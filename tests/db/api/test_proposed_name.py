"""API-002.1: the proposed name and folder over a migrated test schema (acceptance).

Rows are committed through their own connection and deleted by hash in a `finally`, as in
tests/db/api/test_status_files.py, because the app reads through its read-only engine. Every
synthetic name is a coinage, and the dates are far in the future so the seeded rows are the
newest whatever else the session committed. Plants (m4 item 11) are proved served before they
are asserted absent. No caption is shown (API-002.D1), and nothing here writes.
"""

import hashlib
import re
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from sqlalchemy import Engine

from classifier.api.app import create_app, read_only_engine
from classifier.api.report import render_report
from classifier.api.views import (
    FILE_ROW_FIELDS,
    FileFilters,
    build_status,
    file_row,
    rows_query,
)
from classifier.config import Config, load_config

ROOT = Path(__file__).resolve().parents[3]
FUTURE = datetime(2098, 6, 1, 0, 0, tzinfo=UTC)
RAW_PLANT = "Zhyndel-raw-plant"
CAPTION_PLANT = "Qorvex-caption-plant"
HOST_PLANT = "/host/Zhyndel-dir/escape.png"

Seed = Callable[..., str]


@pytest.fixture(scope="module")
def config() -> Config:
    return load_config(ROOT / "config.yaml")


@pytest.fixture
def engine(migrated_db: str) -> Iterator[Engine]:
    eng = read_only_engine(migrated_db)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def client(config: Config, engine: Engine) -> TestClient:
    return TestClient(create_app(config, engine=engine, ollama=None))


@pytest.fixture
def seed(migrated_db: str) -> Iterator[Seed]:
    """Insert committed synthetic rows, each one second newer; delete them by hash at teardown."""
    hashes: list[str] = []
    conn = psycopg.connect(migrated_db, autocommit=True)

    def add(**cols: Any) -> str:
        source_hash = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
        when = FUTURE + timedelta(seconds=len(hashes))
        row: dict[str, Any] = {
            "source_hash": source_hash,
            "short_hash": source_hash[:8],
            "source_path": f"/source/{RAW_PLANT}.png",
            "source_mtime": when,
            "ext": "png",
            "status": "proposed",
            "updated_at": when,
            "original_sanitized": "qorvex-stem",
            "needs_review": True,
            "review_reason": "unsorted",
        }
        row.update(cols)
        if isinstance(row.get("caption"), dict):
            row["caption"] = Jsonb(row["caption"])
        names = ", ".join(row)
        marks = ", ".join(f"%({k})s" for k in row)
        hashes.append(source_hash)
        conn.execute(f"insert into files ({names}) values ({marks})", row)
        return source_hash

    try:
        yield add
    finally:
        try:
            if hashes:
                conn.execute("delete from files where source_hash = any(%s)", [hashes])
        finally:
            conn.close()


def _get(client: TestClient, path: str) -> Any:
    response = client.get(path)
    assert response.status_code == 200, (path, response.status_code)
    return response


def _tr(body: str, source_hash: str) -> str:
    match = re.search(rf'<tr data-hash="{source_hash[:8]}"[^\n]*</tr>', body)
    assert match is not None, "row not served"
    return match.group(0)


def _report(engine: Engine) -> str:
    with engine.connect() as conn:
        status = build_status(conn)
        rows = [file_row(m) for m in conn.execute(rows_query(FileFilters())).mappings()]
    return render_report(status, rows)


def _api_row(client: TestClient, source_hash: str) -> dict[str, Any]:
    rows = _get(client, "/api/files?status=proposed").json()["rows"]
    [row] = [r for r in rows if r["source_hash"] == source_hash]
    return row


def test_a_proposed_row_carries_its_name_and_folder_everywhere(client, engine, seed) -> None:
    h = seed(proposed_path="Adult/Zhyndel/Anime/nsfw_qorvex-name.png", template="descriptive")
    row = _api_row(client, h)
    assert tuple(row) == FILE_ROW_FIELDS and len(row) == 18
    assert row["proposed_name"] == "nsfw_qorvex-name.png"
    assert row["proposed_folder"] == "Adult/Zhyndel/Anime"
    for fragment in ("/ui/latest", "/ui/review?page=1"):
        tr = _tr(_get(client, fragment).text, h)
        assert "<td>nsfw_qorvex-name.png</td><td>Adult/Zhyndel/Anime</td>" in tr
    tr = _tr(_report(engine), h)
    assert "<td>nsfw_qorvex-name.png</td><td>Adult/Zhyndel/Anime</td>" in tr
    assert "template" not in row  # the template's name isn't part of the contract


def test_a_row_before_proposed_has_null_fields_and_dashes(client, engine, seed) -> None:
    h = seed(status="classified", proposed_path=None)
    row = _api_row_any(client, h)
    assert row["proposed_name"] is None and row["proposed_folder"] is None
    assert "<td>—</td><td>—</td>" in _tr(_get(client, "/ui/review?page=1").text, h)
    assert "<td>—</td><td>—</td>" in _tr(_report(engine), h)


def _api_row_any(client: TestClient, source_hash: str) -> dict[str, Any]:
    rows = _get(client, "/api/files?status=classified").json()["rows"]
    [row] = [r for r in rows if r["source_hash"] == source_hash]
    return row


def test_a_bare_name_has_no_folder(client, seed) -> None:
    h = seed(proposed_path="qorvex-name.png")
    row = _api_row(client, h)
    assert row["proposed_name"] == "qorvex-name.png" and row["proposed_folder"] is None


def test_hostile_names_are_escaped_and_never_become_markup(client, engine, seed) -> None:
    h = seed(proposed_path='Zhyndel/<b>Q/"><script>x.png')
    api = _api_row(client, h)
    assert api["proposed_name"] == '"><script>x.png'  # served first: it is held
    assert api["proposed_folder"] == "Zhyndel/<b>Q"
    for body in (
        _tr(_get(client, "/ui/latest").text, h),
        _tr(_get(client, "/ui/review?page=1").text, h),
        _tr(_report(engine), h),
    ):
        assert "&quot;&gt;&lt;script&gt;x.png" in body
        assert "Zhyndel/&lt;b&gt;Q" in body
        assert "<script" not in body.lower() and "<b>" not in body.lower()


@pytest.mark.parametrize(
    "stored",
    [HOST_PLANT, "../Zhyndel/escape.png", "a/../escape.png", "C:/Zhyndel/escape.png"],
)
def test_a_value_that_is_not_a_clean_relative_path_is_dropped(
    client, engine, seed, stored: str
) -> None:
    h = seed(proposed_path=stored)
    row = _api_row(client, h)
    assert row["proposed_name"] is None and row["proposed_folder"] is None
    # Served first: the row is in every output; the stored value is in none.
    bodies = (
        _get(client, "/api/files?status=proposed").text,
        _tr(_get(client, "/ui/latest").text, h),
        _tr(_get(client, "/ui/review?page=1").text, h),
        _tr(_report(engine), h),
    )
    for body in bodies:
        assert "escape.png" not in body and "Zhyndel-dir" not in body


def test_no_source_path_and_no_caption_in_any_output(client, engine, seed) -> None:
    h = seed(
        proposed_path="Unsorted/qorvex-name.png",
        caption={"text": CAPTION_PLANT, "prompt_version": "v1"},
    )
    bodies = {
        "api": _get(client, "/api/files?status=proposed").text,
        "latest": _get(client, "/ui/latest").text,
        "review": _get(client, "/ui/review?page=1").text,
        "report": _report(engine),
    }
    for name, body in bodies.items():
        assert h[:8] in body, name  # served first
        assert "qorvex-name.png" in body, name
        assert RAW_PLANT not in body and "/source/" not in body, name
        assert CAPTION_PLANT not in body, name


def test_the_proposed_fields_stay_out_of_reprs(seed, engine) -> None:
    seed(proposed_path="Unsorted/Zhyndel-held-name.png")
    with engine.connect() as conn:
        rows = [file_row(m) for m in conn.execute(rows_query(FileFilters())).mappings()]
    [row] = [r for r in rows if r.proposed_name == "Zhyndel-held-name.png"]  # held, then hidden
    assert row.proposed_folder == "Unsorted"
    for text in (repr(row), str(row)):
        assert "Zhyndel-held-name" not in text and "Unsorted" not in text
