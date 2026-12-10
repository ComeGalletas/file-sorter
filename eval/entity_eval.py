"""Eval for the entity prompt (MOD-001.2.4, MOD-001.D3), on synthetic names only.

Run in the `test` container, which reaches the compose `ollama` service:

    docker compose --profile test run --rm test python eval/entity_eval.py

It builds `--n` filename-shaped strings from the fictional lists in
`eval/data/entity_synthetic.yaml` with a pinned seed, runs `detect_entities` on each and on
every no-entity string, and prints percentages only:

- recall: the share of seeded entities whose every letter is covered by a returned span,
  i.e. nothing of the name would survive redaction (gate 2's residual criterion);
- exact: the share of seeded entities returned as one span with the right label;
- false redactions: the share of no-entity strings with any span returned, and the share
  of returned spans on the seeded strings that touch no seeded entity.

SAN-006.1 adds, scored apart so the rows above stay comparable with earlier runs: each seeded
string again with a sanitize placeholder before and after it (`recall_beside_placeholders`),
name-node-shaped strings of placeholders only (`false_redaction_placeholder_only`), the share
of placeholder strings where a placeholder came back as an entity (`placeholder_spans`), and
cut-offs over every call. `--prompt-file` loads an older version (e.g. v1 from git) for the
baseline:

    git show origin/main:prompts/sanitize_entity_v1.md > <scratch>/sanitize_entity_v1.md
    python eval/entity_eval.py --prompt-file <scratch>/sanitize_entity_v1.md

SAN-007.1.2 adds, scored apart again: `--n` no-entity strings built from the invented
character, game and brand names and the capitalised ordinary words of
`eval/data/entity_titles.yaml` (`false_redaction_titles`, SAN-007.D3), and `--n` strings with a
seeded person beside such a title (`recall_beside_titles`).
"""

import argparse
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from classifier.config import load_config
from classifier.models.ollama import OllamaClient, OllamaCutOff, OllamaError
from classifier.models.prompts import Prompt, load_prompt
from classifier.models.text_llm import ENTITY_LABELS, Entity, detect_entities, entity_prompt

DATA = Path(__file__).resolve().parent / "data" / "entity_synthetic.yaml"
SEED = 20311
LABEL_OF = {"person": "PERSON", "person2": "PERSON", "org": "ORG", "place": "LOCATION"}


@dataclass(frozen=True)
class Seeded:
    value: str
    label: str
    start: int


@dataclass(frozen=True)
class Case:
    text: str
    seeded: tuple[Seeded, ...]


def _join(words: list[str], sep: str) -> str:
    return sep.join(words) if sep else "".join(w[:1].upper() + w[1:] for w in words)


def build_cases(data: dict, n: int, seed: int = SEED) -> list[Case]:
    """`n` seeded strings, the same for the same data, `n` and seed."""
    rng = random.Random(seed)
    cases = []
    for i in range(n):
        pattern = data["patterns"][i % len(data["patterns"])]
        sep = rng.choice(data["separators"])
        values = {
            "person": _join(
                [rng.choice(data["people"]["first"]), rng.choice(data["people"]["last"])], sep
            ),
            "person2": rng.choice(data["people"]["first"]),
            "org": _join(rng.choice(data["orgs"]).split(), sep),
            "place": _join(rng.choice(data["places"]).split(), sep),
            "date": f"{rng.randint(2029, 2032)}{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}",
            "year": str(rng.randint(2029, 2032)),
            "n": f"{rng.randint(1, 9999):04d}",
        }
        text, seeded, rest = "", [], pattern
        while "{" in rest:
            head, _, tail = rest.partition("{")
            key, _, rest = tail.partition("}")
            text += head
            if key in LABEL_OF:
                seeded.append(Seeded(values[key], LABEL_OF[key], len(text)))
            text += values[key]
        cases.append(Case(text + rest, tuple(seeded)))
    return cases


# SAN-006.1: the placeholders sanitize leaves behind (SAN-006.D5), bracketed as the rules write
# them and bare as R-NAME-5 normalizes them, and the separators a rendered name can carry.
PLACEHOLDERS = (
    "[PERSON]", "[ORG]", "[LOCATION]", "[EMAIL]", "[PHONE]",
    "person", "org", "location", "email", "phone", "PERSON", "Person",
)  # fmt: skip
PLACEHOLDER_WORDS = frozenset({"person", "org", "location", "email", "phone"})
PLACEHOLDER_SEPS = ("_", " ", "-", ".")
PLACEHOLDER_FILLER = ("with", "at", "outing", "trip", "and", "near", "photo")


def build_placeholder_cases(cases: list[Case], seed: int = SEED) -> list[Case]:
    """Each seeded case with a placeholder before and after it, the seeds shifted to match."""
    rng = random.Random(f"{seed}:placeholders")
    out = []
    for case in cases:
        sep = rng.choice(PLACEHOLDER_SEPS)
        head = f"{rng.choice(PLACEHOLDERS)}{sep}{rng.choice(PLACEHOLDER_FILLER)}{sep}"
        tail = f"{sep}{rng.choice(PLACEHOLDERS)}{sep}{rng.randint(1, 999):03d}"
        seeded = tuple(Seeded(s.value, s.label, s.start + len(head)) for s in case.seeded)
        out.append(Case(head + case.text + tail, seeded))
    return out


def build_placeholder_only(n: int, seed: int = SEED) -> list[str]:
    """`n` name-node-shaped strings of placeholders, filler and digits only: no entity."""
    rng = random.Random(f"{seed}:placeholder-only")
    texts = []
    for _ in range(n):
        sep = rng.choice(PLACEHOLDER_SEPS)
        words = [rng.choice(PLACEHOLDERS) for _ in range(rng.randint(2, 4))]
        words.insert(rng.randrange(len(words) + 1), rng.choice(PLACEHOLDER_FILLER))
        words.append(f"{rng.randint(2029, 2032)}{sep}{rng.randint(1, 999):03d}")
        texts.append(sep.join(words))
    return texts


def is_placeholder(entity: Entity) -> bool:
    return entity.text.strip("[]").lower() in PLACEHOLDER_WORDS


# SAN-007.1.2: names that are not entities under SAN-007.D3 (characters, games, brands) and
# capitalised ordinary words, from their own file so gate 2's data stays as it is.
TITLES = Path(__file__).resolve().parent / "data" / "entity_titles.yaml"


def _fill(pattern: str, values: dict[str, str]) -> Case:
    """`pattern` with `values` in place; only {person} is seeded (a title is no entity)."""
    text, seeded, rest = "", [], pattern
    while "{" in rest:
        head, _, tail = rest.partition("{")
        key, _, rest = tail.partition("}")
        text += head
        if key == "person":
            seeded.append(Seeded(values[key], "PERSON", len(text)))
        text += values[key]
    return Case(text + rest, tuple(seeded))


def _title_values(data: dict, titles: dict, rng: random.Random) -> dict[str, str]:
    sep = rng.choice(data["separators"])
    characters = rng.sample(titles["characters"], 2)
    return {
        "character": _join(characters[0].split(), sep),
        "character2": _join(characters[1].split(), sep),
        "game": _join(rng.choice(titles["games"]).split(), sep),
        "brand": rng.choice(titles["brands"]),
        "person": _join(
            [rng.choice(data["people"]["first"]), rng.choice(data["people"]["last"])], sep
        ),
        "date": f"{rng.randint(2029, 2032)}{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}",
        "year": str(rng.randint(2029, 2032)),
        "n": str(rng.randint(1, 99)),
    }


def build_title_no_entity(data: dict, titles: dict, n: int, seed: int = SEED) -> list[str]:
    """`n` no-entity strings: every fourth is capitalised ordinary words, the rest a title."""
    rng = random.Random(f"{seed}:titles")
    texts = []
    for i in range(n):
        if i % 4 == 3:
            sep = rng.choice(data["separators"][:-1])  # CamelCase would hide the words
            texts.append(_join(rng.choice(titles["ordinary"]).split(), sep))
        else:
            pattern = titles["patterns"][i % len(titles["patterns"])]
            texts.append(_fill(pattern, _title_values(data, titles, rng)).text)
    return texts


def build_title_person_cases(data: dict, titles: dict, n: int, seed: int = SEED) -> list[Case]:
    """`n` strings with a seeded person beside a title: the person must still be found."""
    rng = random.Random(f"{seed}:title-person")
    patterns = titles["person_patterns"]
    return [_fill(patterns[i % len(patterns)], _title_values(data, titles, rng)) for i in range(n)]


def _covered(text: str, entities: list[Entity]) -> list[bool]:
    mask = [False] * len(text)
    for e in entities:
        start = text.find(e.text)
        while start != -1:
            for i in range(start, start + len(e.text)):
                mask[i] = True
            start = text.find(e.text, start + 1)
    return mask


def score(cases: list[Case], found: list[list[Entity]]) -> dict[str, float]:
    total = recalled = exact = spans = spurious = 0
    for case, entities in zip(cases, found, strict=True):
        mask = _covered(case.text, entities)
        seeded_chars = set()
        for s in case.seeded:
            total += 1
            idx = range(s.start, s.start + len(s.value))
            seeded_chars.update(idx)
            if all(mask[i] for i in idx if case.text[i].isalpha()):
                recalled += 1
            if Entity(s.value, s.label) in entities:
                exact += 1
        for e in entities:
            spans += 1
            start = case.text.find(e.text)
            if not seeded_chars.intersection(range(start, start + len(e.text))):
                spurious += 1
    return {
        "recall": 100 * recalled / total,
        "exact": 100 * exact / total,
        "spurious_spans": 100 * spurious / spans if spans else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=50)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--thinking",
        action="store_true",
        help="the same prompt through Ollama's chat template, thinking on (MOD-001.D5's "
        "alternative), with no answer cap; for the record only",
    )
    parser.add_argument("--no-entity", type=int, default=None, help="use only the first N")
    parser.add_argument(
        "--prompt-file",
        type=Path,
        default=None,
        help="load this prompt file instead of the current one, e.g. an older version taken "
        "from git for a before/after baseline (SAN-006.1)",
    )
    parser.add_argument(
        "--plain-only",
        action="store_true",
        help="run only the no-entity strings and print their false redaction (SAN-007.1.1: a "
        "quick bisect of the request options)",
    )
    parser.add_argument(
        "--show-flagged",
        action="store_true",
        help="print each flagged no-entity string with its spans; these are the committed "
        "synthetic strings, never a real name (SAN-007.1.1)",
    )
    args = parser.parse_args(argv)

    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    plain = data["no_entity"][: args.no_entity]
    if args.plain_only:
        return _plain_only(plain, _load(args.prompt_file), show=args.show_flagged)
    cases = build_cases(data, args.n, args.seed)
    beside = build_placeholder_cases(cases, args.seed)
    only = build_placeholder_only(len(plain), args.seed)
    titles_data = yaml.safe_load(TITLES.read_text(encoding="utf-8"))
    titles = build_title_no_entity(data, titles_data, args.n, args.seed)
    title_people = build_title_person_cases(data, titles_data, args.n, args.seed)
    model = load_config().models.text_llm
    prompt = _load(args.prompt_file)
    path = "raw"
    if args.thinking:
        prompt = prompt.model_copy(update={"raw": False, "wrap": None, "num_predict": None})
        path = "thinking"
    errors = cut_offs = 0
    with OllamaClient.from_env() as client:

        def run(text: str) -> list[Entity]:
            nonlocal errors, cut_offs
            try:
                return detect_entities(
                    text, ENTITY_LABELS, client=client, model=model, prompt=prompt
                )
            except OllamaCutOff:
                cut_offs += 1  # SAN-006.1: a repetition loop; fails closed in the app
                errors += 1
                return []
            except OllamaError:
                errors += 1  # fails closed in the app; a miss here
                return []

        started = time.monotonic()
        found = [run(c.text) for c in cases]
        flagged_spans = [(text, spans) for text in plain if (spans := run(text))]
        flagged = len(flagged_spans)
        base_calls, base_errors = len(cases) + len(plain), errors
        per_call = (time.monotonic() - started) / base_calls
        found_beside = [run(c.text) for c in beside]
        found_only = [run(text) for text in only]
        titles_flagged = [(text, spans) for text in titles if (spans := run(text))]
        found_title_people = [run(c.text) for c in title_people]
    calls = base_calls + len(beside) + len(only) + len(titles) + len(title_people)
    result = score(cases, found)
    result["false_redaction_no_entity"] = 100 * flagged / len(plain)
    result["errors"] = 100 * base_errors / base_calls  # the same calls as earlier runs
    # SAN-006.1: the placeholder strings, scored apart so the rows above stay comparable.
    result["recall_beside_placeholders"] = score(beside, found_beside)["recall"]
    with_placeholder = [f for f in found_beside + found_only if any(map(is_placeholder, f))]
    result["placeholder_spans"] = 100 * len(with_placeholder) / (len(beside) + len(only))
    result["false_redaction_placeholder_only"] = 100 * sum(map(bool, found_only)) / len(only)
    # SAN-007.1.2: titles and ordinary words (SAN-007.D3), scored apart for the same reason.
    result["false_redaction_titles"] = 100 * len(titles_flagged) / len(titles)
    result["recall_beside_titles"] = score(title_people, found_title_people)["recall"]
    result["cut_off_all_calls"] = 100 * cut_offs / calls
    result["errors_all_calls"] = 100 * errors / calls
    print(
        f"prompt {prompt.version} ({path}) · model {model} · seed {args.seed} · n {args.n}"
        f" + {len(plain)} plain + {len(beside)} beside placeholders + {len(only)} placeholder"
        f" only + {len(titles)} titles + {len(title_people)} beside titles"
        f" · {per_call:.1f} s a call"
    )
    for key, value in result.items():
        print(f"{key}: {value:.1f}%")
    if args.show_flagged:
        _print_flagged(flagged_spans + titles_flagged)
    return 0


def _load(prompt_file: Path | None) -> Prompt:
    if prompt_file is None:
        return entity_prompt()
    return load_prompt(prompt_file.stem, prompt_file.parent)


def _print_flagged(flagged: list[tuple[str, list[Entity]]]) -> None:
    for text, spans in flagged:
        print(f"flagged: {text!r} -> " + ", ".join(f"{e.text!r} {e.label}" for e in spans))


def _plain_only(plain: list[str], prompt: Prompt, *, show: bool) -> int:
    """SAN-007.1.1: only the no-entity strings, for a quick bisect of the request options."""
    model = load_config().models.text_llm
    flagged, errors = [], 0
    with OllamaClient.from_env() as client:
        for text in plain:
            try:
                spans = detect_entities(
                    text, ENTITY_LABELS, client=client, model=model, prompt=prompt
                )
            except OllamaError:
                errors += 1
                continue
            if spans:
                flagged.append((text, spans))
    print(f"prompt {prompt.version} · options {prompt.options} · {len(plain)} plain")
    print(f"false_redaction_no_entity: {100 * len(flagged) / len(plain):.1f}%")
    print(f"errors: {100 * errors / len(plain):.1f}%")
    if show:
        _print_flagged(flagged)
    return 0


if __name__ == "__main__":
    sys.exit(main())
