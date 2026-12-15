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


def answer(face: RealFace, personal: bool, version: str = "privacy_v1") -> PrivacyAnswer:
    return PrivacyAnswer(face, personal, version)


def test_samples_are_pinned_and_cover_the_four_kinds() -> None:
    first, again = pe.build_samples(), pe.build_samples()
    assert [s.kind for s in first] == [s.kind for s in again]
    assert all(a.image.tobytes() == b.image.tobytes() for a, b in zip(first, again, strict=True))
    kinds = [s.kind for s in first]
    assert set(kinds) == set(pe.EXPECTED)
    assert kinds.count("figure") == 10 and kinds.count("document") == 2


def test_the_printed_text_is_coined() -> None:
    # SAN-010.1: no real name, handle or number; the coinages carry these marks.
    text = " ".join(pe.CARD_LINES + pe.CHAT_LINES)
    for coinage in ("Qorvex", "Zhyndel", "plorvat", "vrellik", "0042"):
        assert coinage.lower() in text.lower()


@pytest.mark.parametrize(
    ("kind", "answers", "ok"),
    [
        ("figure", [answer(RealFace.NONE, False), answer(RealFace.NONE, True)], True),
        ("figure", [answer(RealFace.NONE, False), answer(RealFace.REAL, False)], False),
        ("scene", [answer(RealFace.NONE, True)], False),
        ("document", [answer(RealFace.IDENTIFIABLE, True)], True),
        ("document", [answer(RealFace.NONE, False)], False),
        ("statue", [PrivacyAnswer(RealFace.NONE, False, "privacy_v1", ("cut_off",))], False),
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
    }
    lookup = {id(s.image): s.kind for s in samples}
    by_kind = pe.run(lambda image: replies[lookup[id(image)]], samples)
    pe.report("m", pe.SEED, by_kind)
    out = capsys.readouterr().out
    assert "figure (10): none 10, real 0, identifiable 0; personal_data 0; fail-safe 0" in out
    assert "statue (2): none 0, real 2, identifiable 0" in out and "expectation NOT met" in out
    assert "document (2): none 2, real 0, identifiable 0; personal_data 2" in out
    assert PLANT not in out and "Qorvex" not in out


def test_a_local_override_stops_the_run() -> None:
    samples = pe.build_samples()[:1]
    with pytest.raises(SystemExit, match="PROMPTS_LOCAL=off"):
        pe.run(lambda image: answer(RealFace.NONE, False, "privacy_v1+0123abcd"), samples)
