"""CAP-005.2: `name_hint`, a cleared file's original stem (P-2's one exception; CAP-005.D8).

Synthetic coinages only. The rules file is written here; `sanitize.yaml` is never read.
"""

from pathlib import Path

import pytest
import yaml

from classifier.graph.caption import name_hint
from classifier.sanitize.rules import Rules, load_rules

ENV = {"SANITIZE_LOG_KEY": "synthetic-log-key-for-the-hint-tests"}


@pytest.fixture
def rules(tmp_path: Path) -> Rules:
    path = tmp_path / "rules.yaml"
    data = {
        "exif": {"mode": "strip_all"},
        "rules": [
            {"id": "names", "type": "literal", "values": ["Qorvex"], "replace": "[name]"},
            {"id": "codes", "type": "regex", "pattern": r"ZQ-\d{5}", "replace": "[code]"},
            {"id": "people", "type": "entity", "labels": ["PERSON"], "replace": "[{label}]"},
        ],
    }
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_rules(path, env=ENV)


@pytest.mark.parametrize(
    ("path", "stem"),
    [
        ("/source/a/Zorblax_fanart.png", "Zorblax_fanart"),
        ("/source/Zorblax_fanart.JPEG", "Zorblax_fanart"),  # case-insensitive extension
        ("/source/Zorblax.v2.webp", "Zorblax.v2"),  # only the image extension is split
        ("/source/Zorblax.notes", "Zorblax.notes"),  # not an image extension: kept (fail closed)
        ("/source/Zhyndel Vorp sketch.gif", "Zhyndel Vorp sketch"),  # no entity rule here
    ],
)
def test_the_stem_is_split_as_sanitize_name_splits_it(path: str, stem: str, rules: Rules) -> None:
    assert name_hint(path, rules) == stem


@pytest.mark.parametrize(
    "path",
    [
        "/source/Qorvex_fanart.png",  # a literal value
        "/source/fanart ZQ-90417.png",  # a regex match
        "/source/sub/qorvex.png",  # literal matching is case-insensitive in the rules
    ],
)
def test_a_stem_the_deterministic_rules_change_gives_no_hint(path: str, rules: Rules) -> None:
    # CAP-005.D8: a deterministic rule matched the name, so the file isn't cleared after all.
    assert name_hint(path, rules) is None


def test_a_blank_stem_gives_no_hint(rules: Rules) -> None:
    assert name_hint("/source/ .png", rules) is None


def test_a_dotfile_is_its_own_stem_as_in_sanitize_name(rules: Rules) -> None:
    # pathlib reads `.png` as a name with no suffix, so nothing is split off, as sanitize does.
    assert name_hint("/source/.png", rules) == ".png"


def test_an_inner_image_extension_stays_out_of_the_rules(tmp_path: Path) -> None:
    # SAN-013.1: as sanitize_name; a short literal inside `jpg` no longer withholds the hint.
    path = tmp_path / "short.yaml"
    short = {"id": "short", "type": "literal", "values": ["pg"], "replace": "[s]"}
    path.write_text(yaml.safe_dump({"exif": {"mode": "strip_all"}, "rules": [short]}), "utf-8")
    rules = load_rules(path, env=ENV)
    assert name_hint("/source/Zorblax.jpg.v2.png", rules) == "Zorblax.jpg.v2"
    assert name_hint("/source/Zorblax.jpgx.png", rules) is None  # not exactly an extension
