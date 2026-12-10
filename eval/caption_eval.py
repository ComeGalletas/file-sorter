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

from PIL import Image, ImageDraw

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


def _shapes(rng: random.Random, size: tuple[int, int], count: int) -> Image.Image:
    image = Image.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    draw = ImageDraw.Draw(image)
    w, h = size
    for _ in range(count):
        x0, y0 = rng.randrange(w), rng.randrange(h)
        box = (x0, y0, x0 + rng.randrange(8, max(9, w // 3)), y0 + rng.randrange(8, max(9, h // 3)))
        fill = tuple(rng.randrange(256) for _ in range(3))
        (draw.ellipse if rng.random() < 0.5 else draw.rectangle)(box, fill=fill)
    return image


def _scene(size: tuple[int, int]) -> Image.Image:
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
    images = [_shapes(rng, size, 12) for _ in range(frames)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PNG", save_all=True, append_images=images[1:])
    buffer.seek(0)
    return Image.open(buffer)


def build_pictures(seed: int = SEED) -> list[Picture]:
    """The synthetic pictures, the same for the same seed."""
    rng = random.Random(seed)
    pictures = [Picture(f"flat-{s}", Image.new("RGB", (s, s), (200, 40, 40))) for s in (64, 512)]
    pictures += [
        Picture("wide-4000x300", _shapes(rng, (4000, 300), 20)),
        Picture("tall-300x4000", _shapes(rng, (300, 4000), 20)),
        Picture("shapes-1024", _shapes(rng, (1024, 1024), 40)),
        Picture("busy-3000x2000", _shapes(rng, (3000, 2000), 400)),
        Picture("scene-1024x768", _scene((1024, 768))),
        Picture("printed-640x320", _printed((640, 320))),
    ]
    for n, s in ((3, 256), (12, 512), (30, 1024)):
        pictures.append(Picture(f"animated-{n}x{s}", _animated(rng, (s, s), n)))
    return pictures


class _Recorder:
    """Wraps the caption check, so every attempt's outcome is counted, answered or not."""

    def __init__(self) -> None:
        self.attempts: list[str] = []
        self._original = caption_module._check

    def __enter__(self) -> "_Recorder":
        def wrapped(version: str) -> Callable[[dict[str, Any]], Any]:
            inner = self._original(version)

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
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--from-ledger",
        action="store_true",
        help="the human's local diagnosis of the real unanswered rows (on the box only; prints "
        "short hashes and cause codes, never posted)",
    )
    args = parser.parse_args(argv)
    model = load_config().models.vlm_safe
    with OllamaClient.from_env() as client:
        if args.from_ledger:
            from_ledger(client, model)
        else:
            synthetic(client, model, args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
