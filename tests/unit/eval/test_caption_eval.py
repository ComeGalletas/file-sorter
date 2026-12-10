"""CAP-003.1.2: the caption diagnosis script, with a scripted client (no Ollama, no fixture).

Every picture is generated in code and every hint is a coinage.
"""

import json
import sys
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[3]
if str(REPO / "eval") not in sys.path:
    sys.path.insert(0, str(REPO / "eval"))

import caption_eval as ce  # noqa: E402

from classifier.models import vlm_caption as caption_module  # noqa: E402
from classifier.models.ollama import OllamaClient  # noqa: E402

GOOD = {"subject": "red square", "detail": "flat", "caption": "A red square.", "tags": ["red"]}


def scripted(*answers: dict | httpx.Response) -> OllamaClient:
    queue = list(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        answer = queue.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json={"response": json.dumps(answer)})

    return OllamaClient("http://ollama", transport=httpx.MockTransport(handler))


def test_pictures_are_pinned_and_cover_each_kind() -> None:
    first, again = ce.build_pictures(), ce.build_pictures()
    assert [p.kind for p in first] == [p.kind for p in again]
    assert all(a.image.tobytes() == b.image.tobytes() for a, b in zip(first, again, strict=True))
    kinds = {p.kind.split("-")[0] for p in first}
    assert {"flat", "wide", "tall", "shapes", "busy", "scene", "printed", "animated"} <= kinds
    frames = {p.kind: getattr(p.image, "n_frames", 1) for p in first}
    assert frames["animated-30x1024"] == 30


def test_an_answered_call_reports_a_failed_first_attempt() -> None:
    client = scripted(GOOD | {"subject": ""}, GOOD)
    ok, codes, words = ce.run_one(client, "m", ce.build_pictures()[0].image, None)
    assert (ok, codes, words) == (True, ("subject_empty",), 2)


def test_an_unanswered_call_reports_both_causes() -> None:
    cut_off = httpx.Response(200, json={"response": "{", "done_reason": "length"})
    client = scripted(cut_off, GOOD | {"caption": ""})
    ok, codes, words = ce.run_one(client, "m", ce.build_pictures()[0].image, ce.HINTS["short"])
    assert (ok, codes, words) == (False, ("cut_off", "caption_empty"), None)


def test_the_recorder_restores_the_check() -> None:
    original = caption_module._check
    with ce._Recorder():
        assert caption_module._check is not original
    assert caption_module._check is original


def test_from_ledger_needs_the_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_DB_DSN", raising=False)
    with pytest.raises(SystemExit, match="APP_DB_DSN"):
        ce.from_ledger(scripted(), "m")


def test_from_ledger_prints_a_fixed_line_when_no_row_matches(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_DB_DSN", "postgresql://synthetic")
    monkeypatch.setattr(ce, "_ledger_rows", lambda dsn: iter(()))
    ce.from_ledger(scripted(), "m")
    assert capsys.readouterr().out == "no matching rows\n"
