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
        (
            {"LOCAL_AGENT_MODEL_ID": "model", "LOCAL_AGENT_MODEL_BASE_URL": ""},
            "BASE_URL",
        ),
        (
            {"LOCAL_AGENT_MODEL_ID": "model", "LOCAL_AGENT_MODEL_API_KEY": " "},
            "API_KEY",
        ),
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


def _write_provider_config(tmp_path, *, planner_provider="lm_studio",
                           reviewer_provider="ollama", api_key_env=None):
    key = (
        f'api_key_env = "{api_key_env}"\n'
        if api_key_env is not None else ""
    )
    path = tmp_path / "providers.toml"
    path.write_text(
        f"""
[models]
timeout = 90

[models.providers.lm_studio]
base_url = "http://localhost:1235/v1"
{key}
[models.providers.ollama]
base_url = "http://localhost:11434/v1"

[models.roles.planner]
provider = "{planner_provider}"
model = "planner-model"

[models.roles.reviewer]
provider = "{reviewer_provider}"
model = "reviewer-model"
""",
        encoding="utf-8",
    )
    return path


def test_toml_config_routes_roles_to_separate_providers(tmp_path):
    path = _write_provider_config(tmp_path)
    settings = ModelSettings.from_toml(path, {})

    assert settings.models == {
        "planner": "planner-model",
        "reviewer": "reviewer-model",
    }
    assert settings.providers == {
        "planner": "lm_studio",
        "reviewer": "ollama",
    }
    assert settings.endpoints["lm_studio"].base_url == DEFAULT_BASE_URL
    assert settings.endpoints["ollama"].base_url == "http://localhost:11434/v1"
    assert settings.timeout == 90


def test_toml_config_supports_same_provider_for_both_roles(tmp_path):
    path = _write_provider_config(
        tmp_path, planner_provider="ollama", reviewer_provider="ollama"
    )
    settings = ModelSettings.from_toml(path, {})

    assert settings.providers["planner"] == settings.providers["reviewer"]


def test_toml_config_reads_secret_only_from_named_environment_variable(tmp_path):
    path = _write_provider_config(tmp_path, api_key_env="LOCAL_TEST_PROVIDER_KEY")
    settings = ModelSettings.from_toml(
        path, {"LOCAL_TEST_PROVIDER_KEY": "secret-value"}
    )

    assert settings.endpoints["lm_studio"].api_key == "secret-value"
    assert "secret-value" not in repr(settings)
    assert "secret-value" not in repr(settings.endpoints["lm_studio"])


def test_toml_config_rejects_missing_referenced_secret(tmp_path):
    path = _write_provider_config(tmp_path, api_key_env="MISSING_LOCAL_KEY")

    with pytest.raises(ModelConfigurationError, match="MISSING_LOCAL_KEY"):
        ModelSettings.from_toml(path, {})


def test_toml_config_rejects_unknown_provider_before_client_creation(tmp_path):
    path = _write_provider_config(tmp_path, planner_provider="unknown")

    with pytest.raises(ModelConfigurationError, match="Unknown provider"):
        ModelSettings.from_toml(path, {})


def test_toml_config_rejects_invalid_endpoint_url(tmp_path):
    path = _write_provider_config(tmp_path)
    content = path.read_text(encoding="utf-8").replace(
        "http://localhost:1235/v1", "file:///tmp/not-http"
    )
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ModelConfigurationError, match="valid HTTP"):
        ModelSettings.from_toml(path, {})


def test_toml_without_models_section_uses_legacy_environment(tmp_path):
    path = tmp_path / "legacy.toml"
    path.write_text(
        """
[paths]
database_path = "db"
trace_directory = "traces"
workspace_path = "workspace"
""",
        encoding="utf-8",
    )
    settings = ModelSettings.from_toml(
        path, {"LOCAL_AGENT_MODEL_ID": "legacy-model"}
    )

    assert settings.models == {
        "planner": "legacy-model",
        "reviewer": "legacy-model",
    }
    assert settings.providers == {
        "planner": "default",
        "reviewer": "default",
    }


def test_toml_config_rejects_unknown_provider_fields(tmp_path):
    path = _write_provider_config(tmp_path)
    content = path.read_text(encoding="utf-8").replace(
        'base_url = "http://localhost:1235/v1"',
        'base_url = "http://localhost:1235/v1"\nsecret = "not-allowed"',
    )
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ModelConfigurationError, match="Invalid configuration"):
        ModelSettings.from_toml(path, {})


def test_toml_config_rejects_missing_role_assignment(tmp_path):
    path = _write_provider_config(tmp_path)
    content = path.read_text(encoding="utf-8").replace(
        '[models.roles.reviewer]\nprovider = "ollama"\nmodel = "reviewer-model"\n',
        "",
    )
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ModelConfigurationError, match="exactly planner and reviewer"):
        ModelSettings.from_toml(path, {})
