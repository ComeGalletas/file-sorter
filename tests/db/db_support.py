"""TST-002.1: the one place that checks `DB_DSN` for the db tier."""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import psycopg
import pytest


def require_db_dsn() -> str:
    dsn = os.environ.get("DB_DSN")
    if not dsn:
        pytest.fail(
            "DB_DSN is not set: the db tier needs the throwaway Postgres of the `test` "
            "compose profile. Run it with `make test` (or "
            "`docker compose --profile test run --rm test pytest tests/db`).",
            pytrace=False,
        )
    return dsn


def database_name(dsn: str) -> str:
    return urlsplit(dsn).path.lstrip("/")


@contextmanager
def private_database(base_dsn: str) -> Iterator[str]:
    """TST-017.1: yield the DSN of a throwaway database `fs_<uuid>` on the base DSN's server.

    The run lock is a Postgres advisory lock, which is scoped to the database, not the schema
    (DB-007.D1). Two pytest runs on one `db-test` that each isolate by schema still share it,
    so a `run(...)` in one raises `RunLockedError` while the other holds it. A database of its
    own per fixture gives each run its own lock; the lock key itself is unchanged.

    It is dropped on exit, with `force` so a leaked connection can't keep it. Nothing sweeps
    leftovers at startup, because that could drop a database another live run is using. After
    a killed run, drop one by hand: `drop database "fs_<uuid>" with (force)`, or take `db-test`
    down (it is throwaway, on tmpfs).
    """
    name = f"fs_{uuid.uuid4().hex[:12]}"
    parts = urlsplit(base_dsn)
    dsn = parts._replace(path=f"/{name}").geturl()
    with psycopg.connect(base_dsn, autocommit=True) as admin:
        admin.execute(f'create database "{name}"')
        try:
            with psycopg.connect(dsn, autocommit=True) as own:
                own.execute("create extension if not exists vector schema public")
            yield dsn
        finally:
            admin.execute(f'drop database if exists "{name}" with (force)')
