import math

import pytest

from local_agent.model_config import (
    DEFAULT_API_KEY,
    DEFAULT_BASE_URL,
    DEFAULT_TIMEOUT,
    ModelConfigurationError,
    ModelSettings,
)


def test_model_settings_defaults_and_shared_model_id():
    settings = ModelSettings.from_env({"LOCAL_AGENT_MODEL_ID": "local-model"})

    assert settings.base_url == DEFAULT_BASE_URL
    assert settings.api_key == DEFAULT_API_KEY
    assert settings.timeout == DEFAULT_TIMEOUT
    assert settings.models == {
        "planner": "local-model",
        "reviewer": "local-model",
    }


def test_role_specific_model_ids_override_shared_model():
    settings = ModelSettings.from_env({
        "LOCAL_AGENT_MODEL_ID": "shared",
        "LOCAL_AGENT_MODEL_PLANNER": "planner-model",
        "LOCAL_AGENT_MODEL_REVIEWER": "reviewer-model",
    })

    assert settings.models == {
        "planner": "planner-model",
        "reviewer": "reviewer-model",
    }


def test_empty_role_override_falls_back_to_shared_model():
    settings = ModelSettings.from_env({
        "LOCAL_AGENT_MODEL_ID": "shared",
        "LOCAL_AGENT_MODEL_PLANNER": " ",
    })

    assert settings.models["planner"] == "shared"


@pytest.mark.parametrize("timeout", ["0", "-1", "nan", "inf", "invalid"])
def test_invalid_timeout_is_rejected(timeout):
    with pytest.raises(ModelConfigurationError, match="TIMEOUT"):
        ModelSettings.from_env({
            "LOCAL_AGENT_MODEL_ID": "model",
            "LOCAL_AGENT_MODEL_TIMEOUT": timeout,
        })


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({}, "planner"),
        ({"LOCAL_AGENT_MODEL_ID": "model", "LOCAL_AGENT_MODEL_REVIEWER": " "}, None),
        ({"LOCAL_AGENT_MODEL_ID": "model", "LOCAL_AGENT_MODEL_BASE_URL": ""}, "BASE_URL"),
        ({"LOCAL_AGENT_MODEL_ID": "model", "LOCAL_AGENT_MODEL_API_KEY": " "}, "API_KEY"),
    ],
)
def test_missing_or_invalid_configuration_fails_closed(environment, message):
    if message is None:
        # A blank role override falls back to the common model ID.
        settings = ModelSettings.from_env(environment)
        assert settings.models["reviewer"] == "model"
        return

    with pytest.raises(ModelConfigurationError, match=message):
        ModelSettings.from_env(environment)


def test_non_http_endpoint_is_rejected():
    with pytest.raises(ModelConfigurationError, match="BASE_URL"):
        ModelSettings.from_env({
            "LOCAL_AGENT_MODEL_ID": "model",
            "LOCAL_AGENT_MODEL_BASE_URL": "file:///tmp/model",
        })


def test_api_key_is_not_exposed_in_settings_repr():
    settings = ModelSettings.from_env({
        "LOCAL_AGENT_MODEL_ID": "model",
        "LOCAL_AGENT_MODEL_API_KEY": "do-not-log-this",
    })

    assert "do-not-log-this" not in repr(settings)
