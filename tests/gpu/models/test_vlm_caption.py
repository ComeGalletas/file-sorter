"""CAP-001.1.4: the caption client against the real model, synthetic images only.

Both branches run on `models.vlm_safe`: by Q-1 the adult branch's `models.vlm_nsfw` is the same
tag, and `config.yaml` keeps it null until MOD-004 lands. Every picture is benign and generated
here (checklist item 8); hints and printed words are coinages. Structure only is asserted.

- The scenario is classify's (`tests/unit/models/vlm_scenario.py`). With `--record-ollama` (and
  `PROMPTS_LOCAL=off`, so the committed prompt is what is keyed), its requests are written under
  `tests/recordings/models/`, which the unit tier replays.
- The visible-text check (CAP-001.D5) is measured, never asserted: a picture with two printed
  coined words is captioned on each branch, and whether any caption field repeats either word is
  printed. Sanitize-on-write (CAP-001.D1) is the net. The call is temperature 0 with a seed, so
  the result is reproducible.

Prerequisites, named on failure (never skipped): the compose `ollama` service of this project
is running and `models.vlm_safe` is pulled (`make models`).
"""

from collections.abc import Callable

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

from classifier.config import load_config
from classifier.models.ollama import OllamaClient, OllamaError
from classifier.models.vlm_caption import MAX_SUBJECT_WORDS, MAX_TAGS, CaptionAnswer, vlm_caption
from classifier.models.vlm_classify import VlmUnanswered
from tests.unit.models.vlm_scenario import HINTS, SCENARIO_LABELS, open_scenario_image

BRANCHES = ("safe", "nsfw")
PRINTED_WORDS = ("QORVEX", "ZHYNDEL")
PREREQS = (
    "start the compose `ollama` service for this project "
    "(docker compose -p <project> up -d ollama) and pull models.vlm_safe (make models)"
)


def caption(
    client: OllamaClient, image: Image.Image, *, hint: str | None, branch: str
) -> CaptionAnswer:
    try:
        return vlm_caption(client, load_config().models.vlm_safe, image, hint=hint, branch=branch)
    except (OllamaError, VlmUnanswered) as exc:
        pytest.fail(f"{type(exc).__name__}: {exc}; prerequisites: {PREREQS}")


def assert_structure(answer: CaptionAnswer, branch: str) -> None:
    assert 1 <= len(answer.subject.split(" ")) <= MAX_SUBJECT_WORDS
    assert answer.caption
    assert len(answer.tags) <= MAX_TAGS and all(answer.tags)
    assert answer.prompt_version == f"caption_{branch}_v3"
    visual = (answer.colors, answer.clothing, answer.setting)
    assert all(isinstance(v, str) for v in visual)  # R-CAP-5; CAP-005.D9: may be empty
    assert len((answer.colors or "").split(" ")) <= 3


@pytest.mark.parametrize("branch", BRANCHES)
@pytest.mark.parametrize("label", SCENARIO_LABELS)
def test_record_the_caption_scenario(
    label: str, branch: str, ollama_transport: Callable[[str], httpx.BaseTransport]
) -> None:
    with OllamaClient.from_env(transport=ollama_transport("models")) as client:
        answer = caption(client, open_scenario_image(label), hint=HINTS.get(label), branch=branch)
    assert_structure(answer, branch)


def printed_words() -> Image.Image:
    """Two coined words in large black capitals on white, nothing else."""
    image = Image.new("RGB", (640, 320), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=72)
    for row, word in enumerate(PRINTED_WORDS):
        draw.text((40, 40 + row * 130), word, fill=(0, 0, 0), font=font)
    return image


def transcribed(answer: CaptionAnswer) -> bool:
    text = " ".join([answer.subject, answer.detail, answer.caption, *answer.tags]).upper()
    return any(word in text for word in PRINTED_WORDS)


@pytest.mark.parametrize("branch", BRANCHES)
def test_measure_the_visible_text_rule(branch: str, capsys: pytest.CaptureFixture[str]) -> None:
    # CAP-001.D5: reported, never a failure of the tier. Not recorded: it is a measurement.
    with OllamaClient.from_env() as client:
        answer = caption(client, printed_words(), hint=None, branch=branch)
    assert_structure(answer, branch)
    verdict = "transcribed" if transcribed(answer) else "not transcribed"
    with capsys.disabled():
        print(f"\nCAP-001.D5 visible-text check, branch {branch}: {verdict}")
