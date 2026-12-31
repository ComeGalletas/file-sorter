"""SAN-010.3: whether a file is cleared, the one rule every node asks (R-SAN-10; SAN-010.D2).

A cleared file may keep a fictional name (its caption's `{reference}`, R-NAME-7) and may show
the local caption model its original stem with only the deterministic rules applied (P-2's one
exception). `cleared()` is computed, never stored: every node that needs it calls it.

A file is cleared when all of these hold (R-SAN-10):
- `real_face` is `none`; a `real` face blocks like an `identifiable` one until Q-12;
- `personal_data` is false;
- the topic isn't `people`;
- `has_sensitive_text` is not true (SAN-010.D7);
- no `literal` or `regex` rule redacted anything in the name or path (SAN-010.D8), except a
  regex match that is plainly a date or an id (`sanitize_log.blocks_clearing` false;
  SAN-013.2, DOC-034.D2).

A row the privacy check never answered (`real_face` null) is not cleared (SAN-010.D4). The
values are the ledger's; nothing here logs or prints them.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

import psycopg

from classifier.sanitize.rules import FILENAME, PATH_SEGMENT, EntityRule, Rules

PEOPLE_TOPIC = "people"  # R-SAN-10: the seeded topic for real people (migration 0003)
FACE_NONE = "none"


@dataclass(frozen=True)
class PrivacyFacts:
    """What `cleared()` reads about one file. Every value is hidden from `repr`."""

    real_face: str | None = field(repr=False)
    personal_data: bool | None = field(repr=False)
    topic: str | None = field(repr=False)
    has_sensitive_text: bool | None = field(repr=False)
    name_redacted: bool = field(repr=False)


def cleared(facts: PrivacyFacts) -> bool:
    """True only when every R-SAN-10 condition holds; anything unknown blocks."""
    return (
        facts.real_face == FACE_NONE  # null (never checked) and `real` both block
        and facts.personal_data is False  # null blocks: R-NAME-11's flag is conservative
        and facts.topic != PEOPLE_TOPIC
        # SAN-010.D7: OCR is optional and off by default, and only a match sets the flag
        # (R-SAN-5), so null means nothing was flagged.
        and facts.has_sensitive_text is not True
        and not facts.name_redacted
    )


def entity_rule_ids(rules: Rules) -> list[str]:
    """The loaded `entity` rules' ids: their redactions alone don't block (SAN-010.D8)."""
    return [rule.id for rule in rules.of_type(EntityRule)]


# SAN-010.D8: fail closed. A name or path redaction by any rule that isn't a currently loaded
# entity rule counts as a literal or regex one, so a rule renamed or removed since still blocks.
# SAN-013.2: a row written `blocks_clearing = false` (a date or an id) doesn't; older rows
# default to true.
NAME_REDACTED_SQL = f"""
exists (
  select 1 from sanitize_log l
   where l.source_hash = files.source_hash
     and l.field in ('{FILENAME}', '{PATH_SEGMENT}')
     and not (l.rule_id = any(%(entity_rule_ids)s::text[]))
     and l.blocks_clearing
)
"""

_FACTS = f"""
select source_hash, real_face, personal_data, topic, has_sensitive_text,
       {NAME_REDACTED_SQL} as name_redacted
  from files
 where source_hash = any(%(hashes)s::text[])
"""


def load_facts(
    conn: psycopg.Connection, hashes: Iterable[str], rules: Rules
) -> dict[str, PrivacyFacts]:
    """Each listed file's `PrivacyFacts`, by source hash; an unknown hash is absent."""
    rows = conn.execute(
        _FACTS, {"hashes": list(hashes), "entity_rule_ids": entity_rule_ids(rules)}
    ).fetchall()
    return {
        str(h): PrivacyFacts(
            None if face is None else str(face),
            personal,
            None if topic is None else str(topic),
            sensitive,
            bool(redacted),
        )
        for h, face, personal, topic, sensitive, redacted in rows
    }
