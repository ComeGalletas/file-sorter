"""TST-016.1.3: gate 5's runner on a migrated schema, with the real caption and name nodes.

The runner seeds 500 synthetic rows, replays their captions through an in-memory transport,
runs `caption` and then `name` from `classifier/graph/`, and judges the proposed names. Every
value here is a coinage: the "local" rules are written to `tmp_path`, the entity rule answers
through a fake transport that finds exactly the seeded fictional names, and no Ollama runs.
"""

import dataclasses
import importlib.util
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from classifier.sanitize.rules import LOG_KEY_ENV, load_rules
from tests.db.db_support import require_db_dsn

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_5_runner", REPO / "scripts" / "gate_5.py")
assert _spec is not None and _spec.loader is not None
gate_5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate_5)

KEY_HEX = "00112233445566778899aabbccddeeff"
LITERALS = ["Zyxwq Plonkravel", "Vrelkdorn Ashquill"]  # stand in for the human's values
HEAD = "real names (box-only, informational)"


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(LOG_KEY_ENV, KEY_HEX)
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")
    monkeypatch.setenv("DB_DSN", require_db_dsn())


@pytest.fixture
def rules_path(tmp_path: Path) -> Path:
    path = tmp_path / "sanitize.yaml"
    body = {
        "exif": {"mode": "strip_all"},
        "rules": [
            {"id": "mine", "type": "literal", "values": LITERALS, "replace": "[PERSON]"},
            {
                "id": "email",
                "type": "regex",
                "pattern": r"[\w.+-]+@[\w-]+\.[\w.]+",
                "replace": "[EMAIL]",
            },
            {
                "id": "phone",
                "type": "regex",
                "pattern": r"\+?\d[\d\s().-]{7,}\d",
                "replace": "[PHONE]",
            },
            {
                "id": "entities",
                "type": "entity",
                "labels": ["PERSON", "ORG", "LOCATION"],
                "replace": "[{label}]",
            },
        ],
    }
    path.write_text(yaml.safe_dump(body), encoding="utf-8")
    return path


@pytest.fixture
def entity_data(tmp_path: Path) -> Path:
    path = tmp_path / "entities.yaml"
    body = {
        "people": {"first": ["Quorbel", "Ystrava", "Ox"], "last": ["Vantrex", "Odderwick"]},
        "orgs": ["Glimfold Works", "Tarrowby Club"],
        "places": ["Murrowfen Bay", "Ostrivel"],
        "separators": ["_", "-", " ", ".", ""],
    }
    path.write_text(yaml.safe_dump(body), encoding="utf-8")
    return path


@pytest.fixture
def names_file(tmp_path: Path) -> Path:
    path = tmp_path / "names_local.txt"
    path.write_text("# synthetic placeholders\nIMG_0001.jpg\n", encoding="utf-8")
    return path


def _sent_text(prompt: str) -> str:
    """The text the entity prompt fences (`<<<TEXT` ... `TEXT>>>`)."""
    return prompt.split("<<<TEXT\n", 1)[-1].rsplit("\nTEXT>>>", 1)[0]


def fake_entity(
    rows: Sequence[Any], also: Sequence[tuple[str, str]] = (), *, alone: bool = True
) -> httpx.MockTransport:
    """The text model, as a perfect detector: it finds exactly the seeded fictional names, and
    the `also` spans (a word the live model tags though no seed holds it).

    With `alone` (TST-020.1.7), a word of a seeded name sent alone is tagged with that name's
    label, as the live model tags a name's words (#356). DOC-030 asks a visual field's tagged
    words again one by one and replaces only the words tagged alone, so a detector that finds
    a name only whole leaves a multi-word name in the caption, and the fill (one word per call,
    DOC-029) carries it into the name. Only the seeded names' own words, nothing broader.
    `alone=False` is that detector, kept to pin DOC-030.D2's gap: the gate must still fail."""
    seeded = {(s.value, s.label) for r in rows for s in r.seeds if s.kind == gate_5.ENTITY}
    known = seeded | set(also)
    words = {
        word: label
        for value, label in sorted(seeded)
        for word in re.split(r"[^A-Za-z0-9]+", value)
        if word
    }

    def handle(request: httpx.Request) -> httpx.Response:
        prompt = json.loads(request.content)["prompt"]
        found = [{"text": v, "label": lab} for v, lab in sorted(known) if v in prompt]
        sent = _sent_text(prompt).strip()
        if alone and not found and sent in words:
            found = [{"text": sent, "label": words[sent]}]
        return httpx.Response(200, json={"response": json.dumps({"entities": found})})

    return httpx.MockTransport(handle)


def drawn(rules_path: Path, entity_data: Path) -> tuple[Any, ...]:
    names = gate_5._gate_2.load_entity_names(entity_data)
    literals = gate_5.literal_values(load_rules(rules_path).rules)
    return gate_5.draw_rows(literals, names)


def run(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    *args: str,
    also: Sequence[tuple[str, str]] = (),
    alone: bool = True,
) -> int:
    """`main` with the fake entity transport; `also` adds spans it tags as well, and
    `alone=False` never tags a word sent alone (`fake_entity`)."""
    transport = fake_entity(drawn(rules_path, entity_data), also, alone=alone)
    return gate_5.main(
        list(args),
        rules_path=rules_path,
        entity_data=entity_data,
        names_path=names_file,
        entity_transport=transport,
    )


def test_a_clean_run_passes_with_the_public_lines(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(rules_path, entity_data, names_file) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "names: 500 synthetic names, 0 residual seeded values (required 0): ok"
    assert out[1] == f"{HEAD}: ok"
    # DOC-032.D1: the fill report, one line per shape, then the shapes with no kept marker.
    report = out[2:-1]
    assert len(report) == len(gate_5.REPORT_SHAPES) + 1
    for shape, line in zip(gate_5.REPORT_SHAPES, report, strict=False):
        assert line.startswith(f"{gate_5.REPORT_HEAD}: {shape}: ")
        assert line.endswith(
            "0 lost (0 with a recorded entity redaction, 0 with no recorded redaction)"
        )
    assert report[-1] == f"{gate_5.REPORT_HEAD}: shapes with no kept marker: 0 of 6"
    assert out[-1].startswith("gate 5 PASS: ")


def test_a_run_makes_five_hundred_proposed_names_across_every_template(
    rules_path: Path, entity_data: Path
) -> None:
    import tempfile

    from tests.integration.schema_support import migrated_schema

    rows = drawn(rules_path, entity_data)
    rules = load_rules(rules_path)
    with tempfile.TemporaryDirectory() as scratch, migrated_schema(require_db_dsn()) as schema:
        base = Path(scratch)
        (base / "source").mkdir()
        (base / "results").mkdir()
        config = gate_5._gate_2.load_config(
            base / "source", str(base / "results"), schema, rules_path
        )
        transport = gate_5.replay_transport(rows, fake_entity(rows))
        entity = gate_5.entity_for(config, fake_entity(rows))
        by_hash = gate_5.run_nodes(schema, config, rows, rules, entity, transport).names
        cleared = gate_5.expected_cleared(rows, rules, config.naming.fictional_names)
    made = list(by_hash.values())
    assert len(made) == gate_5.TOTAL_NAMES
    # Unique within a folder (R-NAME-6): a template's topic and the branch pick the folder,
    # and two folders may hold the same file name.
    folders = {(r.template, r.branch, by_hash[r.source_hash]) for r in rows}
    assert len(folders) == gate_5.TOTAL_NAMES
    assert any(name.startswith("nsfw_") for name in made)  # the adult prefix path ran
    assert any(not name.startswith("nsfw_") for name in made)
    # TST-020.1: the real nodes cleared exactly the cleared rows, filled the thin ones, and
    # every DOC-027 path ran.
    assert cleared == {r.source_hash for r in rows if r.privacy == "cleared"}
    gate_5.check_coverage(rows, by_hash, cleared)


def with_naming(monkeypatch: pytest.MonkeyPatch, **update: Any) -> None:
    """The gate's config with `naming` changed: a stand-in for a local config.yaml."""
    load = gate_5._gate_2.load_config

    def changed(*args: Any, **kwargs: Any) -> Any:
        config = load(*args, **kwargs)
        naming = config.naming.model_copy(update=update)
        return config.model_copy(update={"naming": naming})

    monkeypatch.setattr(gate_5._gate_2, "load_config", changed)


@pytest.mark.parametrize(
    ("update", "says"),
    [
        ({"fictional_names": False}, "a cleared row's {reference} did not reach its name"),
        ({"min_informative_words": 0}, "the R-NAME-14 fill did not complete any thin name"),
    ],
)
def test_a_run_that_misses_a_doc_027_path_fails_instead_of_passing_vacuously(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    update: dict[str, Any],
    says: str,
) -> None:
    """With the reference or the fill off, no seed can survive through them, so the residue
    line alone would pass: the coverage check must fail the run, in fixed text."""
    with_naming(monkeypatch, **update)
    assert run(rules_path, entity_data, names_file) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith(f"gate 5 FAIL: {says}")
    assert captured.out == ""


def test_a_fill_word_the_entity_rule_takes_is_reported_not_failed(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """DOC-032.D1: the entity model tags a setting word as a person, so the rows whose marker
    it is lose it. The gate passes, and the report counts those losses as explained by a
    recorded entity redaction, in fixed text that never prints the word. The word is one the
    descriptive list doesn't hold: a listed word, such as gate 5's colours, would now be kept
    (R-SAN-12, SAN-014.1)."""
    word = gate_5.SETTINGS[0]
    assert run(rules_path, entity_data, names_file, also=[(word, "PERSON")]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith(gate_5.REPORT_HEAD)]
    recorded = [int(re.search(r"\((\d+) with a recorded", line)[1]) for line in lines[:-1]]
    unrecorded = [int(re.search(r", (\d+) with no recorded", line)[1]) for line in lines[:-1]]
    assert sum(recorded) > 0 and sum(unrecorded) == 0
    assert word not in out


def test_a_name_with_no_word_tagged_alone_still_fails_the_gate(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """DOC-030.D2 pinned (TST-020.1.7): a detector that finds a seeded name only whole, never
    one of its words alone, leaves a multi-word name in a visual field, and the fill carries it
    into the name (#356). The gate must report it as a residue and fail, never pass."""
    assert run(rules_path, entity_data, names_file, alone=False) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "names: 500 synthetic names, seeded values survived (required 0): FAIL"
    assert out[-1].startswith("gate 5 FAIL: ")


def test_a_reference_kept_on_rows_that_are_not_cleared_fails_the_gate(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Both nodes treat every row as cleared: the references of rows that are not, with their
    entity-class seeds, skip the entity model and reach the names. The gate must fail."""
    import classifier.graph.caption as caption_node
    import classifier.graph.name as name_node

    # load_facts answers for every seeded row, so cleared() is asked about each one.
    monkeypatch.setattr(caption_node, "cleared", lambda facts: True)
    monkeypatch.setattr(name_node, "cleared", lambda facts: True)
    assert run(rules_path, entity_data, names_file) == 1
    out = capsys.readouterr().out
    assert "names: 500 synthetic names, seeded values survived (required 0): FAIL" in out
    assert not any(value.lower() in out.lower() for value in LITERALS)


def test_a_planted_leak_turns_the_line_to_fail(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The caption and name nodes load rules that lack the literal rule: the seeded values
    then survive into names, and the gate must say so."""
    import classifier.graph.caption as caption_node
    import classifier.graph.name as name_node

    def without_literals(path: Any) -> Any:
        full = load_rules(path)
        kept = tuple(r for r in full.rules if r.type != "literal")
        return dataclasses.replace(full, rules=kept)

    monkeypatch.setattr(caption_node, "load_rules", without_literals)
    monkeypatch.setattr(name_node, "load_rules", without_literals)
    assert run(rules_path, entity_data, names_file) == 1
    out = capsys.readouterr().out
    assert "names: 500 synthetic names, seeded values survived (required 0): FAIL" in out
    assert "gate 5 FAIL: " in out
    # The real-name section stays informational and the lines hold no value.
    assert not any(value.lower() in out.lower() for value in LITERALS)


def test_detail_lists_hashes_and_kinds_but_never_a_value(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import classifier.graph.caption as caption_node
    import classifier.graph.name as name_node

    def without_literals(path: Any) -> Any:
        full = load_rules(path)
        return dataclasses.replace(full, rules=tuple(r for r in full.rules if r.type != "literal"))

    monkeypatch.setattr(caption_node, "load_rules", without_literals)
    monkeypatch.setattr(name_node, "load_rules", without_literals)
    assert run(rules_path, entity_data, names_file, "--detail") == 1
    out = capsys.readouterr().out
    residues = [line for line in out.splitlines() if line.startswith("residue: row ")]
    assert residues and all("#" in line for line in residues)
    assert not any(value.lower() in out.lower() for value in LITERALS)


def test_a_missing_names_file_prints_its_fail_line_and_keeps_the_exit_code(
    rules_path: Path, entity_data: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "absent.txt"
    assert run(rules_path, entity_data, missing) == 0
    out = capsys.readouterr().out
    assert f"{HEAD}: FAIL: fixtures/names_local.txt is missing (DOC-020.D2)" in out
    assert "gate 5 PASS: " in out


def test_an_unavailable_entity_rule_fails_with_fixed_text(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    code = gate_5.main(
        [],
        rules_path=rules_path,
        entity_data=entity_data,
        names_path=names_file,
        entity_transport=httpx.MockTransport(down),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("gate 5 FAIL: the entity rule can't reach Ollama")
    assert captured.out == ""


def test_a_wrong_colour_mapping_fails_the_run_instead_of_passing_vacuously(
    rules_path: Path,
    entity_data: Path,
    names_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every image read as row 0: each caption is the same one, and every row's seeds would be
    missing from the names. The served-once check must stop the run before it is judged."""
    monkeypatch.setattr(gate_5, "index_of", lambda red, green: 0)
    assert run(rules_path, entity_data, names_file) == 1
    captured = capsys.readouterr()
    assert captured.err == (
        "gate 5 FAIL: the caption replay did not serve every row's caption exactly once: "
        "the gate is broken\n"
    )
    assert captured.out == ""
