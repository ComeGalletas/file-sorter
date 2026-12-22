"""CAP-001.2 acceptance: the caption node against a real ledger and a scripted Ollama.

`FakeOllama` is an `httpx.MockTransport` handler. It answers a caption call from a script keyed
by the image's red channel, and an entity call (the text model, no pixels) from a fixed list. It
keeps every request body and every answer it gave, so a test can prove what a model was sent and
that each planted string was really in the raw answer before it asserts the string is gone.
Images are benign flat colours generated here; names, hints and categories are artificial
coinages. Raw answers exist only inside the fake: privacy checklist items 2, 3, 4 and 17.
"""

import base64
import io
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import httpx
import psycopg
import pytest
import yaml
from PIL import Image

from classifier.config import Config
from classifier.graph.caption import (
    CAPTION_EMPTY,
    UNKNOWN_BRANCH,
    VLM_UNANSWERED,
    CaptionResult,
    caption,
)
from classifier.graph.classify import WORKING_COPY_UNREADABLE
from classifier.graph.nodes import PIPELINE_ORDER, REGISTRY, NodeContext
from classifier.graph.sanitize import ENTITY_CUT_OFF, ENTITY_UNAVAILABLE
from classifier.models.ollama import OllamaUnavailable
from classifier.models.vlm_caption import load_caption_prompt

REPO = Path(__file__).resolve().parents[3]
PATH_SECRET = "Qorvex-Zhyndel-pathsecret"  # planted in source_path: no model may ever get it
HINT = "Vrelkhint_Xandozname"  # the sanitized name: only the caption call may carry it
LITERAL_PLANT = "Qorvex"
REGEX_PLANT = "ZQ-90417"
ENTITY_PLANT = "Zhyndel Vorp"
PLANTS = (LITERAL_PLANT, REGEX_PLANT, ENTITY_PLANT, "Zhyndel", "Vorp")
SAFE_RED, ADULT_RED, OTHER_RED = 10, 120, 230


def _hash(n: int) -> str:
    return f"{n:064x}"


@dataclass(frozen=True)
class Script:
    """What the scripted VLM answers for one image."""

    subject: str = "stone arch"
    detail: str = "a plain arch under a pale sky"
    caption: str = "A stone arch stands under a pale sky."
    tags: tuple[str, ...] = ("stone", "arch")
    fail: str | None = None  # "garbage": no usable answer; "down": Ollama is unreachable
    # CAP-005.1/.2: v3's R-CAP-5 fields and the reference, synthetic ("" means none, D5).
    colors: str = "red"
    clothing: str = "flat shape"
    setting: str = "plain backdrop"
    reference: str = ""


class FakeOllama:
    """A scripted Ollama. Caption calls carry pixels; entity calls go to the text model."""

    def __init__(
        self,
        text_model: str,
        scripts: dict[int, Script] | None = None,
        entity_down: bool = False,
        entity_cut_off: bool = False,
        alone: frozenset[str] = frozenset(),
    ) -> None:
        self.text_model = text_model
        self.scripts = scripts or {}
        self.entity_down = entity_down
        self.entity_cut_off = entity_cut_off
        self.alone = alone  # SAN-011.1: texts that are a PERSON when asked about on their own
        self.requests: list[dict] = []
        self.answers: list[str] = []  # the raw answers given: proves a plant was really held

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if body["model"] == self.text_model:
            return self._entities(body)
        first = Image.open(io.BytesIO(base64.b64decode(body["images"][0]))).convert("RGB")
        red = first.getpixel((0, 0))[0]
        key = min(self.scripts or {0: Script()}, key=lambda k: abs(k - red))
        script = self.scripts.get(key, Script())
        if script.fail == "down":
            raise httpx.ConnectError("synthetic outage", request=request)
        if script.fail == "garbage":
            return httpx.Response(200, json={"response": "not json"})
        answer = json.dumps(
            {
                "subject": script.subject,
                "detail": script.detail,
                "caption": script.caption,
                "tags": list(script.tags),
                # CAP-005.1: v3's R-CAP-5 fields, synthetic; a v1 or v2 check ignores them.
                "colors": script.colors,
                "clothing": script.clothing,
                "setting": script.setting,
                "reference": script.reference,
            }
        )
        self.answers.append(answer)
        return httpx.Response(200, json={"response": answer})

    def _entities(self, body: dict) -> httpx.Response:
        if self.entity_down:
            return httpx.Response(500)
        if self.entity_cut_off:  # SAN-005.D2: the answer hit the token limit
            body = {"response": '{"entities": []}', "done_reason": "length"}
            return httpx.Response(200, json=body)
        held = ENTITY_PLANT in body["prompt"]
        found = [{"text": ENTITY_PLANT, "label": "PERSON"}] if held else []
        if _entity_text(body) in self.alone:
            found = [{"text": _entity_text(body), "label": "PERSON"}]
        return httpx.Response(200, json={"response": json.dumps({"entities": found})})

    def caption_calls(self) -> list[dict]:
        return [r for r in self.requests if r["model"] != self.text_model]

    def entity_calls(self) -> list[dict]:
        return [r for r in self.requests if r["model"] == self.text_model]


def _entity_text(request: dict) -> str:
    """The text an entity call asks about, out of the prompt's text block."""
    return request["prompt"].split("<<<TEXT\n", 1)[1].split("\nTEXT>>>", 1)[0]


def _red_of(request: dict) -> int:
    first = Image.open(io.BytesIO(base64.b64decode(request["images"][0]))).convert("RGB")
    return first.getpixel((0, 0))[0]


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")
    monkeypatch.setenv("SANITIZE_LOG_KEY", "synthetic-log-key-for-the-caption-tests")


RULES_YAML = {
    "exif": {"mode": "strip_all"},
    "rules": [
        {"id": "names", "type": "literal", "values": [LITERAL_PLANT], "replace": "[name]"},
        {"id": "codes", "type": "regex", "pattern": r"ZQ-\d{5}", "replace": "[code]"},
        {"id": "people", "type": "entity", "labels": ["PERSON"], "replace": "[{label}]"},
    ],
}


def _write_rules(tmp_path: Path, rules: dict | None = None) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(rules or RULES_YAML), encoding="utf-8")
    return path


@pytest.fixture
def config(tmp_path: Path) -> Config:
    data = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    data["sanitizer"]["rules_file"] = str(_write_rules(tmp_path))
    return Config.model_validate(data)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    source, results = tmp_path / "source", tmp_path / "results"
    (results / ".work").mkdir(parents=True)
    source.mkdir()
    return source, results


def _add(
    db: psycopg.Connection,
    results: Path,
    n: int,
    red: int = SAFE_RED,
    branch: str = "safe",
    status: str = "classified",
    hint: str | None = HINT,
    image: bool = True,
) -> str:
    """A `classified` row with a flat-colour working copy; its source path holds a secret."""
    source_hash = _hash(n)
    if image:
        Image.new("RGB", (4, 4), (red, 0, 0)).save(results / ".work" / f"{source_hash}.png")
    db.execute(
        "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
        " original_sanitized, branch) values (%s, %s, %s, now(), 'png', %s, %s, %s)",
        (source_hash, source_hash[:8], f"/source/{PATH_SECRET}.png", status, hint, branch),
    )
    return source_hash


def _ctx(folders: tuple[Path, Path], config: Config, ollama: FakeOllama) -> NodeContext:
    return NodeContext(folders[0], True, folders[1], config, ollama_transport=ollama.transport())


def _fake(config: Config, **kwargs: object) -> FakeOllama:
    return FakeOllama(config.models.text_llm, **kwargs)  # type: ignore[arg-type]


def _row(db: psycopg.Connection, source_hash: str) -> dict[str, object]:
    cursor = db.execute(
        "select status, error, caption, prompt_version, original_sanitized from files"
        " where source_hash = %s",
        (source_hash,),
    )
    names = [c.name for c in cursor.description]
    return dict(zip(names, cursor.fetchone(), strict=True))


def _logs(db: psycopg.Connection, source_hash: str) -> list[tuple[str, str, str, str | None]]:
    return db.execute(
        "select rule_id, field, before_hash, after_value from sanitize_log"
        " where source_hash = %s order by id",
        (source_hash,),
    ).fetchall()


def test_the_node_is_registered_after_classify() -> None:
    names = [n.name for n in REGISTRY]
    assert names.index("caption") == names.index("classify") + 1
    assert PIPELINE_ORDER.index("caption") == PIPELINE_ORDER.index("classify") + 1


def test_safe_rows_are_captioned_first_then_adult_rows_each_with_its_branch_prompt(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CAP-001.D1, R-CAP-1
    a = _add(db, folders[1], 1, SAFE_RED, "safe")
    b = _add(db, folders[1], 2, ADULT_RED, "nsfw")
    c = _add(db, folders[1], 3, OTHER_RED, "safe")
    ollama = _fake(config)

    result = caption(db, _ctx(folders, config, ollama))

    assert result == CaptionResult(captioned=3)
    calls = ollama.caption_calls()
    # safe rows in created order, then the adult row
    assert [_red_of(r) for r in calls] == [SAFE_RED, OTHER_RED, ADULT_RED]
    assert calls[0]["system"] == calls[1]["system"] == load_caption_prompt("safe").render()
    assert calls[2]["system"] == load_caption_prompt("nsfw").render()
    assert calls[0]["system"] != calls[2]["system"]
    assert [r["model"] for r in calls] == [
        config.models.vlm_safe,
        config.models.vlm_safe,
        config.models.vlm_nsfw,
    ]
    for h in (a, b, c):
        row = _row(db, h)
        assert (row["status"], row["error"]) == ("captioned", None)
        assert row["caption"]["subject"] == "stone arch"
        assert row["caption"]["tags"] == ["stone", "arch"]
        assert row["caption"]["prompt_version"]
        assert row["prompt_version"] is None  # classify's column is not ours (CAP-001.D3)


def test_the_hint_is_the_sanitized_name_and_the_path_reaches_no_call(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CAP-001.D4, P-2
    _add(db, folders[1], 4)
    ollama = _fake(config)
    caption(db, _ctx(folders, config, ollama))
    assert HINT in json.dumps(ollama.caption_calls()[0])
    assert PATH_SECRET not in json.dumps(ollama.requests)


@pytest.mark.parametrize("hint", [None, "", "   "])
def test_a_missing_or_blank_name_gives_no_hint(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, hint: str | None
) -> None:
    h = _add(db, folders[1], 5, hint=hint)
    ollama = _fake(config)
    caption(db, _ctx(folders, config, ollama))
    assert _row(db, h)["status"] == "captioned"
    assert HINT not in json.dumps(ollama.requests)
    assert PATH_SECRET not in json.dumps(ollama.requests)


def test_planted_strings_are_held_raw_and_absent_everywhere_after(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:  # checklist items 2, 3, 4, 17
    script = Script(
        subject=f"{LITERAL_PLANT} statue",
        detail=f"carved by {ENTITY_PLANT}, plate {REGEX_PLANT}",
        caption=f"A statue by {ENTITY_PLANT} marked {REGEX_PLANT} for {LITERAL_PLANT}.",
        tags=("stone", LITERAL_PLANT, REGEX_PLANT),
    )
    h = _add(db, folders[1], 6)
    ollama = _fake(config, scripts={0: script})

    with caplog.at_level(logging.DEBUG):
        result = caption(db, _ctx(folders, config, ollama))

    # held: the raw answer really carried every plant, so the absences below mean something
    raw = " ".join(ollama.answers)
    for plant in (LITERAL_PLANT, REGEX_PLANT, ENTITY_PLANT):
        assert plant in raw
    assert ollama.entity_calls()  # the entity rule ran on the text model

    assert result == CaptionResult(captioned=1)
    row = _row(db, h)
    stored = json.dumps([row, _logs(db, h)])
    for plant in PLANTS:
        assert plant not in stored
        assert plant not in caplog.text
        assert plant not in repr(result) + str(result)
    assert row["caption"]["subject"] == "[name] statue"
    assert row["caption"]["tags"] == ["stone", "[name]", "[code]"]
    logs = _logs(db, h)
    assert {f for _, f, _, _ in logs} == {
        "caption:subject",
        "caption:detail",
        "caption:caption",
        "caption:tag",
    }
    assert all(len(before) == 64 for _, _, before, _ in logs)  # HMAC hashes, never the raw value


def test_a_call_with_no_answer_errors_that_row_and_the_batch_goes_on(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:  # CLS-004.D4's pattern
    bad = _add(db, folders[1], 7, red=OTHER_RED)
    good = _add(db, folders[1], 8, red=SAFE_RED)
    ollama = _fake(config, scripts={SAFE_RED: Script(), OTHER_RED: Script(fail="garbage")})

    with caplog.at_level(logging.DEBUG):
        result = caption(db, _ctx(folders, config, ollama))

    assert result.captioned == 1 and result.errored == 1
    assert dict(result.by_reason) == {VLM_UNANSWERED: 1}
    assert _row(db, bad)["status"] == "error" and _row(db, bad)["error"] == VLM_UNANSWERED
    assert _row(db, good)["status"] == "captioned"
    assert _hash(7)[:8] in caplog.text and PATH_SECRET not in caplog.text


def test_an_unreachable_ollama_stops_the_node_and_stores_nothing(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    hashes = [_add(db, folders[1], 9, red=SAFE_RED), _add(db, folders[1], 10, red=OTHER_RED)]
    ollama = _fake(config, scripts={SAFE_RED: Script(), OTHER_RED: Script(fail="down")})

    with pytest.raises(OllamaUnavailable):
        caption(db, _ctx(folders, config, ollama))

    for h in hashes:  # run rolls the node back; nothing was written before the batch ended
        assert _row(db, h)["status"] == "classified"
        assert _logs(db, h) == []


def test_an_entity_outage_fails_the_row_and_stores_no_caption(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CAP-001.D1: no unsanitized fallback
    h = _add(db, folders[1], 11)
    ollama = _fake(config, entity_down=True)

    result = caption(db, _ctx(folders, config, ollama))

    assert result.captioned == 0 and dict(result.by_reason) == {ENTITY_UNAVAILABLE: 1}
    row = _row(db, h)
    assert (row["status"], row["error"], row["caption"]) == ("error", ENTITY_UNAVAILABLE, None)


def test_a_cut_off_entity_answer_fails_the_row_with_its_own_reason(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # SAN-005.D2: still no unsanitized fallback, but the cause is readable
    h = _add(db, folders[1], 11)
    ollama = _fake(config)
    ollama.entity_cut_off = True

    result = caption(db, _ctx(folders, config, ollama))

    assert result.captioned == 0 and dict(result.by_reason) == {ENTITY_CUT_OFF: 1}
    row = _row(db, h)
    assert (row["status"], row["error"], row["caption"]) == ("error", ENTITY_CUT_OFF, None)


def test_a_caption_redacted_to_nothing_errors_the_row(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:
    rules = {
        "exif": {"mode": "strip_all"},
        "rules": [{"id": "drop", "type": "literal", "values": [LITERAL_PLANT], "replace": ""}],
    }
    config.sanitizer.rules_file = str(_write_rules(tmp_path, rules))
    h = _add(db, folders[1], 12)
    ollama = _fake(config, scripts={0: Script(caption=LITERAL_PLANT)})

    result = caption(db, _ctx(folders, config, ollama))

    assert dict(result.by_reason) == {CAPTION_EMPTY: 1}
    row = _row(db, h)
    assert (row["status"], row["error"], row["caption"]) == ("error", CAPTION_EMPTY, None)
    assert LITERAL_PLANT not in json.dumps(row, default=str)


def test_a_missing_working_copy_errors_only_that_row(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    gone = _add(db, folders[1], 13, image=False)
    fine = _add(db, folders[1], 14)

    result = caption(db, _ctx(folders, config, _fake(config)))

    assert dict(result.by_reason) == {WORKING_COPY_UNREADABLE: 1} and result.captioned == 1
    assert _row(db, gone)["error"] == WORKING_COPY_UNREADABLE
    assert _row(db, fine)["status"] == "captioned"


def test_a_re_run_is_a_no_op_and_other_statuses_are_never_touched(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # P-4
    _add(db, folders[1], 15)
    waiting = _add(db, folders[1], 16, status="sanitized")
    first = _fake(config)
    assert caption(db, _ctx(folders, config, first)) == CaptionResult(captioned=1)

    second = _fake(config)
    assert caption(db, _ctx(folders, config, second)) == CaptionResult()
    assert second.requests == []
    assert _row(db, waiting)["status"] == "sanitized"


def test_the_node_needs_runs_transaction(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    db.autocommit = True
    with pytest.raises(ValueError, match="run's transaction"):
        caption(db, _ctx(folders, config, _fake(config)))


@pytest.mark.parametrize("branch", [None, "", "Xandozbranch", "NSFW", " safe"])
def test_a_row_whose_branch_is_not_safe_or_nsfw_errors_and_the_batch_goes_on(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
    branch: str | None,
) -> None:  # CAP-002.1: never captioned with a guessed branch's prompt or model
    odd = _add(db, folders[1], 17, red=OTHER_RED, branch=branch)
    safe = _add(db, folders[1], 18, red=SAFE_RED, branch="safe")
    adult = _add(db, folders[1], 19, red=ADULT_RED, branch="nsfw")
    ollama = _fake(config)

    with caplog.at_level(logging.DEBUG):
        result = caption(db, _ctx(folders, config, ollama))

    assert result.captioned == 2 and result.errored == 1
    assert dict(result.by_reason) == {UNKNOWN_BRANCH: 1}
    row = _row(db, odd)
    assert (row["status"], row["error"], row["caption"]) == ("error", UNKNOWN_BRANCH, None)
    assert _row(db, safe)["status"] == _row(db, adult)["status"] == "captioned"
    assert OTHER_RED not in [_red_of(r) for r in ollama.caption_calls()]  # no call for it
    assert len(ollama.caption_calls()) == 2
    assert _hash(17)[:8] in caplog.text
    shown = f"{row['error']} {caplog.text} {result!r}"
    assert "Xandozbranch" not in shown and "NSFW" not in shown


# --- CAP-005.2: the name hint, clearing and the new fields (R-SAN-10, R-CAP-5, P-2) -------

STEM = "Zorblax_Quindlebrack_fanart"  # a coined original stem: no rule matches it
CLEARED_PATH = f"/source/drawn/{STEM}.png"


def _clear(
    db: psycopg.Connection,
    source_hash: str,
    *,
    path: str = CLEARED_PATH,
    real_face: str | None = "none",
    personal_data: bool | None = False,
    topic: str | None = None,
) -> None:
    """Give a row the facts cleared() reads (SAN-010.3); the defaults clear it."""
    db.execute(
        "update files set source_path = %s, real_face = %s, personal_data = %s, topic = %s"
        " where source_hash = %s",
        (path, real_face, personal_data, topic, source_hash),
    )


def _everything_but_the_path(db: psycopg.Connection, source_hash: str) -> str:
    """Every stored value of the row except `source_path` (DOC-004.D3's one allowed place)."""
    row = db.execute(
        "select to_jsonb(f) - 'source_path' - 'duplicate_paths' from files f"
        " where source_hash = %s",
        (source_hash,),
    ).fetchone()[0]
    return json.dumps([row, _logs(db, source_hash)])


def test_a_cleared_file_sends_its_stem_and_keeps_it_nowhere_else(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # P-2's one exception: the deterministic-only stem reaches the local caption model, and
    # never a row, a log row, a log line, the result or a repr (CAP-005.2).
    h = _add(db, folders[1], 40)
    _clear(db, h)
    ollama = _fake(config, scripts={0: Script(reference="Zorblax Saga")})
    with caplog.at_level(logging.DEBUG):
        result = caption(db, _ctx(folders, config, ollama))
    assert result == CaptionResult(captioned=1)
    (call,) = ollama.caption_calls()
    assert STEM in json.dumps(call)  # held: the hint really carried it
    assert HINT not in json.dumps(call)  # in place of original_sanitized
    assert STEM not in _everything_but_the_path(db, h)
    assert STEM not in caplog.text and STEM not in repr(result) + str(result)
    assert _row(db, h)["caption"]["reference"] == "Zorblax Saga"  # kept on a cleared file


def test_the_hint_keeps_an_entity_span_the_model_would_flag(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # Literal and regex rules only: an entity-looking span in the stem reaches the model as is.
    stem = "Zhyndel Vorp sketch"
    h = _add(db, folders[1], 41)
    _clear(db, h, path=f"/source/{stem}.png")
    ollama = _fake(config)
    caption(db, _ctx(folders, config, ollama))
    assert stem in json.dumps(ollama.caption_calls()[0])
    assert stem not in _everything_but_the_path(db, h)


def test_an_outage_with_a_cleared_file_never_carries_the_stem(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 42)
    _clear(db, h)
    ollama = _fake(config, scripts={0: Script(fail="down")})
    with pytest.raises(OllamaUnavailable) as caught:
        caption(db, _ctx(folders, config, ollama))
    error = caught.value
    text = f"{error} {error!r} {error.__cause__!r} {error.__context__!r}"
    assert STEM not in text


def test_a_literal_in_a_cleared_stem_means_no_hint_and_no_reference(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # CAP-005.D8: if the deterministic rules change the stem, the file isn't cleared after all.
    h = _add(db, folders[1], 43)
    _clear(db, h, path=f"/source/{LITERAL_PLANT}_Zorblax_fanart.png")
    ollama = _fake(config, scripts={0: Script(reference="Zorblax Saga")})
    caption(db, _ctx(folders, config, ollama))
    sent = json.dumps(ollama.caption_calls()[0])
    assert HINT in sent and "Zorblax_fanart" not in sent  # original_sanitized, not the stem
    assert _row(db, h)["caption"]["reference"] is None
    assert "caption:reference" not in {f for _, f, _, _ in _logs(db, h)}
    assert "Zorblax" not in _everything_but_the_path(db, h)


@pytest.mark.parametrize(
    "blocker",
    [
        {"real_face": "real"},  # Q-12: blocks like identifiable
        {"real_face": "identifiable"},
        {"real_face": None, "personal_data": None},  # never checked (SAN-010.D4)
        {"personal_data": True},
        {"topic": "people"},
    ],
    ids=["real", "identifiable", "unchecked", "personal-data", "people"],
)
def test_a_file_that_is_not_cleared_gets_the_sanitized_name_and_no_reference(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, blocker: dict
) -> None:
    h = _add(db, folders[1], 44)
    _clear(db, h, **blocker)
    ollama = _fake(config, scripts={0: Script(reference="Zorblax Saga")})
    caption(db, _ctx(folders, config, ollama))
    sent = json.dumps(ollama.caption_calls()[0])
    assert HINT in sent and STEM not in sent
    assert _row(db, h)["caption"]["reference"] is None  # dropped before storage
    assert "caption:reference" not in {f for _, f, _, _ in _logs(db, h)}
    assert "Zorblax" not in _everything_but_the_path(db, h)


def test_a_deterministic_name_redaction_at_sanitize_time_blocks(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # SAN-010.D8: a filename redaction by the literal rule `names` is in sanitize_log.
    h = _add(db, folders[1], 45)
    _clear(db, h)
    db.execute(
        "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
        " values (%s, 'names', 'filename', %s, '[name]')",
        (h, "e" * 64),
    )
    ollama = _fake(config, scripts={0: Script(reference="Zorblax Saga")})
    caption(db, _ctx(folders, config, ollama))
    assert STEM not in json.dumps(ollama.caption_calls()[0])
    assert _row(db, h)["caption"]["reference"] is None


def test_fictional_names_off_clears_nothing(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 46)
    _clear(db, h)
    off = config.model_copy(
        update={"naming": config.naming.model_copy(update={"fictional_names": False})}
    )
    ollama = _fake(off, scripts={0: Script(reference="Zorblax Saga")})
    caption(db, _ctx(folders, off, ollama))
    assert STEM not in json.dumps(ollama.caption_calls()[0])
    assert _row(db, h)["caption"]["reference"] is None


def test_a_cleared_reference_takes_only_the_deterministic_rules(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # R-SAN-7's exception: no entity rule on a cleared reference; a literal value still goes.
    kept = _add(db, folders[1], 47, red=SAFE_RED)
    hushed = _add(db, folders[1], 48, red=OTHER_RED)
    _clear(db, kept)
    _clear(db, hushed)
    scripts = {
        SAFE_RED: Script(reference=f"{ENTITY_PLANT} Saga"),
        OTHER_RED: Script(reference=f"{LITERAL_PLANT} Saga"),
    }
    ollama = _fake(config, scripts=scripts)
    caption(db, _ctx(folders, config, ollama))
    assert _row(db, kept)["caption"]["reference"] == f"{ENTITY_PLANT} Saga"
    # The reference never went to the entity model (no other field says "Saga").
    assert all("Saga" not in c["prompt"] for c in ollama.entity_calls())
    assert _row(db, hushed)["caption"]["reference"] == "[name] Saga"
    assert ("names", "caption:reference") in {(r, f) for r, f, _, _ in _logs(db, hushed)}


def test_the_visual_fields_take_the_full_sanitize_and_are_stored(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # R-CAP-5, CAP-001.D1: entity included, each redaction logged under its own field.
    # DOC-030.D1: the group is flagged, then each word alone, and each is flagged again.
    h = _add(db, folders[1], 49)
    script = Script(
        colors=ENTITY_PLANT,  # two words: v3 keeps the first three (CAP-005.1)
        clothing=f"{LITERAL_PLANT} coat",
        setting=f"plate {REGEX_PLANT}",
    )
    ollama = _fake(config, scripts={0: script}, alone=frozenset(ENTITY_PLANT.split()))
    caption(db, _ctx(folders, config, ollama))
    stored = _row(db, h)["caption"]
    assert stored["colors"] == "[PERSON] [PERSON]"
    assert stored["clothing"] == "[name] coat"
    assert stored["setting"] == "plate [code]"
    assert stored["reference"] is None
    fields = {f for _, f, _, _ in _logs(db, h)}
    assert {"caption:colors", "caption:clothing", "caption:setting"} <= fields
    for plant in PLANTS:
        assert plant not in json.dumps(stored)


def test_the_visual_fields_take_whole_field_then_words_and_the_others_the_single_check(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # DOC-030.D1 (SAN-011.1): the model flags the two-word group and neither word alone, so
    # the words stay in a visual field (the accepted gap, DOC-030.D2) and go everywhere else.
    h = _add(db, folders[1], 50)
    script = Script(
        subject=ENTITY_PLANT,
        detail=f"{ENTITY_PLANT} by a stone arch",
        caption=f"{ENTITY_PLANT} stands by a stone arch.",
        tags=("stone",),
        colors=ENTITY_PLANT,
        clothing=f"{LITERAL_PLANT} coat",
        setting="plain backdrop",
    )
    ollama = _fake(config, scripts={0: script})
    caption(db, _ctx(folders, config, ollama))
    stored = _row(db, h)["caption"]
    assert stored["subject"] == "[PERSON]"
    assert stored["detail"] == "[PERSON] by a stone arch"
    assert stored["caption"] == "[PERSON] stands by a stone arch."
    assert stored["colors"] == ENTITY_PLANT
    assert stored["clothing"] == "[name] coat"
    asked = [_entity_text(call) for call in ollama.entity_calls()]
    first, second = ENTITY_PLANT.split()
    assert asked.count(first) == 1 and asked.count(second) == 1  # the colours' words alone
    assert "coat" in asked  # the clothing's rest, without its placeholder
    assert not any("[name]" in text for text in asked)
    fields = [f for _, f, _, _ in _logs(db, h)]
    assert "caption:colors" not in fields  # only final replacements are logged
