"""SAN-010.3: the dry-run CSV's privacy columns against a real ledger (scope addition on #351).

`rows_under_root` reads `cleared()`'s inputs; a name or path redaction by any rule that isn't a
listed entity rule blocks `cleared` (SAN-010.D8). Synthetic hashes, coined names and invented
rule ids only; each test runs in the `db` fixture's rolled-back transaction.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from classifier.cli.dry_run_report import rows_under_root, write_csv

ROOT = "/source/qorvex-root"
STAMP = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
HMAC = "0123456789abcdef" * 4
ENTITY = "zorp-entity"


def _add(db: psycopg.Connection, n: int, *, face: str | None = "none") -> str:
    h = f"{n:064x}"
    db.execute(
        "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
        " topic, real_face, personal_data) values (%s, %s, %s, now(), 'png', 'classified',"
        " 'Vrelk', %s, %s)",
        (h, h[:8], f"{ROOT}/{n}.png", face, None if face is None else False),
    )
    return h


def _log(db: psycopg.Connection, h: str, rule_id: str) -> None:
    db.execute(
        "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
        " values (%s, %s, 'filename', %s, null)",
        (h, rule_id, HMAC),
    )


def _cells(tmp_path: Path, db: psycopg.Connection, ids: list[str]) -> dict[str, tuple]:
    path = write_csv(str(tmp_path), STAMP, rows_under_root(db, ROOT, ids))
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            r["source_hash"]: (r["real_face"], r["personal_data"], r["cleared"])
            for r in csv.DictReader(handle)
        }


def test_the_privacy_columns_and_cleared(db: psycopg.Connection, tmp_path: Path) -> None:
    clear, entity, literal, unchecked = (
        _add(db, 1),
        _add(db, 2),
        _add(db, 3),
        _add(db, 4, face=None),
    )
    _log(db, entity, ENTITY)
    _log(db, literal, "zorp-literal")
    cells = _cells(tmp_path, db, [ENTITY])
    assert cells[clear] == ("none", "false", "true")
    assert cells[entity] == ("none", "false", "true")  # an entity redaction doesn't block
    assert cells[literal] == ("none", "false", "false")  # SAN-010.D8
    assert cells[unchecked] == ("", "", "")  # SAN-010.D4: never checked, blank (not cleared)


def test_without_entity_ids_every_name_redaction_blocks(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    h = _add(db, 5)
    _log(db, h, ENTITY)
    assert _cells(tmp_path, db, [])[h] == ("none", "false", "false")
