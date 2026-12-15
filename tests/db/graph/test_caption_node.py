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


class FakeOllama:
    """A scripted Ollama. Caption calls carry pixels; entity calls go to the text model."""

    def __init__(
        self,
        text_model: str,
        scripts: dict[int, Script] | None = None,
        entity_down: bool = False,
        entity_cut_off: bool = False,
    ) -> None:
        self.text_model = text_model
        self.scripts = scripts or {}
        self.entity_down = entity_down
        self.entity_cut_off = entity_cut_off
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
                "colors": "red",
                "clothing": "flat shape",
                "setting": "plain backdrop",
                "reference": "",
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
        return httpx.Response(200, json={"response": json.dumps({"entities": found})})

    def caption_calls(self) -> list[dict]:
        return [r for r in self.requests if r["model"] != self.text_model]

    def entity_calls(self) -> list[dict]:
        return [r for r in self.requests if r["model"] == self.text_model]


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
