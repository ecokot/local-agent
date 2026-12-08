import json

import pytest

from local_agent.agents.model_planner import ModelPlanner
from local_agent.agents.model_reviewer import ModelReviewer
from local_agent.agents.stubs import StubPlanner
from local_agent.agents.tool_executor_adapter import ToolExecutorAdapter
from local_agent.approval_manager import ApprovalManager
from local_agent.context_manager import ContextManager
from local_agent.execution.models import ToolExecutionResult, ToolExecutionStatus
from local_agent.execution.recorder import ExecutionRecorder
from local_agent.execution.tool_executor import ToolExecutor
from local_agent.execution.tools.list_directory import DirectoryEntry, DirectoryListing
from local_agent.execution.verification import (
    CriterionVerificationResult,
    VerificationDetails,
    VerificationReport,
    VerificationStatus,
)
from local_agent.model_router import ModelRouter
from local_agent.models.agent import ReviewResult
from local_agent.models.plan import Plan
from local_agent.orchestrator import Orchestrator
from local_agent.state_manager import StateManager, TaskStatus
from local_agent.user_interface import UserInterface


class PassingVerificationExecutor:
    def execute(self, plan):
        results = tuple(
            CriterionVerificationResult(
                criterion_id=criterion.id,
                criterion_type=criterion.type,
                required=criterion.required,
                passed=True,
                status=VerificationStatus.PASSED,
                details=VerificationDetails(),
            )
            for criterion in plan.verification_criteria
        )
        return VerificationReport(
            results=results,
            all_required_passed=True,
        )


class FailingVerificationExecutor:
    def execute(self, plan):
        results = tuple(
            CriterionVerificationResult(
                criterion_id=criterion.id,
                criterion_type=criterion.type,
                required=criterion.required,
                passed=False,
                status=VerificationStatus.FAILED,
                details=VerificationDetails(),
                diagnostic="Required file does not exist",
            )
            for criterion in plan.verification_criteria
        )
        return VerificationReport(
            results=results,
            all_required_passed=False,
        )


class FakeTool:
    def __init__(self, name):
        self.name = name
        self.calls = []
        self.result_override = None

    def execute(self, **parameters):
        self.calls.append(parameters)
        if self.result_override is not None:
            return self.result_override
        return {"tool": self.name, "parameters": parameters}



class FakeGitTool:
    def __init__(self):
        self.calls = []

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.calls.append((method, args, kwargs))
            return {"method": method, "args": args, "parameters": kwargs}
        return call


def build_environment(tmp_path):
    database = tmp_path / "agent.db"
    state = StateManager(database)
    approvals = ApprovalManager(
        connection=state.connection,
        state_manager=state,
    )
    recorder = ExecutionRecorder(database, tmp_path / "traces")
    tools = {
        name: FakeTool(name)
        for name in (
            "list_directory",
            "read_file",
            "create_file",
            "write_file",
            "get_diff",
            "run_command",
            "run_tests",
        )
    }
    tools["git"] = FakeGitTool()
    tool_executor = ToolExecutor(
        approval_manager=approvals,
        execution_recorder=recorder,
        **{name: tool for name, tool in tools.items() if name != "git"},
        git_tool=tools["git"],
    )
    adapter = ToolExecutorAdapter(tool_executor, state_manager=state)
    task_id = state.create_task("Execute approved plan")
    state.transition(task_id, TaskStatus.RUNNING)
    return state, approvals, recorder, tools, adapter, task_id


def close_environment(environment):
    state, approvals, recorder, *_ = environment
    recorder.close()
    approvals.close()
    state.close()


def test_executes_plan_steps_in_order_and_returns_real_results(tmp_path):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Inspect and create",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List files",
                    "action": "list_directory",
                    "parameters": {},
                },
                {
                    "description": "Create file",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "hello"},
                },
            ],
        )

        waiting = adapter.execute(task_id, plan)

        assert waiting.waiting_for_approval is True
        assert waiting.pending_approval_id is not None
        assert tools["list_directory"].calls == [{}]
        assert tools["create_file"].calls == []
        assert state.get_state(task_id) == TaskStatus.WAITING_FOR_APPROVAL

        approvals.approve(waiting.pending_approval_id)
        completed = adapter.execute(task_id, plan)

        assert completed.success is True
        assert completed.waiting_for_approval is False
        assert len(completed.step_results) == 2
        assert tools["list_directory"].calls == [{}]
        assert tools["create_file"].calls == [
            {"path": "result.txt", "content": "hello"}
        ]
        assert len(recorder.get_executions_for_task(task_id)) == 2
    finally:
        close_environment(environment)


def test_rejected_action_marks_task_failed_and_never_runs_tool(tmp_path):
    environment = build_environment(tmp_path)
    state, approvals, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Create file",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Create file",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "hello"},
                }
            ],
        )

        waiting = adapter.execute(task_id, plan)
        approvals.reject(waiting.pending_approval_id)

        assert state.get_state(task_id) == TaskStatus.FAILED
        assert tools["create_file"].calls == []
    finally:
        close_environment(environment)


def test_unknown_tool_fails_without_running_any_tool(tmp_path):
    environment = build_environment(tmp_path)
    _, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Unknown tool",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Run unknown tool",
                    "action": "delete_everything",
                    "parameters": {},
                }
            ],
        )

        result = adapter.execute(task_id, plan)

        assert result.success is False
        assert result.errors
        assert all(not tool.calls for tool in tools.values())
    finally:
        close_environment(environment)


def test_changed_plan_is_rejected_while_execution_is_suspended(tmp_path):
    environment = build_environment(tmp_path)
    _, _, _, tools, adapter, task_id = environment

    try:
        original = Plan(
            summary="Original",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Create file",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "hello"},
                }
            ],
        )
        changed = Plan(
            summary="Changed",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Create another file",
                    "action": "create_file",
                    "parameters": {"path": "other.txt", "content": "hello"},
                }
            ],
        )

        waiting = adapter.execute(task_id, original)
        result = adapter.execute(task_id, changed)

        assert waiting.waiting_for_approval is True
        assert result.success is False
        assert "plan changed" in result.errors[0].lower()
        assert tools["create_file"].calls == []
    finally:
        close_environment(environment)



def test_changed_criteria_are_rejected_while_execution_is_suspended(
    tmp_path,
):
    environment = build_environment(tmp_path)
    _, _, _, tools, adapter, task_id = environment

    try:
        original = Plan(
            summary="Create file",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Create file",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "hello"},
                }
            ],
        )
        changed = Plan(
            summary="Create file",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the updated project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Create file",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "hello"},
                }
            ],
        )

        waiting = adapter.execute(task_id, original)
        result = adapter.execute(task_id, changed)

        assert waiting.waiting_for_approval is True
        assert waiting.pending_approval_id is not None
        assert result.success is False
        assert result.waiting_for_approval is False
        assert "plan changed" in result.errors[0].lower()
        assert tools["create_file"].calls == []
    finally:
        close_environment(environment)


class RecordingReviewer:
    def __init__(self):
        self.result = None

    def review(self, plan, result):
        self.result = result
        return ReviewResult(approved=True)


def test_orchestrator_resumes_after_action_approval_and_reviews_real_results(
    tmp_path,
):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, adapter, task_id = environment
    reviewer = RecordingReviewer()

    try:
        orchestrator = Orchestrator(
            state_manager=state,
            approval_manager=approvals,
            planner=StubPlanner(),
            executor=adapter,
            reviewer=reviewer,
            verification_executor=PassingVerificationExecutor(),
        )

        plan_approval = orchestrator.prepare_task("Create a file")
        task_id = plan_approval.task_id
        approvals.approve(plan_approval.approval_id)

        first_result = orchestrator.execute_approved_plan(
            plan_approval.approval_id
        )

        assert first_result.waiting_for_approval is True
        persisted = state.get_execution_progress(task_id)
        assert persisted["approval_id"] == plan_approval.approval_id
        assert persisted["revision"] == 0
        assert persisted["status"] == "WAITING_FOR_APPROVAL"
        assert (
            persisted["pending_approval_id"]
            == first_result.pending_approval_id
        )
        assert reviewer.result is None
        assert state.get_state(task_id) == TaskStatus.WAITING_FOR_APPROVAL
        assert tools["create_file"].calls == []

        approvals.approve(first_result.pending_approval_id)

        review = orchestrator.execute_approved_plan(
            plan_approval.approval_id
        )

        assert review.approved is True
        assert reviewer.result.success is True
        assert len(reviewer.result.step_results) == 1
        assert reviewer.result.step_results[0]["result"]["tool"] == "create_file"
        assert len(recorder.get_executions_for_task(task_id)) == 1
        assert state.get_state(task_id) == TaskStatus.SUCCEEDED
    finally:
        close_environment(environment)



def test_user_interface_handles_plan_and_action_approvals(
    tmp_path,
    monkeypatch,
):
    environment = build_environment(tmp_path)
    state, approvals, _, tools, adapter, _task_id = environment

    try:
        orchestrator = Orchestrator(
            state_manager=state,
            approval_manager=approvals,
            planner=StubPlanner(),
            executor=adapter,
            reviewer=RecordingReviewer(),
            verification_executor=PassingVerificationExecutor(),
        )
        answers = iter(["y", "y"])
        monkeypatch.setattr("builtins.input", lambda _: next(answers))

        UserInterface(orchestrator, approvals)._run_task("Create a file")

        task = state.get_tasks()[-1]
        assert task.status == TaskStatus.SUCCEEDED
        assert len(tools["create_file"].calls) == 1
    finally:
        close_environment(environment)




def test_user_interface_reports_required_verification_failure_after_reviewer_approval(
    tmp_path,
    monkeypatch,
    capsys,
):
    environment = build_environment(tmp_path)
    state, approvals, _, _, adapter, _task_id = environment

    try:
        orchestrator = Orchestrator(
            state_manager=state,
            approval_manager=approvals,
            planner=StubPlanner(),
            executor=adapter,
            reviewer=RecordingReviewer(),
            verification_executor=FailingVerificationExecutor(),
        )
        answers = iter(["y", "y"])
        monkeypatch.setattr("builtins.input", lambda _: next(answers))

        UserInterface(orchestrator, approvals)._run_task("Create a file")

        output = capsys.readouterr().out
        task = state.get_tasks()[-1]

        assert "Решение Reviewer: одобрено" in output
        assert "Статус задачи: FAILED" in output
        assert "Диагностика: Required file does not exist" in output
        assert "Ошибка выполнения:" in output
        assert "Задача успешно завершена" not in output
        assert task.status is TaskStatus.FAILED
    finally:
        close_environment(environment)


class RevisingListPlanner:
    def create_plan(self, task):
        return Plan(
            summary="Initial",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 10},
                }
            ],
        )

    def revise_plan(self, task, previous_plan, feedback):
        return Plan(
            summary="Revised",
            steps=[
                previous_plan.steps[0],
                {
                    "description": "List a subdirectory",
                    "action": "list_directory",
                    "parameters": {"path": "src", "max_entries": 10},
                },
            ],
            verification_criteria=previous_plan.verification_criteria,
        )


class RejectThenApproveReviewer:
    def __init__(self):
        self.calls = 0

    def review(self, plan, result):
        self.calls += 1
        if self.calls == 1:
            return ReviewResult(
                approved=False,
                feedback="Inspect the source directory too",
            )
        return ReviewResult(approved=True)


def test_revised_plan_reuses_completed_steps_without_running_them_twice(
    tmp_path,
    monkeypatch,
):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, adapter, _ = environment

    try:
        reviewer = RejectThenApproveReviewer()
        orchestrator = Orchestrator(
            state_manager=state,
            approval_manager=approvals,
            planner=RevisingListPlanner(),
            executor=adapter,
            reviewer=reviewer,
            verification_executor=PassingVerificationExecutor(),
        )
        answers = iter(["y", "y"])
        monkeypatch.setattr("builtins.input", lambda _: next(answers))

        UserInterface(orchestrator, approvals)._run_task("Inspect source")

        task = state.get_tasks()[-1]
        assert task.status == TaskStatus.SUCCEEDED
        assert len(tools["list_directory"].calls) == 2
        assert tools["list_directory"].calls == [
            {"path": ".", "max_entries": 10},
            {"path": "src", "max_entries": 10},
        ]
        assert len(recorder.get_executions_for_task(task.task_id)) == 2
        assert len(state.get_review_history(task.task_id)) == 2
        assert task.task_id not in adapter._progress
        persisted = state.get_execution_progress(task.task_id)
        assert persisted["revision"] == 1
        assert persisted["status"] == "COMPLETED"
    finally:
        close_environment(environment)



class StatefulFakeToolExecutor:
    def __init__(self):
        self.file_content = None
        self.calls = []

    def execute(self, task_id, action, parameters):
        self.calls.append((action, dict(parameters)))
        if action == "write_file":
            self.file_content = parameters["content"]
            result = {"written": self.file_content}
        elif action == "read_file":
            result = {"content": self.file_content}
        else:
            raise AssertionError(f"Unexpected action: {action}")
        return ToolExecutionResult(
            status=ToolExecutionStatus.SUCCEEDED,
            execution_id=f"execution-{len(self.calls)}",
            result=result,
        )


def test_changed_step_invalidates_reuse_of_later_dependent_results():
    tool_executor = StatefulFakeToolExecutor()
    adapter = ToolExecutorAdapter(tool_executor)
    original = Plan(
        summary="Write A and read it",
        verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
            {
                "description": "Write A",
                "action": "write_file",
                "parameters": {"path": "data.txt", "content": "A"},
            },
            {
                "description": "Read file",
                "action": "read_file",
                "parameters": {"path": "data.txt"},
            },
        ],
    )
    revised = Plan(
        summary="Write B and read it",
        verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
            {
                "description": "Write B",
                "action": "write_file",
                "parameters": {"path": "data.txt", "content": "B"},
            },
            {
                "description": "Read file",
                "action": "read_file",
                "parameters": {"path": "data.txt"},
            },
        ],
    )

    first_result = adapter.execute("task-1", original)
    revised_result = adapter.execute("task-1", revised)

    assert first_result.success is True
    assert first_result.step_results[1]["result"]["content"] == "A"
    assert revised_result.success is True
    assert revised_result.step_results[1]["result"]["content"] == "B"
    assert tool_executor.calls == [
        ("write_file", {"path": "data.txt", "content": "A"}),
        ("read_file", {"path": "data.txt"}),
        ("write_file", {"path": "data.txt", "content": "B"}),
        ("read_file", {"path": "data.txt"}),
    ]
    assert "task-1" in adapter._progress
    adapter.clear_progress("task-1")
    assert "task-1" not in adapter._progress



def test_adapter_executes_read_only_git_action_through_tool_executor(tmp_path):
    environment = build_environment(tmp_path)
    _, _, recorder, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Read Git status",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "Read repository status",
                    "action": "git_status",
                    "parameters": {},
                }
            ],
        )

        result = adapter.execute(task_id, plan)

        assert result.success is True
        assert result.step_results[0]["result"]["method"] == "status"
        assert tools["git"].calls == [("status", (), {})]
        executions = recorder.get_executions_for_task(task_id)
        assert len(executions) == 1
        assert recorder.get_status(executions[0].execution_id) == "SUCCEEDED"
    finally:
        close_environment(environment)



def test_completed_steps_survive_adapter_recreation_without_replay(tmp_path):
    environment = build_environment(tmp_path)
    state, _approvals, _recorder, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Run two read-only steps",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                },
                {
                    "description": "List source",
                    "action": "list_directory",
                    "parameters": {"path": "src", "max_entries": 5},
                },
            ],
        )

        first = adapter.execute(task_id, plan)
        assert first.success is True
        assert len(tools["list_directory"].calls) == 2

        adapter.clear_progress(task_id)
        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        restored = restored_adapter.execute(task_id, plan)

        assert restored.success is True
        assert restored.step_results == first.step_results
        repeated = restored_adapter.execute(task_id, plan)
        assert repeated.success is True
        assert repeated.step_results == first.step_results
        assert len(tools["list_directory"].calls) == 2
        persisted = state.get_execution_progress(task_id)
        assert persisted["status"] == "COMPLETED"
        assert persisted["next_step"] == 2
    finally:
        close_environment(environment)


def test_in_progress_step_is_not_replayed_after_adapter_recreation(tmp_path):
    environment = build_environment(tmp_path)
    state, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="One step",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                }
            ],
        )
        # Simulate a process interruption after the durable pre-dispatch write.
        progress = adapter._load_or_create_progress(
            task_id, plan, None, 0
        )
        states = json.loads(
            state.get_execution_progress(task_id)["steps_json"]
        )
        states[0]["status"] = "IN_PROGRESS"
        adapter._save_progress(
            task_id, progress, None, 0, "IN_PROGRESS", None, states
        )

        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        result = restored_adapter.execute(task_id, plan)

        assert result.success is False
        assert "automatic replay is blocked" in result.errors[0]
        assert tools["list_directory"].calls == []
    finally:
        close_environment(environment)



def test_waiting_approval_survives_adapter_recreation(tmp_path):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Inspect then create",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                },
                {
                    "description": "Create result",
                    "action": "create_file",
                    "parameters": {"path": "result.txt", "content": "ok"},
                },
            ],
        )

        waiting = adapter.execute(task_id, plan)
        assert waiting.waiting_for_approval is True
        assert waiting.pending_approval_id is not None
        assert len(tools["list_directory"].calls) == 1
        assert tools["create_file"].calls == []

        adapter.clear_progress(task_id)
        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        approvals.approve(waiting.pending_approval_id)
        completed = restored_adapter.execute(task_id, plan)

        assert completed.success is True
        assert len(completed.step_results) == 2
        assert len(tools["list_directory"].calls) == 1
        assert len(tools["create_file"].calls) == 1
        assert recorder.get_executions_for_task(task_id)
        assert state.get_execution_progress(task_id)["status"] == "COMPLETED"
    finally:
        close_environment(environment)


def test_corrupt_plan_snapshot_is_rejected_before_tool_execution(tmp_path):
    environment = build_environment(tmp_path)
    state, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="One read-only step",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                }
            ],
        )
        adapter._load_or_create_progress(task_id, plan, None, 0)
        state.connection.execute(
            "UPDATE execution_progress SET plan_hash = ? WHERE task_id = ?",
            ("corrupt-hash", task_id),
        )
        state.connection.commit()

        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        result = restored_adapter.execute(task_id, plan)

        assert result.success is False
        assert "hash mismatch" in result.errors[0]
        assert tools["list_directory"].calls == []
    finally:
        close_environment(environment)



def test_completed_plan_progress_survives_sqlite_connection_restart(tmp_path):
    environment = build_environment(tmp_path)
    _state, _, _, tools, adapter, task_id = environment
    database = tmp_path / "agent.db"
    trace_directory = tmp_path / "traces"
    plan = Plan(
        summary="Completed plan",
        verification_criteria=[
            {
                "id": "tests",
                "type": "pytest",
                "description": "Run the project test suite",
                "parameters": {},
            }
        ],
        steps=[
            {
                "description": "List root",
                "action": "list_directory",
                "parameters": {"path": ".", "max_entries": 5},
            }
        ],
    )

    first = adapter.execute(task_id, plan)
    assert first.success is True
    assert len(tools["list_directory"].calls) == 1
    close_environment(environment)

    restarted_state = StateManager(database)
    restarted_approvals = ApprovalManager(
        connection=restarted_state.connection,
        state_manager=restarted_state,
    )
    restarted_recorder = ExecutionRecorder(database, trace_directory)
    restarted_tools = {
        name: FakeTool(name)
        for name in (
            "list_directory",
            "read_file",
            "create_file",
            "write_file",
            "get_diff",
            "run_command",
            "run_tests",
        )
    }
    restarted_tools["git"] = FakeGitTool()
    restarted_tool_executor = ToolExecutor(
        approval_manager=restarted_approvals,
        execution_recorder=restarted_recorder,
        **{
            name: tool
            for name, tool in restarted_tools.items()
            if name != "git"
        },
        git_tool=restarted_tools["git"],
    )
    restarted_adapter = ToolExecutorAdapter(
        restarted_tool_executor,
        state_manager=restarted_state,
    )

    try:
        restored = restarted_adapter.execute(task_id, plan)

        assert restored.success is True
        assert restored.step_results == first.step_results
        assert all(not tool.calls for tool in restarted_tools.values())
        assert (
            restarted_state.get_execution_progress(task_id)["status"]
            == "COMPLETED"
        )
    finally:
        restarted_recorder.close()
        restarted_approvals.close()
        restarted_state.close()



def test_orchestrator_resumes_approved_step_after_full_sqlite_restart(tmp_path):
    database = tmp_path / "agent.db"
    trace_directory = tmp_path / "traces"

    def make_components():
        state = StateManager(database)
        approvals = ApprovalManager(
            connection=state.connection,
            state_manager=state,
        )
        recorder = ExecutionRecorder(database, trace_directory)
        tools = {
            name: FakeTool(name)
            for name in (
                "list_directory",
                "read_file",
                "create_file",
                "write_file",
                "get_diff",
                "run_command",
                "run_tests",
            )
        }
        tools["git"] = FakeGitTool()
        tool_executor = ToolExecutor(
            approval_manager=approvals,
            execution_recorder=recorder,
            **{
                name: tool
                for name, tool in tools.items()
                if name != "git"
            },
            git_tool=tools["git"],
        )
        adapter = ToolExecutorAdapter(tool_executor, state_manager=state)
        orchestrator = Orchestrator(
            state_manager=state,
            approval_manager=approvals,
            planner=StubPlanner(),
            executor=adapter,
            reviewer=RecordingReviewer(),
            verification_executor=PassingVerificationExecutor(),
        )
        return state, approvals, recorder, tools, adapter, orchestrator

    state, approvals, recorder, tools, _adapter, orchestrator = (
        make_components()
    )
    task_id = state.create_task("Resume an approved plan after restart")
    state.transition(task_id, TaskStatus.RUNNING)
    plan = Plan(
        summary="List and create",
        verification_criteria=[
            {
                "id": "tests",
                "type": "pytest",
                "description": "Run the project test suite",
                "parameters": {},
            }
        ],
        steps=[
            {
                "description": "List root",
                "action": "list_directory",
                "parameters": {"path": ".", "max_entries": 5},
            },
            {
                "description": "Create result",
                "action": "create_file",
                "parameters": {"path": "result.txt", "content": "ok"},
            },
        ],
    )
    plan_approval = approvals.request_approval(
        task_id,
        "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )
    approvals.approve(plan_approval.approval_id)

    waiting = orchestrator.execute_approved_plan(plan_approval.approval_id)
    assert waiting.waiting_for_approval is True
    assert len(tools["list_directory"].calls) == 1
    assert tools["create_file"].calls == []

    recorder.close()
    approvals.close()
    state.close()

    (
        restarted_state,
        restarted_approvals,
        restarted_recorder,
        restarted_tools,
        _restarted_adapter,
        restarted_orchestrator,
    ) = make_components()
    try:
        from local_agent.recovery_manager import RecoveryManager

        recovery = RecoveryManager(
            restarted_state,
            restarted_recorder,
            restarted_approvals,
        )
        classified = recovery.recover()
        assert classified.waiting_for_approval_task_ids == (task_id,)

        restarted_approvals.approve(waiting.pending_approval_id)
        classified_after_approval = recovery.recover()
        assert classified_after_approval.recovered_task_ids == ()
        assert any(
            item.task_id == task_id
            for item in classified_after_approval.unresolved_tasks
        )

        review = restarted_orchestrator.execute_approved_plan(
            plan_approval.approval_id
        )

        assert review.approved is True
        assert restarted_state.get_state(task_id) == TaskStatus.SUCCEEDED
        assert restarted_tools["list_directory"].calls == []
        assert len(restarted_tools["create_file"].calls) == 1
        assert (
            restarted_state.get_execution_progress(task_id)["status"]
            == "COMPLETED"
        )
    finally:
        restarted_recorder.close()
        restarted_approvals.close()
        restarted_state.close()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("__whole__", {}),
        ("__whole__", None),
        ("step_index", 99),
        ("action", "write_file"),
        ("parameters", {}),
        ("execution_id", ""),
        ("__remove_result__", None),
    ],
)
def test_corrupt_completed_step_result_is_rejected_without_success(
    tmp_path,
    field,
    value,
):
    environment = build_environment(tmp_path)
    state, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Persist one completed step",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                }
            ],
        )

        first = adapter.execute(task_id, plan)
        assert first.success is True
        assert len(tools["list_directory"].calls) == 1

        record = state.get_execution_progress(task_id)
        step_states = json.loads(record["steps_json"])
        if field == "__whole__":
            step_states[0]["result"] = value
        elif field == "__remove_result__":
            step_states[0]["result"].pop("result")
        else:
            step_states[0]["result"][field] = value
        state.connection.execute(
            "UPDATE execution_progress SET steps_json = ? WHERE task_id = ?",
            (json.dumps(step_states), task_id),
        )
        state.connection.commit()

        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        restored = restored_adapter.execute(task_id, plan)

        assert restored.success is False
        assert restored.errors
        assert "Persisted execution progress is invalid" in restored.errors[0]
        assert "completed step 0" in restored.errors[0]
        assert len(tools["list_directory"].calls) == 1
    finally:
        close_environment(environment)


def test_in_progress_step_recovers_from_durable_tool_result_without_replay(
    tmp_path,
):
    environment = build_environment(tmp_path)
    state, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Recover completed invocation",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                },
                {
                    "description": "Read project README",
                    "action": "read_file",
                    "parameters": {"path": "README.md"},
                },
            ],
        )
        adapter._load_or_create_progress(task_id, plan, None, 0)
        invocation_id = adapter._invocation_identity(task_id, None, 0, 0)
        states = json.loads(
            state.get_execution_progress(task_id)["steps_json"]
        )
        states[0] = {
            "status": "IN_PROGRESS",
            "signature": list(adapter._step_signature(plan.steps[0])),
            "invocation_id": invocation_id,
            "result": None,
        }
        adapter._save_progress(
            task_id, adapter._progress[task_id], None, 0,
            "IN_PROGRESS", None, states,
        )

        # Simulate the tool returning and SQLite committing its result, while
        # the adapter has not yet persisted the completed step.
        dispatched = adapter._tool_executor.execute(
            task_id, "list_directory", plan.steps[0].parameters,
            invocation_id=invocation_id,
        )
        assert dispatched.status == ToolExecutionStatus.SUCCEEDED
        assert len(tools["list_directory"].calls) == 1

        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        recovered = restored_adapter.execute(task_id, plan)

        assert recovered.success is True
        assert len(recovered.step_results) == 2
        assert recovered.step_results[0]["invocation_id"] == invocation_id
        assert len(tools["list_directory"].calls) == 1
        assert len(tools["read_file"].calls) == 1
        assert state.get_execution_progress(task_id)["status"] == "COMPLETED"
    finally:
        close_environment(environment)


def test_revised_plan_preserves_invocation_identity_for_reused_prefix(tmp_path):
    environment = build_environment(tmp_path)
    _state, _, _, tools, adapter, task_id = environment

    try:
        criteria = [
            {
                "id": "tests",
                "type": "pytest",
                "description": "Run the project test suite",
                "parameters": {},
            }
        ]
        original = Plan(
            summary="Original plan",
            verification_criteria=criteria,
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                },
                {
                    "description": "List docs",
                    "action": "list_directory",
                    "parameters": {"path": "docs", "max_entries": 5},
                },
            ],
        )
        revised = Plan(
            summary="Revised plan",
            verification_criteria=criteria,
            steps=[
                original.steps[0],
                {
                    "description": "List source",
                    "action": "list_directory",
                    "parameters": {"path": "src", "max_entries": 5},
                },
            ],
        )

        adapter.set_plan_approval_context(task_id, "plan-approval-0", 0)
        first = adapter.execute(task_id, original)
        assert first.success is True
        first_identity = first.step_results[0]["invocation_id"]

        adapter.set_plan_approval_context(task_id, "plan-approval-1", 1)
        second = adapter.execute(task_id, revised)

        assert second.success is True
        assert second.step_results[0]["invocation_id"] == first_identity
        assert len(tools["list_directory"].calls) == 3
        assert tools["list_directory"].calls[0] == {
            "path": ".", "max_entries": 5
        }
        assert tools["list_directory"].calls[1] == {
            "path": "docs", "max_entries": 5
        }
        assert tools["list_directory"].calls[2] == {
            "path": "src", "max_entries": 5
        }
    finally:
        close_environment(environment)


def test_dataclass_tool_result_survives_restart_and_following_step(tmp_path):
    environment = build_environment(tmp_path)
    active_environment = environment
    state, approvals, recorder, tools, adapter, task_id = environment

    try:
        listing = DirectoryListing(
            path=".",
            entries=(DirectoryEntry(path="src", kind="directory"),),
            truncated=False,
        )
        tools["list_directory"].result_override = listing
        criteria = [
            {
                "id": "tests",
                "type": "pytest",
                "description": "Run the project test suite",
                "parameters": {},
            }
        ]
        first_plan = Plan(
            summary="Persist typed result",
            verification_criteria=criteria,
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                }
            ],
        )
        adapter.set_plan_approval_context(task_id, "typed-plan-0", 0)
        first = adapter.execute(task_id, first_plan)
        assert first.success is True
        assert first.step_results[0]["result"] == listing

        revised_plan = Plan(
            summary="Continue after restart",
            verification_criteria=criteria,
            steps=[
                first_plan.steps[0],
                {
                    "description": "List source",
                    "action": "read_file",
                    "parameters": {"path": "README.md"},
                },
            ],
        )
        # Reopen every SQLite-backed component to prove the result survives
        # a real recorder/state connection restart, not only an Adapter reset.
        database = tmp_path / "agent.db"
        trace_directory = tmp_path / "traces"
        recorder.close()
        approvals.close()
        state.close()

        restarted_state = StateManager(database)
        restarted_approvals = ApprovalManager(
            connection=restarted_state.connection,
            state_manager=restarted_state,
        )
        restarted_recorder = ExecutionRecorder(database, trace_directory)
        restarted_executor = ToolExecutor(
            approval_manager=restarted_approvals,
            execution_recorder=restarted_recorder,
            **{
                name: tool for name, tool in tools.items()
                if name != "git"
            },
            git_tool=tools["git"],
        )
        restored_adapter = ToolExecutorAdapter(
            restarted_executor,
            state_manager=restarted_state,
        )
        active_environment = (
            restarted_state, restarted_approvals, restarted_recorder,
            tools, restored_adapter, task_id,
        )
        restored_adapter.set_plan_approval_context(task_id, "typed-plan-1", 1)

        durable_replay = restarted_executor.execute(
            task_id, "list_directory", first_plan.steps[0].parameters,
            invocation_id=first.step_results[0]["invocation_id"],
            replay_only=True,
        )
        assert durable_replay.status == ToolExecutionStatus.SUCCEEDED
        assert durable_replay.result == listing

        restored = restored_adapter.execute(task_id, revised_plan)

        assert restored.success is True
        assert isinstance(restored.step_results[0]["result"], DirectoryListing)
        assert restored.step_results[0]["result"] == listing
        assert len(tools["list_directory"].calls) == 1
        assert len(tools["read_file"].calls) == 1
        persisted_states = json.loads(
            restarted_state.get_execution_progress(task_id)["steps_json"]
        )
        assert (
            persisted_states[0]["result"]["result"]["$local_agent_result_codec"]
            == "typed-json-v1"
        )
    finally:
        close_environment(active_environment)



def test_legacy_completed_progress_without_invocation_identity_is_blocked(
    tmp_path,
):
    environment = build_environment(tmp_path)
    state, _, _, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Legacy progress must fail closed",
            verification_criteria=[
                {
                    "id": "tests",
                    "type": "pytest",
                    "description": "Run the project test suite",
                    "parameters": {},
                }
            ],
            steps=[
                {
                    "description": "List root",
                    "action": "list_directory",
                    "parameters": {"path": ".", "max_entries": 5},
                }
            ],
        )
        completed = adapter.execute(task_id, plan)
        assert completed.success is True
        assert len(tools["list_directory"].calls) == 1

        progress = state.get_execution_progress(task_id)
        states = json.loads(progress["steps_json"])
        states[0]["result"].pop("invocation_id")
        state.connection.execute(
            """
            UPDATE execution_progress
            SET steps_json = ?
            WHERE task_id = ?
            """,
            (json.dumps(states, ensure_ascii=False), task_id),
        )
        state.connection.commit()

        restored_adapter = ToolExecutorAdapter(
            adapter._tool_executor,
            state_manager=state,
        )
        restored = restored_adapter.execute(task_id, plan)

        assert restored.success is False
        assert restored.errors
        assert "missing fields: invocation_id" in restored.errors[0]
        assert len(tools["list_directory"].calls) == 1
    finally:
        close_environment(environment)


def test_resume_pending_action_blocks_when_prepared_invocation_is_missing(
    tmp_path,
):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, adapter, task_id = environment

    try:
        plan = Plan(
            summary="Create file after approval",
            verification_criteria=[{
                "id": "exists",
                "type": "file_exists",
                "description": "Output exists",
                "parameters": {"path": "result.txt"},
            }],
            steps=[{
                "description": "Create file",
                "action": "create_file",
                "parameters": {"path": "result.txt", "content": "hello"},
            }],
        )

        waiting = adapter.execute(task_id, plan)
        assert waiting.waiting_for_approval is True
        progress = state.get_execution_progress(task_id)
        step_state = json.loads(progress["steps_json"])[0]
        invocation_id = step_state["invocation_id"]

        recorder._connection.execute(
            "DELETE FROM tool_invocations WHERE invocation_id = ?",
            (invocation_id,),
        )
        recorder._connection.commit()
        approvals.approve(waiting.pending_approval_id)

        adapter.clear_progress(task_id)
        resumed = adapter.execute(task_id, plan)

        assert resumed.success is False
        assert "prepared invocation" in resumed.errors[0].lower()
        assert tools["create_file"].calls == []
    finally:
        close_environment(environment)


class RaisingModelReviewer:
    def review(self, plan, result):
        raise RuntimeError("local model reviewer failed")


class RejectingModelReviewer:
    def review(self, plan, result):
        return ReviewResult(
            approved=False,
            feedback="The plan needs revision",
        )


class RaisingRevisionPlanner(StubPlanner):
    def revise_plan(self, task, previous_plan, feedback):
        raise RuntimeError("local model planner revision failed")


def _execute_approved_plan_until_model_failure(
    environment,
    *,
    planner,
    reviewer,
):
    state, approvals, _, tools, adapter, _ = environment
    orchestrator = Orchestrator(
        state_manager=state,
        approval_manager=approvals,
        planner=planner,
        executor=adapter,
        reviewer=reviewer,
        verification_executor=PassingVerificationExecutor(),
    )

    plan_approval = orchestrator.prepare_task("Create a test file")
    approvals.approve(plan_approval.approval_id)

    waiting = orchestrator.execute_approved_plan(plan_approval.approval_id)
    assert waiting.waiting_for_approval is True
    approvals.approve(waiting.pending_approval_id)

    with pytest.raises(RuntimeError, match="local model"):
        orchestrator.execute_approved_plan(plan_approval.approval_id)

    progress = state.get_execution_progress(plan_approval.task_id)
    assert progress is not None
    assert progress["status"] == "COMPLETED"
    assert tools["create_file"].calls == [
        {"path": "test.txt", "content": "test"}
    ]

    # The task is terminal FAILED, so a repeated Orchestrator call is rejected
    # before the adapter can dispatch any previously completed invocation.
    with pytest.raises(ValueError, match="Task is not in a state"):
        orchestrator.execute_approved_plan(plan_approval.approval_id)
    assert tools["create_file"].calls == [
        {"path": "test.txt", "content": "test"}
    ]

    return plan_approval.task_id


def test_reviewer_failure_preserves_completed_execution_evidence(tmp_path):
    environment = build_environment(tmp_path)
    state, approvals, recorder, tools, _adapter, _ = environment

    try:
        task_id = _execute_approved_plan_until_model_failure(
            environment,
            planner=StubPlanner(),
            reviewer=RaisingModelReviewer(),
        )

        progress = state.get_execution_progress(task_id)
        assert progress is not None
        assert progress["status"] == "COMPLETED"
        assert len(recorder.get_executions_for_task(task_id)) == 1

        # Startup recovery classifies FAILED as terminal and does not dispatch.
        from local_agent.recovery_manager import RecoveryManager

        RecoveryManager(state, recorder, approvals).recover()
        assert tools["create_file"].calls == [
            {"path": "test.txt", "content": "test"}
        ]
    finally:
        close_environment(environment)


def test_revision_failure_preserves_completed_execution_evidence(tmp_path):
    environment = build_environment(tmp_path)
    state, _, recorder, tools, _, _ = environment

    try:
        task_id = _execute_approved_plan_until_model_failure(
            environment,
            planner=RaisingRevisionPlanner(),
            reviewer=RejectingModelReviewer(),
        )

        progress = state.get_execution_progress(task_id)
        assert progress is not None
        assert progress["status"] == "COMPLETED"
        assert len(recorder.get_executions_for_task(task_id)) == 1
        assert tools["create_file"].calls == [
            {"path": "test.txt", "content": "test"}
        ]
    finally:
        close_environment(environment)


class QueueModelClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, *, model, messages, **kwargs):
        self.calls.append({"model": model, "messages": messages})
        return self.responses.pop(0)


def test_fake_model_agents_complete_approval_execution_verification_review_flow(
    tmp_path,
):
    environment = build_environment(tmp_path)
    state, approvals, _, tools, adapter, _ = environment
    plan_response = json.dumps({
        "summary": "Create a file",
        "steps": [{
            "description": "Create result file",
            "action": "create_file",
            "parameters": {"path": "result.txt", "content": "hello"},
        }],
        "verification_criteria": [{
            "id": "tests",
            "type": "pytest",
            "description": "Run required tests",
            "required": True,
            "parameters": {},
        }],
    })
    client = QueueModelClient([
        plan_response,
        '{"approved":true,"feedback":"Execution and verification accepted"}',
    ])
    router = ModelRouter({
        "planner": "shared-local-model",
        "reviewer": "shared-local-model",
    })
    orchestrator = Orchestrator(
        state_manager=state,
        approval_manager=approvals,
        planner=ModelPlanner(client, router, ContextManager()),
        executor=adapter,
        reviewer=ModelReviewer(client, router, ContextManager()),
        verification_executor=PassingVerificationExecutor(),
    )

    try:
        plan_approval = orchestrator.prepare_task("Create result.txt")
        assert plan_approval.action_type == "PLAN_APPROVAL"
        assert plan_approval.status.value == "PENDING"
        approvals.approve(plan_approval.approval_id)

        waiting = orchestrator.execute_approved_plan(plan_approval.approval_id)
        assert waiting.waiting_for_approval is True
        assert waiting.pending_approval_id is not None
        assert tools["create_file"].calls == []

        action_approval = approvals.get_approval(waiting.pending_approval_id)
        assert action_approval.action_type == "CREATE_FILE"
        approvals.approve(action_approval.approval_id)

        review = orchestrator.execute_approved_plan(plan_approval.approval_id)

        assert isinstance(review, ReviewResult)
        assert review.approved is True
        assert review.verification_report.all_required_passed is True
        assert state.get_state(plan_approval.task_id) == TaskStatus.SUCCEEDED
        assert tools["create_file"].calls == [
            {"path": "result.txt", "content": "hello"}
        ]
        assert [call["model"] for call in client.calls] == [
            "shared-local-model",
            "shared-local-model",
        ]
    finally:
        close_environment(environment)
