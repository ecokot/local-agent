from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field


DEFAULT_BASE_URL = "http://localhost:1235/v1"
DEFAULT_API_KEY = "lm-studio"
DEFAULT_TIMEOUT = 120.0


class ModelConfigurationError(ValueError):
    """Raised when the local model configuration is incomplete or invalid."""


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """Validated settings for the shared OpenAI-compatible model endpoint."""

    base_url: str
    api_key: str = field(repr=False)
    timeout: float
    models: dict[str, str]

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> ModelSettings:
        values = os.environ if environ is None else environ

        base_url = values.get("LOCAL_AGENT_MODEL_BASE_URL", DEFAULT_BASE_URL).strip()
        if not base_url or not base_url.startswith(("http://", "https://")):
            raise ModelConfigurationError(
                "LOCAL_AGENT_MODEL_BASE_URL must be a non-empty HTTP(S) URL"
            )

        api_key = values.get("LOCAL_AGENT_MODEL_API_KEY", DEFAULT_API_KEY).strip()
        if not api_key:
            raise ModelConfigurationError(
                "LOCAL_AGENT_MODEL_API_KEY must not be empty"
            )

        raw_timeout = values.get("LOCAL_AGENT_MODEL_TIMEOUT", str(DEFAULT_TIMEOUT))
        try:
            timeout = float(raw_timeout)
        except (TypeError, ValueError) as error:
            raise ModelConfigurationError(
                "LOCAL_AGENT_MODEL_TIMEOUT must be a positive finite number"
            ) from error
        if not math.isfinite(timeout) or timeout <= 0:
            raise ModelConfigurationError(
                "LOCAL_AGENT_MODEL_TIMEOUT must be a positive finite number"
            )

        common_model = values.get("LOCAL_AGENT_MODEL_ID", "").strip()
        models: dict[str, str] = {}
        for role, variable in (
            ("planner", "LOCAL_AGENT_MODEL_PLANNER"),
            ("reviewer", "LOCAL_AGENT_MODEL_REVIEWER"),
        ):
            role_model = values.get(variable, "").strip()
            effective_model = role_model or common_model
            if not effective_model:
                raise ModelConfigurationError(
                    f"Model ID is missing for role '{role}': set "
                    f"{variable} or LOCAL_AGENT_MODEL_ID"
                )
            models[role] = effective_model

        return cls(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            models=models,
        )
