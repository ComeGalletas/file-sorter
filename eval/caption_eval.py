"""Why caption calls end unanswered (CAP-003.1.2, CAP-003.D1): cause codes only, never a caption.

Synthetic mode (the default) builds pictures in code with a pinned seed: flat stills of several
sizes and shapes, busy drawn scenes, printed coined words, and animated images of 3 to 30 frames.
Each is captioned on the safe branch with no hint, a short coined hint and a long coined hint.
Run in the `test` container, which reaches the compose `ollama` service:

    docker compose -p <project> --profile test run --rm test python eval/caption_eval.py

It prints, per picture kind, how many calls were answered, every failed attempt's fixed cause
code (`VlmUnanswered.causes`, CAP-003.1.1; first attempts that failed but whose retry was
answered are counted too, except a transport failure such as a cut-off before an answered
retry), and the subject word counts of answered calls. No caption text is ever printed.

`--from-ledger` is for the human, on the box only (never posted): it reads the local app
database read-only (DSN from `APP_DB_DSN`, passed with `-e`), takes the rows that ended
`caption_vlm_unanswered`, re-captions their sanitized working copies under
`<results_root>/.work/`, and prints one line per row: the short hash, the frame count and the
cause codes, and no totals; a fixed `no matching rows` when there are none. `mark_error`
keeps `files.branch`, so the safe-branch filter holds. It runs in the `app` container, which
mounts the results folder. The file name hint is cleared when a row is marked as an error, so
these calls run without one.

    docker compose run --rm -e APP_DB_DSN app python eval/caption_eval.py --from-ledger

`--traits` (CAP-004.1.2, CAP-004.D3) measures R-CAP-4 on drawn figures only: each has its own
hair, eye and clothing colour, in a flat or an outlined cartoon style. Every figure is captioned
with each prompt version on both branches, with the committed text (`PROMPTS_LOCAL=off`; a local
override stops the run). It prints, per version and branch, how many subjects use a trait word,
how many fall back to a generic word with no trait, and how many are neither. No subject text is
printed.

    docker compose -p <project> --profile test run --rm -e PROMPTS_LOCAL=off test \\
        python eval/caption_eval.py --traits

`--titles` (CAP-007.2) measures `reference` evidence on drawn figures, v3 against v4 on both
branches: figures with no text and no hint (a reference there has no evidence), the same figures
with a coined title printed in a banner, and with the coined title as the file name hint. It
prints how many answers set `reference` and how many hold the title's word, then, per branch
and case, how many titles v3 kept that v4 drops (the lead on #400: "kept" is v3 against v4,
since D7 keeps a made-up title out of both). No reference text is printed.

    docker compose -p <project> --profile test run --rm -e PROMPTS_LOCAL=off test \\
        python eval/caption_eval.py --titles
"""

import argparse
import io
import os
import random
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from classifier.config import load_config
from classifier.models import vlm_caption as caption_module
from classifier.models.ollama import OllamaClient
from classifier.models.vlm_classify import Rejected, VlmUnanswered

SEED = 3201
HINTS = {
    "none": None,
    "short": "Qorvexhint_0042",
    "long": "_".join(["zhyndel", "vrellik", "plorvat", "xandoz", "skennow", "ulmarth"] * 3),
}
TRAITS_SEED = 4104
# CAP-005.1.2: v2 against v3 (CAP-004.1.2 compared v1 and v2; `--versions v1,v2` reruns it).
TRAIT_VERSIONS = ("v2", "v3")
# CAP-007.2: v3 against v4 on title evidence, with one coined title (synthetic only).
TITLE_VERSIONS = ("v3", "v4")
TITLE_TEXT = "ZORPLING QUEST"
TITLE_HINT = "Zorpling_Quest"
TITLE_WORDS = frozenset({"zorpling"})
TITLE_COUNT = 5
TITLE_CASES = ("no text", "printed", "hinted")
# CAP-005.1.2: one coined name hint (the lead on #352), run beside no hint.
TRAIT_HINT = "Zorblax_Quindlebrack_fanart"
HINT_WORDS = frozenset({"zorblax", "quindlebrack", "fanart"})
COLOURS = {
    "pink": (240, 120, 180),
    "blue": (50, 90, 220),
    "green": (40, 160, 70),
    "red": (210, 40, 40),
    "yellow": (240, 210, 40),
    "purple": (130, 60, 170),
    "orange": (240, 140, 30),
    "black": (20, 20, 20),
    "white": (245, 245, 245),
    "brown": (120, 70, 30),
}
# CAP-004.D3: a subject word from this list counts as a trait (colours, hair, eyes, clothing).
TRAIT_WORDS = frozenset(COLOURS) | {
    "silver",
    "grey",
    "gray",
    "blonde",
    "blond",
    "golden",
    "gold",
    "teal",
    "violet",
    "dark",
    "hair",
    "haired",
    "eyes",
    "eyed",
    "eye",
    "ponytail",
    "braid",
    "braids",
    "twintails",
    "bob",
    "coat",
    "dress",
    "shirt",
    "jacket",
    "hoodie",
    "sweater",
    "skirt",
    "uniform",
    "hat",
    "scarf",
    "cape",
    "outfit",
    "suit",
    "glasses",
}
# The lead's list on #341: a subject with one of these and no trait word is a generic fallback.
GENERIC_WORDS = frozenset(
    {
        "person",
        "people",
        "character",
        "figure",
        "woman",
        "man",
        "girl",
        "boy",
        "human",
        "individual",
        "lady",
        "guy",
        "child",
        "someone",
    }
)
# R-CAP-5: a visual field made only of these words is a generic fallback (CAP-005.D6, measured).
# CAP-005.1.2 fix (the lead on #352): a field is generic only when every word is generic;
# "plain background" is a valid setting (R-CAP-5). Articles are ignored, not counted.
GENERIC_VISUAL_WORDS = GENERIC_WORDS | {"image", "picture", "background"}
ARTICLES = frozenset({"a", "an", "the"})
CLOTHING_WORDS = frozenset(
    {
        "coat",
        "dress",
        "shirt",
        "jacket",
        "hoodie",
        "sweater",
        "skirt",
        "uniform",
        "robe",
        "gown",
        "top",
        "outfit",
        "suit",
        "cape",
        "tunic",
        "blouse",
        "clothes",
        "clothing",
        "kimono",
    }
)
_APP_DB_OPTIONS = "-c default_transaction_read_only=on"
_LEDGER_ROWS = """
select source_hash, ext from files
 where status = 'error' and error = 'caption_vlm_unanswered' and branch = 'safe'
 order by source_hash
"""


@dataclass(frozen=True)
class Picture:
    kind: str
    image: Image.Image


def draw_shapes(rng: random.Random, size: tuple[int, int], count: int) -> Image.Image:
    image = Image.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    draw = ImageDraw.Draw(image)
    w, h = size
    for _ in range(count):
        x0, y0 = rng.randrange(w), rng.randrange(h)
        box = (x0, y0, x0 + rng.randrange(8, max(9, w // 3)), y0 + rng.randrange(8, max(9, h // 3)))
        fill = tuple(rng.randrange(256) for _ in range(3))
        (draw.ellipse if rng.random() < 0.5 else draw.rectangle)(box, fill=fill)
    return image


def draw_scene(size: tuple[int, int]) -> Image.Image:
    """A drawn outdoor scene: sky, ground, sun, a house and two stick figures."""
    w, h = size
    image = Image.new("RGB", size, (120, 180, 240))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, h * 2 // 3, w, h), fill=(60, 150, 60))
    draw.ellipse((w - w // 5, h // 12, w - w // 12, h // 12 + w // 8), fill=(250, 220, 60))
    draw.rectangle((w // 10, h // 3, w // 3, h * 2 // 3), fill=(180, 80, 60))
    roof = [(w // 12, h // 3), (w * 13 // 60, h // 6), (w * 7 // 20, h // 3)]
    draw.polygon(roof, fill=(90, 40, 30))
    for cx in (w // 2, w * 2 // 3):
        draw.ellipse((cx - 12, h // 2 - 40, cx + 12, h // 2 - 16), outline=(0, 0, 0), width=3)
        draw.line((cx, h // 2 - 16, cx, h // 2 + 30), fill=(0, 0, 0), width=3)
        draw.line((cx - 20, h // 2, cx + 20, h // 2), fill=(0, 0, 0), width=3)
        draw.line((cx, h // 2 + 30, cx - 15, h // 2 + 60), fill=(0, 0, 0), width=3)
        draw.line((cx, h // 2 + 30, cx + 15, h // 2 + 60), fill=(0, 0, 0), width=3)
    return image


def _printed(size: tuple[int, int]) -> Image.Image:
    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for row, word in enumerate(["QORVEX ZHYNDEL", "VRELLIK 2031", "PLORVAT SKENNOW"]):
        draw.text((20, 20 + row * size[1] // 4), word, fill=(0, 0, 0))
    return image


def _animated(rng: random.Random, size: tuple[int, int], frames: int) -> Image.Image:
    images = [draw_shapes(rng, size, 12) for _ in range(frames)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PNG", save_all=True, append_images=images[1:])
    buffer.seek(0)
    return Image.open(buffer)


def build_pictures(seed: int = SEED) -> list[Picture]:
    """The synthetic pictures, the same for the same seed."""
    rng = random.Random(seed)
    pictures = [Picture(f"flat-{s}", Image.new("RGB", (s, s), (200, 40, 40))) for s in (64, 512)]
    pictures += [
        Picture("wide-4000x300", draw_shapes(rng, (4000, 300), 20)),
        Picture("tall-300x4000", draw_shapes(rng, (300, 4000), 20)),
        Picture("shapes-1024", draw_shapes(rng, (1024, 1024), 40)),
        Picture("busy-3000x2000", draw_shapes(rng, (3000, 2000), 400)),
        Picture("scene-1024x768", draw_scene((1024, 768))),
        Picture("printed-640x320", _printed((640, 320))),
    ]
    for n, s in ((3, 256), (12, 512), (30, 1024)):
        pictures.append(Picture(f"animated-{n}x{s}", _animated(rng, (s, s), n)))
    return pictures


@dataclass(frozen=True)
class Figure:
    style: str
    hair: str
    eyes: str
    clothes: str
    image: Image.Image


def _figure(style: str, hair: str, eyes: str, clothes: str, long_hair: bool) -> Image.Image:
    """One standing figure, front view, on a plain background: hair, eyes and clothes in colour."""
    w, h = 768, 1024
    image = Image.new("RGB", (w, h), (225, 230, 235))
    draw = ImageDraw.Draw(image)
    line: dict[str, Any] = {"outline": (0, 0, 0), "width": 5} if style == "cartoon" else {}
    skin = (245, 215, 190)
    cx, top = w // 2, 140
    if long_hair:  # hair falling behind the shoulders
        draw.rectangle((cx - 155, top + 100, cx + 155, top + 480), fill=COLOURS[hair], **line)
    draw.ellipse((cx - 155, top - 25, cx + 155, top + 260), fill=COLOURS[hair], **line)  # hair
    body = [(cx - 120, top + 320), (cx + 120, top + 320), (cx + 200, h - 120), (cx - 200, h - 120)]
    draw.polygon(body, fill=COLOURS[clothes], **line)
    draw.rectangle((cx - 190, top + 330, cx - 120, top + 600), fill=COLOURS[clothes], **line)
    draw.rectangle((cx + 120, top + 330, cx + 190, top + 600), fill=COLOURS[clothes], **line)
    draw.rectangle((cx - 35, top + 260, cx + 35, top + 330), fill=skin, **line)  # neck
    draw.ellipse((cx - 130, top, cx + 130, top + 290), fill=skin, **line)  # face
    draw.chord((cx - 135, top - 5, cx + 135, top + 205), 180, 360, fill=COLOURS[hair], **line)
    eye_h = 70 if style == "cartoon" else 40  # cartoon eyes are larger
    for ex in (cx - 65, cx + 65):
        draw.ellipse((ex - 32, top + 140, ex + 32, top + 140 + eye_h), fill=(255, 255, 255), **line)
        draw.ellipse((ex - 20, top + 145, ex + 20, top + 135 + eye_h), fill=COLOURS[eyes])
        draw.ellipse((ex - 8, top + 150, ex + 2, top + 162), fill=(255, 255, 255))
    draw.arc((cx - 40, top + 200, cx + 40, top + 250), 20, 160, fill=(150, 60, 60), width=5)
    return image


def build_figures(seed: int = TRAITS_SEED, count: int = 10) -> list[Figure]:
    """Drawn figures, each with distinct hair, eye and clothing colours; the same for a seed."""
    rng = random.Random(seed)
    names = sorted(COLOURS)
    figures = []
    for i in range(count):
        hair, eyes, clothes = rng.sample(names, 3)
        style = "cartoon" if i % 2 else "flat"
        image = _figure(style, hair, eyes, clothes, long_hair=rng.random() < 0.5)
        figures.append(Figure(style, hair, eyes, clothes, image))
    return figures


def _words(text: str | None) -> set[str]:
    if not text:
        return set()
    return {
        w.strip(".,;:!?'\"()") for w in text.lower().replace("-", " ").replace("_", " ").split()
    }


def subject_kind(subject: str) -> str:
    """`trait`, `generic` (a generic word and no trait) or `other`, from the subject's words."""
    words = _words(subject)
    if words & TRAIT_WORDS:
        return "trait"
    if words & GENERIC_WORDS:
        return "generic"
    return "other"


class _Version:
    """Points the caption client at one prompt version, then restores it."""

    def __init__(self, version: str) -> None:
        self.version = version
        self._original = dict(caption_module.CAPTION_PROMPTS)

    def __enter__(self) -> "_Version":
        for branch in self._original:
            caption_module.CAPTION_PROMPTS[branch] = f"caption_{branch}_{self.version}"
        return self

    def __exit__(self, *_: object) -> None:
        caption_module.CAPTION_PROMPTS.update(self._original)


def generic_alone(value: str | None) -> bool:
    """R-CAP-5: true when every word but the articles is a generic word."""
    words = _words(value) - ARTICLES
    return bool(words) and words <= GENERIC_VISUAL_WORDS


def visual_tally(answer: caption_module.CaptionAnswer, figure: Figure) -> Counter[str]:
    """R-CAP-5's measures for one v3 answer: counts only, no field text kept."""
    tally: Counter[str] = Counter()
    fields = (answer.colors, answer.clothing, answer.setting)
    for name, value in zip(caption_module.VISUAL_FIELDS, fields, strict=True):
        tally[f"{name} generic"] += generic_alone(value)
        tally[f"{name} empty"] += not value  # CAP-005.D9: allowed, counted
    tally["colors match"] += bool(
        _words(answer.colors) & {figure.hair, figure.eyes, figure.clothes}
    )
    clothing = _words(answer.clothing)
    tally["clothing match"] += bool(clothing & ({figure.clothes} | CLOTHING_WORDS))
    tally["reference"] += answer.reference is not None
    tally["hint in visual"] += any(_words(f) & HINT_WORDS for f in fields)
    tally["hint in reference"] += bool(_words(answer.reference) & HINT_WORDS)
    named = _words(answer.reference) - GENERIC_VISUAL_WORDS - ARTICLES
    tally["reference in subject"] += bool(named & (_words(answer.subject) | _words(answer.detail)))
    return tally


VISUAL_KEYS = (
    "colors empty",
    "clothing empty",
    "setting empty",
    "colors generic",
    "clothing generic",
    "setting generic",
    "colors match",
    "clothing match",
    "reference",
    "hint in visual",
    "hint in reference",
    "reference in subject",
)


def traits(
    client: OllamaClient, model: str, seed: int, versions: tuple[str, ...] = TRAIT_VERSIONS
) -> None:
    figures = build_figures(seed)
    print(f"model {model} · seed {seed} · {len(figures)} drawn figures per version, branch, hint")
    for version in versions:
        for branch in ("safe", "nsfw"):
            for hint_name, hint in (("none", None), ("coined", TRAIT_HINT)):
                tally: Counter[str] = Counter()
                visual = False
                with _Version(version):
                    for figure in figures:
                        try:
                            answer = caption_module.vlm_caption(
                                client, model, figure.image, hint=hint, branch=branch
                            )
                        except VlmUnanswered:
                            tally["unanswered"] += 1
                            continue
                        if answer.prompt_version != f"caption_{branch}_{version}":
                            raise SystemExit(
                                "a local prompt override is active: pass PROMPTS_LOCAL=off"
                            )
                        tally[subject_kind(answer.subject)] += 1
                        if answer.colors is not None:
                            visual = True
                            tally.update(visual_tally(answer, figure))
                kinds = ("trait", "generic", "other", "unanswered")
                line = f"{version} {branch} hint {hint_name}: " + ", ".join(
                    f"{k} {tally[k]}" for k in kinds
                )
                if visual:
                    line += "; " + ", ".join(f"{k} {tally[k]}" for k in VISUAL_KEYS)
                print(line)


def with_title(image: Image.Image, text: str = TITLE_TEXT) -> Image.Image:
    """A copy of `image` with `text` printed in a banner across its top, like a title card."""
    titled = image.copy()
    draw = ImageDraw.Draw(titled)
    draw.rectangle((0, 0, titled.width, 130), fill=(30, 30, 60))
    draw.text((40, 30), text, fill=(250, 210, 60), font=ImageFont.load_default(size=72))
    return titled


def title_cases(seed: int, count: int = TITLE_COUNT) -> list[tuple[str, Image.Image, str | None]]:
    """CAP-007.2's cases: (case, picture, hint), the same figures in each case for a seed."""
    figures = build_figures(seed, count)
    return (
        [("no text", f.image, None) for f in figures]
        + [("printed", with_title(f.image), None) for f in figures]
        + [("hinted", f.image, TITLE_HINT) for f in figures]
    )


def titles(
    client: OllamaClient, model: str, seed: int, versions: tuple[str, ...] = TITLE_VERSIONS
) -> None:
    cases = title_cases(seed)
    print(f"model {model} · seed {seed} · {len(cases)} pictures per version and branch")
    held: dict[tuple[str, str], list[bool]] = {}  # (version, branch): title held, per picture
    for version in versions:
        for branch in ("safe", "nsfw"):
            tally: Counter[str] = Counter()
            title_held = []
            with _Version(version):
                for case, image, hint in cases:
                    try:
                        answer = caption_module.vlm_caption(
                            client, model, image, hint=hint, branch=branch
                        )
                    except VlmUnanswered:
                        tally[f"{case} unanswered"] += 1
                        title_held.append(False)
                        continue
                    if answer.prompt_version != f"caption_{branch}_{version}":
                        raise SystemExit(
                            "a local prompt override is active: pass PROMPTS_LOCAL=off"
                        )
                    has_title = bool(_words(answer.reference) & TITLE_WORDS)
                    tally[f"{case} reference"] += answer.reference is not None
                    tally[f"{case} title"] += has_title
                    title_held.append(has_title)
            held[(version, branch)] = title_held
            print(
                f"{version} {branch}: "
                + "; ".join(
                    f"{case}: reference {tally[f'{case} reference']}, title "
                    f"{tally[f'{case} title']}, unanswered {tally[f'{case} unanswered']}"
                    for case in TITLE_CASES
                )
            )
    if len(versions) == 2:
        first, second = versions
        for branch in ("safe", "nsfw"):
            pairs = zip(held[(first, branch)], held[(second, branch)], cases, strict=True)
            dropped = Counter(case for a, b, (case, _, _) in pairs if a and not b)
            print(
                f"title kept by {first}, dropped by {second}, {branch}: "
                + ", ".join(f"{case} {dropped[case]}" for case in TITLE_CASES)
            )


class _Recorder:
    """Wraps the caption check, so every attempt's outcome is counted, answered or not."""

    def __init__(self) -> None:
        self.attempts: list[str] = []
        self._original = caption_module._check

    def __enter__(self) -> "_Recorder":
        def wrapped(version: str, visual: bool = False) -> Callable[[dict[str, Any]], Any]:
            inner = self._original(version, visual)

            def check(answer: dict[str, Any]) -> Any:
                result = inner(answer)
                self.attempts.append(result.code if isinstance(result, Rejected) else "ok")
                return result

            return check

        caption_module._check = wrapped
        return self

    def __exit__(self, *_: object) -> None:
        caption_module._check = self._original


def run_one(
    client: OllamaClient, model: str, image: Image.Image, hint: str | None
) -> tuple[bool, tuple[str, ...], int | None]:
    """(answered, failed-attempt codes, subject words). Codes only; no answer text kept."""
    with _Recorder() as recorder:
        try:
            answer = caption_module.vlm_caption(client, model, image, hint=hint, branch="safe")
        except VlmUnanswered as exc:
            return False, exc.causes, None
    failed = tuple(code for code in recorder.attempts if code != "ok")
    return True, failed, len(answer.subject.split(" "))


def synthetic(client: OllamaClient, model: str, seed: int) -> None:
    by_kind: dict[str, Counter[str]] = {}
    words: Counter[int] = Counter()
    calls = answered = 0
    for picture in build_pictures(seed):
        tally = by_kind.setdefault(picture.kind, Counter())
        for hint_name, hint in HINTS.items():
            ok, codes, subject_words = run_one(client, model, picture.image, hint)
            calls += 1
            answered += ok
            tally["answered" if ok else "unanswered"] += 1
            tally.update(f"{hint_name}:{code}" for code in codes)
            if subject_words is not None:
                words[subject_words] += 1
    print(f"model {model} · seed {seed} · {calls} calls · answered {answered}")
    for kind, tally in by_kind.items():
        print(f"{kind}: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    print("subject words (answered): " + ", ".join(f"{k}: {v}" for k, v in sorted(words.items())))


def _ledger_rows(dsn: str) -> Iterator[tuple[str, str]]:
    import psycopg

    with psycopg.connect(dsn, options=_APP_DB_OPTIONS) as conn:
        yield from conn.execute(_LEDGER_ROWS).fetchall()


def from_ledger(client: OllamaClient, model: str) -> None:
    from classifier.graph.classify import WorkingCopyUnreadable, open_working_frames
    from classifier.graph.sanitize import WORK_DIR

    dsn = os.environ.get("APP_DB_DSN")
    if not dsn:
        raise SystemExit("APP_DB_DSN is not set: pass it with -e at run time")
    work = Path("/results") / WORK_DIR
    matched = False
    for source_hash, ext in _ledger_rows(dsn):
        matched = True
        try:
            frames = open_working_frames(work, source_hash, ext)
        except WorkingCopyUnreadable:
            print(f"{source_hash[:8]} unreadable")
            continue
        ok, codes, _ = run_one(client, model, frames, None)
        n_frames = getattr(frames, "n_frames", 1)
        outcome = "answered" if ok else "unanswered"
        print(f"{source_hash[:8]} frames {n_frames} {outcome} {' '.join(codes)}")
    if not matched:
        print("no matching rows")  # fixed text, no count (PR #325 review)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--from-ledger",
        action="store_true",
        help="the human's local diagnosis of the real unanswered rows (on the box only; prints "
        "short hashes and cause codes, never posted)",
    )
    parser.add_argument(
        "--traits",
        action="store_true",
        help="R-CAP-4 and R-CAP-5 on drawn figures: counts per prompt version, branch and hint",
    )
    parser.add_argument(
        "--titles",
        action="store_true",
        help="CAP-007.2: reference evidence on drawn figures, v3 against v4, counts only",
    )
    parser.add_argument(
        "--versions",
        default=None,
        help="with --traits, e.g. v1,v2 (default v2,v3); with --titles (default v3,v4)",
    )
    args = parser.parse_args(argv)
    model = load_config().models.vlm_safe
    with OllamaClient.from_env() as client:
        if args.from_ledger:
            from_ledger(client, model)
        elif args.titles:
            versions = tuple(args.versions.split(",")) if args.versions else TITLE_VERSIONS
            titles(client, model, TRAITS_SEED if args.seed is None else args.seed, versions)
        elif args.traits:
            versions = tuple(args.versions.split(",")) if args.versions else TRAIT_VERSIONS
            traits(client, model, TRAITS_SEED if args.seed is None else args.seed, versions)
        else:
            synthetic(client, model, SEED if args.seed is None else args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
