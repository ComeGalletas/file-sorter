"""SAN-006.1: the entity eval's placeholder cases, pure functions only (no Ollama, no fixture).

Every name comes from the eval's own fictional list (`eval/data/entity_synthetic.yaml`).
"""

import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
if str(REPO / "eval") not in sys.path:
    sys.path.insert(0, str(REPO / "eval"))

import entity_eval as ev  # noqa: E402

from classifier.models.text_llm import Entity  # noqa: E402


def _cases(n: int = 24) -> list[ev.Case]:
    data = yaml.safe_load(ev.DATA.read_text(encoding="utf-8"))
    return ev.build_cases(data, n)


def test_placeholder_cases_keep_every_seed_in_place() -> None:
    cases = _cases()
    beside = ev.build_placeholder_cases(cases)
    assert len(beside) == len(cases)
    for case, new in zip(cases, beside, strict=True):
        assert case.text in new.text and new.text != case.text
        assert len(new.seeded) == len(case.seeded)
        for s in new.seeded:
            assert new.text[s.start : s.start + len(s.value)] == s.value
        assert any(p in new.text for p in ev.PLACEHOLDERS)


def test_placeholder_builders_are_pinned() -> None:
    cases = _cases()
    assert ev.build_placeholder_cases(cases) == ev.build_placeholder_cases(cases)
    assert ev.build_placeholder_only(10) == ev.build_placeholder_only(10)
    assert ev.build_placeholder_only(10, seed=1) != ev.build_placeholder_only(10, seed=2)


def test_placeholder_only_strings_hold_no_seeded_name() -> None:
    data = yaml.safe_load(ev.DATA.read_text(encoding="utf-8"))
    names = {*data["people"]["first"], *data["people"]["last"], *data["orgs"], *data["places"]}
    texts = ev.build_placeholder_only(30)
    assert len(texts) == 30
    for text in texts:
        assert any(p in text for p in ev.PLACEHOLDERS)
        assert not any(name in text for name in names)


def test_is_placeholder() -> None:
    for text in ("[PERSON]", "person", "Org", "[EMAIL]", "PHONE", "location"):
        assert ev.is_placeholder(Entity(text, "PERSON"))
    for text in ("Personnel", "Zorvane", "[PERSON] Zorvane", "orgs"):
        assert not ev.is_placeholder(Entity(text, "PERSON"))


def test_print_flagged_names_each_string_and_span(capsys) -> None:
    ev._print_flagged([("snow day 2031", [Entity("snow", "LOCATION")])])
    assert capsys.readouterr().out == "flagged: 'snow day 2031' -> 'snow' LOCATION\n"


def test_load_without_a_file_is_the_current_prompt() -> None:
    from classifier.models.text_llm import entity_prompt

    assert ev._load(None) == entity_prompt()


def test_load_reads_an_older_version_from_a_file(tmp_path: Path) -> None:
    src = (REPO / "prompts" / "sanitize_entity_v2.md").read_text(encoding="utf-8")
    old = tmp_path / "sanitize_entity_v2.md"
    old.write_text(src.replace("num_ctx: 4096\n", ""), encoding="utf-8")
    assert ev._load(old).num_ctx is None


def _titles() -> tuple[dict, dict]:
    data = yaml.safe_load(ev.DATA.read_text(encoding="utf-8"))
    return data, yaml.safe_load(ev.TITLES.read_text(encoding="utf-8"))


def test_title_names_are_not_in_the_entity_lists() -> None:
    data, titles = _titles()
    entity_words = {
        w.lower()
        for name in data["people"]["first"] + data["people"]["last"] + data["orgs"] + data["places"]
        for w in name.split()
    }
    title_words = {
        w.lower()
        for name in titles["characters"] + titles["games"] + titles["brands"] + titles["ordinary"]
        for w in name.split()
    }
    assert not entity_words & title_words


def test_title_builders_are_pinned() -> None:
    data, titles = _titles()
    assert ev.build_title_no_entity(data, titles, 12) == ev.build_title_no_entity(data, titles, 12)
    assert ev.build_title_no_entity(data, titles, 12, seed=2) != ev.build_title_no_entity(
        data, titles, 12
    )


def test_every_fourth_title_string_is_ordinary_words() -> None:
    data, titles = _titles()
    ordinary = {w for name in titles["ordinary"] for w in name.split()}
    texts = ev.build_title_no_entity(data, titles, 16)
    for text in texts[3::4]:
        assert set(text.replace("_", " ").replace("-", " ").replace(".", " ").split()) <= ordinary


def test_title_strings_hold_no_person() -> None:
    data, titles = _titles()
    people = data["people"]["first"] + data["people"]["last"]
    for text in ev.build_title_no_entity(data, titles, 40):
        assert not any(name in text for name in people), text


def test_title_person_cases_seed_the_person_in_place() -> None:
    data, titles = _titles()
    for case in ev.build_title_person_cases(data, titles, 12):
        (seed,) = case.seeded
        assert seed.label == "PERSON"
        assert case.text[seed.start : seed.start + len(seed.value)] == seed.value
