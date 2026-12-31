"""SAN-013.2: a name or path regex match that is plainly a date or an id doesn't block clearing.

R-SAN-10, DOC-034.D2. The match is still redacted and logged; only `Redaction.blocks_clearing`
changes. Synthetic strings only; the phone pattern is `sanitize.example.yaml`'s, and the phone
shapes are the ones gates 2 and 5 plant. `sanitize.yaml` is never read.
"""

from pathlib import Path

import pytest
import yaml

from classifier.graph.caption import name_hint
from classifier.sanitize.rules import (
    FILENAME,
    PATH_SEGMENT,
    Rules,
    load_rules,
    sanitize_name,
    sanitize_text,
)

ENV = {"SANITIZE_LOG_KEY": "synthetic-log-key-for-the-date-tests"}
PHONE = {"id": "phone", "type": "regex", "pattern": r"\+?\d[\d\s().-]{7,}\d", "replace": "[PHONE]"}
ZORP = {"id": "zorp", "type": "literal", "values": ["zorp"], "replace": "[Z]"}
DAY = {"id": "day", "type": "literal", "values": ["2023-12-15"], "replace": "[D]"}
UUID = "3f2a9c10-1234-4abc-8def-0123456789ab"


def write_rules(tmp_path: Path, *rules: dict) -> Rules:
    path = tmp_path / "rules.yaml"
    data = {"exif": {"mode": "strip_all"}, "rules": list(rules)}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_rules(path, env=ENV)


@pytest.fixture
def rules(tmp_path: Path) -> Rules:
    return write_rules(tmp_path, ZORP, PHONE)


@pytest.fixture
def with_day(tmp_path: Path) -> Rules:
    return write_rules(tmp_path, ZORP, DAY, PHONE)  # a literal that is itself a date


def phone_rows(text: str, rules: Rules, field: str = FILENAME) -> list[bool]:
    """`blocks_clearing` of each phone-rule redaction in `text`; at least one must exist."""
    _, found = sanitize_text(text, field, rules)
    rows = [r.blocks_clearing for r in found if r.rule_id == "phone"]
    assert rows, "the synthetic text must hold a phone-rule match"
    return rows


@pytest.mark.parametrize(
    "text",
    [
        "quib_2023-12-15",  # a date, year first
        "quib 2023.12.15 vorn",
        "quib_15-12-2023",  # day first, four-digit year
        "quib_12-31-2023",  # month first
        "quib 2023-12-15 14.30.22",  # a date and a time, one match across the space
        "quib_20231215143022",  # a compact timestamp
        "quib_202312151430",  # compact, without seconds
        "2023-12-15T14-30-22_quib",  # an ISO-style T between them
        f"quib_{UUID}",  # the match is only part of a UUID
        f"{UUID.upper()}",
        "quib_3f2a9c1041234567890e",  # part of a hex id of 16+ characters
        "quib_1234567890123456",  # 16 digits, longer than any phone number
        "quib_12345678901234567890",
    ],
)
def test_a_date_or_an_id_is_redacted_but_does_not_block(text: str, rules: Rules) -> None:
    done, _ = sanitize_text(text, FILENAME, rules)
    assert "[PHONE]" in done  # still redacted
    assert phone_rows(text, rules) == [False] * len(phone_rows(text, rules))


@pytest.mark.parametrize(
    "text",
    [
        # The phone shapes gates 2 and 5 plant (scripts/gate_2.py, scripts/gate_5.py).
        "quib +44 123 456 7890",
        "quib (123) 456-7890",
        "quib 123.456.7890",
        "quib +44-123-456-7890",
        "quib 01234567890",  # 0 + 10 digits
        # A 9 to 15 digit run that isn't a date.
        "quib_123456789",
        "quib_123456789012345",
        # Not a real date or time.
        "quib_2023-13-15",
        "quib_2023-02-30",
        "quib_1899-12-15",
        "quib_2100-01-01",
        "quib_202313151430",  # compact, month 13
        "quib 2023-12-15 25.00.00",
        "quib_15-12-23 456",  # a two-digit year
        # The token holds more than the date or id.
        "vorn-2023-12-15",
        "2023-12-15x",
        "zorp-2023-12-15",  # a placeholder an earlier rule wrote
        "quib_a1234567890123b",  # hex, but 15 characters
        f"quib_{UUID}-7",
    ],
)
def test_anything_else_still_blocks(text: str, rules: Rules) -> None:
    assert all(phone_rows(text, rules))


def test_a_path_segment_gets_the_same_rule(with_day: Rules) -> None:
    name = sanitize_name("2023-12-15/quib 123.456.7890/vorn.png", with_day)
    assert name.segments == ("[D]", "quib [PHONE]")
    assert [(r.rule_id, r.field, r.blocks_clearing) for r in name.redactions] == [
        ("day", PATH_SEGMENT, True),  # a literal always blocks
        ("phone", PATH_SEGMENT, True),
    ]
    dated = sanitize_name("2024.01.20/vorn.png", with_day)
    assert [(r.rule_id, r.blocks_clearing) for r in dated.redactions] == [("phone", False)]


def test_a_file_name_with_an_inner_extension_decides_per_run(rules: Rules) -> None:
    name = sanitize_name("quib_2023-12-15.jpg.vorn.png", rules)
    assert name.stem == "quib_[PHONE].jpg.vorn"
    assert [r.blocks_clearing for r in name.redactions] == [False]


def test_a_literal_match_always_blocks(with_day: Rules) -> None:
    _, found = sanitize_text("quib_2023-12-15", FILENAME, with_day)
    assert [(r.rule_id, r.blocks_clearing) for r in found] == [("day", True)]


def test_outside_the_name_every_row_blocks(rules: Rules) -> None:
    # Only the name and path decide the clearing; caption rows keep the default.
    assert phone_rows("quib 2023.12.15", rules, field="caption:caption") == [True]


def test_the_flag_never_holds_the_matched_text(rules: Rules) -> None:
    _, found = sanitize_text("quib_2023.12.15", FILENAME, rules)
    assert "2023" not in repr(found)


def test_a_date_keeps_the_caption_hint_with_its_placeholder(rules: Rules) -> None:
    assert name_hint("/source/quib_2023.12.15.png", rules) == "quib_[PHONE]"
    assert name_hint("/source/quib_123.456.7890.png", rules) is None
    assert name_hint("/source/zorp_2023.12.15.png", rules) is None  # a literal still blocks


# --- SAN-013.3: the date and time shapes, tightened (#394) ----------------------------------

# A second synthetic pattern that also spans `_`, so a whole date-time can be one match.
SPANNING = {"id": "phone", "type": "regex", "pattern": r"\d[\d_ .-]{6,}\d", "replace": "[N]"}


@pytest.fixture(params=[False, True], ids=["phone", "spanning"])
def either(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Rules, bool]:
    """The example phone pattern, and one that matches across `_` and spaces (True)."""
    return write_rules(tmp_path, ZORP, SPANNING if request.param else PHONE), request.param


@pytest.mark.parametrize(
    "text",
    [
        # The lead's shapes on #394, which must still clear.
        "zorp_2030-12-05_21-26-16",
        "zorp 2030-12-05 213348",  # a separated date, a compact time
        "2030-12-05_15-41-53-812_quib",  # milliseconds after the seconds
        "20301205224404_1",  # a counter after a compact date-time
        "20301205201217_273_273298",  # two trailing groups
        "zorp_12052030_010641",  # month, day, year, compact
        # The forms #394 keeps.
        "quib_20301205",
        "quib_203012052126",
        "quib_20301205212616",
        "quib_20301205_2126",
        "quib_20301205-212616",
        "quib 2030-12-05 21:26",
        "quib_05.12.2030_21.26.16",
    ],
)
def test_the_accepted_date_time_shapes_still_clear(text: str, either: tuple[Rules, bool]) -> None:
    rules, spanning = either
    done, found = sanitize_text(text, FILENAME, rules)
    rows = [r.blocks_clearing for r in found if r.rule_id == "phone"]
    assert not any(rows)
    # The example phone pattern needs 9+ characters, so it may not match a short shape at all;
    # the spanning one always does, and the digits are still redacted.
    if spanning:
        assert rows and "[N]" in done


@pytest.mark.parametrize(
    "text",
    [
        "quib_2023-1-12345",  # the reviewer's case: no separator before a time
        # 9-15 digit runs a backtracking parse could read as a date and time.
        "quib_202312151",
        "quib_2023121514",
        "quib_20231215143",
        "quib_2023121514302",
        "quib_202312151430221",
        # A separated date with a group run together, or a bad time.
        "quib_2023-12-1514-30",
        "quib 2023-12-15 14:30:99",
        "quib 2023-12-15 1430 99",  # a trailing group needs the seconds first
        "quib 2023-12-15 14:30:22 123 4567 89",  # at most two trailing groups
        # A phone next to a date in the same token.
        "quib_2023-12-15+44-123-456-7890",
        "quib_2023-12-15(123)456-7890",
        "quib 2023-12-15 (123) 456-7890",
        "quib_2023-12-15_555-123-4567",
    ],
)
def test_loose_date_shapes_and_phones_beside_a_date_block(
    text: str, either: tuple[Rules, bool]
) -> None:
    _, found = sanitize_text(text, FILENAME, either[0])
    rows = [r.blocks_clearing for r in found if r.rule_id == "phone"]
    assert rows and any(rows)


# --- SAN-013.4: two trailing groups shaped like a local number block (#397) -----------------


@pytest.mark.parametrize(
    "text",
    [
        "2030-12-05_15-41-53-555-1234",  # 3-4
        "2030-12-05_15-41-53.5555.1234",  # 4-4
        "2030-12-05_15-41-53 555123 1234",  # 6-4
        "2030-12-05_15-41-53-55512-34567",  # 5-5
        "20301205201217-555-1234",  # after a compact date-time
        "quib_5551234567_2030-12-05",  # a 10-digit number beside a date (the review's case)
        # The accepted residual, fail closed: milliseconds and a 4-digit counter read as 3-4.
        "2030-12-05_15-41-53-812-0001",
    ],
)
def test_two_trailing_groups_like_a_local_number_block(
    text: str, either: tuple[Rules, bool]
) -> None:
    _, found = sanitize_text(text, FILENAME, either[0])
    rows = [r.blocks_clearing for r in found if r.rule_id == "phone"]
    assert rows and any(rows)


@pytest.mark.parametrize(
    "text",
    ["20301205201217_555_1234", "2030-12-05_15-41-53_5555_1234", "20301205201217_55512_34567"],
)
def test_underscore_separated_trailing_groups_block_too(tmp_path: Path, text: str) -> None:
    # The example phone pattern doesn't cross `_`; one that does sees the date-time whole.
    rules = write_rules(tmp_path, ZORP, SPANNING)
    _, found = sanitize_text(text, FILENAME, rules)
    assert [r.blocks_clearing for r in found] == [True]


@pytest.mark.parametrize(
    "text",
    [
        "20301205201217_273_273298",  # a 6-digit last group: a counter
        "2030-12-05_15-41-53-812_quib",  # milliseconds alone
        "20301205201217_12_3456",  # 6 digits in all: shorter than a local number
    ],
)
def test_trailing_groups_that_are_no_local_number_still_clear(
    text: str, either: tuple[Rules, bool]
) -> None:
    _, found = sanitize_text(text, FILENAME, either[0])
    assert not any(r.blocks_clearing for r in found if r.rule_id == "phone")


def test_a_rule_spanning_an_inner_extension_is_not_matched_whole(tmp_path: Path) -> None:
    # DOC-034.D1, accepted: the extension piece is held out, so a value that runs across it
    # is no longer seen whole; each side is checked on its own.
    across = {"id": "across", "type": "literal", "values": ["zorp jpg quib"], "replace": "[A]"}
    name = sanitize_name("zorp.jpg.quib.png", write_rules(tmp_path, across))
    assert (name.stem, name.redactions) == ("zorp.jpg.quib", ())
