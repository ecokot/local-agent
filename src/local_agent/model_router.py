from collections.abc import Mapping


class ModelRouter:
    """Resolve the model and provider assigned to each application role."""

    def __init__(
        self,
        models: Mapping[str, str],
        providers: Mapping[str, str] | None = None,
    ) -> None:
        if not models:
            raise ValueError("Models configuration cannot be empty")

        for role, model in models.items():
            if not role.strip():
                raise ValueError("Model role cannot be empty")
            if not model.strip():
                raise ValueError(f"Model ID for role '{role}' cannot be empty")

        provider_map = dict(
            providers
            if providers is not None
            else {role: "default" for role in models}
        )
        if set(provider_map) != set(models):
            raise ValueError("Provider assignments must match configured model roles")
        for role, provider in provider_map.items():
            if not isinstance(provider, str) or not provider.strip():
                raise ValueError(f"Provider for role '{role}' cannot be empty")

        self.models = dict(models)
        self.providers = provider_map

    def get_model(self, role: str) -> str:
        try:
            return self.models[role]
        except KeyError:
            raise ValueError(f"Unknown model role: {role}") from None

    def get_provider(self, role: str) -> str:
        try:
            return self.providers[role]
        except KeyError:
            raise ValueError(f"Unknown model role: {role}") from None
