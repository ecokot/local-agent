
import pytest

from local_agent.model_router import ModelRouter


def test_get_model_returns_correct_model():
    router = ModelRouter({
        "planner": "qwen3.5_4b",
        "coder": "qwen2.5-coder-7b-instruct",
    })

    assert router.get_model("coder") == "qwen2.5-coder-7b-instruct"


def test_get_model_rejects_unknown_role():
    router = ModelRouter({
        "coder": "qwen2.5-coder-7b-instruct",
    })

    with pytest.raises(ValueError, match="Unknown model role"):
        router.get_model("unknown")


def test_empty_models_are_rejected():
    with pytest.raises(ValueError):
        ModelRouter({})



def test_router_returns_independent_provider_and_model_assignments():
    router = ModelRouter(
        {"planner": "planner-model", "reviewer": "reviewer-model"},
        {"planner": "lm_studio", "reviewer": "ollama"},
    )

    assert router.get_model("planner") == "planner-model"
    assert router.get_model("reviewer") == "reviewer-model"
    assert router.get_provider("planner") == "lm_studio"
    assert router.get_provider("reviewer") == "ollama"


def test_router_defaults_legacy_roles_to_default_provider():
    router = ModelRouter({"planner": "legacy-model", "reviewer": "legacy-model"})

    assert router.get_provider("planner") == "default"
    assert router.get_provider("reviewer") == "default"


def test_router_rejects_incomplete_provider_assignments():
    with pytest.raises(ValueError, match="match configured model roles"):
        ModelRouter(
            {"planner": "planner-model", "reviewer": "reviewer-model"},
            {"planner": "lm_studio"},
        )


def test_router_rejects_explicitly_empty_provider_assignments():
    with pytest.raises(ValueError, match="match configured model roles"):
        ModelRouter({"planner": "planner-model"}, {})
