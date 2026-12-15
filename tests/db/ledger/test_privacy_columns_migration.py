"""SAN-010.2 acceptance: migration 0011 adds the privacy columns, the new caption fields and
`thin_name` (DOC-027; R-SAN-10, R-NAME-14, R-CAP-5; DB-005.D1, SAN-010.D6).

Isolated like the other ledger migration tests: a throwaway schema per test, dropped with
`cascade`. Every value is synthetic; refusals are asserted on the constraint name only.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from classifier.db.models import REAL_FACE_VALUES, REVIEW_REASONS, File, SanitizeLog
from classifier.db.url import to_sqlalchemy_url
from tests.db.db_support import require_db_dsn

INI = Path(__file__).resolve().parents[3] / "classifier" / "db" / "alembic.ini"
HASH = "b" * 64
HMAC = "0123456789abcdef" * 4
NEW_FIELDS = ["caption:colors", "caption:clothing", "caption:setting", "caption:reference"]
OLD_FIELDS = ["filename", "path_segment", "caption:subject", "caption:tag", "exif:GPSLatitude"]
PRIVACY_COLUMNS = {
    "real_face": ("text", True),
    "personal_data": ("boolean", True),
    "privacy_prompt_version": ("text", True),
}
INSERT_FILE = (
    "insert into files (source_hash, short_hash, source_path, source_mtime, ext) "
    "values (%s, 'bbbbbbbb', '/source/x', now(), 'png')"
)
INSERT_LOG = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value) "
    "values (%s, 'r', %s, %s, null)"
)
REFUSED_REASON = "Downgrade refused: rows with review_reason thin_name exist."
REFUSED_FIELD = "Downgrade refused: sanitize_log rows with a new caption field exist."


@pytest.fixture
def schema() -> Iterator[str]:
    name = f"mig_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(require_db_dsn(), autocommit=True) as conn:
        conn.execute(f'create schema "{name}"')
        try:
            yield name
        finally:
            conn.execute(f'drop schema "{name}" cascade')


def _url(schema: str) -> str:
    url = make_url(to_sqlalchemy_url(require_db_dsn())).update_query_dict(
        {"options": f"-c search_path={schema},public"}
    )
    return url.render_as_string(hide_password=False)


@pytest.fixture
def alembic_cfg(schema: str) -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("sqlalchemy.url", _url(schema).replace("%", "%%"))
    return cfg


def _connect(schema: str) -> psycopg.Connection:
    c = psycopg.connect(require_db_dsn(), autocommit=True)
    c.execute(f'set search_path to "{schema}", public')
    return c


@pytest.fixture
def conn(alembic_cfg: Config, schema: str) -> Iterator[psycopg.Connection]:
    """An autocommit connection on a schema at 0011, with one files row."""
    command.upgrade(alembic_cfg, "0011")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        yield c


def _columns(c: psycopg.Connection, schema: str) -> dict[str, tuple[str, bool]]:
    rows = c.execute(
        "select column_name, data_type, is_nullable = 'YES' from information_schema.columns "
        "where table_schema = %s and table_name = 'files' and column_name = any(%s)",
        (schema, list(PRIVACY_COLUMNS)),
    ).fetchall()
    return {name: (kind, nullable) for name, kind, nullable in rows}


def _checks(c: psycopg.Connection) -> dict[str, str]:
    """Postgres's own rendering of every CHECK on `files` and `sanitize_log`."""
    rows = c.execute(
        "select conname, pg_get_constraintdef(oid) from pg_constraint where contype = 'c' "
        "and conrelid in ('files'::regclass, 'sanitize_log'::regclass)"
    ).fetchall()
    return dict(rows)


def _version(c: psycopg.Connection) -> list[tuple[str]]:
    return c.execute("select version_num from alembic_version").fetchall()


def _set(c: psycopg.Connection, column: str, value: object) -> None:
    c.execute(f"update files set {column} = %s where source_hash = %s", (value, HASH))


# --- shape --------------------------------------------------------------------------------


def test_0011_extends_0010_and_the_chain_has_one_head(alembic_cfg: Config) -> None:
    script = ScriptDirectory.from_config(alembic_cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("0011").down_revision == "0010"


def test_the_privacy_columns_are_nullable_and_null_by_default(
    conn: psycopg.Connection, schema: str
) -> None:
    assert _columns(conn, schema) == PRIVACY_COLUMNS
    row = conn.execute(
        "select real_face, personal_data, privacy_prompt_version from files"
    ).fetchone()
    assert row == (None, None, None)  # null until the privacy check runs on the row


def test_there_is_no_original_reference_column(conn: psycopg.Connection, schema: str) -> None:
    # DOC-027.D5: the original stem is never stored.
    rows = conn.execute(
        "select column_name from information_schema.columns "
        "where table_schema = %s and column_name like %s",
        (schema, "%original_ref%"),
    ).fetchall()
    assert rows == []


# --- files.real_face, personal_data, privacy_prompt_version -------------------------------


@pytest.mark.parametrize("value", [*REAL_FACE_VALUES, None])
def test_a_good_real_face_is_accepted(conn: psycopg.Connection, value: str | None) -> None:
    _set(conn, "real_face", value)
    assert conn.execute("select real_face from files").fetchone() == (value,)


@pytest.mark.parametrize("value", ["", "None", "Real", "IDENTIFIABLE", "blurred", "real "])
def test_a_bad_real_face_is_refused(conn: psycopg.Connection, value: str) -> None:
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        _set(conn, "real_face", value)
    assert caught.value.diag.constraint_name == "files_real_face"


@pytest.mark.parametrize("value", [True, False, None])
def test_personal_data_holds_a_boolean(conn: psycopg.Connection, value: bool | None) -> None:
    _set(conn, "personal_data", value)
    assert conn.execute("select personal_data from files").fetchone() == (value,)


def test_privacy_prompt_version_holds_text(conn: psycopg.Connection) -> None:
    _set(conn, "privacy_prompt_version", "privacy_v1")
    assert conn.execute("select privacy_prompt_version from files").fetchone() == ("privacy_v1",)


# --- review_reason ------------------------------------------------------------------------


@pytest.mark.parametrize("reason", REVIEW_REASONS)
def test_every_review_reason_is_accepted(conn: psycopg.Connection, reason: str) -> None:
    _set(conn, "review_reason", reason)
    assert conn.execute("select review_reason from files").fetchone() == (reason,)


@pytest.mark.parametrize("reason", ["thin", "Thin_name", "thin_names", "too_generic"])
def test_an_unknown_review_reason_is_refused(conn: psycopg.Connection, reason: str) -> None:
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        _set(conn, "review_reason", reason)
    assert caught.value.diag.constraint_name == "files_review_reason"


# --- sanitize_log.field -------------------------------------------------------------------


@pytest.mark.parametrize("field", [*NEW_FIELDS, *OLD_FIELDS])
def test_the_new_and_old_fields_are_accepted(conn: psycopg.Connection, field: str) -> None:
    conn.execute(INSERT_LOG, (HASH, field, HMAC))


@pytest.mark.parametrize(
    "field",
    ["caption:colour", "caption:color", "caption:reference2", "Caption:colors",
     "caption:clothes", "caption:settings", "caption:"],
)  # fmt: skip
def test_a_look_alike_field_is_refused(conn: psycopg.Connection, field: str) -> None:
    with pytest.raises(psycopg.errors.CheckViolation) as caught:
        conn.execute(INSERT_LOG, (HASH, field, HMAC))
    assert caught.value.diag.constraint_name == "sanitize_log_field"


def test_the_new_values_are_refused_before_0011(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "0010")
    with _connect(schema) as c:
        c.execute(INSERT_FILE, (HASH,))
        with pytest.raises(psycopg.errors.CheckViolation):
            _set(c, "review_reason", "thin_name")
        for field in NEW_FIELDS:
            with pytest.raises(psycopg.errors.CheckViolation):
                c.execute(INSERT_LOG, (HASH, field, HMAC))


# --- downgrade (DB-005.D1, SAN-010.D6) ----------------------------------------------------


def test_downgrade_refuses_while_thin_name_is_held(
    alembic_cfg: Config, conn: psycopg.Connection
) -> None:
    _set(conn, "review_reason", "thin_name")
    with pytest.raises(RuntimeError) as caught:
        command.downgrade(alembic_cfg, "0010")
    assert str(caught.value) == REFUSED_REASON
    assert _version(conn) == [("0011",)]
    assert conn.execute("select review_reason from files").fetchone() == ("thin_name",)


@pytest.mark.parametrize("field", NEW_FIELDS)
def test_downgrade_refuses_while_a_new_field_is_held(
    alembic_cfg: Config, conn: psycopg.Connection, field: str
) -> None:
    conn.execute(INSERT_LOG, (HASH, field, HMAC))
    with pytest.raises(RuntimeError) as caught:
        command.downgrade(alembic_cfg, "0010")
    assert str(caught.value) == REFUSED_FIELD
    assert _version(conn) == [("0011",)]
    assert conn.execute("select field from sanitize_log").fetchall() == [(field,)]


def test_downgrade_drops_the_privacy_columns_without_refusing(
    alembic_cfg: Config, conn: psycopg.Connection, schema: str
) -> None:
    # SAN-010.D6: the values can be recomputed (a reclassify reruns the check).
    _set(conn, "real_face", "identifiable")
    _set(conn, "personal_data", True)
    _set(conn, "privacy_prompt_version", "privacy_v1")
    conn.execute(INSERT_LOG, (HASH, "caption:tag", HMAC))  # an 0009 field doesn't block 0011
    command.downgrade(alembic_cfg, "0010")
    assert _version(conn) == [("0010",)]
    assert _columns(conn, schema) == {}
    checks = _checks(conn)
    assert "files_real_face" not in checks
    assert "thin_name" not in checks["files_review_reason"]
    assert "caption:colors" not in checks["sanitize_log_field"]
    assert "caption:tag" in checks["sanitize_log_field"]
    assert conn.execute("select count(*) from sanitize_log").fetchone() == (1,)


def test_downgrade_restores_0010s_checks_exactly(alembic_cfg: Config, schema: str) -> None:
    command.upgrade(alembic_cfg, "0010")
    with _connect(schema) as c:
        before = _checks(c)
        command.upgrade(alembic_cfg, "0011")
        assert _checks(c) != before
        command.downgrade(alembic_cfg, "0010")
        assert _checks(c) == before
        command.upgrade(alembic_cfg, "0011")  # and up again
        assert _version(c) == [("0011",)]


# --- the ORM mirrors the migration --------------------------------------------------------


def test_the_orm_mirrors_the_migration(conn: psycopg.Connection, schema: str) -> None:
    # Same SQL: create the ORM's two tables in a second schema and compare Postgres's rendering
    # of the CHECKs and of the privacy columns.
    mirror = f"{schema}_orm"
    (vector_schema,) = conn.execute(
        "select n.nspname from pg_extension e join pg_namespace n on n.oid = e.extnamespace "
        "where e.extname = 'vector'"
    ).fetchone()  # files.image_vec's type lives where 0001 installed the extension
    conn.execute(f'create schema "{mirror}"')
    try:
        url = make_url(to_sqlalchemy_url(require_db_dsn())).update_query_dict(
            {"options": f"-c search_path={mirror},{vector_schema},public"}
        )
        engine = create_engine(url.render_as_string(hide_password=False))
        try:
            File.__table__.create(engine)
            SanitizeLog.__table__.create(engine)
        finally:
            engine.dispose()
        conn.execute(f'set search_path to "{mirror}", public')
        from_orm = (_checks(conn), _columns(conn, mirror))
        conn.execute(f'set search_path to "{schema}", public')
        assert from_orm == (_checks(conn), _columns(conn, schema))
    finally:
        conn.execute(f'drop schema "{mirror}" cascade')
