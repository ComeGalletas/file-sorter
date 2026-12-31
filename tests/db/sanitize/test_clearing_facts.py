"""SAN-010.3: `load_facts` reads `cleared()`'s inputs from the ledger (SAN-010.D4, D8).

Synthetic hashes, coined category names and invented rule ids only. Each test runs in the
`db` fixture's rolled-back transaction.
"""

from pathlib import Path

import psycopg
import pytest
import yaml

from classifier.sanitize.clearing import PrivacyFacts, cleared, load_facts
from classifier.sanitize.rules import Rules, load_rules

ENV = {"SANITIZE_LOG_KEY": "qorvex-test-key"}
HMAC = "0123456789abcdef" * 4
INSERT_FILE = (
    "insert into files (source_hash, short_hash, source_path, source_mtime, ext, topic,"
    " real_face, personal_data, has_sensitive_text)"
    " values (%s, %s, '/source/x.png', now(), 'png', %s, %s, %s, %s)"
)
INSERT_LOG = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value)"
    " values (%s, %s, %s, %s, null)"
)


def _hash(n: int) -> str:
    return f"{n:064x}"


@pytest.fixture
def rules(tmp_path: Path) -> Rules:
    path = tmp_path / "rules.yaml"
    entity = {"id": "zorp-entity", "type": "entity", "labels": ["PERSON"], "replace": "[P]"}
    literal = {"id": "zorp-literal", "type": "literal", "values": ["vrelkmoor"], "replace": "[L]"}
    path.write_text(
        yaml.safe_dump({"exif": {"mode": "strip_all", "keep": []}, "rules": [entity, literal]}),
        encoding="utf-8",
    )
    return load_rules(path, env=ENV)


def _add(
    db: psycopg.Connection,
    n: int,
    *,
    topic: str | None = "Vrelk",
    real_face: str | None = "none",
    personal_data: bool | None = False,
    sensitive: bool | None = None,
) -> str:
    h = _hash(n)
    db.execute(INSERT_FILE, (h, h[:8], topic, real_face, personal_data, sensitive))
    return h


def _log(db: psycopg.Connection, h: str, rule_id: str, field: str) -> None:
    db.execute(INSERT_LOG, (h, rule_id, field, HMAC))


def test_the_facts_are_read_as_stored(db: psycopg.Connection, rules: Rules) -> None:
    h = _add(db, 1, topic=None, real_face="real", personal_data=True, sensitive=True)
    assert load_facts(db, [h], rules) == {h: PrivacyFacts("real", True, None, True, False)}


def test_a_clean_row_is_cleared(db: psycopg.Connection, rules: Rules) -> None:
    h = _add(db, 2)
    facts = load_facts(db, [h], rules)[h]
    assert not facts.name_redacted and cleared(facts)


def test_a_row_the_check_never_answered_is_not_cleared(
    db: psycopg.Connection, rules: Rules
) -> None:
    h = _add(db, 3, real_face=None, personal_data=None)  # SAN-010.D4
    assert not cleared(load_facts(db, [h], rules)[h])


@pytest.mark.parametrize("field", ["filename", "path_segment"])
def test_an_entity_redaction_of_the_name_does_not_block(
    db: psycopg.Connection, rules: Rules, field: str
) -> None:
    h = _add(db, 4)
    _log(db, h, "zorp-entity", field)
    assert cleared(load_facts(db, [h], rules)[h])


@pytest.mark.parametrize("rule_id", ["zorp-literal", "gone-rule"])
@pytest.mark.parametrize("field", ["filename", "path_segment"])
def test_any_other_rule_on_the_name_or_path_blocks(
    db: psycopg.Connection, rules: Rules, rule_id: str, field: str
) -> None:
    # SAN-010.D8: a literal rule, or a rule no longer loaded, counts as deterministic.
    h = _add(db, 5)
    _log(db, h, rule_id, field)
    facts = load_facts(db, [h], rules)[h]
    assert facts.name_redacted and not cleared(facts)


@pytest.mark.parametrize("field", ["exif:Artist", "caption:subject", "caption:reference"])
def test_redactions_outside_the_name_and_path_do_not_count(
    db: psycopg.Connection, rules: Rules, field: str
) -> None:
    h = _add(db, 6)
    _log(db, h, "zorp-literal", field)
    assert cleared(load_facts(db, [h], rules)[h])


def test_another_files_redaction_does_not_count(db: psycopg.Connection, rules: Rules) -> None:
    mine, other = _add(db, 7), _add(db, 8)
    _log(db, other, "zorp-literal", "filename")
    facts = load_facts(db, [mine, other], rules)
    assert cleared(facts[mine]) and not cleared(facts[other])


def test_with_no_entity_rule_loaded_every_name_redaction_blocks(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    path = tmp_path / "none.yaml"
    path.write_text(yaml.safe_dump({"exif": {"mode": "strip_all", "keep": []}, "rules": []}))
    h = _add(db, 9)
    _log(db, h, "zorp-entity", "filename")
    assert not cleared(load_facts(db, [h], load_rules(path, env=ENV))[h])


def test_an_unknown_hash_is_absent(db: psycopg.Connection, rules: Rules) -> None:
    assert load_facts(db, [_hash(99)], rules) == {}


# --- SAN-013.2: a date or an id doesn't block (R-SAN-10, DOC-034.D2) -----------------------

PHONE = {"id": "zorp-phone", "type": "regex", "pattern": r"\d[\d.-]{7,}\d", "replace": "[N]"}
INSERT_FLAGGED = (
    "insert into sanitize_log (source_hash, rule_id, field, before_hash, after_value,"
    " blocks_clearing) values (%s, 'zorp-phone', %s, %s, '[N]', %s)"
)


@pytest.mark.parametrize("field", ["filename", "path_segment"])
def test_a_row_flagged_not_blocking_does_not_block(
    db: psycopg.Connection, rules: Rules, field: str
) -> None:
    h = _add(db, 10)
    db.execute(INSERT_FLAGGED, (h, field, HMAC, False))
    assert cleared(load_facts(db, [h], rules)[h])


def test_one_blocking_row_beside_a_date_still_blocks(db: psycopg.Connection, rules: Rules) -> None:
    h = _add(db, 11)
    db.execute(INSERT_FLAGGED, (h, "filename", HMAC, False))
    db.execute(INSERT_FLAGGED, (h, "path_segment", HMAC, True))
    assert not cleared(load_facts(db, [h], rules)[h])


def test_a_row_written_without_the_flag_blocks(db: psycopg.Connection, rules: Rules) -> None:
    h = _add(db, 12)
    _log(db, h, "zorp-phone", "filename")  # the old insert, which doesn't name the column
    assert not cleared(load_facts(db, [h], rules)[h])
