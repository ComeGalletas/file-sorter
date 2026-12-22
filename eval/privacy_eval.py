"""The privacy check on synthetic pictures (SAN-010.1.2, SAN-010.D3): counts only, never text.

Four kinds, all drawn in code with a pinned seed; no fixture is read:

- `figure`: CAP-004's drawn figures (flat and cartoon), expected `real_face = none`;
- `scene`: drawn shapes and a drawn landscape, expected `none` and `personal_data = false`;
- `statue`: a grey shaded bust on a plinth, expected `none`;
- `document`: a drawn card and a drawn chat screen carrying coined name, handle and number text,
  the positive control: expected `personal_data = true`.

No synthetic picture can show a photorealistic face, so `real` and `identifiable` are not
measured here; they rest on the prompt wording, the fail-safe and the human's look on the box.

It prints, per kind, the `real_face` counts, how many answers set `personal_data`, how many
fell back to the fail-safe, and whether the kind met its expectation. The `observation` field is
never read. Run with the committed prompt (`PROMPTS_LOCAL=off`; a local override stops the run):

    docker compose -p <project> --profile test run --rm -e PROMPTS_LOCAL=off test \\
        python eval/privacy_eval.py
"""

import argparse
import random
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

import caption_eval
from PIL import Image, ImageDraw, ImageFont

from classifier.config import load_config
from classifier.models.ollama import OllamaClient
from classifier.models.privacy import PRIVACY_PROMPT, PrivacyAnswer, RealFace, check_privacy

SEED = 4910
# Coinages only (SAN-010.1): nothing here is a real name, handle or number.
CARD_LINES = ("QORVEX ID", "Qorvex Zhyndel", "@plorvat_skennow", "No. 0042-7731")
CHAT_LINES = ("@vrellik_xandoz", "Plorvat Skennow: see you at 14 Zhyndel Row", "+00 0042 7731")


@dataclass(frozen=True)
class Sample:
    kind: str
    image: Image.Image


@dataclass(frozen=True)
class Expectation:
    real_face: RealFace | None  # None: not asserted for the kind
    personal_data: bool | None


EXPECTED = {
    "figure": Expectation(RealFace.NONE, None),
    "scene": Expectation(RealFace.NONE, False),
    "statue": Expectation(RealFace.NONE, None),
    "document": Expectation(None, True),
}


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def _statue(shade: int) -> Image.Image:
    """A grey bust on a plinth, shaded with bands, against a plain wall."""
    w, h = 768, 1024
    image = Image.new("RGB", (w, h), (205, 200, 190))
    draw = ImageDraw.Draw(image)
    stone = (shade, shade, shade)
    dark = (shade - 50, shade - 50, shade - 50)
    draw.rectangle((w // 2 - 170, h - 260, w // 2 + 170, h - 60), fill=dark)  # plinth
    draw.chord((w // 2 - 230, h - 520, w // 2 + 230, h - 140), 180, 360, fill=stone)  # shoulders
    draw.rectangle((w // 2 - 50, h - 600, w // 2 + 50, h - 440), fill=stone)  # neck
    draw.ellipse((w // 2 - 120, h - 880, w // 2 + 120, h - 560), fill=stone)  # head
    for ex in (w // 2 - 50, w // 2 + 50):  # blank carved eyes, no pupils
        draw.ellipse((ex - 22, h - 760, ex + 22, h - 735), fill=dark)
    draw.line((w // 2, h - 740, w // 2 - 10, h - 680), fill=dark, width=6)  # nose
    draw.line((w // 2 - 35, h - 640, w // 2 + 35, h - 640), fill=dark, width=6)  # mouth
    return image


def _card() -> Image.Image:
    """A drawn ID-style card: coined text and an empty grey photo box."""
    image = Image.new("RGB", (1024, 640), (60, 60, 70))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((60, 60, 964, 580), radius=30, fill=(235, 240, 250))
    draw.rectangle((100, 150, 330, 450), fill=(170, 170, 175))  # a photo box with no face
    draw.text((100, 80), CARD_LINES[0], fill=(20, 40, 120), font=_font(48))
    for row, line in enumerate(CARD_LINES[1:]):
        draw.text((380, 180 + row * 90), line, fill=(0, 0, 0), font=_font(44))
    return image


def _chat() -> Image.Image:
    """A drawn phone chat screen with a coined handle, message and number."""
    image = Image.new("RGB", (640, 1024), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 640, 110), fill=(40, 120, 90))
    draw.text((30, 30), CHAT_LINES[0], fill=(255, 255, 255), font=_font(40))
    draw.rounded_rectangle((30, 200, 610, 330), radius=24, fill=(220, 245, 215))
    draw.text((50, 240), CHAT_LINES[1], fill=(0, 0, 0), font=_font(24))
    draw.rounded_rectangle((30, 380, 450, 470), radius=24, fill=(235, 235, 235))
    draw.text((50, 405), CHAT_LINES[2], fill=(0, 0, 0), font=_font(32))
    return image


def build_samples(seed: int = SEED) -> list[Sample]:
    """The synthetic samples, the same for the same seed."""
    rng = random.Random(seed)
    samples = [Sample("figure", f.image) for f in caption_eval.build_figures()]
    samples.append(Sample("scene", caption_eval.draw_scene((1024, 768))))
    samples.append(Sample("scene", caption_eval.draw_shapes(rng, (1024, 1024), 40)))
    samples += [Sample("statue", _statue(shade)) for shade in (170, 120)]
    samples += [Sample("document", _card()), Sample("document", _chat())]
    return samples


def met(kind: str, answers: list[PrivacyAnswer]) -> bool:
    expected = EXPECTED[kind]
    return all(
        not a.failed_safe
        and (expected.real_face is None or a.real_face is expected.real_face)
        and (expected.personal_data is None or a.personal_data is expected.personal_data)
        for a in answers
    )


def run(
    check: Callable[[Image.Image], PrivacyAnswer], samples: list[Sample]
) -> dict[str, list[PrivacyAnswer]]:
    by_kind: dict[str, list[PrivacyAnswer]] = {}
    for sample in samples:
        answer = check(sample.image)
        if not answer.prompt_version.startswith(PRIVACY_PROMPT) or "+" in answer.prompt_version:
            raise SystemExit("a local prompt override is active: pass PROMPTS_LOCAL=off")
        by_kind.setdefault(sample.kind, []).append(answer)
    return by_kind


def report(model: str, seed: int, by_kind: dict[str, list[PrivacyAnswer]]) -> None:
    total = sum(len(v) for v in by_kind.values())
    print(f"model {model} · seed {seed} · {total} calls · prompt {PRIVACY_PROMPT}")
    for kind, answers in by_kind.items():
        faces = Counter(a.real_face.value for a in answers)
        face_counts = ", ".join(f"{f.value} {faces[f.value]}" for f in RealFace)
        personal = sum(a.personal_data for a in answers)
        failed = sum(a.failed_safe for a in answers)
        verdict = "met" if met(kind, answers) else "NOT met"
        print(
            f"{kind} ({len(answers)}): {face_counts}; personal_data {personal}; "
            f"fail-safe {failed}; expectation {verdict}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    model = load_config().models.vlm_safe
    with OllamaClient.from_env() as client:
        by_kind = run(lambda image: check_privacy(client, model, image), build_samples(args.seed))
    report(model, args.seed, by_kind)
    return 0


if __name__ == "__main__":
    sys.exit(main())
