"""SAN-013.2 acceptance: migration 0013 adds `sanitize_log.blocks_clearing` (R-SAN-10).

Isolated like test_sanitize_log_caption_migration.py: a throwaway schema per test. Synthetic
values only.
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
HASH = "b" * 64
HMAC = "0123456789abcdef" * 4
INSERT_FILE = (
    "insert into files (source_hash, short_hash, source_path, source_mtime, ext) "
    "values (%s, 'bbbbbbbb', '/source/x', now(), 'png')"
)
INSERT_LOG = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value) "
    "values (%s, 'zorp-phone', 'filename', %s, '[n]')"
)
COLUMN = (
    "select data_type, is_nullable, column_default from information_schema.columns "
    "where table_schema = %s and table_name = 'sanitize_log' and column_name = 'blocks_clearing'"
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


def test_0013_extends_0012_and_the_chain_has_one_head(alembic_cfg: Config) -> None:
    script = ScriptDirectory.from_config(alembic_cfg)
    assert script.get_heads() == ["0013"]
    assert script.get_revision("0013").down_revision == "0012"


def test_the_column_is_a_boolean_not_null_default_true(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        assert c.execute(COLUMN, (schema,)).fetchone() == ("boolean", "NO", "true")


def test_a_row_written_before_the_upgrade_keeps_blocking(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "0012")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        c.execute(INSERT_LOG, (HASH, HMAC))
    command.upgrade(alembic_cfg, "0013")
    with _connect(schema) as c:
        assert c.execute("select blocks_clearing from sanitize_log").fetchall() == [(True,)]
        # A writer that doesn't name the column gets the blocking default too.
        c.execute(INSERT_LOG, (HASH, HMAC))
        assert c.execute("select bool_and(blocks_clearing) from sanitize_log").fetchone() == (True,)
        with pytest.raises(psycopg.errors.NotNullViolation):
            c.execute("update sanitize_log set blocks_clearing = null")


def test_the_downgrade_drops_the_column_and_keeps_the_rows(
    alembic_cfg: Config, schema: str
) -> None:
    command.upgrade(alembic_cfg, "head")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        c.execute(INSERT_LOG, (HASH, HMAC))
        c.execute("update sanitize_log set blocks_clearing = false")
    command.downgrade(alembic_cfg, "0012")
    with _connect(schema) as c:
        assert c.execute(COLUMN, (schema,)).fetchone() is None
        assert c.execute("select count(*) from sanitize_log").fetchone() == (1,)
