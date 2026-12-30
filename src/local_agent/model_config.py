from __future__ import annotations

import math
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "http://localhost:1235/v1"
DEFAULT_API_KEY = "lm-studio"
DEFAULT_TIMEOUT = 120.0


class ModelConfigurationError(ValueError):
    """Raised when the local model configuration is incomplete or invalid."""


@dataclass(frozen=True, slots=True)
class ModelEndpoint:
    provider: str
    base_url: str
    api_key: str = field(repr=False)
    timeout: float = DEFAULT_TIMEOUT


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """Validated provider endpoints and independent role assignments."""

    base_url: str
    api_key: str = field(repr=False)
    timeout: float
    models: dict[str, str]
    providers: dict[str, str] = field(default_factory=dict)
    endpoints: dict[str, ModelEndpoint] = field(default_factory=dict)

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> ModelSettings:
        values = os.environ if environ is None else environ
        base_url = _validate_url(
            values.get("LOCAL_AGENT_MODEL_BASE_URL", DEFAULT_BASE_URL),
            "LOCAL_AGENT_MODEL_BASE_URL",
        )
        api_key = values.get("LOCAL_AGENT_MODEL_API_KEY", DEFAULT_API_KEY).strip()
        if not api_key:
            raise ModelConfigurationError(
                "LOCAL_AGENT_MODEL_API_KEY must not be empty"
            )
        timeout = _validate_timeout(
            values.get("LOCAL_AGENT_MODEL_TIMEOUT", str(DEFAULT_TIMEOUT)),
            "LOCAL_AGENT_MODEL_TIMEOUT",
        )
        models = _load_legacy_models(values)
        endpoint = ModelEndpoint("default", base_url, api_key, timeout)
        return cls(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            models=models,
            providers={role: "default" for role in models},
            endpoints={"default": endpoint},
        )

    @classmethod
    def from_toml(
        cls,
        config_path: str | Path,
        environ: Mapping[str, str] | None = None,
    ) -> ModelSettings:
        values = os.environ if environ is None else environ
        try:
            with Path(config_path).expanduser().open("rb") as stream:
                data = tomllib.load(stream)
        except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
            raise ModelConfigurationError(
                f"Cannot read model configuration: {type(error).__name__}"
            ) from error

        if "models" not in data:
            return cls.from_env(values)
        section = data["models"]
        if not isinstance(section, dict):
            raise ModelConfigurationError("[models] must be a TOML table")
        if set(section) != {"timeout", "providers", "roles"}:
            raise ModelConfigurationError(
                "[models] must contain only timeout, providers, and roles"
            )

        if "timeout" not in section:
            raise ModelConfigurationError("[models].timeout is required")
        timeout = _validate_timeout(section["timeout"], "[models].timeout")
        raw_providers = section["providers"]
        raw_roles = section["roles"]
        if not isinstance(raw_providers, dict) or set(raw_providers) != {
            "lm_studio", "ollama"
        }:
            raise ModelConfigurationError(
                "[models.providers] must define lm_studio and ollama"
            )
        if not isinstance(raw_roles, dict) or set(raw_roles) != {"planner", "reviewer"}:
            raise ModelConfigurationError(
                "[models.roles] must define exactly planner and reviewer"
            )

        endpoints: dict[str, ModelEndpoint] = {}
        for name, raw in raw_providers.items():
            if not isinstance(name, str) or not name.strip():
                raise ModelConfigurationError("Provider name must be non-empty")
            if not isinstance(raw, dict) or set(raw) - {"base_url", "api_key_env"}:
                raise ModelConfigurationError(
                    f"Invalid configuration for provider '{name}'"
                )
            if "base_url" not in raw:
                raise ModelConfigurationError(
                    f"Provider '{name}' is missing base_url"
                )
            url = _validate_url(raw["base_url"], f"models.providers.{name}.base_url")
            env_name = raw.get("api_key_env")
            if env_name is not None:
                if not isinstance(env_name, str) or not env_name.strip():
                    raise ModelConfigurationError(
                        f"Provider '{name}' api_key_env must be a non-empty name"
                    )
                env_name = env_name.strip()
                api_key = values.get(env_name, "").strip()
                if not api_key:
                    raise ModelConfigurationError(
                        f"Environment variable '{env_name}' for provider '{name}' "
                        "is missing or empty"
                    )
            else:
                api_key = "ollama" if name == "ollama" else DEFAULT_API_KEY
            endpoints[name] = ModelEndpoint(name, url, api_key, timeout)

        models: dict[str, str] = {}
        providers: dict[str, str] = {}
        for role in ("planner", "reviewer"):
            assignment = raw_roles[role]
            if not isinstance(assignment, dict) or set(assignment) != {
                "provider", "model"
            }:
                raise ModelConfigurationError(
                    f"models.roles.{role} must define provider and model"
                )
            provider = assignment["provider"]
            model = assignment["model"]
            if not isinstance(provider, str) or provider not in endpoints:
                raise ModelConfigurationError(
                    f"Unknown provider for role '{role}'"
                )
            if not isinstance(model, str) or not model.strip():
                raise ModelConfigurationError(
                    f"Model ID for role '{role}' must be non-empty"
                )
            providers[role] = provider
            models[role] = model.strip()

        first = endpoints[providers["planner"]]
        return cls(
            base_url=first.base_url,
            api_key=first.api_key,
            timeout=timeout,
            models=models,
            providers=providers,
            endpoints=endpoints,
        )


def _validate_url(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelConfigurationError(f"{label} must be a valid HTTP(S) URL")
    url = value.strip()
    try:
        parsed = urlsplit(url)
        parsed.port
    except ValueError:
        raise ModelConfigurationError(f"{label} must be a valid HTTP(S) URL") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ModelConfigurationError(
            f"{label} must be a valid HTTP(S) URL without credentials, "
            "query, or fragment"
        )
    return url


def _validate_timeout(value: object, label: str) -> float:
    if isinstance(value, bool):
        raise ModelConfigurationError(
            f"{label} must be a positive finite number"
        )
    try:
        timeout = float(value)
    except (TypeError, ValueError) as error:
        raise ModelConfigurationError(
            f"{label} must be a positive finite number"
        ) from error
    if not math.isfinite(timeout) or timeout <= 0:
        raise ModelConfigurationError(
            f"{label} must be a positive finite number"
        )
    return timeout


def _load_legacy_models(values: Mapping[str, str]) -> dict[str, str]:
    common = values.get("LOCAL_AGENT_MODEL_ID", "").strip()
    models: dict[str, str] = {}
    for role, variable in (
        ("planner", "LOCAL_AGENT_MODEL_PLANNER"),
        ("reviewer", "LOCAL_AGENT_MODEL_REVIEWER"),
    ):
        model = values.get(variable, "").strip() or common
        if not model:
            raise ModelConfigurationError(
                f"Model ID is missing for role '{role}': set "
                f"{variable} or LOCAL_AGENT_MODEL_ID"
            )
        models[role] = model
    return models
