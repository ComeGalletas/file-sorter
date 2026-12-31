"""SAN-010.1.3: the privacy check against the real model, synthetic images only.

Structure only: every picture is a flat or animated colour field from the shared scenario
(`tests/unit/models/vlm_scenario.py`), generated in code. With `--record-ollama` (and
`PROMPTS_LOCAL=off`, so the committed prompt is what is keyed), the scenario's requests are
written under `tests/recordings/models/`, which the unit tier replays
(`tests/unit/models/test_privacy.py`).

The residency check (R-MOD-1, R-PIPE-1) runs one NSFW-level call and then a privacy batch on
`models.vlm_safe`, and asserts that Ollama then holds exactly that one model: the privacy prompt
pins the same `num_ctx`, so the stage swap reloads nothing. It is not recorded.

Prerequisites, named on failure (never skipped): the compose `ollama` service of this project
is running and `models.vlm_safe` is pulled (`make models`).
"""

from collections.abc import Callable

import httpx
import pytest

from classifier.config import load_config
from classifier.models.ollama import OllamaClient, OllamaError
from classifier.models.privacy import (
    PRIVACY_PROMPT,
    PrivacyAnswer,
    RealFace,
    check_privacy,
    check_privacy_batch,
)
from classifier.models.vlm_classify import VlmUnanswered, rate_nsfw
from tests.unit.models.vlm_scenario import SCENARIO_LABELS, open_scenario_image

PREREQS = (
    "start the compose `ollama` service for this project "
    "(docker compose -p <project> up -d ollama) and pull models.vlm_safe (make models)"
)


def assert_answered(answer: PrivacyAnswer) -> None:
    # A fail-safe answer here means the call failed: name the prerequisites.
    assert not answer.failed_safe, f"the privacy call failed ({answer.causes}); {PREREQS}"
    assert isinstance(answer.real_face, RealFace) and isinstance(answer.personal_data, bool)
    assert answer.prompt_version == PRIVACY_PROMPT


@pytest.mark.parametrize("label", SCENARIO_LABELS)
def test_record_the_privacy_scenario(
    label: str, ollama_transport: Callable[[str], httpx.BaseTransport]
) -> None:
    with OllamaClient.from_env(transport=ollama_transport("models")) as client:
        answer = check_privacy(client, load_config().models.vlm_safe, open_scenario_image(label))
    assert_answered(answer)
    assert answer.real_face is RealFace.NONE  # a flat colour field shows no face


def test_the_privacy_batch_keeps_one_resident_model() -> None:
    model = load_config().models.vlm_safe
    images = [open_scenario_image(label) for label in SCENARIO_LABELS]
    with OllamaClient.from_env() as client:
        try:
            rate_nsfw(client, model, images[0])  # the stage before: the NSFW-level call
        except (OllamaError, VlmUnanswered) as exc:
            pytest.fail(f"{type(exc).__name__}; prerequisites: {PREREQS}")
        answers = check_privacy_batch(client, model, images)
        loaded = client.loaded_models()
    for answer in answers:
        assert_answered(answer)
    assert loaded is not None, f"/api/ps did not answer; {PREREQS}"
    assert [m.name for m in loaded] == [model]  # R-MOD-1: one resident model, no second load
