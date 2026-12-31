"""SAN-010.1: the privacy-check prompt and client (R-SAN-10, R-NAME-11, R-CAP-3, R-MOD-1, P-2).

No model is called and no fixture is read: the client gets a scripted `httpx.MockTransport`,
images are generated in code, and every planted string is a synthetic coinage.
"""

import base64
import dataclasses
import io
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from PIL import Image

from classifier.config import load_config
from classifier.models import privacy as privacy_module
from classifier.models.ollama import OllamaClient, OllamaUnavailable
from classifier.models.privacy import (
    IMAGE_UNREADABLE,
    PRIVACY_PROMPT,
    PrivacyAnswer,
    RealFace,
    check_privacy,
    check_privacy_batch,
)
from classifier.models.prompts import Prompt, load_prompt
from tests.unit.models.vlm_scenario import SCENARIO_LABELS, open_scenario_image

HOST = "http://ollama"
MODEL = "synthetic-vlm:1b"
PROMPTS = Path(__file__).resolve().parents[3] / "prompts"
VERSIONS = ("privacy_v1", "privacy_v2")  # CAP-006.1: v1 stays (R-CAP-3)
OBSERVATION = "Qorvexian zhyndel plorvat observation"  # planted: must never come back

Reply = dict | httpx.Response | type[httpx.RequestError]


def reply(**fields: object) -> dict:
    base = {"observation": OBSERVATION, "real_face": "none", "personal_data": False}
    return base | fields


def scripted(*replies: Reply) -> tuple[OllamaClient, list[dict]]:
    """A client answering with `replies` in order, and the request bodies it was sent."""
    seen: list[dict] = []
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        answer = queue.pop(0)
        if isinstance(answer, type):
            raise answer("synthetic failure", request=request)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json={"response": json.dumps(answer)})

    return OllamaClient(HOST, transport=httpx.MockTransport(handler)), seen


def picture(color: tuple[int, int, int] = (200, 40, 40)) -> Image.Image:
    return Image.new("RGB", (64, 48), color)


def animated(colors: list[tuple[int, int, int]]) -> Image.Image:
    frames = [Image.new("RGB", (32, 32), c) for c in colors]
    buffer = io.BytesIO()
    frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:])
    buffer.seek(0)
    return Image.open(buffer)


def sent_colors(body: dict) -> list[tuple[int, ...]]:
    colors = []
    for encoded in body["images"]:
        image = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")
        colors.append(image.getpixel((image.width // 2, image.height // 2)))
    return colors


def near(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return all(abs(x - y) <= 8 for x, y in zip(a, b, strict=True))


# --- the prompt ----------------------------------------------------------------------------


def test_the_prompt_front_matter() -> None:
    prompt = load_prompt(PRIVACY_PROMPT)
    assert prompt.version == "privacy_v2"
    assert prompt.temperature == 0  # R-SAN-10
    assert prompt.num_ctx == 4096 and prompt.options["num_ctx"] == 4096  # R-MOD-1
    assert prompt.retry_options["temperature"] > 0
    assert prompt.max_side == 1024 and prompt.jpeg_quality == 90
    assert prompt.raw is False


def test_the_user_lines_take_no_slot_so_no_name_can_reach_the_call() -> None:
    prompt = load_prompt(PRIVACY_PROMPT)  # P-2: the image only
    assert prompt.slots == frozenset()
    assert "{" not in (prompt.user or "") and "{" not in (prompt.user_alt or "")


def test_the_prompt_pins_the_same_num_ctx_as_every_prompt_file() -> None:
    # R-MOD-1, CLS-004.D9: a different num_ctx reloads the one resident model between stages.
    mine = load_prompt(PRIVACY_PROMPT).num_ctx
    others = {}
    for path in sorted(PROMPTS.glob("*.md")):
        num_ctx = load_prompt(path.stem).num_ctx
        if num_ctx is not None:
            others[path.name] = num_ctx
    assert {"classify_v1.md", "nsfw_level_v1.md", "privacy_v2.md"} <= set(others)
    differs = sorted(name for name, value in others.items() if value != mine)
    assert not differs, f"num_ctx differs from privacy_v2's {mine} in: {differs}"


def test_the_prompt_keeps_the_nsfw_calls_keep_alive() -> None:
    assert load_prompt(PRIVACY_PROMPT).keep_alive == load_prompt("nsfw_level_v1").keep_alive


def test_the_schema_asks_observation_first_then_the_two_fields() -> None:
    schema = load_prompt(PRIVACY_PROMPT).output_schema
    assert schema["required"] == ["observation", "real_face", "personal_data"]
    assert list(schema["properties"]) == ["observation", "real_face", "personal_data"]
    assert schema["properties"]["real_face"]["enum"] == ["none", "real", "identifiable"]
    assert schema["properties"]["personal_data"] == {"type": "boolean"}


@pytest.mark.parametrize(
    "rule",
    [
        "plainly drawn, painted, stylized or sculpted",  # the only way to `none`
        "including renders and ai-generated images",  # photorealistic counts as real
        "a cosplay photo shows a real face",
        "masked or covered is real, never none",
        "when unsure, answer identifiable",
        "too small, blurred, turned away, masked or covered",  # `real`
        "clear enough to recognize the person",  # `identifiable`
    ],
)
@pytest.mark.parametrize("version", VERSIONS)
def test_the_prompt_states_each_real_face_boundary(rule: str, version: str) -> None:
    assert rule in load_prompt(version).render().lower()  # CAP-006.1: v2 keeps every rule


@pytest.mark.parametrize(
    "item",
    [
        "a readable name, handle, address, phone number, email",
        "an id, card or other document",
        "a licence plate",
        "a real person's face",
        "when unsure, true",
    ],
)
@pytest.mark.parametrize("version", VERSIONS)
def test_the_prompt_states_the_personal_data_flag(item: str, version: str) -> None:
    assert item in load_prompt(version).render().lower()  # R-NAME-11; CAP-006.1: v2 keeps them


# --- CAP-006.1: privacy_v2 -----------------------------------------------------------------


def test_v2_keeps_v1s_schema_sampling_and_user_lines() -> None:
    # Wording only (CAP-006.1): the front matter differs in the version alone.
    v1, v2 = load_prompt("privacy_v1"), load_prompt("privacy_v2")
    assert v2.version == "privacy_v2"
    assert v2.output_schema == v1.output_schema
    assert (v2.options, v2.retry_options, v2.keep_alive) == (
        v1.options,
        v1.retry_options,
        v1.keep_alive,
    )
    assert (v2.max_side, v2.jpeg_quality, v2.raw) == (v1.max_side, v1.jpeg_quality, v1.raw)
    assert (v2.user, v2.user_alt, v2.slots) == (v1.user, v1.user_alt, frozenset())


@pytest.mark.parametrize(
    "rule",
    [
        "menus, hud",  # a game's interface ...
        "chat window or inventory screen is not a photograph and not a document",
        "stylized or clearly rendered game character",  # ... and its characters are drawn
        "a game image alone sets neither real_face nor personal_data",
        "rendered to look like a photograph counts as real",  # photorealistic still real
        "a real account, profile, messaging or chat screen counts, even when it is about a game",
    ],
)
def test_v2_tells_game_images_from_photos_and_documents(rule: str) -> None:
    assert rule in load_prompt("privacy_v2").render().lower()


def test_v2_has_a_local_example_file() -> None:
    assert (PROMPTS / "local" / "privacy_v2.example.md").is_file()


# --- the client ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("face", "personal"),
    [("none", False), ("real", True), ("identifiable", True), ("none", True)],
)
def test_an_answer_is_parsed(face: str, personal: bool) -> None:
    client, _ = scripted(reply(real_face=face, personal_data=personal))
    answer = check_privacy(client, MODEL, picture())
    assert answer == PrivacyAnswer(RealFace(face), personal, "privacy_v2")
    assert not answer.failed_safe


def test_only_the_image_and_the_fixed_lines_are_sent() -> None:
    prompt = load_prompt(PRIVACY_PROMPT)
    client, seen = scripted(reply())
    check_privacy(client, MODEL, picture())
    (body,) = seen
    assert body["model"] == MODEL
    assert body["prompt"] == "Check this image."
    assert body["system"] == prompt.render()
    assert body["format"] == prompt.output_schema
    assert body["options"] == prompt.options and body["options"]["num_ctx"] == 4096
    assert body["keep_alive"] == "5m"
    assert len(body["images"]) == 1


def test_there_is_no_parameter_for_a_name_hint_or_caption() -> None:
    import inspect

    params = set(inspect.signature(check_privacy).parameters)
    assert params == {"client", "model", "image", "prompt"}  # P-2: the image only


def test_an_animated_image_sends_first_middle_and_last() -> None:
    colors = [(250, 0, 0), (0, 250, 0), (0, 0, 250), (250, 250, 0), (0, 250, 250)]
    client, seen = scripted(reply())
    check_privacy(client, MODEL, animated(colors))
    (body,) = seen
    sent = sent_colors(body)
    assert all(near(s, c) for s, c in zip(sent, [colors[0], colors[2], colors[4]], strict=True))
    assert body["prompt"] == load_prompt(PRIVACY_PROMPT).render_user(alt=True)


def test_a_bad_first_answer_is_retried_once_warmer() -> None:
    client, seen = scripted(reply(real_face="maybe"), reply(real_face="real", personal_data=True))
    answer = check_privacy(client, MODEL, picture())
    assert (answer.real_face, answer.personal_data, answer.causes) == (RealFace.REAL, True, ())
    assert seen[1]["options"]["temperature"] > seen[0]["options"]["temperature"] == 0


FAILURES = [
    ((reply(real_face="maybe"), reply(real_face="cartoon")), ("real_face", "real_face")),
    ((reply(personal_data="no"), reply(personal_data=None)), ("personal_data", "personal_data")),
    ((reply(real_face=None), {"personal_data": False}), ("real_face", "real_face")),
    (
        (
            httpx.Response(200, json={"response": "{", "done_reason": "length"}),
            httpx.Response(200, json={"response": "not json"}),
        ),
        ("cut_off", "bad_answer"),
    ),
    (
        (httpx.Response(500, text=OBSERVATION), reply(personal_data=1)),
        ("ollama_error", "personal_data"),
    ),
]


@pytest.mark.parametrize(("replies", "causes"), FAILURES)
def test_two_failures_give_the_fail_safe_and_never_raise(
    replies: tuple[Reply, Reply], causes: tuple[str, str]
) -> None:
    client, seen = scripted(*replies)
    answer = check_privacy(client, MODEL, picture())
    # R-SAN-10: identifiable; R-NAME-11: personal data true; the codes say why.
    assert (answer.real_face, answer.personal_data) == (RealFace.IDENTIFIABLE, True)
    assert answer.causes == causes and answer.failed_safe
    assert answer.prompt_version == "privacy_v2"
    assert len(seen) == 2


def test_an_unreadable_image_gives_the_fail_safe_without_a_call() -> None:
    client, seen = scripted()
    truncated = io.BytesIO()
    Image.new("RGB", (64, 64), (1, 2, 3)).save(truncated, format="PNG")
    broken = Image.open(io.BytesIO(truncated.getvalue()[:60]))
    answer = check_privacy(client, MODEL, broken)
    assert (answer.real_face, answer.personal_data) == (RealFace.IDENTIFIABLE, True)
    assert answer.causes == (IMAGE_UNREADABLE,)
    assert seen == []


def test_ollama_unavailable_propagates_without_a_retry() -> None:
    client, seen = scripted(httpx.ConnectError)  # SAN-010.D5: not an answer about the file
    with pytest.raises(OllamaUnavailable):
        check_privacy(client, MODEL, picture())
    assert len(seen) == 1


def test_the_observation_is_discarded() -> None:
    # SAN-010.1 (the lead on #349): asked first, never returned, stored, logged or in a repr.
    client, _ = scripted(reply())
    answer = check_privacy(client, MODEL, picture())
    assert [f.name for f in dataclasses.fields(answer)] == [
        "real_face",
        "personal_data",
        "prompt_version",
        "causes",
    ]
    shown = repr(answer) + str(answer) + repr(dataclasses.asdict(answer))
    assert "Qorvexian" not in shown and "zhyndel" not in shown and "observation" not in shown


def test_the_module_never_logs(caplog: pytest.LogCaptureFixture) -> None:
    client, _ = scripted(reply(real_face="maybe"), reply(real_face="maybe"))
    with caplog.at_level("DEBUG"):
        check_privacy(client, MODEL, picture())
    assert not [r for r in caplog.records if r.name.startswith("classifier.models.privacy")]
    assert all(OBSERVATION not in r.getMessage() for r in caplog.records)


def test_a_local_replacement_joins_the_version(monkeypatch: pytest.MonkeyPatch) -> None:
    def replaced(name: str) -> Prompt:
        update = {"replacement": "Qorvex placeholder.", "replacement_hash": "0123abcd"}
        return load_prompt(name).model_copy(update=update)

    monkeypatch.setattr(privacy_module, "load_effective_prompt", replaced)
    client, seen = scripted(reply(), reply(real_face="maybe"), reply(real_face="maybe"))
    assert check_privacy(client, MODEL, picture()).prompt_version == "privacy_v2+0123abcd"
    assert seen[0]["system"] == "Qorvex placeholder."
    failed = check_privacy(client, MODEL, picture())  # R-CAP-3: the fail-safe keeps the version
    assert failed.failed_safe and failed.prompt_version == "privacy_v2+0123abcd"


# --- the per-stage batch (R-PIPE-1, R-MOD-1) -----------------------------------------------


def test_the_batch_runs_in_order_on_one_model_and_one_prompt_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loads: list[str] = []
    real = privacy_module.load_effective_prompt

    def counted(name: str) -> Prompt:
        loads.append(name)
        return real(name)

    monkeypatch.setattr(privacy_module, "load_effective_prompt", counted)
    client, seen = scripted(
        reply(real_face="none"),
        reply(real_face="maybe"),
        reply(real_face="maybe"),  # the second image fails safe; the batch goes on
        reply(real_face="real", personal_data=True),
    )
    pictures = [picture((250, 0, 0)), picture((0, 250, 0)), picture((0, 0, 250))]
    answers = check_privacy_batch(client, MODEL, pictures)
    assert [a.real_face for a in answers] == [RealFace.NONE, RealFace.IDENTIFIABLE, RealFace.REAL]
    assert [a.failed_safe for a in answers] == [False, True, False]
    assert loads == [PRIVACY_PROMPT]
    assert {body["model"] for body in seen} == {MODEL}
    assert {body["options"]["num_ctx"] for body in seen} == {4096}
    assert near(sent_colors(seen[0])[0], (250, 0, 0)) and near(sent_colors(seen[3])[0], (0, 0, 250))


def test_the_batch_stops_only_when_ollama_is_down() -> None:
    client, _ = scripted(reply(), httpx.ConnectError)
    with pytest.raises(OllamaUnavailable):
        check_privacy_batch(client, MODEL, [picture(), picture()])


# --- the recorded scenario (SAN-010.1.3) ---------------------------------------------------


@pytest.mark.parametrize("label", SCENARIO_LABELS)
def test_the_recorded_privacy_scenario_replays(
    label: str, ollama_transport: Callable[[str], httpx.BaseTransport]
) -> None:
    # Recorded by tests/gpu/models/test_privacy.py with the committed prompt. Replay is exact,
    # so a changed prompt or frame misses its recording and fails here.
    model = load_config().models.vlm_safe
    with OllamaClient(HOST, transport=ollama_transport("models")) as client:
        answer = check_privacy(client, model, open_scenario_image(label))
    assert not answer.failed_safe
    assert answer.real_face is RealFace.NONE and answer.prompt_version == "privacy_v2"


@pytest.mark.parametrize("label", SCENARIO_LABELS)
def test_v1_regression_replay_of_the_recorded_privacy_scenario(
    label: str, ollama_transport: Callable[[str], httpx.BaseTransport]
) -> None:
    # A v1 regression replay, not a behaviour the classify node uses: it checks with v2.
    # CAP-006.1 keeps privacy_v1 loadable and traceable (R-CAP-3); this replays its committed
    # recordings (SAN-010.1.3) so the v1 text stays pinned and none is orphaned.
    model = load_config().models.vlm_safe
    prompt = load_prompt("privacy_v1")
    with OllamaClient(HOST, transport=ollama_transport("models")) as client:
        answer = check_privacy(client, model, open_scenario_image(label), prompt=prompt)
    assert not answer.failed_safe
    assert answer.real_face is RealFace.NONE and answer.prompt_version == "privacy_v1"
