"""CLI-005.1: the classify columns of the dry-run CSV, with no database."""

import csv
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from classifier.cli import app
from classifier.cli.dry_run_report import (
    COLUMNS,
    REPORT_FOLDER_FAILED,
    REPORT_WRITE_FAILED,
    LedgerRow,
    ReportFolderError,
    ReportWriteError,
    folder_resolver,
    write_csv,
)
from classifier.config import Config
from tests.unit.cli.test_dry_run_config_errors import _config_file, _fake_run_result, _FakeConn

STAMP = datetime(2026, 10, 6, 12, 0, 0, tzinfo=UTC)
REAL_CONFIG = Path(__file__).resolve().parents[3] / "config.yaml"
PLANTED = "Qorvex-secret"  # made up; it may reach the CSV only


def _classified(**kw: object) -> LedgerRow:
    base: dict[str, object] = {
        "source_hash": "c" * 64,
        "short_hash": "c" * 8,
        "source_path": f"/source/{PLANTED}.png",
        "sanitized_name": f"{PLANTED}-stem",
        "status": "classified",
        "reason": None,
        "format": "Zhyndelfmt",
        "topic": f"{PLANTED}-topic",
        "branch": "safe",
        "needs_review": False,
    }
    return LedgerRow(**{**base, **kw})  # type: ignore[arg-type]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_classify_columns_follow_proposed_output(tmp_path: Path) -> None:
    assert COLUMNS[COLUMNS.index("proposed_output") + 1 :] == (
        "format",
        "topic",
        "branch",
        "needs_review",
        "review_reason",
        "proposed_folder",
        "real_face",  # SAN-010.3: appended after the classify columns
        "personal_data",
        "cleared",
    )
    rows = [
        _classified(),
        _classified(format="unsorted", topic=None, needs_review=True, review_reason="unsorted"),
        LedgerRow("d" * 64, "d" * 8, "/source/y.png", None, "queued", None),
    ]
    written = _read(write_csv(str(tmp_path), STAMP, rows, lambda row: "F/" + row.short_hash))
    assert [r["format"] for r in written] == ["Zhyndelfmt", "unsorted", ""]
    assert [r["topic"] for r in written] == [PLANTED + "-topic", "", ""]
    assert [r["branch"] for r in written] == ["safe", "safe", ""]
    assert [r["needs_review"] for r in written] == ["false", "true", ""]
    assert [r["review_reason"] for r in written] == ["", "unsorted", ""]
    assert [r["proposed_folder"] for r in written] == ["F/cccccccc", "F/cccccccc", "F/dddddddd"]
    assert all(r["proposed_output"] == "" for r in written)


def test_the_privacy_columns_come_from_the_ledger_and_cleared(tmp_path: Path) -> None:
    # SAN-010.3 (scope addition on #351): box-only columns; `cleared` is `cleared()`'s answer.
    clear = {"real_face": "none", "personal_data": False, "topic": "Vrelk"}
    rows = [
        _classified(**clear),
        _classified(**{**clear, "real_face": "real"}),  # Q-12: a real face blocks
        _classified(**{**clear, "personal_data": True}),
        _classified(**{**clear, "name_redacted": True}),  # SAN-010.D8
        _classified(**{**clear, "topic": "people"}),
        _classified(**{**clear, "has_sensitive_text": True}),
        _classified(**{**clear, "has_sensitive_text": None}),  # SAN-010.D7: OCR off
        _classified(),  # never checked (SAN-010.D4)
    ]
    written = _read(write_csv(str(tmp_path), STAMP, rows))
    assert [r["real_face"] for r in written] == ["none", "real"] + ["none"] * 5 + [""]
    assert [r["personal_data"] for r in written] == (
        ["false", "false", "true"] + ["false"] * 4 + [""]
    )
    # The last row was never checked: blank, which reads as not cleared (SAN-010.D4).
    assert [r["cleared"] for r in written] == (["true"] + ["false"] * 5 + ["true", ""])


def test_the_privacy_facts_stay_out_of_the_repr() -> None:
    row = _classified(real_face="identifiable", personal_data=True, name_redacted=True)
    for text in (repr(row), str(row)):
        assert "identifiable" not in text and "name_redacted" not in text


def test_without_a_resolver_proposed_folder_is_empty(tmp_path: Path) -> None:
    written = _read(write_csv(str(tmp_path), STAMP, [_classified()]))
    assert [r["proposed_folder"] for r in written] == [""]


def test_repr_and_str_hide_every_path_name_and_category() -> None:
    row = _classified()
    for text in (repr(row), str(row)):
        assert PLANTED not in text
        assert "Zhyndelfmt" not in text
        assert "/source" not in text
    assert "cccccccc" in repr(row)  # hashes stay visible


def test_a_non_utf8_name_is_written_back_as_its_original_bytes(tmp_path: Path) -> None:
    raw = b"/source/caf\xe9.png"  # a latin-1 name, held as a surrogate escape
    row = _classified(source_path=raw.decode("utf-8", errors="surrogateescape"))
    assert raw in write_csv(str(tmp_path), STAMP, [row]).read_bytes()


def test_a_lone_surrogate_outside_the_escape_range_is_a_fixed_error(tmp_path: Path) -> None:
    row = _classified(source_path="/source/\ud800.png")
    with pytest.raises(ReportWriteError) as caught:
        write_csv(str(tmp_path), STAMP, [row])
    assert str(caught.value) == REPORT_WRITE_FAILED
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_a_folder_problem_leaves_no_report_and_no_value_in_the_error(tmp_path: Path) -> None:
    def broken(row: LedgerRow) -> str:
        raise ReportFolderError(REPORT_FOLDER_FAILED)

    with pytest.raises(ReportFolderError) as caught:
        write_csv(str(tmp_path), STAMP, [_classified()], broken)
    assert not (tmp_path / "reports").exists()
    assert str(caught.value) == REPORT_FOLDER_FAILED
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


# --- CLI-005.1.4: no partial report; the CLI-level surrogate case; the resolver ------------


def test_an_unencodable_row_leaves_no_report_file_at_all(tmp_path: Path) -> None:
    rows = [_classified(), _classified(source_path="/source/\ud800.png")]
    with pytest.raises(ReportWriteError):
        write_csv(str(tmp_path), STAMP, rows)
    assert not (tmp_path / "reports").exists()  # encoded in memory first: not even a header
    (tmp_path / "reports").mkdir()
    with pytest.raises(ReportWriteError):
        write_csv(str(tmp_path), STAMP, rows)
    assert list((tmp_path / "reports").iterdir()) == []


def test_a_write_failure_after_the_file_was_created_leaves_it_and_a_rerun_writes_anew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = write_csv(str(tmp_path), STAMP, [_classified()])
    real_open = Path.open

    class Failing:
        def __enter__(self) -> "Failing":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def write(self, data: bytes) -> int:
            raise OSError(28, "no space", "/source/Qorvex-secret")

    def opening(self: Path, mode: str = "r", *args: object, **kwargs: object):
        handle = real_open(self, mode, *args, **kwargs)  # type: ignore[arg-type]
        if "x" in mode:
            handle.close()
            return Failing()  # the file exists now, as the exclusive open created it
        return handle

    monkeypatch.setattr(Path, "open", opening)
    with pytest.raises(ReportWriteError) as caught:
        write_csv(str(tmp_path), STAMP, [_classified()])
    assert str(caught.value) == REPORT_WRITE_FAILED
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    # the partial file stays (only fileops/delete.py deletes); nothing else is touched
    left = sorted(p.name for p in (tmp_path / "reports").iterdir())
    assert left == sorted([first.name, "dry-run-20261006T120000Z-1.csv"])
    monkeypatch.undo()
    again = write_csv(str(tmp_path), STAMP, [_classified()])
    assert again.name == "dry-run-20261006T120000Z-2.csv"  # a re-run writes a new report


def test_the_cli_reports_a_lone_surrogate_path_with_fixed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_file(tmp_path)
    row = _classified(source_path="/source/Qorvex-\ud800-secret.png")
    monkeypatch.setattr("classifier.cli.psycopg.connect", lambda dsn: _FakeConn())
    monkeypatch.setattr("classifier.cli.dry_run_report.rows_under_root", lambda c, r, i: [row])
    monkeypatch.setattr("classifier.cli.dry_run_report.folder_resolver", lambda c, cfg: None)
    monkeypatch.setattr("classifier.cli.run", lambda cfg, dry_run: _fake_run_result())
    result = CliRunner().invoke(
        app, ["dry-run", "--csv", "--config", str(config)], env={"DB_DSN": "postgresql://u:p@db/x"}
    )
    assert result.exit_code == 2, result.output
    assert result.stderr == f"error: {REPORT_WRITE_FAILED}\n"
    for stream in (result.stdout, result.stderr):
        assert PLANTED not in stream
        assert "\ud800" not in stream
        assert "ud800" not in stream
    assert "Traceback" not in result.output
    assert not (tmp_path / "res" / "reports").exists()


class _Cursor:
    def __init__(self, rows: list[tuple]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple]:
        return self._rows


class _CategoriesConn:
    """Answers the categories query: (id, axis, name, folder, min_score, branch, parent_id)."""

    def execute(self, sql: str) -> _Cursor:
        return _Cursor(
            [
                (1, "format", "Zhyndelfmt", "Zhyndel", None, "any", None),
                (2, "format", "unsorted", "Unsorted", None, "any", None),
                (3, "topic", "Qorvex", "Qorvex", None, "any", None),
            ]
        )


def test_an_unknown_format_or_removed_topic_gets_an_empty_proposed_folder() -> None:
    """DB-003.D1: the ledger keeps the old text; the report leaves the folder blank."""
    config = Config.model_validate(yaml.safe_load(REAL_CONFIG.read_text(encoding="utf-8")))
    folder_of = folder_resolver(_CategoriesConn(), config)  # type: ignore[arg-type]
    assert folder_of(_classified(format="Zhyndelfmt", topic="Qorvex")) == "Qorvex/Zhyndel"
    assert folder_of(_classified(format="Zhyndelfmt", topic=None)) != ""
    assert folder_of(_classified(format="Removedfmt", topic=None)) == ""
    assert folder_of(_classified(format="Zhyndelfmt", topic="Removedtopic")) == ""
    assert folder_of(_classified(status="queued")) == ""


def test_a_proposed_row_carries_its_name_and_folder() -> None:
    """NAME-002.1.3: `proposed_output` is the name node's path; the folder is its parent."""
    config = Config.model_validate(yaml.safe_load(REAL_CONFIG.read_text(encoding="utf-8")))
    folder_of = folder_resolver(_CategoriesConn(), config)  # type: ignore[arg-type]
    proposed = _classified(status="proposed", proposed_path="Qorvex/Zhyndel/thexil_001.png")
    assert folder_of(proposed) == "Qorvex/Zhyndel"
    # Taken from the stored path, so a category removed since doesn't blank it.
    gone = _classified(status="proposed", format="Removedfmt", proposed_path="A/B/x_001.png")
    assert folder_of(gone) == "A/B"
    # A proposed row with no path (not written by the name node) falls back to nothing.
    assert folder_of(_classified(status="proposed", format=None)) == ""


def test_the_csv_writes_proposed_output_only_when_there_is_one(tmp_path: Path) -> None:
    rows = [
        _classified(status="proposed", proposed_path="Qorvex/Zhyndel/thexil_001.png"),
        _classified(),
    ]
    written = _read(write_csv(str(tmp_path), STAMP, rows, lambda row: "F"))
    assert [r["proposed_output"] for r in written] == ["Qorvex/Zhyndel/thexil_001.png", ""]
    assert "proposed_path" not in repr(rows[0]) and "thexil" not in repr(rows[0])
