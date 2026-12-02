"""NAME-002.1.2: the name node against a real ledger (R-NAME-1 to R-NAME-8, R-SAN-7; NAME-002.D1
to D8). Captions, names and categories are artificial coinages; no image is read or written.

The node only lists folders under `results_root`, so each test snapshots the tree before and
after and asserts nothing changed. A planted caption value and a planted source path are held
first (they reach the ledger), then asserted absent from every log line and from the result.
"""

import logging
import os
from pathlib import Path

import psycopg
import pytest
import yaml
from psycopg.types.json import Jsonb

from classifier.config import Config
from classifier.graph.name import (
    CAPTION_MISSING,
    FOLDER_FAILED,
    TARGET_UNREADABLE,
    NameResult,
    name,
)
from classifier.graph.nodes import NodeContext

REPO = Path(__file__).resolve().parents[3]
PATH_SECRET = "Qorvex-Zhyndel-pathsecret"  # planted in source_path
CAPTION_SECRET = "Vrelkplant"  # planted in a caption's subject


def _hash(n: int) -> str:
    return f"{n:064x}"


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    source, results = tmp_path / "source", tmp_path / "results"
    (results / ".work").mkdir(parents=True)
    source.mkdir()
    return source, results


@pytest.fixture
def rules_file(tmp_path: Path) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "exif": {"mode": "strip_all", "keep": []},
                "rules": [
                    {
                        "id": "hushed",
                        "type": "literal",
                        "values": ["glorm_002"],
                        "replace": "[HUSHED]",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def config(rules_file: Path) -> Config:
    data = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    data["sanitizer"]["rules_file"] = str(rules_file)
    return Config.model_validate(data)


@pytest.fixture(autouse=True)
def categories(db: psycopg.Connection) -> None:
    """Two formats (one of them `unsorted`) and two topics, the second nested under the first."""
    db.execute("delete from categories")  # the seed (and its template assignments)
    db.execute(
        "insert into categories (axis, name, folder) values "
        "('format', 'Glorpic', 'Glorpic-dir'), ('format', 'unsorted', 'Unsorted'),"
        " ('topic', 'Vexmoor', 'Vexmoor-dir')"
    )
    db.execute(
        "insert into categories (axis, name, folder, parent_id) "
        "select 'topic', 'Krandle', 'Krandle-dir', id from categories where name = 'Vexmoor'"
    )


def _caption(subject: str = "Zhyndel", detail: str = "beside a quarbish") -> dict[str, object]:
    return {
        "subject": subject,
        "detail": detail,
        "caption": f"{subject} {detail}.",
        "tags": ["plimmer", "glorm"],
    }


def _add(
    db: psycopg.Connection,
    n: int,
    *,
    caption: object = ...,
    fmt: str | None = "Glorpic",
    topic: str | None = None,
    branch: str = "safe",
    status: str = "captioned",
    ext: str = "png",
    animated: bool = False,
) -> str:
    source_hash = _hash(n)
    db.execute(
        "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
        " original_sanitized, branch, format, topic, animated, caption)"
        " values (%s, %s, %s, '2030-03-04 05:06:07+00', %s, %s, 'qorvex draft',"
        " %s, %s, %s, %s, %s)",
        (
            source_hash,
            source_hash[:8],
            f"/source/{PATH_SECRET}.png",
            ext,
            status,
            branch,
            fmt,
            topic,
            animated,
            Jsonb(_caption() if caption is ... else caption),
        ),
    )
    return source_hash


def _ctx(folders: tuple[Path, Path], config: Config) -> NodeContext:
    return NodeContext(folders[0], True, folders[1], config)


def _row(db: psycopg.Connection, source_hash: str) -> dict[str, object]:
    cursor = db.execute(
        "select status, template, proposed_path, error from files where source_hash = %s",
        (source_hash,),
    )
    names = [c.name for c in cursor.description]
    return dict(zip(names, cursor.fetchone(), strict=True))


def _tree(root: Path) -> list[str]:
    return sorted(
        os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
        for d, dirs, files in os.walk(root)
        for f in [*files, *(x + "/" for x in dirs)]
    )


def test_a_captioned_row_is_proposed_in_its_folder(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 1)
    before = _tree(folders[1])
    result = name(db, _ctx(folders, config))
    assert result == NameResult(proposed=1)
    row = _row(db, h)
    # No topic: the no_topic folder; the default template `descriptive` (D3), seq 1.
    assert row["status"] == "proposed" and row["template"] == "descriptive"
    assert row["proposed_path"] == "General/Glorpic-dir/zhyndel_beside_a_quarbish_001.png"
    assert row["error"] is None
    assert _tree(folders[1]) == before  # nothing written under results_root


def test_a_topic_row_goes_into_its_nested_topic_folder(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 2, topic="Krandle")
    name(db, _ctx(folders, config))
    assert _row(db, h)["proposed_path"].startswith("Vexmoor-dir/Krandle-dir/Glorpic-dir/")


def test_an_unsorted_row_keeps_its_topic_for_the_category_token(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-002.D8: {category} is {topic}_{format}; the folder is still Unsorted (R-CLS-5).
    db.execute(
        "insert into template_assignments (scope, template_id) "
        "select 'global', id from naming_templates where name = 'category-seq' "
        "on conflict (scope) where scope = 'global' "
        "do update set template_id = excluded.template_id"
    )
    h = _add(db, 3, fmt="unsorted", topic="Vexmoor")
    name(db, _ctx(folders, config))
    row = _row(db, h)
    assert row["template"] == "category-seq"
    assert row["proposed_path"] == "Unsorted/vexmoor_unsorted_0001.png"


def test_an_adult_row_is_mirrored_with_the_prefix(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 4, branch="nsfw", topic="Vexmoor")
    result = name(db, _ctx(folders, config))
    assert result == NameResult(proposed=1, adult=1)
    path = _row(db, h)["proposed_path"]
    assert path.startswith("Adult/Vexmoor-dir/Glorpic-dir/nsfw_zhyndel_")


def test_the_adult_template_override_applies_to_adult_rows_only(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    config = config.model_copy(
        update={"naming": config.naming.model_copy(update={"nsfw_template": "hash"})}
    )
    safe, adult = _add(db, 5), _add(db, 6, branch="nsfw")
    name(db, _ctx(folders, config))
    assert _row(db, safe)["template"] == "descriptive"
    assert _row(db, adult)["template"] == "hash"
    assert _row(db, adult)["proposed_path"].endswith(f"/nsfw_{_hash(6)[:8]}.png")


def test_assignment_precedence_topic_then_format_then_global(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    def assign(category: str, axis: str, template: str) -> None:
        db.execute(
            "insert into template_assignments (scope, category_id, template_id) "
            "select 'category', c.id, t.id from categories c, naming_templates t "
            "where c.axis = %s and c.name = %s and t.name = %s",
            (axis, category, template),
        )

    assign("Glorpic", "format", "hash")
    assign("Vexmoor", "topic", "dated")
    by_topic, by_format = _add(db, 7, topic="Vexmoor"), _add(db, 8)
    other = _add(db, 9, fmt="unsorted")
    name(db, _ctx(folders, config))
    assert _row(db, by_topic)["template"] == "dated"
    assert _row(db, by_format)["template"] == "hash"
    assert _row(db, other)["template"] == "descriptive"  # the seeded global row
    assert "2030_03_04" in _row(db, by_topic)["proposed_path"]  # R-NAME-3: the ingest mtime


def test_names_are_unique_within_the_run_and_per_folder(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    a, b, c = _add(db, 10), _add(db, 11), _add(db, 12, topic="Vexmoor")
    name(db, _ctx(folders, config))
    paths = [_row(db, h)["proposed_path"] for h in (a, b, c)]
    assert paths[0].endswith("_001.png") and paths[1].endswith("_002.png")  # R-NAME-6
    assert paths[2].endswith("_001.png")  # another folder: the same name is free


def test_names_already_on_disk_or_in_the_ledger_are_taken(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    folder = folders[1] / "General" / "Glorpic-dir"
    folder.mkdir(parents=True)
    (folder / "Zhyndel_Beside_A_Quarbish_001.PNG").write_bytes(b"")  # NAME-001.D3: casefolded
    _add(db, 13, status="proposed")  # a name proposed by an earlier run
    db.execute(
        "update files set proposed_path = 'General/Glorpic-dir/zhyndel_beside_a_quarbish_002.png'"
        " where source_hash = %s",
        (_hash(13),),
    )
    h = _add(db, 14)
    before = _tree(folders[1])
    name(db, _ctx(folders, config))
    assert _row(db, h)["proposed_path"].endswith("_003.png")
    assert _tree(folders[1]) == before


def test_the_final_name_is_sanitized_again_after_a_suffix(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-002.D4: the rule hides "glorm_002". The first row's name is fine; the second gets
    # that suffix from unique(), so the re-run must catch it and the row gets another name.
    first = _add(db, 15, caption=_caption("glorm", ""))
    second = _add(db, 16, caption=_caption("glorm", ""))
    name(db, _ctx(folders, config))
    assert _row(db, first)["proposed_path"].endswith("/glorm_001.png")
    second_path = _row(db, second)["proposed_path"]
    assert "glorm_002" not in second_path and second_path.endswith(".png")
    assert second_path != _row(db, first)["proposed_path"]


def test_a_broken_stored_template_falls_back_and_logs_only_its_name(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "{zhyndel-brokentext"
    db.execute("insert into naming_templates (name, template) values ('bent', %s)", (secret,))
    db.execute(
        "insert into template_assignments (scope, category_id, template_id) "
        "select 'category', c.id, t.id from categories c, naming_templates t "
        "where c.name = 'Glorpic' and t.name = 'bent'"
    )
    h = _add(db, 17)
    planted = db.execute("select count(*) from naming_templates where template = %s", (secret,))
    assert planted.fetchone()[0] == 1  # held first
    with caplog.at_level(logging.DEBUG):
        result = name(db, _ctx(folders, config))
    assert result == NameResult(proposed=1, fell_back=1)
    row = _row(db, h)
    assert row["template"] == "descriptive" and row["status"] == "proposed"  # D7: no needs_review
    flagged = db.execute("select needs_review from files where source_hash = %s", (h,))
    assert flagged.fetchone()[0] is False
    assert "bent" in caplog.text and secret not in caplog.text


@pytest.mark.parametrize(
    "caption",
    [None, {}, "text", {"subject": "Zhyndel"}, {"subject": " ", "caption": "x"},
     {"subject": "Zhyndel", "caption": "x", "tags": "plimmer"}],
)  # fmt: skip
def test_a_row_without_a_usable_caption_goes_to_error(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, caption: object
) -> None:
    h = _add(db, 18, caption=caption)
    result = name(db, _ctx(folders, config))
    assert result.errored == 1 and result.proposed == 0
    assert result.by_reason == {CAPTION_MISSING: 1}  # D6: no silent fallback name
    assert (_row(db, h)["status"], _row(db, h)["error"]) == ("error", CAPTION_MISSING)


def test_a_removed_category_goes_to_error(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 19, fmt="Gone")
    result = name(db, _ctx(folders, config))
    assert result.by_reason == {FOLDER_FAILED: 1}
    assert _row(db, h)["error"] == FOLDER_FAILED


def test_a_file_in_the_way_of_the_folder_goes_to_error(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    (folders[1] / "General").write_bytes(b"")
    h = _add(db, 20)
    other = _add(db, 21, topic="Vexmoor")
    result = name(db, _ctx(folders, config))
    assert result == NameResult(proposed=1, errored=1, by_reason={TARGET_UNREADABLE: 1})
    assert _row(db, h)["error"] == TARGET_UNREADABLE
    assert _row(db, other)["status"] == "proposed"  # the batch goes on


def test_other_statuses_are_untouched_and_a_rerun_is_a_noop(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    classified = _add(db, 22, status="classified")
    h = _add(db, 23)
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    after = _row(db, h)
    assert name(db, _ctx(folders, config)) == NameResult()  # P-4
    assert _row(db, h) == after
    assert _row(db, classified)["status"] == "classified"
    assert _row(db, classified)["proposed_path"] is None


def test_nothing_private_reaches_the_logs_or_the_result(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = _add(db, 24, caption=_caption(CAPTION_SECRET, "beside a quarbish"))
    bad = _add(db, 25, caption=None)
    with caplog.at_level(logging.DEBUG):
        result = name(db, _ctx(folders, config))
    # Held first: the plants are in the ledger, so their absence below means something.
    assert CAPTION_SECRET.lower() in _row(db, h)["proposed_path"]
    assert (
        db.execute("select source_path from files where source_hash = %s", (bad,))
        .fetchone()[0]
        .endswith(f"{PATH_SECRET}.png")
    )
    seen = caplog.text + repr(result) + repr(result.by_reason)
    for plant in (CAPTION_SECRET, CAPTION_SECRET.lower(), PATH_SECRET, "quarbish", "General"):
        assert plant not in seen
    assert _hash(24)[:8] in caplog.text or _hash(25)[:8] in caplog.text  # hashes only
    assert "name: " in caplog.text


def test_a_node_outside_a_transaction_is_refused(
    folders: tuple[Path, Path], config: Config, migrated_db: str
) -> None:
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        with pytest.raises(ValueError, match="run's transaction"):
            name(conn, _ctx(folders, config))
