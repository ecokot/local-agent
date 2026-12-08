import json

import pytest

from local_agent.agents.model_planner import (
    MAX_AGENT_CONTEXT_CHARS,
    MAX_AGENT_RESPONSE_CHARS,
    ModelPlanner,
)
from local_agent.agents.model_reviewer import ModelReviewer
from local_agent.context_manager import ContextManager
from local_agent.execution.verification import (
    CriterionVerificationResult,
    VerificationDetails,
    VerificationReport,
    VerificationStatus,
)
from local_agent.model_client import ModelRequestError, ModelResponseError
from local_agent.model_router import ModelRouter
from local_agent.models.agent import ExecutionResult, ReviewResult
from local_agent.models.plan import Plan
from local_agent.models.task import Task
from local_agent.state_manager import TaskStatus


PLAN_JSON = json.dumps({
    "summary": "Create a file",
    "steps": [{
        "description": "Create output",
        "action": "create_file",
        "parameters": {"path": "output.txt", "content": "hello"},
    }],
    "verification_criteria": [{
        "id": "output-file",
        "type": "file_exists",
        "description": "Check output file",
        "required": True,
        "parameters": {"path": "output.txt"},
    }],
})


class FakeModelClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete(self, *, model, messages, **kwargs):
        self.calls.append({
            "model": model,
            "messages": messages,
            "kwargs": kwargs,
        })
        return self.response


def make_task(description="Create output.txt"):
    return Task(
        task_id="task-123",
        description=description,
        status=TaskStatus.CREATED,
    )


def make_report():
    return VerificationReport(
        results=(
            CriterionVerificationResult(
                criterion_id="output-file",
                criterion_type="file_exists",
                required=True,
                passed=True,
                status=VerificationStatus.PASSED,
                details=VerificationDetails(),
            ),
        ),
        all_required_passed=True,
    )


def make_execution_result():
    return ExecutionResult(
        success=True,
        output="Created output.txt",
        step_results=[{"step_index": 0, "result": {"size_bytes": 5}}],
        verification_report=make_report(),
    )


def test_model_planner_creates_strict_plan_and_routes_planner_role():
    client = FakeModelClient(PLAN_JSON)
    planner = ModelPlanner(
        client,
        ModelRouter({"planner": "shared-model", "reviewer": "shared-model"}),
        ContextManager(),
    )

    plan = planner.create_plan(make_task())

    assert plan.summary == "Create a file"
    assert client.calls[0]["model"] == "shared-model"
    assert client.calls[0]["messages"][0]["role"] == "system"
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["task"]["task_id"] == "task-123"


def test_model_planner_revision_includes_previous_plan_and_feedback():
    client = FakeModelClient(PLAN_JSON)
    planner = ModelPlanner(
        client,
        ModelRouter({"planner": "planner-model", "reviewer": "reviewer-model"}),
        ContextManager(),
    )
    previous = Plan.model_validate_json(PLAN_JSON)
    planner.revise_plan(make_task(), previous, "Add a required file check")

    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["operation"] == "revise_plan"
    assert payload["reviewer_feedback"] == "Add a required file check"
    assert payload["previous_plan"]["summary"] == previous.summary


@pytest.mark.parametrize("response", ["", "not-json", '{"summary":"missing fields"}'])
def test_model_planner_rejects_empty_malformed_and_schema_invalid_response(response):
    planner = ModelPlanner(
        FakeModelClient(response),
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )

    with pytest.raises(ModelResponseError):
        planner.create_plan(make_task())


def test_model_planner_rejects_oversized_response():
    planner = ModelPlanner(
        FakeModelClient("x" * (MAX_AGENT_RESPONSE_CHARS + 1)),
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )

    with pytest.raises(ModelResponseError, match="character limit"):
        planner.create_plan(make_task())


def test_model_planner_rejects_oversized_context_before_model_call():
    client = FakeModelClient(PLAN_JSON)
    planner = ModelPlanner(
        client,
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )

    with pytest.raises(ModelRequestError, match="context"):
        planner.create_plan(make_task("x" * MAX_AGENT_CONTEXT_CHARS))

    assert client.calls == []


def test_model_reviewer_returns_review_result_and_preserves_python_report():
    client = FakeModelClient('{"approved":true,"feedback":"Verified"}')
    reviewer = ModelReviewer(
        client,
        ModelRouter({"planner": "planner-model", "reviewer": "reviewer-model"}),
        ContextManager(),
    )
    result = make_execution_result()

    review = reviewer.review(Plan.model_validate_json(PLAN_JSON), result)

    assert isinstance(review, ReviewResult)
    assert review.approved is True
    assert review.verification_report is result.verification_report
    assert client.calls[0]["model"] == "reviewer-model"
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["verification_report"]["all_required_passed"] is True


@pytest.mark.parametrize(
    "response",
    [
        "",
        "not-json",
        '{"approved":"yes","feedback":"ok"}',
        '{"approved":true,"feedback":"ok","verification_report":{}}',
        '{"approved":false,"feedback":""}',
    ],
)
def test_model_reviewer_fails_closed_for_invalid_response(response):
    reviewer = ModelReviewer(
        FakeModelClient(response),
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )
    with pytest.raises((ModelResponseError, ValueError)):
        reviewer.review(Plan.model_validate_json(PLAN_JSON), make_execution_result())


def test_model_reviewer_requires_python_verification_report():
    reviewer = ModelReviewer(
        FakeModelClient('{"approved":true,"feedback":"ok"}'),
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )
    with pytest.raises(ModelResponseError, match="VerificationReport"):
        reviewer.review(
            Plan.model_validate_json(PLAN_JSON),
            ExecutionResult(success=True),
        )


def test_model_reviewer_rejects_oversized_context_before_model_call():
    client = FakeModelClient('{"approved":true,"feedback":"ok"}')
    reviewer = ModelReviewer(
        client,
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )
    result = make_execution_result().model_copy(
        update={"output": "x" * MAX_AGENT_CONTEXT_CHARS}
    )

    with pytest.raises(ModelRequestError, match="context"):
        reviewer.review(Plan.model_validate_json(PLAN_JSON), result)

    assert client.calls == []


def test_model_reviewer_rejects_oversized_response():
    from local_agent.agents.model_reviewer import MAX_AGENT_RESPONSE_CHARS

    reviewer = ModelReviewer(
        FakeModelClient("x" * (MAX_AGENT_RESPONSE_CHARS + 1)),
        ModelRouter({"planner": "model", "reviewer": "model"}),
        ContextManager(),
    )

    with pytest.raises(ModelResponseError, match="character limit"):
        reviewer.review(
            Plan.model_validate_json(PLAN_JSON),
            make_execution_result(),
        )
