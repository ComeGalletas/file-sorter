"""CLS-004.4: the classify node against a real ledger, with a numeric vision double and a scripted
Ollama.

`FakeVision` stands in for SigLIP and Falconsai (numbers only: an image's red channel is its
embedding index, its green channel the Falconsai score). `FakeOllama` is an `httpx.MockTransport`
handler that answers the VLM's two classify calls per image, and the privacy check's one
(SAN-010.3), from a script keyed by the image's red channel, and keeps every request body so
the tests can check what a model was sent. Images are
benign flat colours generated here; names, categories and hints are artificial coinages. The
replayed-recording run is the integration acceptance test.
"""

import base64
import io
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np
import psycopg
import pytest
import yaml
from PIL import Image

from classifier.config import Config, NsfwLevel
from classifier.graph.classify import (
    LEDGER_WRITE_FAILED,
    VLM_UNANSWERED,
    WORKING_COPY_UNREADABLE,
    ClassifyConfigError,
    ClassifyResult,
    classify,
)
from classifier.graph.nodes import NodeContext
from classifier.graph.sanitize import WorkDirError
from classifier.models import privacy as privacy_module
from classifier.models import vlm_classify as vlm_module
from classifier.models.classify_rules import VlmAnswer
from classifier.models.ollama import OllamaUnavailable
from classifier.models.privacy import PRIVACY_PROMPT
from classifier.models.prompts import PROMPTS_DIR
from classifier.models.siglip import BATCH_SIZE
from classifier.models.vision import VisionError
from classifier.models.vlm_classify import VlmImageError

REPO = Path(__file__).resolve().parents[3]
DIM = 1152
PATH_SECRET = "Qorvex-Zhyndel-pathsecret"  # planted in source_path: no model may ever get it
HINT = "Vrelkhint_Xandozname"  # the sanitized name: only the classify call may carry it


def _hash(n: int) -> str:
    return f"{n:064x}"


class FakeVision:
    """Embedding one-hot at an image's red value; Falconsai score from its green channel."""

    classifier_id = "fake-classifier"
    nsfw_id = "fake-gate"

    def __init__(self, fail_images: bool = False) -> None:
        self.fail_images = fail_images
        self.image_calls = 0
        self.seen: list[Image.Image] = []

    def embed_images(self, images: Sequence[Image.Image]) -> np.ndarray:
        self.image_calls += 1
        if self.fail_images:
            raise VisionError("could not load the SigLIP weights; run `make models`")
        self.seen.extend(images)
        rows = []
        for image in images:
            row = np.zeros(DIM, dtype=np.float32)
            row[image.getpixel((0, 0))[0]] = 1.0
            rows.append(row)
        return np.stack(rows)

    def nsfw_scores(self, images: Sequence[Image.Image]) -> np.ndarray:
        return np.array([image.getpixel((0, 0))[1] / 255 for image in images], dtype=np.float32)


@dataclass(frozen=True)
class Script:
    """What the scripted VLM answers for one image."""

    format: str = "Qorvex"
    topic: str = "none"
    level: str = "safe"
    traces: bool = False
    fail: str | None = None  # "http": every call gets a 500; "down": Ollama is unreachable
    real_face: str = "none"  # the privacy check's answer (SAN-010.3)
    personal_data: bool = False
    # "garbage": the privacy call alone answers off-schema; "down": it alone is unreachable
    privacy_fail: str | None = None


def _kind(body: dict) -> str:
    properties = body["format"]["properties"]
    if "real_face" in properties:
        return "privacy"
    return "nsfw" if "nsfw_level" in properties else "classify"


class FakeOllama:
    """A scripted Ollama: answers by the red channel of the first image in each request."""

    def __init__(self, scripts: dict[int, Script] | None = None) -> None:
        self.scripts = scripts or {}
        self.requests: list[dict] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        first = Image.open(io.BytesIO(base64.b64decode(body["images"][0]))).convert("RGB")
        red = first.getpixel((0, 0))[0]
        key = min(self.scripts or {0: Script()}, key=lambda k: abs(k - red))
        script = self.scripts.get(key, Script())
        if script.fail == "down":
            raise httpx.ConnectError("synthetic outage", request=request)
        if script.fail == "http":
            return httpx.Response(500)
        if _kind(body) == "privacy":
            if script.privacy_fail == "down":
                raise httpx.ConnectError("synthetic outage", request=request)
            if script.privacy_fail == "garbage":
                return httpx.Response(200, json={"response": json.dumps({"real_face": "zorp"})})
            answer = {
                "observation": "synthetic cues",
                "real_face": script.real_face,
                "personal_data": script.personal_data,
            }
        elif _kind(body) == "nsfw":
            answer = {
                "observation": "synthetic cues",
                "nsfw_level": script.level,
                "traces": script.traces,
            }
        else:
            answer = {
                "observation": "synthetic cues",
                "format": script.format,
                "topic": script.topic,
            }
        return httpx.Response(200, json={"response": json.dumps(answer)})

    def calls(self, kind: str) -> list[dict]:
        """The requests of one call: `classify` (format and topic), `nsfw` (the level) or
        `privacy` (SAN-010.3)."""
        return [r for r in self.requests if _kind(r) == kind]


@pytest.fixture(autouse=True)
def ollama_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")


@pytest.fixture
def config() -> Config:
    data = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    data["nsfw"]["min_level"] = "nudity"
    data["nsfw"]["cross_check"] = {"safe_above": None, "adult_below": None}
    return Config.model_validate(data)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    source, results = tmp_path / "source", tmp_path / "results"
    (results / ".work").mkdir(parents=True)
    source.mkdir()
    return source, results


@pytest.fixture
def categories(db: psycopg.Connection) -> None:
    """Four synthetic categories: two formats, and two topics one of which twins a format."""
    db.execute("delete from categories")  # the seed
    for axis, name in [
        ("format", "Qorvex"),
        ("format", "Zhyndel"),
        ("topic", "Vrelk"),
        ("topic", "Qorvex"),
    ]:
        db.execute(
            "insert into categories (axis, name, folder) values (%s, %s, %s)",
            (axis, name, f"{name}-{axis}"),
        )


def _add(
    db: psycopg.Connection,
    results: Path,
    n: int,
    red: int = 0,
    green: int = 0,
    hint: str | None = HINT,
) -> str:
    """A `sanitized` row with a flat-colour working copy; its source path holds a secret."""
    source_hash = _hash(n)
    Image.new("RGB", (4, 4), (red, green, 0)).save(results / ".work" / f"{source_hash}.png")
    db.execute(
        "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
        " original_sanitized) values (%s, %s, %s, now(), 'png', 'sanitized', %s)",
        (source_hash, source_hash[:8], f"/source/{PATH_SECRET}.png", hint),
    )
    return source_hash


def _ctx(
    folders: tuple[Path, Path], config: Config, vision: FakeVision, ollama: FakeOllama
) -> NodeContext:
    return NodeContext(
        folders[0], True, folders[1], config, ollama_transport=ollama.transport(), vision=vision
    )


def _row(db: psycopg.Connection, source_hash: str) -> dict[str, object]:
    cursor = db.execute(
        "select status, branch, nsfw_score, nsfw_level, nsfw_traces, format, topic, format_scores,"
        " topic_scores, needs_review, review_reason, image_vec is not null as has_vec, error"
        " from files where source_hash = %s",
        (source_hash,),
    )
    names = [c.name for c in cursor.description]
    return dict(zip(names, cursor.fetchone(), strict=True))


@pytest.mark.usefixtures("categories")
def test_format_topic_and_level_are_written(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 1, red=0, green=51)
    ollama = FakeOllama({0: Script("Zhyndel", "Vrelk", "safe")})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert result == ClassifyResult(classified=1)
    row = _row(db, h)
    assert (row["status"], row["branch"], row["nsfw_level"]) == ("classified", "safe", "safe")
    assert (row["format"], row["topic"]) == ("Zhyndel", "Vrelk")
    assert row["needs_review"] is False and row["review_reason"] is None
    assert row["nsfw_score"] == pytest.approx(51 / 255)  # Falconsai's score stays as evidence
    assert row["format_scores"] is None and row["topic_scores"] is None  # CLS-004.D7
    assert row["has_vec"] is True  # CLS-002.D10: SigLIP still embeds


@pytest.mark.usefixtures("categories")
def test_a_topic_that_twins_the_format_is_dropped(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # R-CLS-3b, CLS-002.D3
    h = _add(db, folders[1], 2)
    ollama = FakeOllama({0: Script("Qorvex", "Qorvex", "safe")})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert result == ClassifyResult(classified=1, no_topic=1)
    assert (_row(db, h)["format"], _row(db, h)["topic"]) == ("Qorvex", None)


@pytest.mark.usefixtures("categories")
def test_unsorted_is_for_review_but_the_topic_is_kept(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 3)
    ollama = FakeOllama({0: Script("unsorted", "Vrelk", "safe")})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert result == ClassifyResult(classified=1, unsorted=1)
    row = _row(db, h)
    assert (row["format"], row["topic"]) == ("unsorted", "Vrelk")
    assert (row["needs_review"], row["review_reason"]) == (True, "unsorted")


@pytest.mark.usefixtures("categories")
@pytest.mark.parametrize(
    ("level", "branch"),
    [("safe", "safe"), ("suggestive", "safe"), ("nudity", "nsfw"), ("explicit", "nsfw")],
)
def test_the_branch_follows_the_level_against_min_level(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    level: str,
    branch: str,
) -> None:  # CLS-004.D3
    h = _add(db, folders[1], 4)
    ollama = FakeOllama({0: Script(level=level)})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (_row(db, h)["branch"], _row(db, h)["nsfw_level"]) == (branch, level)
    assert result.adult == (branch == "nsfw")


@pytest.mark.usefixtures("categories")
def test_a_changed_min_level_moves_the_branch_but_not_the_stored_level(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 5)
    config.nsfw.min_level = NsfwLevel.suggestive
    ollama = FakeOllama({0: Script(level="suggestive")})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (_row(db, h)["branch"], _row(db, h)["nsfw_level"]) == ("nsfw", "suggestive")


@pytest.mark.usefixtures("categories")
def test_a_safe_only_format_falls_back_for_an_adult_image(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-002.D2
    db.execute("update categories set branch = 'safe' where axis = 'format' and name = 'Qorvex'")
    h = _add(db, folders[1], 6)
    ollama = FakeOllama({0: Script("Qorvex", "none", "explicit")})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    row = _row(db, h)
    assert (row["branch"], row["format"], row["needs_review"]) == ("nsfw", "unsorted", True)


@pytest.mark.usefixtures("categories")
def test_the_hint_reaches_only_the_classify_call_and_the_path_reaches_no_call(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-004.D2, D6, P-2
    _add(db, folders[1], 7)
    ollama = FakeOllama()
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert len(ollama.calls("classify")) == 1 and len(ollama.calls("nsfw")) == 1
    assert HINT in json.dumps(ollama.calls("classify")[0])
    assert HINT not in json.dumps(ollama.calls("nsfw")[0])
    assert PATH_SECRET not in json.dumps(ollama.requests)
    assert {r["model"] for r in ollama.requests} == {config.models.vlm_safe}


@pytest.mark.usefixtures("categories")
@pytest.mark.parametrize("hint", [None, "", "   "])
def test_a_missing_or_blank_name_gives_no_hint(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, hint: str | None
) -> None:  # CLS-004.D6: fail closed
    h = _add(db, folders[1], 8, hint=hint)
    ollama = FakeOllama()
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert _row(db, h)["status"] == "classified"
    assert PATH_SECRET not in json.dumps(ollama.requests)


@pytest.mark.usefixtures("categories")
def test_an_animated_copy_gives_the_level_call_three_frames_and_classify_one(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-004.D2
    h = _hash(9)
    frames = [Image.new("RGB", (4, 4), (0, 0, c)) for c in (10, 120, 240, 60, 200)]
    frames[0].save(
        folders[1] / ".work" / f"{h}.gif", save_all=True, append_images=frames[1:], duration=50
    )
    db.execute(
        "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status)"
        " values (%s, %s, %s, now(), 'gif', 'sanitized')",
        (h, h[:8], f"/source/{PATH_SECRET}.gif"),
    )
    ollama = FakeOllama()
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert len(ollama.calls("classify")[0]["images"]) == 1
    assert len(ollama.calls("nsfw")[0]["images"]) == 3
    assert _row(db, h)["status"] == "classified"


@pytest.mark.usefixtures("categories")
def test_an_unreadable_working_copy_errors_only_that_file(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:  # CLS-002.D7
    bad, good = _add(db, folders[1], 10), _add(db, folders[1], 11)
    (folders[1] / ".work" / f"{bad}.png").write_bytes(b"not an image")
    db.execute(
        "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
        " values (%s, 'r1', 'filename', %s, 'x')",
        (bad, "e" * 64),
    )
    ollama = FakeOllama()
    with caplog.at_level(logging.INFO):
        result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.errored) == (1, 1)
    assert dict(result.by_reason) == {WORKING_COPY_UNREADABLE: 1}
    assert _row(db, bad)["status"] == "error" and _row(db, bad)["error"] == WORKING_COPY_UNREADABLE
    assert _row(db, good)["status"] == "classified"
    # The bad file never reached the model: the good one's two classify calls and its privacy check.
    assert len(ollama.requests) == 3
    log_rows = db.execute("select count(*) from sanitize_log where source_hash = %s", (bad,))
    assert log_rows.fetchone()[0] == 0
    text = caplog.text
    assert bad[:8] in text and PATH_SECRET not in text and HINT not in text
    assert str(folders[1]) not in text


@pytest.mark.usefixtures("categories")
def test_a_symlinked_working_copy_is_an_error_not_a_read(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 12)
    copy = folders[1] / ".work" / f"{h}.png"
    elsewhere = folders[1] / "elsewhere.png"
    copy.rename(elsewhere)
    copy.symlink_to(elsewhere)
    result = classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert result.errored == 1 and _row(db, h)["status"] == "error"


@pytest.mark.usefixtures("categories")
def test_a_rerun_is_a_no_op(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    _add(db, folders[1], 13)
    classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    again, ollama = FakeVision(), FakeOllama()
    assert classify(db, _ctx(folders, config, again, ollama)) == ClassifyResult()
    assert (again.image_calls, len(ollama.requests)) == (0, 0)  # nothing selected, no model call


@pytest.mark.usefixtures("categories")
def test_images_go_to_siglip_in_batches_and_the_vlm_gets_two_calls_each(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    for n in range(BATCH_SIZE + 1):
        _add(db, folders[1], 100 + n)
    vision, ollama = FakeVision(), FakeOllama()
    assert classify(db, _ctx(folders, config, vision, ollama)).classified == BATCH_SIZE + 1
    assert vision.image_calls == 2
    assert len(ollama.calls("classify")) + len(ollama.calls("nsfw")) == 2 * (BATCH_SIZE + 1)
    # SAN-010.3: one privacy check per file, as its own stage after each chunk's topics
    # (R-PIPE-1): every classify call of a chunk comes before that chunk's privacy checks.
    kinds = ["privacy" if _kind(r) == "privacy" else "vlm" for r in ollama.requests]
    assert kinds == (
        ["vlm"] * 2 * BATCH_SIZE + ["privacy"] * BATCH_SIZE + ["vlm"] * 2 + ["privacy"]
    )


@pytest.mark.usefixtures("categories")
def test_siglip_gets_decoded_first_frame_pixels_never_the_source_path(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    _add(db, folders[1], 14)  # the row's source_path does not exist on disk
    vision = FakeVision()
    classify(db, _ctx(folders, config, vision, FakeOllama()))
    assert len(vision.seen) == 1 and vision.seen[0].mode == "RGB"
    assert getattr(vision.seen[0], "filename", "") == ""


def _unchanged(db: psycopg.Connection, source_hash: str) -> None:
    assert _row(db, source_hash)["status"] == "sanitized"
    assert _row(db, source_hash)["format"] is None


@pytest.mark.usefixtures("categories")
def test_a_null_score_default_no_longer_refuses(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-004.D7: nothing compares a score on the VLM path
    h = _add(db, folders[1], 15)
    db.execute("update categories set min_score = null")
    classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert _row(db, h)["status"] == "classified"


@pytest.mark.usefixtures("categories")
def test_separate_mode_fails_fast_naming_the_key(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-002.D9
    h = _add(db, folders[1], 16)
    separate = config.model_copy(deep=True)
    separate.nsfw.mode = "separate"
    with pytest.raises(ClassifyConfigError, match=r"nsfw\.mode"):
        classify(db, _ctx(folders, separate, FakeVision(), FakeOllama()))
    _unchanged(db, h)


@pytest.mark.usefixtures("categories")
def test_a_model_that_cannot_load_stops_the_run_with_fixed_text(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-002.D7
    h = _add(db, folders[1], 17)
    ollama = FakeOllama()
    with pytest.raises(VisionError, match="make models"):
        classify(db, _ctx(folders, config, FakeVision(fail_images=True), ollama))
    _unchanged(db, h)
    assert ollama.requests == []


@pytest.mark.usefixtures("categories")
def test_a_linked_work_folder_refuses_before_any_row_changes(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config, tmp_path: Path
) -> None:  # CLS-002.D8
    h = _add(db, folders[1], 18)
    (folders[1] / ".work").rename(tmp_path / "moved")
    (folders[1] / ".work").symlink_to(tmp_path / "moved")
    with pytest.raises(WorkDirError):
        classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    _unchanged(db, h)


def test_the_node_needs_runs_transaction(
    folders: tuple[Path, Path], config: Config, migrated_db: str
) -> None:
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        with pytest.raises(ValueError, match="transaction"):
            classify(conn, _ctx(folders, config, FakeVision(), FakeOllama()))


@pytest.mark.usefixtures("categories")
def test_one_rejected_write_errors_only_that_row(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:  # CLS-002.2.5: one savepoint per file
    first, bad, last = (_add(db, folders[1], n) for n in (20, 21, 22))
    # The ledger refuses to hold this one row as `classified`; the other rows are unaffected.
    db.execute(
        f"alter table files add constraint t_refuse check "
        f"(source_hash <> '{bad}' or status <> 'classified')"
    )
    with caplog.at_level(logging.INFO):
        result = classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert (result.classified, result.errored) == (2, 1)
    assert dict(result.by_reason) == {LEDGER_WRITE_FAILED: 1}
    assert _row(db, first)["status"] == _row(db, last)["status"] == "classified"
    assert (_row(db, bad)["status"], _row(db, bad)["error"]) == ("error", LEDGER_WRITE_FAILED)
    assert bad[:8] in caplog.text and "t_refuse" not in caplog.text


# --- a failed answer, the Falconsai cross-check (CLS-004.4.3, CLS-004.D4, D5) ----------------


@pytest.mark.usefixtures("categories")
def test_an_unanswered_file_errors_after_one_retry_and_the_batch_goes_on(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    mute, fine = _add(db, folders[1], 30, red=0), _add(db, folders[1], 31, red=200)
    db.execute(
        "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
        " values (%s, 'r1', 'filename', %s, 'x')",
        (mute, "e" * 64),
    )
    ollama = FakeOllama({0: Script(fail="http"), 200: Script("Zhyndel")})
    with caplog.at_level(logging.INFO):
        result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.errored) == (1, 1)
    assert dict(result.by_reason) == {VLM_UNANSWERED: 1}
    row = _row(db, mute)
    assert (row["status"], row["error"], row["format"]) == ("error", VLM_UNANSWERED, None)
    assert _row(db, fine)["status"] == "classified"
    assert len(ollama.calls("classify")) == 3 and len(ollama.calls("nsfw")) == 1  # 2 tries + 1
    assert db.execute("select count(*) from sanitize_log").fetchone()[0] == 0
    assert db.execute(
        "select original_sanitized from files where source_hash = %s", (mute,)
    ).fetchone() == (None,)
    assert mute[:8] in caplog.text and VLM_UNANSWERED in caplog.text
    assert HINT not in caplog.text and PATH_SECRET not in caplog.text


@pytest.mark.usefixtures("categories")
def test_a_name_the_rules_do_not_know_counts_as_unanswered(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    h = _add(db, folders[1], 32)

    def stray(*_args: object, **_kwargs: object) -> VlmAnswer:
        return VlmAnswer(format="Nonexistent", topic=None, level=NsfwLevel.safe)

    monkeypatch.setattr("classifier.graph.classify.vlm_classify", stray)
    result = classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert dict(result.by_reason) == {VLM_UNANSWERED: 1}
    assert (_row(db, h)["status"], _row(db, h)["error"]) == ("error", VLM_UNANSWERED)


@pytest.mark.usefixtures("categories")
def test_an_undecodable_frame_is_an_unreadable_copy(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    h = _add(db, folders[1], 33)

    def broken(*_args: object, **_kwargs: object) -> VlmAnswer:
        raise VlmImageError("fixed text")

    monkeypatch.setattr("classifier.graph.classify.vlm_classify", broken)
    result = classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert dict(result.by_reason) == {WORKING_COPY_UNREADABLE: 1}
    assert _row(db, h)["error"] == WORKING_COPY_UNREADABLE


@pytest.mark.usefixtures("categories")
def test_ollama_being_unreachable_stops_the_node_instead_of_erroring_files(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # run rolls the node back: nothing says this file is at fault
    h = _add(db, folders[1], 34)
    ollama = FakeOllama({0: Script(fail="down")})
    with pytest.raises(OllamaUnavailable) as caught:
        classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert HINT not in str(caught.value) and PATH_SECRET not in str(caught.value)
    assert _row(db, h)["status"] == "sanitized"  # never marked `error`


@pytest.fixture
def cross_checked(config: Config) -> Config:
    config.nsfw.cross_check.safe_above = 0.9
    config.nsfw.cross_check.adult_below = 0.1
    return config


@pytest.mark.usefixtures("categories")
def test_a_strong_disagreement_sets_review_and_never_the_branch(
    db: psycopg.Connection, folders: tuple[Path, Path], cross_checked: Config
) -> None:
    says_safe = _add(db, folders[1], 40, red=0, green=255)  # VLM safe, Falconsai 1.0
    says_adult = _add(db, folders[1], 41, red=100, green=0)  # VLM explicit, Falconsai 0.0
    agrees = _add(db, folders[1], 42, red=200, green=0)  # VLM safe, Falconsai 0.0
    ollama = FakeOllama(
        {0: Script(level="safe"), 100: Script(level="explicit"), 200: Script(level="safe")}
    )
    classify(db, _ctx(folders, cross_checked, FakeVision(), ollama))
    one, two, three = (_row(db, h) for h in (says_safe, says_adult, agrees))
    assert (one["branch"], one["needs_review"], one["review_reason"]) == (
        "safe",
        True,
        "nsfw_disagreement",
    )
    assert (two["branch"], two["needs_review"], two["review_reason"]) == (
        "nsfw",
        True,
        "nsfw_disagreement",
    )
    assert (three["branch"], three["needs_review"]) == ("safe", False)


@pytest.mark.usefixtures("categories")
def test_no_thresholds_means_no_cross_check(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # both null: the cross-check is off
    h = _add(db, folders[1], 43, red=0, green=255)
    classify(db, _ctx(folders, config, FakeVision(), FakeOllama({0: Script(level="safe")})))
    assert _row(db, h)["needs_review"] is False


PLANT_FORMAT = "Plantwhisk lorem"  # synthetic description plants (CLS-007.D1)
PLANT_TOPIC = "Plantgrove ipsum"


def _text(request: dict) -> str:
    """Every text field of one Ollama request (never the images)."""
    return str(request.get("prompt", "")) + str(request.get("system", ""))


@pytest.fixture
def slot_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """The classify prompt with a system text that uses both definition slots.

    The committed body doesn't use them (CLS-007.D1); only a local replacement does, so the test
    sets one in memory and never reads `prompts/local/`.
    """
    real = vlm_module.load_effective_prompt

    def load(name: str) -> object:
        prompt = real(name, PROMPTS_DIR)
        if name != vlm_module.CLASSIFY_PROMPT:
            return prompt
        text = "Formats:\n{format_definitions}\nTopics:\n{topic_definitions}\n{formats} {topics}"
        return prompt.model_copy(update={"replacement": text, "replacement_hash": "0badc0de"})

    monkeypatch.setattr(vlm_module, "load_effective_prompt", load)


def _describe(db: psycopg.Connection, axis: str, name: str, description: str) -> None:
    db.execute(
        "update categories set description = %s where axis = %s and name = %s",
        (description, axis, name),
    )


@pytest.mark.usefixtures("categories", "slot_prompt")
def test_a_shared_name_carries_each_axis_its_own_description(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:  # CLS-007.D1, CLS-007.2
    _describe(db, "format", "Qorvex", PLANT_FORMAT)
    _describe(db, "topic", "Qorvex", PLANT_TOPIC)
    h = _add(db, folders[1], 20)
    ollama = FakeOllama({0: Script("Qorvex", "Qorvex")})
    with caplog.at_level(logging.DEBUG):
        classify(db, _ctx(folders, config, FakeVision(), ollama))
    (call,) = ollama.calls("classify")
    text = _text(call)
    assert PLANT_FORMAT in text and PLANT_TOPIC in text  # the plants reached the prompt
    lines = [ln for ln in text.splitlines() if ln.lstrip().startswith("- Qorvex")]
    assert any(PLANT_FORMAT in ln for ln in lines)
    assert any(PLANT_TOPIC in ln for ln in lines)
    assert not any(PLANT_FORMAT in ln and PLANT_TOPIC in ln for ln in lines)  # kept apart
    for plant in (PLANT_FORMAT, PLANT_TOPIC):
        assert plant not in caplog.text
        assert plant not in _text(ollama.calls("nsfw")[0])
    assert _row(db, h)["status"] == "classified"


@pytest.mark.usefixtures("categories", "slot_prompt")
def test_a_missing_description_renders_the_fallback_line(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    _add(db, folders[1], 21)
    ollama = FakeOllama({0: Script()})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert "- Zhyndel: " in _text(ollama.calls("classify")[0])


@pytest.mark.usefixtures("categories")
def test_the_raw_level_and_traces_are_stored_and_the_branch_is_unchanged_at_nudity(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-007.D2, D3: at min_level nudity the floor can't flip the branch
    assert config.nsfw.conservative_traces is True
    h = _add(db, folders[1], 22)
    ollama = FakeOllama({0: Script(level="safe", traces=True)})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    row = _row(db, h)
    assert (row["nsfw_level"], row["nsfw_traces"], row["branch"]) == ("safe", True, "safe")


@pytest.mark.usefixtures("categories")
@pytest.mark.parametrize(
    ("conservative", "traces", "branch"),
    [(True, True, "nsfw"), (False, True, "safe"), (True, False, "safe")],
)
def test_the_floor_moves_the_branch_at_min_level_suggestive_but_not_the_stored_level(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    conservative: bool,
    traces: bool,
    branch: str,
) -> None:  # CLS-007.D3
    config.nsfw.min_level = NsfwLevel.suggestive
    config.nsfw.conservative_traces = conservative
    h = _add(db, folders[1], 23)
    ollama = FakeOllama({0: Script(level="safe", traces=traces)})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    row = _row(db, h)
    assert (row["branch"], row["nsfw_level"], row["nsfw_traces"]) == (branch, "safe", traces)
    assert result.adult == (branch == "nsfw")


@pytest.mark.usefixtures("categories")
def test_the_cross_check_compares_the_raw_level_not_the_floored_one(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:  # CLS-007.D5
    config.nsfw.min_level = NsfwLevel.suggestive
    config.nsfw.cross_check.safe_above = 0.90
    h = _add(db, folders[1], 24, green=255)  # Falconsai score 1.0
    ollama = FakeOllama({0: Script(level="safe", traces=True)})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    row = _row(db, h)
    assert row["branch"] == "nsfw"  # the floor made it adult ...
    assert row["needs_review"] is True  # ... yet the raw `safe` still disagrees with the score


# CLS-004.7: the effective prompt version reaches `files.prompt_version` (R-CLS-8). The hashes are
# coined constants set in memory; `prompts/local/` is never read (PROMPTS_LOCAL=off, TST-011.1).
CLASSIFY_HASH = "0badc0de"
NSFW_HASH = "0fadedd1"


def _replace(monkeypatch: pytest.MonkeyPatch, *, nsfw: bool) -> None:
    """Synthetic local replacements: always the classify prompt, the NSFW one when `nsfw`."""
    real = vlm_module.load_effective_prompt

    def load(name: str) -> object:
        prompt = real(name, PROMPTS_DIR)
        if name == vlm_module.CLASSIFY_PROMPT:
            text = "Qorvex rules:\n{format_definitions}\n{topic_definitions}\n{formats} {topics}"
            digest = CLASSIFY_HASH
        elif nsfw:
            text, digest = "Zhyndel rating rules for a synthetic image.", NSFW_HASH
        else:
            return prompt
        return prompt.model_copy(update={"replacement": text, "replacement_hash": digest})

    monkeypatch.setattr(vlm_module, "load_effective_prompt", load)


def _version(db: psycopg.Connection, source_hash: str) -> str | None:
    row = db.execute("select prompt_version from files where source_hash = %s", (source_hash,))
    return row.fetchone()[0]


@pytest.mark.usefixtures("categories")
def test_the_committed_prompt_version_is_stored(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 40)
    assert _version(db, h) is None  # unset before the node
    assert classify(db, _ctx(folders, config, FakeVision(), FakeOllama())).classified == 1
    assert _version(db, h) == "classify_v1"  # no replacement: no hash, no NSFW part


@pytest.mark.parametrize(
    ("nsfw", "expected"),
    [
        (False, f"classify_v1+{CLASSIFY_HASH}"),
        (True, f"classify_v1+{CLASSIFY_HASH}/nsfw_level_v1+{NSFW_HASH}"),
    ],
)
@pytest.mark.usefixtures("categories")
def test_a_replacement_hash_is_stored_and_never_logged(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    nsfw: bool,
    expected: str,
) -> None:
    _replace(monkeypatch, nsfw=nsfw)
    h = _add(db, folders[1], 41)
    with caplog.at_level(logging.DEBUG):
        result = classify(db, _ctx(folders, config, FakeVision(), FakeOllama()))
    assert result.classified == 1
    assert _version(db, h) == expected  # held in the ledger first
    for planted in (CLASSIFY_HASH, NSFW_HASH):
        assert planted not in caplog.text
        assert planted not in repr(result) and planted not in str(result)


@pytest.mark.usefixtures("categories")
def test_rows_that_are_not_classified_keep_no_version_and_a_rerun_keeps_it(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _replace(monkeypatch, nsfw=False)
    mute, broken = _add(db, folders[1], 42, red=0), _add(db, folders[1], 43, red=100)
    fine = _add(db, folders[1], 44, red=200)
    (folders[1] / ".work" / f"{broken}.png").write_bytes(b"not an image")
    ollama = FakeOllama({0: Script(fail="http"), 200: Script("Zhyndel")})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.errored) == (1, 2)
    assert _version(db, mute) is None  # unanswered
    assert _version(db, broken) is None  # unreadable copy
    assert _version(db, fine) == f"classify_v1+{CLASSIFY_HASH}"
    assert classify(db, _ctx(folders, config, FakeVision(), FakeOllama())) == ClassifyResult()
    assert _version(db, fine) == f"classify_v1+{CLASSIFY_HASH}"  # a re-run touches nothing


# --- SAN-010.3: the privacy check (R-SAN-10) ----------------------------------------------

PRIVACY_HASH = "0dec0ded"  # a coined replacement hash, set in memory only


def _privacy(db: psycopg.Connection, source_hash: str) -> tuple[object, object, object]:
    row = db.execute(
        "select real_face, personal_data, privacy_prompt_version from files where source_hash = %s",
        (source_hash,),
    )
    return row.fetchone()


@pytest.mark.usefixtures("categories")
def test_the_privacy_answers_are_stored_with_the_classification(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    drawn = _add(db, folders[1], 50, red=0)
    face = _add(db, folders[1], 51, red=100)
    ollama = FakeOllama({0: Script(), 100: Script(real_face="identifiable", personal_data=True)})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.privacy_failed_safe) == (2, 0)
    assert _privacy(db, drawn) == ("none", False, PRIVACY_PROMPT)
    assert _privacy(db, face) == ("identifiable", True, PRIVACY_PROMPT)
    assert _row(db, face)["status"] == "classified"


@pytest.mark.usefixtures("categories")
def test_the_privacy_check_gets_the_image_only(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # SAN-010.1, P-2: no hint, no name, no path in the privacy request.
    _add(db, folders[1], 52)
    ollama = FakeOllama()
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    (request,) = ollama.calls("privacy")
    text = json.dumps({k: v for k, v in request.items() if k != "images"})
    assert HINT not in text and PATH_SECRET not in text
    assert request["model"] == config.models.vlm_safe  # R-MOD-1: the safe model, one stage


@pytest.mark.usefixtures("categories")
def test_an_adult_file_gets_the_privacy_check_on_the_safe_model(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    h = _add(db, folders[1], 53, red=100)
    ollama = FakeOllama({100: Script(level="explicit", real_face="real")})
    classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert _row(db, h)["branch"] == "nsfw"
    assert _privacy(db, h)[0] == "real"
    assert [r["model"] for r in ollama.calls("privacy")] == [config.models.vlm_safe]


@pytest.mark.usefixtures("categories")
def test_a_failed_privacy_check_is_stored_fail_safe_and_the_file_is_classified(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = _add(db, folders[1], 54)
    ollama = FakeOllama({0: Script(privacy_fail="garbage")})
    with caplog.at_level(logging.INFO):
        result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.errored, result.privacy_failed_safe) == (1, 0, 1)
    assert _privacy(db, h) == ("identifiable", True, PRIVACY_PROMPT)  # R-SAN-10's fail-safe
    assert _row(db, h)["status"] == "classified"
    assert "1 privacy fail-safe" in caplog.text


@pytest.mark.usefixtures("categories")
def test_a_file_that_errors_in_classify_gets_no_privacy_check(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    bad = _add(db, folders[1], 55, red=0)
    good = _add(db, folders[1], 56, red=100)
    ollama = FakeOllama({0: Script(fail="http"), 100: Script()})
    result = classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert (result.classified, result.errored) == (1, 1)
    assert _privacy(db, bad) == (None, None, None)
    assert _privacy(db, good) == ("none", False, PRIVACY_PROMPT)
    assert len(ollama.calls("privacy")) == 1


@pytest.mark.usefixtures("categories")
def test_ollama_down_during_the_privacy_stage_stops_the_node(
    db: psycopg.Connection, folders: tuple[Path, Path], config: Config
) -> None:
    # SAN-010.D5: a down Ollama says nothing about the file; run rolls the node back.
    h = _add(db, folders[1], 57)
    ollama = FakeOllama({0: Script(privacy_fail="down")})
    with pytest.raises(OllamaUnavailable):
        classify(db, _ctx(folders, config, FakeVision(), ollama))
    assert _row(db, h)["status"] == "sanitized"
    assert _privacy(db, h) == (None, None, None)
    assert len(ollama.calls("classify")) == 1  # it got through classify first


@pytest.mark.usefixtures("categories")
def test_a_privacy_replacement_hash_is_stored_and_never_logged(
    db: psycopg.Connection,
    folders: tuple[Path, Path],
    config: Config,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = privacy_module.load_effective_prompt

    def load(name: str) -> object:
        prompt = real(name, PROMPTS_DIR)
        text = "Zorp face rules for a synthetic image."
        return prompt.model_copy(update={"replacement": text, "replacement_hash": PRIVACY_HASH})

    monkeypatch.setattr(privacy_module, "load_effective_prompt", load)
    h = _add(db, folders[1], 58)
    with caplog.at_level(logging.DEBUG):
        assert classify(db, _ctx(folders, config, FakeVision(), FakeOllama())).classified == 1
    assert _privacy(db, h)[2] == f"{PRIVACY_PROMPT}+{PRIVACY_HASH}"  # held in the ledger first
    assert PRIVACY_HASH not in caplog.text
