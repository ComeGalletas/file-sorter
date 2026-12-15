"""CAP-001.2.7 acceptance: migration 0009 lets `sanitize_log.field` name caption fields.

Isolated like test_sanitize_log_migration.py: a throwaway schema per test. Synthetic values only.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from classifier.db.url import to_sqlalchemy_url
from tests.db.db_support import require_db_dsn

INI = Path(__file__).resolve().parents[3] / "classifier" / "db" / "alembic.ini"
HASH = "a" * 64
HMAC = "0123456789abcdef" * 4
CAPTION_FIELDS = ["caption:subject", "caption:detail", "caption:caption", "caption:tag"]
INSERT_FILE = (
    "insert into files (source_hash, short_hash, source_path, source_mtime, ext) "
    "values (%s, 'aaaaaaaa', '/source/x', now(), 'png')"
)
INSERT_LOG = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value) "
    "values (%s, %s, %s, %s, %s)"
)


@pytest.fixture
def schema() -> Iterator[str]:
    name = f"mig_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(require_db_dsn(), autocommit=True) as conn:
        conn.execute(f'create schema "{name}"')
        try:
            yield name
        finally:
            conn.execute(f'drop schema "{name}" cascade')


@pytest.fixture
def alembic_cfg(schema: str) -> Config:
    url = make_url(to_sqlalchemy_url(require_db_dsn())).update_query_dict(
        {"options": f"-c search_path={schema},public"}
    )
    cfg = Config(str(INI))
    rendered = url.render_as_string(hide_password=False).replace("%", "%%")
    cfg.set_main_option("sqlalchemy.url", rendered)
    return cfg


def _connect(schema: str) -> psycopg.Connection:
    c = psycopg.connect(require_db_dsn(), autocommit=True)
    c.execute(f'set search_path to "{schema}", public')
    return c


def test_0009_extends_0008_and_the_chain_has_one_head(alembic_cfg: Config) -> None:
    script = ScriptDirectory.from_config(alembic_cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("0009").down_revision == "0008"


@pytest.mark.parametrize("field", CAPTION_FIELDS)
def test_caption_fields_insert_after_upgrade(alembic_cfg: Config, schema: str, field: str) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        c.execute(INSERT_LOG, (HASH, "person-names", field, HMAC, "[name]"))
        assert c.execute("select count(*) from sanitize_log").fetchone() == (1,)


@pytest.mark.parametrize(
    "field", ["caption", "caption:", "caption:other", "Caption:tag", "caption:tag2"]
)
def test_other_caption_shapes_are_still_rejected(
    alembic_cfg: Config, schema: str, field: str
) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(INSERT_LOG, (HASH, "r", field, HMAC, None))


def test_old_fields_still_work(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        for field in ("filename", "path_segment", "exif:GPSLatitude"):
            c.execute(INSERT_LOG, (HASH, "r", field, HMAC, None))


def test_caption_fields_are_refused_before_0009(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "0008")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(INSERT_LOG, (HASH, "r", "caption:tag", HMAC, None))


def test_downgrade_and_back_keeps_older_rows(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        c.execute(INSERT_LOG, (HASH, "r", "filename", HMAC, "[x]"))

    command.downgrade(alembic_cfg, "0008")
    with _connect(schema) as c:
        assert c.execute("select version_num from alembic_version").fetchall() == [("0008",)]
        assert c.execute("select count(*) from sanitize_log").fetchone() == (1,)
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(INSERT_LOG, (HASH, "r", "caption:tag", HMAC, None))

    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_LOG, (HASH, "r", "caption:tag", HMAC, None))


def test_downgrade_refuses_while_a_caption_row_exists(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "0009")  # the revision under test, not head (0010 follows it)
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        c.execute(INSERT_LOG, (HASH, "r", "caption:subject", HMAC, "[x]"))

    with pytest.raises(RuntimeError, match="Downgrade refused"):
        command.downgrade(alembic_cfg, "0008")
    with _connect(schema) as c:
        assert c.execute("select count(*) from sanitize_log").fetchone() == (1,)
        assert c.execute("select version_num from alembic_version").fetchall() == [("0009",)]
