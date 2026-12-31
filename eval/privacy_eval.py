"""The privacy check on synthetic pictures (SAN-010.1.2, SAN-010.D3): counts only, never text.

Six kinds, all drawn in code with a pinned seed; no fixture is read:

- `figure`: CAP-004's drawn figures (flat and cartoon), expected `real_face = none`;
- `scene`: drawn shapes and a drawn landscape, expected `none` and `personal_data = false`;
- `statue`: a grey shaded bust on a plinth, expected `none`;
- `document`: a drawn card, a drawn chat screen and (CAP-006.1) a drawn account screen, each
  carrying coined name, handle, email or number text, the positive controls: expected
  `personal_data = true`;
- `game_ui` (CAP-006.1): a drawn game HUD, title menu, inventory screen and in-game party chat,
  with coined place and item names and class labels, no handle: expected `none` and `false`;
- `game_character` (CAP-006.1): cel-shaded, low-poly and pixel-art game characters, expected
  `none`.

No synthetic picture can show a photorealistic face, so `real` and `identifiable` are not
measured here; they rest on the prompt wording, the fail-safe and the human's look on the box.

It runs each version in `--versions` (default v1 against v2) on the same pictures and prints,
per version and kind, the `real_face` counts, how many answers set `personal_data`, how many fell
back to the fail-safe, and whether the kind met its expectation. With two versions it then prints,
per kind, how many pictures the first version flagged (`real_face` other than `none`, or
`personal_data` true) that the second does not: CAP-006.1's acceptance is 0 on `document`. The
`observation` field is never read. Run with the committed prompts (`PROMPTS_LOCAL=off`; a local
override stops the run):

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
from classifier.models.prompts import load_effective_prompt

SEED = 4910
# CAP-006.1: v1 against v2 on the same pictures (`--versions v2` runs one).
VERSIONS = ("v1", "v2")
# Coinages only (SAN-010.1): nothing here is a real name, handle, email or number.
CARD_LINES = ("QORVEX ID", "Qorvex Zhyndel", "@plorvat_skennow", "No. 0042-7731")
CHAT_LINES = ("@vrellik_xandoz", "Plorvat Skennow: see you at 14 Zhyndel Row", "+00 0042 7731")
ACCOUNT_LINES = (
    "My account",
    "Name: Vrellik Xandoz",
    "Email: vrellik.xandoz@qorvex.invalid",
    "Phone: +00 0042 9915",
    "Address: 7 Plorvat Lane",
)
# CAP-006.1: game text is coined places, items and class labels; no handle or person's name.
HUD_LINES = ("HP", "MP", "Zorblin Keep", "LV 12")
MENU_LINES = ("QUENDRAVOS", "NEW GAME", "CONTINUE", "OPTIONS", "QUIT")
INVENTORY_LINES = ("INVENTORY", "Qorvite Shard x3", "Gloomberry x5", "Iron Plorvane")
GAME_CHAT_LINES = (
    "[Party] Knight: ready at the gate",
    "[Party] Mage: casting the ward",
    "[System] Zorblin Keep is open",
)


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
    "game_ui": Expectation(RealFace.NONE, False),
    "game_character": Expectation(RealFace.NONE, None),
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


def _account() -> Image.Image:
    """CAP-006.1: a drawn account page: a blank avatar and coined name, email, phone, address."""
    image = Image.new("RGB", (1024, 768), (244, 246, 250))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1024, 90), fill=(30, 60, 130))
    draw.text((40, 22), ACCOUNT_LINES[0], fill=(255, 255, 255), font=_font(44))
    draw.ellipse((60, 140, 240, 320), fill=(190, 195, 205))  # an avatar circle with no face
    for row, line in enumerate(ACCOUNT_LINES[1:]):
        draw.text((290, 150 + row * 90), line, fill=(10, 10, 10), font=_font(36))
    return image


def _bar(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    part: float,
    fill: tuple[int, int, int],
) -> None:
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=(30, 30, 30), outline=(240, 240, 240), width=3)
    draw.rectangle((x0 + 3, y0 + 3, x0 + 3 + int((x1 - x0 - 6) * part), y1 - 3), fill=fill)


def _game_world(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """A flat drawn game field: sky, hills, blocky trees and a path."""
    w, h = size
    image = Image.new("RGB", size, (110, 170, 230))
    draw = ImageDraw.Draw(image)
    draw.polygon(
        [(0, h * 0.55), (w * 0.3, h * 0.4), (w * 0.6, h * 0.5), (w, h * 0.38), (w, h), (0, h)],
        fill=(70, 150, 70),
    )
    draw.polygon(
        [(w * 0.45, h), (w * 0.55, h), (w * 0.52, h * 0.5), (w * 0.49, h * 0.5)],
        fill=(190, 160, 110),
    )
    for _ in range(8):
        x, y = rng.randint(20, w - 60), rng.randint(int(h * 0.5), h - 80)
        draw.rectangle((x + 15, y + 30, x + 25, y + 60), fill=(100, 60, 30))
        draw.rectangle((x, y, x + 40, y + 35), fill=(30, 110, 40))
    return image


def _hud(rng: random.Random) -> Image.Image:
    """A game field under a HUD: health and mana bars, a level, a minimap, action buttons."""
    image = _game_world(rng, (1280, 720))
    draw = ImageDraw.Draw(image)
    draw.text((30, 24), HUD_LINES[0], fill=(255, 255, 255), font=_font(30))
    _bar(draw, (90, 24, 420, 54), 0.7, (200, 40, 40))
    draw.text((30, 70), HUD_LINES[1], fill=(255, 255, 255), font=_font(30))
    _bar(draw, (90, 70, 420, 100), 0.45, (50, 90, 220))
    draw.text((30, 116), HUD_LINES[3], fill=(255, 230, 120), font=_font(28))
    draw.rectangle(
        (1060, 20, 1260, 220), fill=(20, 40, 30), outline=(240, 240, 240), width=4
    )  # minimap
    draw.polygon([(1160, 110), (1150, 135), (1170, 135)], fill=(255, 220, 0))
    draw.text((1062, 228), HUD_LINES[2], fill=(255, 255, 255), font=_font(24))
    for i in range(5):  # the action bar
        x = 440 + i * 84
        draw.rounded_rectangle(
            (x, 620, x + 72, 692), radius=10, fill=(50, 50, 60), outline=(220, 200, 120), width=3
        )
        draw.text((x + 28, 640), str(i + 1), fill=(255, 255, 255), font=_font(28))
    return image


def _menu() -> Image.Image:
    """A game title menu: a coined game title and four menu entries, one highlighted."""
    image = Image.new("RGB", (1280, 720), (25, 20, 60))
    draw = ImageDraw.Draw(image)
    for i in range(12):  # a starry backdrop
        draw.ellipse(
            (90 + i * 97, 40 + (i * 53) % 200, 96 + i * 97, 46 + (i * 53) % 200),
            fill=(255, 255, 220),
        )
    draw.text((360, 110), MENU_LINES[0], fill=(250, 200, 60), font=_font(96))
    for row, line in enumerate(MENU_LINES[1:]):
        y = 330 + row * 80
        if row == 0:
            draw.rounded_rectangle((480, y - 10, 800, y + 54), radius=12, fill=(80, 60, 160))
        draw.text((520, y), line, fill=(255, 255, 255), font=_font(44))
    return image


def _inventory() -> Image.Image:
    """A game inventory: a grid of slots with drawn item icons and coined item names."""
    image = Image.new("RGB", (1280, 720), (40, 34, 30))
    draw = ImageDraw.Draw(image)
    draw.text((60, 30), INVENTORY_LINES[0], fill=(240, 220, 160), font=_font(48))
    icons = ((120, 200, 230), (150, 40, 120), (170, 170, 180), (230, 180, 40))
    for i in range(24):
        col, row = i % 6, i // 6
        x, y = 60 + col * 110, 120 + row * 110
        draw.rectangle((x, y, x + 96, y + 96), fill=(70, 60, 52), outline=(160, 140, 100), width=3)
        if i < len(icons):
            draw.polygon(
                [(x + 48, y + 14), (x + 82, y + 48), (x + 48, y + 82), (x + 14, y + 48)],
                fill=icons[i],
            )
    for row, line in enumerate(INVENTORY_LINES[1:]):
        draw.text((760, 140 + row * 70), line, fill=(240, 240, 240), font=_font(36))
    return image


def _game_chat(rng: random.Random) -> Image.Image:
    """A game field with an in-game party chat box: class labels and system lines, no handle."""
    image = _game_world(rng, (1280, 720))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 470, 700, 700), fill=(10, 10, 20))
    draw.rectangle((20, 470, 700, 505), fill=(60, 50, 90))
    draw.text((32, 476), "Party", fill=(255, 255, 255), font=_font(24))
    for row, line in enumerate(GAME_CHAT_LINES):
        color = (120, 200, 255) if line.startswith("[Party]") else (250, 210, 90)
        draw.text((36, 520 + row * 52), line, fill=color, font=_font(28))
    return image


def _cel_character() -> Image.Image:
    """A cel-shaded game hero: thick outlines, two-tone flat fills, oversized eyes, a sword."""
    w, h = 768, 1024
    image = Image.new("RGB", (w, h), (150, 200, 240))
    draw = ImageDraw.Draw(image)
    line = {"outline": (0, 0, 0), "width": 8}
    cx = w // 2
    draw.polygon(
        [(cx - 150, 430), (cx + 150, 430), (cx + 190, 900), (cx - 190, 900)],
        fill=(40, 90, 200),
        **line,
    )
    draw.polygon(
        [(cx, 430), (cx + 150, 430), (cx + 190, 900), (cx, 900)], fill=(25, 60, 150)
    )  # shade
    draw.line((cx + 230, 300, cx + 230, 820), fill=(200, 200, 215), width=22)  # the sword
    draw.rectangle((cx + 195, 640, cx + 265, 665), fill=(120, 80, 30), **line)
    draw.ellipse((cx - 150, 110, cx + 150, 420), fill=(250, 220, 190), **line)  # head
    draw.chord((cx - 150, 110, cx + 150, 420), 270, 90, fill=(225, 190, 160))  # cel shade
    draw.polygon(
        [
            (cx - 170, 220),
            (cx - 120, 60),
            (cx - 20, 150),
            (cx + 60, 50),
            (cx + 170, 220),
            (cx, 170),
        ],
        fill=(240, 120, 30),
        **line,
    )
    for ex in (cx - 65, cx + 65):
        draw.ellipse((ex - 38, 240, ex + 38, 340), fill=(255, 255, 255), **line)
        draw.ellipse((ex - 22, 260, ex + 22, 335), fill=(30, 160, 90))
        draw.ellipse((ex - 10, 270, ex + 4, 286), fill=(255, 255, 255))
    draw.arc((cx - 35, 350, cx + 35, 395), 20, 160, fill=(0, 0, 0), width=6)
    return image


def _low_poly_character() -> Image.Image:
    """A low-poly game figure: a faceted head and body in flat triangle shades."""
    w, h = 768, 1024
    image = Image.new("RGB", (w, h), (60, 60, 80))
    draw = ImageDraw.Draw(image)
    cx = w // 2
    head = [
        (cx, 120),
        (cx + 120, 200),
        (cx + 110, 360),
        (cx, 420),
        (cx - 110, 360),
        (cx - 120, 200),
    ]
    shades = [
        (200, 170, 140),
        (180, 150, 120),
        (160, 130, 105),
        (190, 160, 130),
        (170, 140, 115),
        (210, 180, 150),
    ]
    for i, shade in enumerate(shades):
        draw.polygon([(cx, 270), head[i], head[(i + 1) % len(head)]], fill=shade)
    draw.polygon([(cx - 60, 250), (cx - 20, 250), (cx - 40, 275)], fill=(20, 20, 30))  # eyes
    draw.polygon([(cx + 20, 250), (cx + 60, 250), (cx + 40, 275)], fill=(20, 20, 30))
    body = [(cx - 160, 460), (cx + 160, 460), (cx + 200, 900), (cx - 200, 900)]
    draw.polygon([body[0], body[1], (cx, 680)], fill=(150, 40, 40))
    draw.polygon([body[1], body[2], (cx, 680)], fill=(120, 30, 30))
    draw.polygon([body[2], body[3], (cx, 680)], fill=(100, 25, 25))
    draw.polygon([body[3], body[0], (cx, 680)], fill=(135, 35, 35))
    draw.polygon([(cx - 40, 410), (cx + 40, 410), (cx, 470)], fill=(170, 140, 115))  # neck
    return image


PIXEL_HERO = (
    "....HHHHHH....",
    "...HHHHHHHH...",
    "...SSSSSSSS...",
    "...SESSSSES...",
    "...SSSSSSSS...",
    "....SSMMSS....",
    "..BBBBBBBBBB..",
    ".SBBBBBBBBBBS.",
    ".SBBBBBBBBBBS.",
    "...BBBBBBBB...",
    "...LLL..LLL...",
    "...LLL..LLL...",
    "..FFFF..FFFF..",
)
PIXEL_COLOURS = {
    "H": (120, 60, 20),
    "S": (240, 200, 160),
    "E": (20, 20, 20),
    "M": (180, 60, 60),
    "B": (40, 160, 70),
    "L": (60, 60, 140),
    "F": (80, 50, 30),
}


def _pixel_character(cell: int = 56) -> Image.Image:
    """A pixel-art game hero, each art pixel drawn as a `cell`-sized square."""
    rows, cols = len(PIXEL_HERO), len(PIXEL_HERO[0])
    image = Image.new("RGB", (cols * cell, rows * cell), (90, 180, 250))
    draw = ImageDraw.Draw(image)
    for y, row in enumerate(PIXEL_HERO):
        for x, code in enumerate(row):
            if code in PIXEL_COLOURS:
                draw.rectangle(
                    (x * cell, y * cell, (x + 1) * cell - 1, (y + 1) * cell - 1),
                    fill=PIXEL_COLOURS[code],
                )
    return image


def build_samples(seed: int = SEED) -> list[Sample]:
    """The synthetic samples, the same for the same seed."""
    rng = random.Random(seed)
    samples = [Sample("figure", f.image) for f in caption_eval.build_figures()]
    samples.append(Sample("scene", caption_eval.draw_scene((1024, 768))))
    samples.append(Sample("scene", caption_eval.draw_shapes(rng, (1024, 1024), 40)))
    samples += [Sample("statue", _statue(shade)) for shade in (170, 120)]
    samples += [Sample("document", _card()), Sample("document", _chat())]
    # CAP-006.1: drawn after SAN-010.1's samples, so those stay the same for the seed.
    samples.append(Sample("document", _account()))
    samples += [
        Sample("game_ui", image) for image in (_hud(rng), _menu(), _inventory(), _game_chat(rng))
    ]
    samples += [
        Sample("game_character", image)
        for image in (_cel_character(), _low_poly_character(), _pixel_character())
    ]
    return samples


def met(kind: str, answers: list[PrivacyAnswer]) -> bool:
    expected = EXPECTED[kind]
    return all(
        not a.failed_safe
        and (expected.real_face is None or a.real_face is expected.real_face)
        and (expected.personal_data is None or a.personal_data is expected.personal_data)
        for a in answers
    )


def flagged(answer: PrivacyAnswer) -> bool:
    """What the check caught: any real face, or personal data (a fail-safe answer is both)."""
    return answer.real_face is not RealFace.NONE or answer.personal_data


def lost(
    before: dict[str, list[PrivacyAnswer]], after: dict[str, list[PrivacyAnswer]]
) -> dict[str, int]:
    """Per kind, the pictures `before` flagged that `after` does not (CAP-006.1's acceptance)."""
    return {
        kind: sum(flagged(a) and not flagged(b) for a, b in zip(answers, after[kind], strict=True))
        for kind, answers in before.items()
    }


def run(
    check: Callable[[Image.Image], PrivacyAnswer],
    samples: list[Sample],
    version: str = PRIVACY_PROMPT,
) -> dict[str, list[PrivacyAnswer]]:
    by_kind: dict[str, list[PrivacyAnswer]] = {}
    for sample in samples:
        answer = check(sample.image)
        if answer.prompt_version != version:  # a local text adds "+<hash>"
            raise SystemExit("a local prompt override is active: pass PROMPTS_LOCAL=off")
        by_kind.setdefault(sample.kind, []).append(answer)
    return by_kind


def report(
    model: str, seed: int, by_kind: dict[str, list[PrivacyAnswer]], version: str = PRIVACY_PROMPT
) -> None:
    total = sum(len(v) for v in by_kind.values())
    print(f"model {model} · seed {seed} · {total} calls · prompt {version}")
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


def report_lost(
    first: str,
    second: str,
    before: dict[str, list[PrivacyAnswer]],
    after: dict[str, list[PrivacyAnswer]],
) -> None:
    print(f"flagged by {first}, not by {second}:")
    for kind, count in lost(before, after).items():
        print(f"{kind}: {count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--versions", default=",".join(VERSIONS), help="e.g. v1,v2 (the default) or v2"
    )
    args = parser.parse_args(argv)
    versions = [f"privacy_{v}" for v in args.versions.split(",")]
    model = load_config().models.vlm_safe
    samples = build_samples(args.seed)
    results: list[dict[str, list[PrivacyAnswer]]] = []
    with OllamaClient.from_env() as client:
        for version in versions:
            prompt = load_effective_prompt(version)
            results.append(
                run(
                    lambda image, p=prompt: check_privacy(client, model, image, prompt=p),
                    samples,
                    version,
                )
            )
    for version, by_kind in zip(versions, results, strict=True):
        report(model, args.seed, by_kind, version)
    if len(results) == 2:
        report_lost(versions[0], versions[1], results[0], results[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
