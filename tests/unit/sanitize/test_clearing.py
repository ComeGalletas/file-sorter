"""SAN-010.3: `cleared()`, the one rule (R-SAN-10; SAN-010.D2, D4, D7, D8). Synthetic values."""

import dataclasses

import pytest

from classifier.sanitize.clearing import PrivacyFacts, cleared

CLEAR = PrivacyFacts(
    real_face="none",
    personal_data=False,
    topic="Vrelk",
    has_sensitive_text=False,
    name_redacted=False,
)


def test_a_file_meeting_every_condition_is_cleared() -> None:
    assert cleared(CLEAR)


def test_no_topic_and_no_ocr_flag_still_clear() -> None:
    # A missing topic isn't `people`; SAN-010.D7: a null `has_sensitive_text` flagged nothing.
    assert cleared(dataclasses.replace(CLEAR, topic=None, has_sensitive_text=None))


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"real_face": "real"}, "a real face blocks until Q-12"),
        ({"real_face": "identifiable"}, "an identifiable face"),
        ({"real_face": None}, "SAN-010.D4: never checked"),
        ({"real_face": "None"}, "only the exact value"),
        ({"personal_data": True}, "personal data"),
        ({"personal_data": None}, "an unknown personal-data flag"),
        ({"topic": "people"}, "the people topic"),
        ({"has_sensitive_text": True}, "R-SAN-5: OCR flagged text"),
        ({"name_redacted": True}, "SAN-010.D8: a deterministic name or path redaction"),
    ],
)
def test_each_blocker_alone_blocks(change: dict[str, object], why: str) -> None:
    assert not cleared(dataclasses.replace(CLEAR, **change)), why


def test_every_blocker_together_blocks() -> None:
    worst = PrivacyFacts("identifiable", True, "people", True, True)
    assert not cleared(worst)


def test_the_repr_holds_no_value() -> None:
    planted = PrivacyFacts("identifiable", True, "Qorvexmark", True, True)
    for text in (repr(planted), str(planted)):
        assert text == "PrivacyFacts()"
        assert "Qorvexmark" not in text and "identifiable" not in text
