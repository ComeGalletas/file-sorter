"""TST-017.1 acceptance: two test runs on one `db-test` can't collide on the run lock.

The run lock is a Postgres advisory lock (DB-007.D1), scoped to the database, not the schema.
`migrated_schema` and `migrated_db` therefore build a private database, so a second pytest
process that holds the lock on the shared database never makes this process's `run(...)` raise
RunLockedError. "The other process" is a plain connection to the base database here. Every
value is synthetic.
"""

from pathlib import Path

import psycopg
import pytest
import yaml
from sqlalchemy import Connection, create_engine
from sqlalchemy.pool import NullPool

from classifier.config import Config
from classifier.db.runlock import release_run_lock, try_run_lock
from classifier.db.url import to_sqlalchemy_url
from classifier.graph.ingest import IngestResult
from classifier.graph.nodes import Node
from classifier.graph.run import RunLockedError, run
from tests.db.db_support import database_name, private_database, require_db_dsn
from tests.integration.schema_support import migrated_schema

REAL_CONFIG = Path(__file__).resolve().parents[2] / "config.yaml"
NODES = (Node("ingest", lambda conn, ctx: IngestResult(new=0, duplicate=0)),)


def _config(tmp_path: Path, dsn: str) -> Config:
    source = tmp_path / "source"
    source.mkdir(exist_ok=True)
    data = yaml.safe_load(REAL_CONFIG.read_text(encoding="utf-8"))
    data["paths"] = {"source_root": str(source), "results_root": str(tmp_path / "results")}
    data["db"] = {"dsn": dsn}
    return Config.model_validate(data)


def _session(dsn: str) -> Connection:
    """A session of its own, as another pytest process would have (the lock takes SQLAlchemy)."""
    return create_engine(to_sqlalchemy_url(dsn), poolclass=NullPool).connect()


def _holds_lock(dsn: str) -> Connection:
    conn = _session(dsn)
    assert try_run_lock(conn) is True, "nothing else should hold the run lock here"
    return conn


def _exists(base: str, name: str) -> bool:
    with psycopg.connect(base) as conn:
        row = conn.execute("select count(*) from pg_database where datname = %s", (name,))
        return row.fetchone() == (1,)


def test_premise_two_sessions_on_one_database_contend() -> None:
    """The collision itself: the lock is database-wide, so a second session is refused."""
    base = require_db_dsn()
    with _holds_lock(base) as first, _session(base) as second:
        assert try_run_lock(second) is False
        release_run_lock(first)
        assert try_run_lock(second) is True
        release_run_lock(second)


def test_a_run_ignores_a_lock_held_on_the_shared_database(tmp_path: Path) -> None:
    """The bug: another process holds the lock on `db-test`; this run must not see it."""
    base = require_db_dsn()
    with _holds_lock(base) as other_process, migrated_schema(base) as dsn:
        try:
            result = run(_config(tmp_path, dsn), dry_run=True, nodes=NODES)
        except RunLockedError:
            pytest.fail("a run in a private database was refused by another process's lock")
        finally:
            release_run_lock(other_process)
        assert result.record_id > 0


def test_two_private_databases_hold_the_lock_at_once() -> None:
    base = require_db_dsn()
    with migrated_schema(base) as first, migrated_schema(base) as second:
        assert database_name(first) != database_name(second)
        with _session(first) as a, _session(second) as b:
            assert try_run_lock(a) is True
            assert try_run_lock(b) is True
            release_run_lock(a)
            release_run_lock(b)


def test_a_private_database_is_dropped_on_exit() -> None:
    base = require_db_dsn()
    with private_database(base) as dsn:
        name = database_name(dsn)
        assert name.startswith("fs_")
        assert name != database_name(base)
        assert _exists(base, name)
    assert not _exists(base, name)
