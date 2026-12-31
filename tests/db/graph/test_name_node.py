"""NAME-002.1.2: the name node against a real ledger (R-NAME-1 to R-NAME-8, R-SAN-7; NAME-002.D1
to D8). Captions, names and categories are artificial coinages; no image is read or written.

The node only lists folders under `results_root`, so each test snapshots the tree before and
after and asserts nothing changed. A planted caption value and a planted source path are held
first (they reach the ledger), then asserted absent from every log line and from the result.
"""

import io
import json
import logging
import os
import re
from pathlib import Path, PurePosixPath

import httpx
import psycopg
import pytest
import yaml
from PIL import Image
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
from classifier.graph.sanitize import ENTITY_UNAVAILABLE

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
                "exif": {"mode": "strip_all", "keep": ["Orientation", "DateTimeOriginal"]},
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
    # R-NAME-14's fill is off here, so each test's names stay on what it checks; the NAME-008
    # tests turn it on with `_filling`.
    data["naming"]["min_informative_words"] = 0
    return Config.model_validate(data)


def _filling(config: Config, least: int = 3) -> Config:
    naming = config.naming.model_copy(update=dict(min_informative_words=least))
    return config.model_copy(update=dict(naming=naming))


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
    # No topic: the no_topic folder; the default template `descriptive` (D3), no number: the
    # name isn't taken (R-NAME-6, DOC-026.D2).
    assert row["status"] == "proposed" and row["template"] == "descriptive"
    assert row["proposed_path"] == "General/Glorpic-dir/zhyndel_beside_a_quarbish.png"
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
    # R-NAME-6 (DOC-026.D2): the first keeps the bare name, the second gets _002.
    assert paths[0].endswith("/zhyndel_beside_a_quarbish.png")
    assert paths[1].endswith("/zhyndel_beside_a_quarbish_002.png")
    assert paths[2].endswith("/zhyndel_beside_a_quarbish.png")  # another folder: free


def test_names_already_on_disk_or_in_the_ledger_are_taken(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    folder = folders[1] / "General" / "Glorpic-dir"
    folder.mkdir(parents=True)
    (folder / "Zhyndel_Beside_A_Quarbish.PNG").write_bytes(b"")  # NAME-001.D3: casefolded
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


def test_a_run_of_one_name_is_bare_then_002_then_003(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # R-NAME-6 (DOC-026.D2, NAME-006.D1): no number unless the name is taken, in arrival order.
    rows = [_add(db, 17 + i) for i in range(3)]
    assert name(db, _ctx(folders, config)) == NameResult(proposed=3)
    names = [PurePosixPath(str(_row(db, h)["proposed_path"])).name for h in rows]
    assert names == [
        "zhyndel_beside_a_quarbish.png",
        "zhyndel_beside_a_quarbish_002.png",
        "zhyndel_beside_a_quarbish_003.png",
    ]


BARE = "General/Glorpic-dir/zhyndel_beside_a_quarbish.png"


def test_a_rerun_does_not_collide_with_its_own_earlier_proposal(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # R-NAME-6 as amended (NAME-006.D3): a row named again still carries its earlier
    # proposal; only `proposed`/`filed` rows feed the ledger's taken names, so it keeps the
    # bare name instead of taking _002 from itself.
    h = _add(db, 20)
    db.execute("update files set proposed_path = %s where source_hash = %s", (BARE, h))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"] == BARE


def test_another_rows_proposal_of_the_same_name_is_still_taken(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # The control for NAME-006.D3: the same stale proposal on a row being named, but another
    # row's live proposal holds the bare name, so this one gets _002.
    other = _add(db, 21, status="proposed")
    db.execute("update files set proposed_path = %s where source_hash = %s", (BARE, other))
    h = _add(db, 22)
    db.execute("update files set proposed_path = %s where source_hash = %s", (BARE, h))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"] == BARE.replace(".png", "_002.png")
    assert _row(db, other)["proposed_path"] == BARE  # untouched


def test_the_final_name_is_sanitized_again_after_a_suffix(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-002.D4: the rule hides "glorm_002". The first row's name is fine; the second gets
    # that suffix from unique(), so the re-run must catch it and the row gets another name.
    first = _add(db, 15, caption=_caption("glorm", ""))
    second = _add(db, 16, caption=_caption("glorm", ""))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=2)
    assert _row(db, first)["proposed_path"].endswith("/glorm.png")
    second_path = _row(db, second)["proposed_path"]
    assert "glorm_002" not in second_path and second_path.endswith(".png")
    assert second_path != _row(db, first)["proposed_path"]
    # R-NAME-9 (DOC-027.D2): "[HUSHED]" is dropped, which empties the stem, so it falls back
    # to the short hash (NAME-001.D4), never to the unchecked "glorm_002".
    assert second_path.endswith(f"/{_hash(16)[:8]}.png")


def test_a_placeholder_the_suffix_recheck_writes_is_dropped(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # R-NAME-9 (PR #344 review; DOC-027.D2): the second row's suffix makes "glorm_002" and the
    # rule writes "[HUSHED]" for it. The re-check's result is pruned, so the placeholder goes,
    # then the shorter name is made unique and checked again.
    first = _add(db, 17, caption=_caption("zorp glorm", ""))
    second = _add(db, 18, caption=_caption("zorp glorm", ""))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=2)
    # The first keeps the bare name (R-NAME-6, NAME-006.2's 0010 seed).
    assert _row(db, first)["proposed_path"].endswith("/zorp_glorm.png")
    assert _row(db, second)["proposed_path"].endswith("/zorp.png")  # not "zorp_hushed"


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


# --- entity rules, R-SAN-7 (NAME-002.D9) ----------------------------------------------------

ENTITY_RULE = {
    "id": "test-entity",
    "type": "entity",
    "labels": ["PERSON"],
    "replace": "[{label}]",
}


def _with_rules(
    config: Config,
    tmp_path: Path,
    *,
    entity: bool,
    keep: list[str],
    entity_keep: list[str] | None = None,
) -> Config:
    path = tmp_path / "rules-other.yaml"
    rule = ENTITY_RULE if entity_keep is None else {**ENTITY_RULE, "keep": entity_keep}
    rules = [rule] if entity else []
    path.write_text(
        yaml.safe_dump({"exif": {"mode": "strip_all", "keep": keep}, "rules": rules}),
        encoding="utf-8",
    )
    sanitizer = config.sanitizer.model_copy(update=dict(rules_file=str(path)))
    return config.model_copy(update=dict(sanitizer=sanitizer))


class FakeEntityOllama:
    """The text model's entity answers, scripted by the stem it is asked about. No live Ollama."""

    def __init__(self, spans: dict[str, str] | None = None, fail: bool = False) -> None:
        self.spans = spans or {}  # stem -> the span to call a PERSON
        self.fail = fail
        self.stems: list[str] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if self.fail:
                raise httpx.ConnectError(f"refused {CAPTION_SECRET}", request=request)
            prompt = json.loads(request.content)["prompt"]
            stem = prompt.split("<<<TEXT\n", 1)[1].split("\nTEXT>>>", 1)[0]
            self.stems.append(stem)
            found = [{"text": self.spans[stem], "label": "PERSON"}] if stem in self.spans else []
            return httpx.Response(200, json={"response": json.dumps({"entities": found})})

        return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def ollama_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")


def _entity_ctx(folders: tuple[Path, Path], config: Config, fake: FakeEntityOllama) -> NodeContext:
    return NodeContext(folders[0], True, folders[1], config, ollama_transport=fake.transport())


def test_the_render_runs_the_entity_rule_on_the_stem_only(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    config = _with_rules(config, tmp_path, entity=True, keep=["Orientation"])
    h = _add(db, 30)
    fake = FakeEntityOllama({"zhyndel_beside_a_quarbish": "zhyndel"})
    result = name(db, _entity_ctx(folders, config, fake))
    assert result == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"] == "General/Glorpic-dir/beside_a_quarbish.png"  # R-NAME-9
    # DOC-007.D1: the model got the normalized stem, never a path, a folder or an extension.
    # (`descriptive` has no {seq} since DOC-026.D2; a template that keeps one is pinned in the
    # NAME-005 / DOC-024 section below.)
    assert fake.stems == ["zhyndel_beside_a_quarbish"]


def test_the_render_keeps_a_span_the_entity_keep_list_names(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-SAN-9, SAN-008.D4: the R-SAN-7 re-check of the rendered name applies the keep list. The
    # model calls the made-up word a PERSON in its `_`-joined rendered form; the entry matches.
    config = _with_rules(config, tmp_path, entity=True, keep=[], entity_keep=["ZHYNDEL"])
    h = _add(db, 33)
    fake = FakeEntityOllama({"zhyndel_beside_a_quarbish": "zhyndel"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/zhyndel_beside_a_quarbish.png")
    assert fake.stems == ["zhyndel_beside_a_quarbish"]


@pytest.mark.parametrize(
    ("subject", "span", "stem"),
    [
        # R-SAN-12 (SAN-014.1): a span of listed descriptive words stays in the rendered name.
        ("silver-haired", "silver_haired", "silver_haired_beside_a_quarbish"),
        # A surname colour alone is still a name: replaced, and its placeholder dropped.
        ("brown", "brown", "beside_a_quarbish"),
    ],
)
def test_the_render_keeps_a_span_of_descriptive_words_only(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    tmp_path: Path,
    subject: str,
    span: str,
    stem: str,
) -> None:
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 36, caption=_caption(subject, "beside a quarbish"))
    rendered = f"{span}_beside_a_quarbish"
    fake = FakeEntityOllama({rendered: span})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith(f"/{stem}.png")
    assert fake.stems == [rendered]


def test_the_placeholders_the_rules_write_are_dropped(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-NAME-9 (DOC-027.D2): the entity rule writes `person` for each span; none of them stays.
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 34, caption=_caption("Zhyndel", "beside zhyndel"))
    fake = FakeEntityOllama({"zhyndel_beside_zhyndel": "zhyndel"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/beside.png")  # bare: one row
    assert fake.stems == ["zhyndel_beside_zhyndel"]


def test_the_config_generic_words_reach_the_name_node(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-NAME-9: naming.generic_words, with no sanitize rule writing the word.
    config = _with_rules(config, tmp_path, entity=False, keep=[])
    naming = config.naming.model_copy(update=dict(generic_words=["Quarbish"]))
    config = config.model_copy(update=dict(naming=naming))
    h = _add(db, 35, caption=_caption("quarbish Zhyndel", "beside a quarbish"))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    # bare; the trailing joining word "a" is trimmed (R-NAME-9, NAME-010.2)
    assert _row(db, h)["proposed_path"].endswith("/quarbish_zhyndel_beside.png")


def test_the_entity_model_is_not_asked_about_an_incremented_seq(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # NAME-003.D2, D4: the "_002" the node made by incrementing {seq} is checked by the literal
    # and regex rules only, so a span the model would find there is never asked for.
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    _assign_template(db, SEQ_TEMPLATE)
    first, second = _add(db, 31), _add(db, 32)
    fake = FakeEntityOllama({"zhyndel_beside_a_quarbish_002": "beside"})
    name(db, _entity_ctx(folders, config, fake))
    assert _row(db, first)["proposed_path"].endswith("/zhyndel_beside_a_quarbish_001.png")
    assert _row(db, second)["proposed_path"].endswith("/zhyndel_beside_a_quarbish_002.png")
    assert "zhyndel_beside_a_quarbish_002" not in fake.stems  # the render-time stems only


# NAME-005's shape, a trailing {seq}: the old `descriptive`, now a user template's
# (DOC-026.D2). The tests about a rendered or incremented {seq} assign it explicitly.
SEQ_TEMPLATE = "{subject}_{detail|max=40}_{seq:3}"


def _assign_template(db: psycopg.Connection, template: str) -> None:
    db.execute("insert into naming_templates (name, template) values ('plain', %s)", (template,))
    db.execute(
        "insert into template_assignments (scope, category_id, template_id) "
        "select 'category', c.id, t.id from categories c, naming_templates t "
        "where c.name = 'Glorpic' and t.name = 'plain'"
    )


def test_the_entity_model_is_not_asked_about_an_appended_suffix(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # NAME-003.D2, D4: a template with no {seq} gets "_002" appended by unique() (NAME-006.D1);
    # same rule.
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    _assign_template(db, "{subject}")
    first, second = _add(db, 33), _add(db, 35)
    fake = FakeEntityOllama({"zhyndel_002": "zhyndel"})
    result = name(db, _entity_ctx(folders, config, fake))
    assert result == NameResult(proposed=2)
    assert _row(db, first)["proposed_path"].endswith("/zhyndel.png")
    assert _row(db, second)["proposed_path"].endswith("/zhyndel_002.png")
    assert "zhyndel_002" not in fake.stems


def test_a_literal_rule_still_applies_to_an_appended_suffix(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-003.D2: the deterministic re-check is real. The rule hides "glorm_002", which the
    # second row would get appended (NAME-006.D1: the suffix starts at _002).
    _assign_template(db, "{subject}")
    rows = [_add(db, 36 + i, caption=_caption("glorm", "")) for i in range(3)]
    name(db, _ctx(folders, config))
    paths = [str(_row(db, h)["proposed_path"]) for h in rows]
    assert paths[0].endswith("/glorm.png")
    assert "glorm_002" not in paths[1] and "glorm_002" not in paths[2]
    assert len(set(paths)) == 3


def test_an_entity_outage_fails_the_row_with_no_fallback_name(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 33, caption=_caption(CAPTION_SECRET, "beside a quarbish"))
    with caplog.at_level(logging.DEBUG):
        result = name(db, _entity_ctx(folders, config, FakeEntityOllama(fail=True)))
    assert result == NameResult(errored=1, by_reason={ENTITY_UNAVAILABLE: 1})
    row = _row(db, h)
    assert (row["status"], row["error"], row["proposed_path"]) == (
        "error",
        ENTITY_UNAVAILABLE,
        None,
    )
    assert CAPTION_SECRET not in caplog.text and CAPTION_SECRET.lower() not in caplog.text


# --- NAME-003.1.1: the live entity model on a suffixed name (the reproduction) -----------------

COINED = ("zhyndel", "beside", "quarbish")


class LiveLikeEntityOllama:
    """A scripted text model that behaves as the live one did on made-up stems (NAME-003.D1).

    It calls each coined word a PERSON, and, once everything before a trailing number is only
    a label word, it calls that number a PERSON too (the live model turned a suffix into a
    label there). Deterministic, and it never flags a label word: like the live model, it is
    stable on a name it has already redacted.
    """

    def __init__(self) -> None:
        self.stems: list[str] = []

    def spans(self, stem: str) -> list[str]:
        tail = re.fullmatch(r"(?:person_)+(\d+)", stem)
        if tail is not None:
            return [tail.group(1)]
        return [word for word in COINED if word in stem]

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            prompt = json.loads(request.content)["prompt"]
            stem = prompt.split("<<<TEXT\n", 1)[1].split("\nTEXT>>>", 1)[0]
            self.stems.append(stem)
            found = [{"text": span, "label": "PERSON"} for span in self.spans(stem)]
            return httpx.Response(200, json={"response": json.dumps({"entities": found})})

        return httpx.MockTransport(handler)


def test_many_rows_that_redact_to_one_name_all_settle_under_a_live_like_model(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    """Five rows render the same stem, and the model redacts every one to the same label name.

    Before NAME-003.1 each later row needed one more pass than the one before (its suffix was
    redacted into one more label word, and that name was taken by the row before), so the
    loop's four passes ran out on the fifth row, which ended `name_unstable` on the live run.
    Now the generated suffix is checked by the deterministic rules only (DOC-023).
    """
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    caption = _caption("zhyndel", "beside quarbish")
    hashes = [_add(db, 40 + i, caption=caption) for i in range(5)]
    fake = LiveLikeEntityOllama()
    ctx = NodeContext(folders[0], True, folders[1], config, ollama_transport=fake.transport())

    result = name(db, ctx)

    rows = [_row(db, h) for h in hashes]
    assert [r["error"] for r in rows] == [None] * 5
    assert result == NameResult(proposed=5)
    stems = [str(r["proposed_path"]).rsplit("/", 1)[1].removesuffix(".png") for r in rows]
    assert len(set(stems)) == 5  # R-NAME-6: unique
    for stem in stems:  # R-SAN-7 (DOC-023): the part from the file is clean; the suffix is ours
        assert fake.spans(re.sub(r"_\d+$", "", stem)) == [], stem


def test_a_cut_off_entity_answer_fails_the_row_with_its_own_reason(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # SAN-005.D2: the reason says the answer was cut off; there is still no fallback name.
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 34)

    def cut_off(request: httpx.Request) -> httpx.Response:
        body = {"response": '{"entities": []}', "done_reason": "length"}
        return httpx.Response(200, json=body)

    ctx = NodeContext(
        folders[0], True, folders[1], config, ollama_transport=httpx.MockTransport(cut_off)
    )
    result = name(db, ctx)
    assert result == NameResult(errored=1, by_reason={"sanitize_entity_cut_off": 1})
    row = _row(db, h)
    assert (row["status"], row["error"], row["proposed_path"]) == (
        "error",
        "sanitize_entity_cut_off",
        None,
    )


# --- {date} from the working copy's kept DateTimeOriginal (NAME-002.D12) -------------------


def _working_copy(results: Path, n: int, taken: str | None) -> None:
    """A JPEG working copy; with `taken`, its EXIF DateTimeOriginal (what sanitize keeps)."""
    exif = Image.Exif()
    if taken is not None:
        exif.get_ifd(0x8769)[0x9003] = taken
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (9, 9, 9)).save(buffer, "JPEG", exif=exif)
    (results / ".work" / f"{_hash(n)}.jpg").write_bytes(buffer.getvalue())


def _dated(db: psycopg.Connection) -> None:
    db.execute(
        "insert into template_assignments (scope, template_id) "
        "select 'global', id from naming_templates where name = 'dated' "
        "on conflict (scope) where scope = 'global' "
        "do update set template_id = excluded.template_id"
    )


def test_date_is_the_kept_date_time_original_else_the_mtime(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _dated(db)
    kept = _add(db, 40, ext="jpg")
    bare = _add(db, 41, ext="jpg")
    unreadable = _add(db, 42, ext="jpg")
    _working_copy(folders[1], 40, "2031:05:06 07:08:09")
    _working_copy(folders[1], 41, None)
    _working_copy(folders[1], 42, "0000:00:00 00:00:00")  # unparsable
    with caplog.at_level(logging.DEBUG):
        name(db, _ctx(folders, config))
    assert "2031_05_06" in _row(db, kept)["proposed_path"]
    assert "2030_03_04" in _row(db, bare)["proposed_path"]  # the ingest mtime
    assert "2030_03_04" in _row(db, unreadable)["proposed_path"]
    assert "2031" not in caplog.text  # the value is never logged


def test_the_date_is_ignored_when_exif_keep_does_not_allow_it(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    config = _with_rules(config, tmp_path, entity=False, keep=["Orientation"])
    _dated(db)
    h = _add(db, 43, ext="jpg")
    _working_copy(folders[1], 43, "2031:05:06 07:08:09")
    name(db, _ctx(folders, config))
    assert "2030_03_04" in _row(db, h)["proposed_path"]


def test_a_missing_working_copy_falls_back_to_the_mtime(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    _dated(db)
    h = _add(db, 44, ext="jpg")  # no working copy on disk
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    assert "2030_03_04" in _row(db, h)["proposed_path"]


# --- NAME-005 / DOC-024: a rendered {seq} keeps its number ------------------------------------

PLACEHOLDERS = _caption("[PERSON]", "[PERSON] at [LOCATION]")  # placeholder words only
PLACEHOLDER_STEM = "person_person_at_location"  # what the entity model sees
# The proposed name: the rules' placeholder `person` dropped (R-NAME-9, DOC-027.D2). These
# rules write only `person`, so `location` is a plain caption word here. The drop leaves the
# joining word `at` first, and the trim takes it (R-NAME-9, NAME-010.D2).
NAMED_STEM = "location"


@pytest.mark.parametrize("span", ["location_001", "001"])
def test_placeholder_names_keep_their_seq_when_the_model_would_eat_it(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    tmp_path: Path,
    span: str,
) -> None:
    # NAME-005.D1's reproduction: the model calls the digits after label words one more
    # entity. Before DOC-024 the first row's name lost its number and the second got "_001".
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    _assign_template(db, SEQ_TEMPLATE)
    first, second = _add(db, 60, caption=PLACEHOLDERS), _add(db, 61, caption=PLACEHOLDERS)
    fake = FakeEntityOllama({f"{PLACEHOLDER_STEM}_001": span})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=2)
    assert _row(db, first)["proposed_path"].endswith(f"/{NAMED_STEM}_001.png")
    assert _row(db, second)["proposed_path"].endswith(f"/{NAMED_STEM}_002.png")
    assert fake.stems == [PLACEHOLDER_STEM, PLACEHOLDER_STEM]  # never a generated number


def test_a_name_split_by_a_middle_seq_reaches_the_entity_model_whole(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # PR #329's privacy review: a {seq} before file-derived text takes the full path, so the
    # model sees the whole stem and a name cut in two by the number is still redacted.
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    _assign_template(db, "{subject}{seq:3}{detail}")
    h = _add(db, 63, caption=_caption("Qorvex", "Zhyndel"))
    fake = FakeEntityOllama({"qorvex001zhyndel": "qorvex001zhyndel"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    # The whole stem was one span, and its placeholder is dropped: NAME-001.D4's short hash.
    assert _row(db, h)["proposed_path"].endswith(f"/{_hash(63)[:8]}.png")
    assert fake.stems == ["qorvex001zhyndel"]


def test_a_literal_rule_still_applies_to_a_rendered_seq(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-SAN-7 / DOC-024: the deterministic rules re-check the whole stem, number included.
    path = tmp_path / "rules-seq.yaml"
    rule = {"id": "hushed", "type": "literal", "values": ["glorm_001"], "replace": "[HUSHED]"}
    path.write_text(
        yaml.safe_dump({"exif": {"mode": "strip_all", "keep": []}, "rules": [rule]}),
        encoding="utf-8",
    )
    sanitizer = config.sanitizer.model_copy(update=dict(rules_file=str(path)))
    config = config.model_copy(update=dict(sanitizer=sanitizer))
    _assign_template(db, "{subject}_{seq:3}")
    h = _add(db, 62, caption=_caption("glorm", ""))
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    # "glorm_001" became "[HUSHED]", which is dropped: NAME-001.D4's short hash.
    assert _row(db, h)["proposed_path"].endswith(f"/{_hash(62)[:8]}.png")


# --- NAME-008.1.4: the R-NAME-14 fill in the node, and thin_name (DOC-027.D3, D7) ------------


def _global(db: psycopg.Connection, template_name: str) -> None:
    db.execute(
        "insert into template_assignments (scope, template_id) "
        "select 'global', id from naming_templates where name = %s "
        "on conflict (scope) where scope = 'global' "
        "do update set template_id = excluded.template_id",
        (template_name,),
    )


def _review(db: psycopg.Connection, source_hash: str) -> tuple[object, object]:
    found = db.execute(
        "select needs_review, review_reason from files where source_hash = %s", (source_hash,)
    ).fetchone()
    assert found is not None
    return found[0], found[1]


def _visual_caption(subject: str, **visual: str) -> dict[str, object]:
    return {**_caption(subject, ""), **visual}


def test_the_visual_fields_fill_a_thin_name(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 70, caption=_visual_caption("zorp", colors="teal gold", clothing="kimono"))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    # NAME-010.D1: clothing first, then colors while the name is still short.
    assert _row(db, h)["proposed_path"].endswith("/zorp_kimono_teal_gold.png")
    assert _review(db, h) == (False, None)


def test_the_original_name_fills_a_caption_with_no_visual_fields(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # A caption from before R-CAP-5 still names; the fill goes to original_sanitized.
    h = _add(db, 71, caption=_caption("zorp", ""))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/zorp_qorvex_draft.png")
    assert _review(db, h) == (False, None)


def test_a_name_still_thin_is_flagged_thin_name(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 72, caption=_caption("zorp", ""))
    db.execute("update files set original_sanitized = '0042' where source_hash = %s", (h,))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1, thin=1)
    row = _row(db, h)
    assert (row["status"], row["error"]) == ("proposed", None)
    assert row["proposed_path"].endswith("/zorp_0042.png")  # kept as it is (R-NAME-14)
    assert _review(db, h) == (True, "thin_name")


def test_an_earlier_review_reason_stays(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-008.D2: classify's reason is kept; the row is flagged either way.
    h = _add(db, 73, caption=_caption("zorp", ""))
    db.execute(
        "update files set original_sanitized = '0042', needs_review = true,"
        " review_reason = 'nsfw_disagreement' where source_hash = %s",
        (h,),
    )
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1, thin=1)
    assert _review(db, h) == (True, "nsfw_disagreement")


def test_a_full_name_leaves_an_earlier_review_alone(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 74, caption=_caption("zorp quib glim", ""))
    db.execute(
        "update files set needs_review = true, review_reason = 'unsorted' where source_hash = %s",
        (h,),
    )
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    assert _review(db, h) == (True, "unsorted")


@pytest.mark.parametrize("template_name", ["hash", "category-seq", "keep-original"])
def test_the_non_descriptive_builtins_are_never_filled(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, template_name: str
) -> None:
    # NAME-008.D6: keyed by the resolved template's name.
    _global(db, template_name)
    h = _add(db, 75, caption=_visual_caption("zorp", colors="teal gold"))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    path = str(_row(db, h)["proposed_path"])
    assert "teal" not in path
    assert _review(db, h) == (False, None)  # never thin either


@pytest.mark.parametrize("template_name", ["descriptive", "dated", "reference"])
def test_the_descriptive_builtins_are_filled(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, template_name: str
) -> None:
    _global(db, template_name)
    h = _add(db, 76, caption=_visual_caption("zorp", colors="teal gold"))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    assert "zorp_teal_gold" in str(_row(db, h)["proposed_path"])


def test_a_user_template_is_filled(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    _assign_template(db, "{subject}_{seq:3}")
    h = _add(db, 77, caption=_visual_caption("zorp", colors="teal gold"))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/zorp_teal_gold_001.png")  # number last


def test_the_fill_reaches_the_entity_model_and_a_redacted_word_is_dropped(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # DOC-027.D7: the fill gets the full re-check, entity included, with no exception, one
    # word per call (NAME-009.D1).
    config = _filling(_with_rules(config, tmp_path, entity=True, keep=[]))
    h = _add(db, 78, caption=_visual_caption("zorp", clothing="zhyndel hat"))
    fake = FakeEntityOllama({"zhyndel": "zhyndel"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1, thin=1)
    # The field brought the count to 3 before the check, so the original name wasn't used.
    assert fake.stems == ["zorp", "zhyndel", "hat"]
    assert _row(db, h)["proposed_path"].endswith("/zorp_hat.png")  # one attempt: kept thin
    assert _review(db, h) == (True, "thin_name")


def test_a_listed_visual_word_filled_into_a_name_stays(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-SAN-12 (SAN-014.1, the human's refinement): the fill's visual words get the descriptive
    # list, so a listed word the entity model tags alone is kept.
    config = _filling(_with_rules(config, tmp_path, entity=True, keep=[]), least=2)
    h = _add(db, 94, caption=_visual_caption("zorp", clothing="poncho"))
    fake = FakeEntityOllama({"poncho": "poncho"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert fake.stems == ["zorp", "poncho"]
    assert _row(db, h)["proposed_path"].endswith("/zorp_poncho.png")
    assert _review(db, h) == (False, None)


def test_the_same_word_from_the_original_name_is_still_replaced(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # R-SAN-12: words from the original name never get the list. The same word, filled from the
    # original name's head (R-NAME-14 step 2), goes to the full entity rule and is replaced.
    config = _filling(_with_rules(config, tmp_path, entity=True, keep=[]), least=2)
    h = _add(db, 95, caption=_visual_caption("zorp"))
    db.execute("update files set original_sanitized = 'poncho' where source_hash = %s", (h,))
    fake = FakeEntityOllama({"poncho": "poncho"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1, thin=1)
    assert fake.stems == ["zorp", "poncho"]
    assert _row(db, h)["proposed_path"].endswith("/zorp.png")
    assert _review(db, h) == (True, "thin_name")


class _AnyJoinedSpan(dict):
    """Every stem of two or more words is one PERSON span; no single word is one."""

    def __contains__(self, stem: object) -> bool:
        return isinstance(stem, str) and "_" in stem.strip("_")

    def __getitem__(self, stem: str) -> str:
        return stem


def test_a_thin_rows_colours_survive_a_model_that_tags_any_joined_span(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # NAME-009.D1, the regression: case (b) of #356's table. Joined to the block, the fill was
    # tagged whole and removed; each word alone, the colours stay.
    config = _filling(_with_rules(config, tmp_path, entity=True, keep=[]))
    h = _add(db, 93, caption=_visual_caption("zorp", colors="teal gold"))
    fake = FakeEntityOllama(_AnyJoinedSpan())
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert fake.stems == ["zorp", "teal", "gold"]
    assert _row(db, h)["proposed_path"].endswith("/zorp_teal_gold.png")
    assert _review(db, h) == (False, None)


# --- NAME-008.2.3: a cleared file's {reference} in the name (R-NAME-7, R-SAN-7, R-SAN-10) -----

REFERENCE_STEM = "qorvex_zhyndel_beside_a_quarbish"  # what the entity model would see whole


def _referenced(subject: str = "Zhyndel", detail: str = "beside a quarbish", **more: str) -> dict:
    return {**_caption(subject, detail), "reference": "Qorvex", **more}


def _clear(db: psycopg.Connection, source_hash: str, **facts: object) -> None:
    """The privacy facts `cleared()` passes (R-SAN-10), with `facts` overriding them."""
    values: dict[str, object] = {"real_face": "none", "personal_data": False, **facts}
    db.execute(
        "update files set real_face = %(real_face)s, personal_data = %(personal_data)s,"
        " has_sensitive_text = %(sensitive)s where source_hash = %(hash)s",
        {**values, "sensitive": values.get("has_sensitive_text"), "hash": source_hash},
    )


def test_a_cleared_files_reference_skips_the_entity_model(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 80, caption=_referenced())
    _clear(db, h)
    fake = FakeEntityOllama({"zhyndel_beside_a_quarbish": "zhyndel", REFERENCE_STEM: "qorvex"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert _row(db, h)["template"] == "descriptive"
    assert _row(db, h)["proposed_path"].endswith("/qorvex_beside_a_quarbish.png")
    assert fake.stems == ["zhyndel_beside_a_quarbish"]  # the reference never reached it


def test_the_deterministic_rules_still_check_a_cleared_reference(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # The fixture's literal rule redacts `glorm_002`; a reference that holds it loses it, and
    # R-NAME-9 then drops the rule's placeholder word (`hushed`).
    h = _add(db, 81, caption={**_caption("Zhyndel", ""), "reference": "glorm 002"})
    _clear(db, h)
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/zhyndel.png")


@pytest.mark.parametrize(
    "facts",
    [
        pytest.param({"real_face": None}, id="never-checked"),
        pytest.param({"real_face": "real"}, id="real-face"),
        pytest.param({"real_face": "identifiable"}, id="identifiable-face"),
        pytest.param({"personal_data": True}, id="personal-data"),
        pytest.param({"personal_data": None}, id="personal-data-unknown"),
        pytest.param({"has_sensitive_text": True}, id="sensitive-text"),
    ],
)
def test_a_file_that_isnt_cleared_renders_no_reference(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    tmp_path: Path,
    facts: dict[str, object],
) -> None:
    config = _with_rules(config, tmp_path, entity=True, keep=[])
    h = _add(db, 82, caption=_referenced())
    _clear(db, h, **facts)
    fake = FakeEntityOllama({"zhyndel_beside_a_quarbish": "zhyndel"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/beside_a_quarbish.png")
    assert fake.stems == ["zhyndel_beside_a_quarbish"]


def test_fictional_names_off_renders_no_reference(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # NAME-008.D7: `false` treats every row as not cleared, as the caption node does.
    naming = config.naming.model_copy(update=dict(fictional_names=False))
    config = config.model_copy(update=dict(naming=naming))
    h = _add(db, 83, caption=_referenced())
    _clear(db, h)
    assert name(db, _ctx(folders, config)) == NameResult(proposed=1)
    assert _row(db, h)["proposed_path"].endswith("/zhyndel_beside_a_quarbish.png")


def test_a_fill_word_beside_a_cleared_reference_still_gets_the_entity_model(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    # DOC-027.D7: the exception is the reference's only; the fill is checked in full.
    config = _filling(_with_rules(config, tmp_path, entity=True, keep=[]))
    # The tagged fill word is a coin: a listed colour such as `teal` would be kept (R-SAN-12).
    h = _add(db, 84, caption=_referenced("zorp", "", colors="vrask gold"))
    _clear(db, h)
    fake = FakeEntityOllama({"vrask": "vrask"})
    assert name(db, _entity_ctx(folders, config, fake)) == NameResult(proposed=1)
    assert fake.stems == ["zorp", "vrask", "gold"]  # one fill word per call (NAME-009.D1)
    assert _row(db, h)["proposed_path"].endswith("/qorvex_zorp_gold.png")
    assert _review(db, h) == (False, None)  # qorvex, zorp, gold: three words


# --- NAME-008.2.4: thin counted on the final name (NAME-008.D10; #360's review) ----------------


def test_a_word_the_suffix_recheck_drops_makes_the_row_thin(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # The fill brings both rows to "zorp_teal_glorm" (three words). The second gets "_002",
    # the literal rule hides "glorm_002", and R-NAME-9 drops the placeholder: "zorp_teal",
    # two words. The render counted three; the final name has two, so it is flagged.
    caption = _visual_caption("zorp", colors="teal glorm")
    first, second = _add(db, 90, caption=caption), _add(db, 91, caption=caption)
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=2, thin=1)
    assert _row(db, first)["proposed_path"].endswith("/zorp_teal_glorm.png")
    assert _review(db, first) == (False, None)
    assert _row(db, second)["proposed_path"].endswith("/zorp_teal.png")
    assert _review(db, second) == (True, "thin_name")


def test_the_nsfw_prefix_never_counts_as_a_word(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, 92, caption=_visual_caption("zorp", colors="teal"), branch="nsfw")
    db.execute("update files set original_sanitized = '0042' where source_hash = %s", (h,))
    assert name(db, _ctx(folders, _filling(config))) == NameResult(proposed=1, adult=1, thin=1)
    assert _row(db, h)["proposed_path"].endswith("/nsfw_zorp_teal_0042.png")
    assert _review(db, h) == (True, "thin_name")
