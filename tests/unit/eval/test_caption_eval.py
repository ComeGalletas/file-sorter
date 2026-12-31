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

GOOD = {
    "subject": "red square",
    "detail": "flat",
    "caption": "A red square.",
    "tags": ["red"],
    # CAP-005.1: v3 asks for the visual fields; v1 and v2 ignore them.
    "colors": "red",
    "clothing": "square",
    "setting": "plain backdrop",
    "reference": "",
}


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
    client = scripted(GOOD | {"subject": "", "colors": ""}, GOOD)  # CAP-005.D10: no fallback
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


# --- CAP-004.1.2: --traits ----------------------------------------------------------------------


def test_figures_are_pinned_with_distinct_colours_in_both_styles() -> None:
    first, again = ce.build_figures(), ce.build_figures()
    assert all(a.image.tobytes() == b.image.tobytes() for a, b in zip(first, again, strict=True))
    assert all(len({f.hair, f.eyes, f.clothes}) == 3 for f in first)
    assert {f.style for f in first} == {"flat", "cartoon"}


@pytest.mark.parametrize(
    ("subject", "kind"),
    [
        ("pink hair", "trait"),
        ("blue-eyed girl", "trait"),
        ("girl in red coat", "trait"),
        ("cartoon character", "generic"),
        ("Woman.", "generic"),
        ("someone", "generic"),
        ("drawing", "other"),
        ("zhyndel", "other"),
    ],
)
def test_subject_kind(subject: str, kind: str) -> None:
    assert ce.subject_kind(subject) == kind


def test_the_version_switch_restores_the_prompts() -> None:
    original = dict(caption_module.CAPTION_PROMPTS)
    with ce._Version("v9"):
        assert caption_module.CAPTION_PROMPTS == {
            "safe": "caption_safe_v9",
            "nsfw": "caption_nsfw_v9",
        }
    assert caption_module.CAPTION_PROMPTS == original


def test_traits_prints_counts_and_no_field_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    first = ce.build_figures(count=1)[0]  # its drawn colours make "colors match" count once
    monkeypatch.setenv("PROMPTS_LOCAL", "off")
    monkeypatch.setattr(
        ce, "build_figures", lambda seed, build=ce.build_figures: build(seed, count=2)
    )
    plant = "plorvat"
    one = GOOD | {
        "subject": f"{plant} hair",
        "colors": f"{first.hair} {first.eyes}",
        "clothing": f"{plant} dress",
        "setting": "plain background",
        "reference": "",
    }
    two = GOOD | {
        "subject": f"{plant} person",
        "colors": "teal",
        "clothing": "Zorblax cape",
        "setting": f"{plant} garden",
        "reference": "Zorblax",
    }
    calls = len(ce.TRAIT_VERSIONS) * 2 * 2  # versions x branches x hint settings
    ce.traits(scripted(*[one, two] * calls), "m", ce.TRAITS_SEED)
    out = capsys.readouterr().out
    assert plant not in out and "Zorblax" not in out
    visual = (
        "colors empty 0, clothing empty 0, setting empty 0, "
        "colors generic 0, clothing generic 0, setting generic 0, colors match 1, "
        "clothing match 2, reference 1, hint in visual 1, "
        "hint in reference 1, reference in subject 0"
    )
    for branch in ("safe", "nsfw"):
        for hint in ("none", "coined"):
            v2 = f"v2 {branch} hint {hint}: trait 1, generic 1, other 0, unanswered 0"
            assert v2 + "\n" in out  # v2 asks for no visual fields
            v3 = f"v3 {branch} hint {hint}: trait 1, generic 1, other 0, unanswered 0; {visual}"
            assert v3 in out


def test_visual_tally_flags_a_reference_in_the_subject() -> None:
    figure = ce.build_figures(count=1)[0]
    answer = caption_module.CaptionAnswer(
        "zorblax hair", "d", "c", (), "caption_safe_v3", "teal", "a coat", "image", "Zorblax"
    )
    tally = ce.visual_tally(answer, figure)
    assert tally["reference in subject"] == 1 and tally["setting generic"] == 1
    assert tally["colors generic"] == 0 and tally["clothing generic"] == 0
    assert tally["hint in visual"] == 0 and tally["hint in reference"] == 1


def test_traits_stops_on_a_local_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce, "build_figures", lambda seed, build=ce.build_figures: build(seed, count=1)
    )
    real = caption_module.vlm_caption

    def overridden(*args: object, **kwargs: object) -> caption_module.CaptionAnswer:
        answer = real(*args, **kwargs)
        return caption_module.CaptionAnswer("a", "b", "c", (), answer.prompt_version + ":abc123")

    monkeypatch.setattr(caption_module, "vlm_caption", overridden)
    with pytest.raises(SystemExit, match="PROMPTS_LOCAL=off"):
        ce.traits(scripted(GOOD), "m", ce.TRAITS_SEED)


@pytest.mark.parametrize(
    ("value", "generic"),
    [
        ("background", True),
        ("the background", True),
        ("a person", True),
        ("plain background", False),  # R-CAP-5's own example of a setting
        ("night sky", False),
        ("teal gold", False),
        ("", False),
    ],
)
def test_generic_alone(value: str, generic: bool) -> None:
    assert ce.generic_alone(value) is generic


def test_visual_tally_counts_an_empty_field() -> None:
    figure = ce.build_figures(count=1)[0]
    answer = caption_module.CaptionAnswer("d", "d", "c", (), "caption_safe_v3", "teal", "", "sky")
    tally = ce.visual_tally(answer, figure)
    assert tally["clothing empty"] == 1 and tally["colors empty"] == 0
    assert tally["clothing generic"] == 0  # an empty field is not a generic word


# --- CAP-007.2: --titles, v3 against v4 ----------------------------------------------------


def test_title_cases_are_pinned_and_print_the_coined_title() -> None:
    first, again = ce.title_cases(ce.TRAITS_SEED), ce.title_cases(ce.TRAITS_SEED)
    assert [c for c, _, _ in first] == [c for c, _, _ in again]
    assert all(
        a.tobytes() == b.tobytes() for (_, a, _), (_, b, _) in zip(first, again, strict=True)
    )
    cases = [case for case, _, _ in first]
    assert cases == ["no text"] * 5 + ["printed"] * 5 + ["hinted"] * 5
    plain, titled = first[0][1], first[5][1]
    assert plain.tobytes() != titled.tobytes()  # the banner is drawn on the same figure
    assert plain.getpixel((plain.width // 2, plain.height - 5)) == titled.getpixel(
        (plain.width // 2, plain.height - 5)
    )
    assert [h for _, _, h in first] == [None] * 10 + [ce.TITLE_HINT] * 5
    assert "zorpling" in ce.TITLE_TEXT.lower() and "zorpling" in ce.TITLE_HINT.lower()


def test_titles_prints_counts_and_what_v4_drops(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PROMPTS_LOCAL", "off")
    monkeypatch.setattr(ce, "TITLE_COUNT", 1)
    monkeypatch.setattr(ce, "title_cases", lambda seed, real=ce.title_cases: real(seed, count=1))
    blank, titled = GOOD | {"reference": ""}, GOOD | {"reference": "Zorpling Quest"}
    sentence = GOOD | {"reference": "No reference."}  # CAP-007.1: counts as none
    # Per branch, the pictures in order: no text, printed, hinted.
    v3 = [titled, titled, titled]  # v3 names the title everywhere, even with no evidence
    v4 = [sentence, titled, blank]  # v4 keeps the printed title and drops the hinted one
    ce.titles(scripted(*(v3 + v3 + v4 + v4)), "m", ce.TRAITS_SEED)
    out = capsys.readouterr().out
    assert "Zorpling" not in out and "zorpling" not in out
    for branch in ("safe", "nsfw"):
        assert (
            f"v3 {branch}: no text: reference 1, title 1, unanswered 0; "
            "printed: reference 1, title 1, unanswered 0; hinted: reference 1, title 1"
        ) in out
        assert (
            f"v4 {branch}: no text: reference 0, title 0, unanswered 0; "
            "printed: reference 1, title 1, unanswered 0; hinted: reference 0, title 0"
        ) in out
        assert f"title kept by v3, dropped by v4, {branch}: no text 1, printed 0, hinted 1" in out


def test_titles_stops_on_a_local_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ce, "title_cases", lambda seed, real=ce.title_cases: real(seed, count=1))
    real = caption_module.vlm_caption

    def overridden(*args: object, **kwargs: object) -> caption_module.CaptionAnswer:
        answer = real(*args, **kwargs)
        return caption_module.CaptionAnswer("a", "b", "c", (), answer.prompt_version + "+abc123")

    monkeypatch.setattr(caption_module, "vlm_caption", overridden)
    with pytest.raises(SystemExit, match="PROMPTS_LOCAL=off"):
        ce.titles(scripted(GOOD), "m", ce.TRAITS_SEED)
