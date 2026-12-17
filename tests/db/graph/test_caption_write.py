"""CAP-001.2.3 and 2.4: sanitize on write and the caption ledger write.

Every value is a synthetic coinage. Each plant is proved held in the raw fields first, then
absent from every place the node may put text: the stored row, `sanitize_log`, the logs, the
reprs and the errors (privacy checklist items 3, 5 and 17).
"""

import logging

import psycopg
import pytest

from classifier.graph.caption import (
    CAPTION_EMPTY,
    CAPTION_LEDGER_REJECTED,
    CaptionEmptyError,
    CaptionFields,
    CaptionLedgerRejected,
    sanitize_caption,
    write_caption,
)
from classifier.sanitize.entity import EntityUnavailableError
from classifier.sanitize.rules import (
    EntityRule,
    ExifSettings,
    LiteralRule,
    Redaction,
    RegexRule,
    Rules,
)

HASH = "d" * 64
OTHER = "e" * 64
HMAC = "0123456789abcdef" * 4
LITERAL_PLANT = "Qorvex"
REGEX_PLANT = "ZQ-90417"
ENTITY_PLANT = "Zhyndel Vorp"
PLANTS = (LITERAL_PLANT, REGEX_PLANT, ENTITY_PLANT, "Zhyndel", "Vorp")

RULES = Rules(
    exif=ExifSettings(mode="strip_all"),
    rules=(
        LiteralRule(id="names", type="literal", values=[LITERAL_PLANT], replace="[name]"),
        RegexRule(id="codes", type="regex", pattern=r"ZQ-\d{5}", replace="[code]"),
        EntityRule(id="people", type="entity", labels=["PERSON"], replace="[{label}]"),
    ),
    log_key=b"k" * 32,
)
RAW = CaptionFields(
    subject=f"{LITERAL_PLANT} statue",
    detail=f"carved by {ENTITY_PLANT}, plate {REGEX_PLANT}",
    caption=f"A statue by {ENTITY_PLANT} marked {REGEX_PLANT} for {LITERAL_PLANT}.",
    tags=("stone", LITERAL_PLANT, REGEX_PLANT, "plain"),
    prompt_version="caption_safe_v1:abc123",
)

INSERT_FILE = (
    "insert into files (source_hash, short_hash, source_path, source_mtime, ext, status,"
    " original_sanitized) values (%s, %s, '/source/x', now(), 'png', %s, 'zhyndel-stem')"
)
INSERT_LOG = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
    " values (%s, 'r1', %s, %s, 'after')"
)


def entity(text: str, labels: object) -> list[tuple[str, str]]:
    return [("Zhyndel Vorp", "PERSON")] if "Zhyndel Vorp" in text else []


def _everything_stored(db: psycopg.Connection, source_hash: str) -> str:
    """Every text column of the row and of its log, as one string."""
    row = db.execute(
        "select row_to_json(f)::text from files f where source_hash = %s", (source_hash,)
    ).fetchone()
    logs = db.execute(
        "select coalesce(string_agg(row_to_json(s)::text, ' '), '') from sanitize_log s"
        " where source_hash = %s",
        (source_hash,),
    ).fetchone()
    return f"{row[0]} {logs[0]}"


def test_the_plants_are_held_in_the_raw_fields() -> None:
    held = " ".join([RAW.subject, RAW.detail, RAW.caption, *RAW.tags])
    for plant in (LITERAL_PLANT, REGEX_PLANT, ENTITY_PLANT):
        assert plant in held


def test_every_field_is_sanitized_and_no_plant_survives() -> None:
    clean, redactions = sanitize_caption(RAW, RULES, entity)
    text = " ".join([clean.subject, clean.detail, clean.caption, *clean.tags])
    for plant in PLANTS:
        assert plant not in text
    assert clean.subject == "[name] statue"
    assert clean.tags == ("stone", "[name]", "[code]", "plain")
    assert clean.prompt_version == RAW.prompt_version
    assert {r.field for r in redactions} == {
        "caption:subject",
        "caption:detail",
        "caption:caption",
        "caption:tag",
    }
    assert all(len(r.before_hash) == 64 for r in redactions)


def test_reprs_and_strs_show_no_text() -> None:
    clean, redactions = sanitize_caption(RAW, RULES, entity)
    shown = " ".join([repr(RAW), str(RAW), repr(clean), str(clean), *(repr(r) for r in redactions)])
    for plant in PLANTS:
        assert plant not in shown
    assert "statue" not in shown and "stone" not in shown
    assert RAW.prompt_version in repr(RAW)


def test_a_tag_that_sanitizes_to_empty_is_dropped() -> None:
    rules = Rules(
        exif=ExifSettings(mode="strip_all"),
        rules=(LiteralRule(id="drop", type="literal", values=["Qorvex"], replace=""),),
        log_key=b"k" * 32,
    )
    raw = CaptionFields("s", "d", "a caption", ("Qorvex", "kept"), "v1")
    clean, _ = sanitize_caption(raw, rules)
    assert clean.tags == ("kept",)


def test_a_caption_that_sanitizes_to_empty_raises_fixed_unchained_text() -> None:
    rules = Rules(
        exif=ExifSettings(mode="strip_all"),
        rules=(LiteralRule(id="drop", type="literal", values=["Qorvex"], replace=""),),
        log_key=b"k" * 32,
    )
    raw = CaptionFields("s", "d", "Qorvex", (), "v1")
    with pytest.raises(CaptionEmptyError) as caught:
        sanitize_caption(raw, rules)
    assert str(caught.value) == CAPTION_EMPTY
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "Qorvex" not in repr(caught.value)


def test_an_unavailable_entity_backend_stores_nothing() -> None:
    def down(text: str, labels: object) -> list[tuple[str, str]]:
        raise EntityUnavailableError

    with pytest.raises(EntityUnavailableError):
        sanitize_caption(RAW, RULES, down)


def test_entity_rule_redacts_what_the_detector_finds() -> None:
    clean, redactions = sanitize_caption(RAW, RULES, entity)
    assert ENTITY_PLANT not in clean.caption and "[PERSON]" in clean.caption
    assert any(r.rule_id == "people" for r in redactions)


def _seed(db: psycopg.Connection, source_hash: str, status: str = "classified") -> None:
    db.execute(INSERT_FILE, (source_hash, source_hash[:8], status))


def test_write_stores_the_caption_the_status_and_one_log_row_per_redaction(
    db: psycopg.Connection,
) -> None:
    _seed(db, HASH)
    db.execute(INSERT_LOG, (HASH, "filename", HMAC))  # the name's row from sanitize
    clean, redactions = sanitize_caption(RAW, RULES, entity)

    assert write_caption(db, HASH, clean, redactions) is True

    status, error, caption, prompt_version = db.execute(
        "select status, error, caption, prompt_version from files where source_hash = %s", (HASH,)
    ).fetchone()
    assert (status, error, prompt_version) == ("captioned", None, None)  # classify's stays
    assert caption == {
        "subject": clean.subject,
        "detail": clean.detail,
        "caption": clean.caption,
        "tags": list(clean.tags),
        "prompt_version": RAW.prompt_version,
        # CAP-005.2: the v3 keys, null for a caption with no visual fields and no reference
        "colors": None,
        "clothing": None,
        "setting": None,
        "reference": None,
    }
    rows = db.execute(
        "select field, count(*) from sanitize_log where source_hash = %s group by field", (HASH,)
    ).fetchall()
    by_field = dict(rows)
    assert by_field.pop("filename") == 1  # the name's row is untouched
    assert sum(by_field.values()) == len(redactions)
    assert set(by_field) <= {"caption:subject", "caption:detail", "caption:caption", "caption:tag"}
    stored = _everything_stored(db, HASH)
    for plant in PLANTS:
        assert plant not in stored


def test_write_replaces_earlier_caption_log_rows_only(db: psycopg.Connection) -> None:
    _seed(db, HASH)
    db.execute(INSERT_LOG, (HASH, "filename", HMAC))
    db.execute(INSERT_LOG, (HASH, "caption:tag", "1" * 64))
    clean, redactions = sanitize_caption(RAW, RULES, entity)

    assert write_caption(db, HASH, clean, redactions) is True

    hashes = {h for (h,) in db.execute("select before_hash from sanitize_log").fetchall()}
    assert "1" * 64 not in hashes and HMAC in hashes


def test_a_row_that_is_no_longer_classified_is_untouched(db: psycopg.Connection) -> None:
    _seed(db, HASH, "captioned")
    clean, redactions = sanitize_caption(RAW, RULES, entity)

    assert write_caption(db, HASH, clean, redactions) is False

    assert db.execute("select caption from files where source_hash = %s", (HASH,)).fetchone() == (
        None,
    )
    assert db.execute("select count(*) from sanitize_log").fetchone() == (0,)


def test_a_second_write_is_a_no_op(db: psycopg.Connection) -> None:
    _seed(db, HASH)
    clean, redactions = sanitize_caption(RAW, RULES, entity)
    assert write_caption(db, HASH, clean, redactions) is True
    count = db.execute("select count(*) from sanitize_log").fetchone()
    assert write_caption(db, HASH, clean, redactions) is False
    assert db.execute("select count(*) from sanitize_log").fetchone() == count


def test_a_rejected_write_raises_fixed_unchained_text_and_rolls_back(
    db: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(db, HASH)
    clean, _ = sanitize_caption(RAW, RULES, entity)
    bad = [Redaction("names", "caption:other", HMAC, f"{LITERAL_PLANT}")]  # refused by the CHECK

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CaptionLedgerRejected) as caught:
            write_caption(db, HASH, clean, bad)

    assert str(caught.value) == CAPTION_LEDGER_REJECTED
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert LITERAL_PLANT not in repr(caught.value) + caplog.text
    # the savepoint undid the status change as well
    row = db.execute("select status, caption from files where source_hash = %s", (HASH,)).fetchone()
    assert row == ("classified", None)
    assert db.execute("select count(*) from sanitize_log").fetchone() == (0,)


def test_another_rows_log_is_never_touched(db: psycopg.Connection) -> None:
    _seed(db, HASH)
    _seed(db, OTHER)
    db.execute(INSERT_LOG, (OTHER, "caption:tag", "2" * 64))
    clean, redactions = sanitize_caption(RAW, RULES, entity)
    assert write_caption(db, HASH, clean, redactions) is True
    assert db.execute(
        "select count(*) from sanitize_log where source_hash = %s", (OTHER,)
    ).fetchone() == (1,)
