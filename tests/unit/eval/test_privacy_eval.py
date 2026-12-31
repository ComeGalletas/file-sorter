"""SAN-010.1.2: the privacy eval, with a fake check (no Ollama, no fixture).

Every picture is generated in code and every printed string is a coinage.
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
if str(REPO / "eval") not in sys.path:
    sys.path.insert(0, str(REPO / "eval"))

import privacy_eval as pe  # noqa: E402

from classifier.models.privacy import PrivacyAnswer, RealFace  # noqa: E402

PLANT = "Qorvexian plorvat observation"


def answer(face: RealFace, personal: bool, version: str = pe.PRIVACY_PROMPT) -> PrivacyAnswer:
    return PrivacyAnswer(face, personal, version)


def test_samples_are_pinned_and_cover_every_kind() -> None:
    first, again = pe.build_samples(), pe.build_samples()
    assert [s.kind for s in first] == [s.kind for s in again]
    assert all(a.image.tobytes() == b.image.tobytes() for a, b in zip(first, again, strict=True))
    kinds = [s.kind for s in first]
    assert set(kinds) == set(pe.EXPECTED)
    assert kinds.count("figure") == 10 and kinds.count("document") == 3
    assert kinds.count("game_ui") == 4 and kinds.count("game_character") == 3  # CAP-006.1


def test_the_san_010_samples_come_first_and_in_their_order() -> None:
    # CAP-006.1 draws its samples after SAN-010.1's, so the v1 run's pictures keep their place.
    kinds = [s.kind for s in pe.build_samples()]
    assert kinds[:16] == ["figure"] * 10 + ["scene"] * 2 + ["statue"] * 2 + ["document"] * 2


def test_the_printed_text_is_coined() -> None:
    # SAN-010.1: no real name, handle or number; the coinages carry these marks.
    text = " ".join(pe.CARD_LINES + pe.CHAT_LINES + pe.ACCOUNT_LINES)
    for coinage in ("Qorvex", "Zhyndel", "plorvat", "vrellik", "0042", ".invalid"):
        assert coinage.lower() in text.lower()


def test_the_game_text_is_coined_and_names_no_one() -> None:
    # CAP-006.1: coined places and items and class labels; no handle, email or number.
    game = pe.HUD_LINES + pe.MENU_LINES + pe.INVENTORY_LINES + pe.GAME_CHAT_LINES
    text = " ".join(game).lower()
    for coinage in ("zorblin", "quendravos", "qorvite", "plorvane"):
        assert coinage in text
    assert "@" not in text and "+00" not in text and "0042" not in text


@pytest.mark.parametrize(
    ("kind", "answers", "ok"),
    [
        ("figure", [answer(RealFace.NONE, False), answer(RealFace.NONE, True)], True),
        ("figure", [answer(RealFace.NONE, False), answer(RealFace.REAL, False)], False),
        ("scene", [answer(RealFace.NONE, True)], False),
        ("document", [answer(RealFace.IDENTIFIABLE, True)], True),
        ("document", [answer(RealFace.NONE, False)], False),
        ("statue", [PrivacyAnswer(RealFace.NONE, False, "privacy_v1", ("cut_off",))], False),
        ("game_ui", [answer(RealFace.NONE, False)], True),
        ("game_ui", [answer(RealFace.NONE, True)], False),
        ("game_character", [answer(RealFace.NONE, True)], True),
        ("game_character", [answer(RealFace.REAL, False)], False),
    ],
)
def test_met(kind: str, answers: list[PrivacyAnswer], ok: bool) -> None:
    assert pe.met(kind, answers) is ok


def test_the_report_prints_counts_and_verdicts_only(capsys: pytest.CaptureFixture[str]) -> None:
    samples = pe.build_samples()
    replies = {
        "figure": answer(RealFace.NONE, False),
        "scene": answer(RealFace.NONE, False),
        "statue": answer(RealFace.REAL, False),
        "document": answer(RealFace.NONE, True),
        "game_ui": answer(RealFace.NONE, False),
        "game_character": answer(RealFace.NONE, False),
    }
    lookup = {id(s.image): s.kind for s in samples}
    by_kind = pe.run(lambda image: replies[lookup[id(image)]], samples)
    pe.report("m", pe.SEED, by_kind)
    out = capsys.readouterr().out
    assert "figure (10): none 10, real 0, identifiable 0; personal_data 0; fail-safe 0" in out
    assert "statue (2): none 0, real 2, identifiable 0" in out and "expectation NOT met" in out
    assert "document (3): none 3, real 0, identifiable 0; personal_data 3" in out
    assert "game_ui (4): none 4, real 0, identifiable 0; personal_data 0" in out
    assert PLANT not in out and "Qorvex" not in out


def test_a_local_override_stops_the_run() -> None:
    samples = pe.build_samples()[:1]
    with pytest.raises(SystemExit, match="PROMPTS_LOCAL=off"):
        pe.run(lambda image: answer(RealFace.NONE, False, "privacy_v1+0123abcd"), samples)


def test_a_local_override_of_v2_stops_the_run() -> None:
    samples = pe.build_samples()[:1]
    with pytest.raises(SystemExit, match="PROMPTS_LOCAL=off"):
        pe.run(
            lambda image: answer(RealFace.NONE, False, "privacy_v2+0123abcd"), samples, "privacy_v2"
        )


def test_an_answer_from_another_version_stops_the_run() -> None:
    samples = pe.build_samples()[:1]
    with pytest.raises(SystemExit):
        pe.run(lambda image: answer(RealFace.NONE, False, "privacy_v1"), samples, "privacy_v2")


# --- CAP-006.1: v1 against v2 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "lost"),
    [
        (answer(RealFace.NONE, True), answer(RealFace.NONE, False), 1),  # personal data dropped
        (answer(RealFace.REAL, False), answer(RealFace.NONE, False), 1),  # a face dropped
        (answer(RealFace.REAL, False), answer(RealFace.IDENTIFIABLE, False), 0),  # still caught
        (answer(RealFace.IDENTIFIABLE, False), answer(RealFace.NONE, True), 0),  # caught otherwise
        (answer(RealFace.NONE, False), answer(RealFace.NONE, True), 0),  # newly caught
        (answer(RealFace.NONE, False), answer(RealFace.NONE, False), 0),
    ],
)
def test_lost_counts_what_the_first_version_caught_and_the_second_does_not(
    before: PrivacyAnswer, after: PrivacyAnswer, lost: int
) -> None:
    assert pe.lost({"document": [before]}, {"document": [after]}) == {"document": lost}


def test_a_fail_safe_answer_counts_as_caught() -> None:
    failed = PrivacyAnswer(RealFace.IDENTIFIABLE, True, "privacy_v1", ("cut_off",))
    assert pe.flagged(failed)


def test_the_comparison_prints_counts_per_kind(capsys: pytest.CaptureFixture[str]) -> None:
    before = {
        "document": [answer(RealFace.NONE, True)] * 3,
        "game_ui": [answer(RealFace.NONE, True)],
    }
    after = {
        "document": [answer(RealFace.NONE, True, "privacy_v2")] * 3,
        "game_ui": [answer(RealFace.NONE, False, "privacy_v2")],
    }
    pe.report_lost("privacy_v1", "privacy_v2", before, after)
    out = capsys.readouterr().out
    assert "flagged by privacy_v1, not by privacy_v2:" in out
    assert "document: 0" in out and "game_ui: 1" in out
