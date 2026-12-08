import hashlib
import json
import sqlite3

import pytest

from local_agent.agents.stubs import StubExecutor, StubPlanner, StubReviewer
from local_agent.agents.tool_executor_adapter import ToolExecutorAdapter
from local_agent.approval_manager import ApprovalManager
from local_agent.execution.recorder import ExecutionRecorder
from local_agent.execution.tool_executor import ToolExecutor
from local_agent.execution.tools.create_file import CreateFileTool
from local_agent.execution.tools.get_diff import GetDiffTool
from local_agent.execution.tools.git import GitTool
from local_agent.execution.tools.list_directory import ListDirectoryTool
from local_agent.execution.tools.read_file import ReadFileTool
from local_agent.execution.tools.run_command import RunCommandTool
from local_agent.execution.tools.run_tests import RunTestsTool
from local_agent.execution.tools.write_file import WriteFileTool
from local_agent.models import ApprovalStatus
from local_agent.models.plan import Plan
from local_agent.recovery_manager import RecoveryError, RecoveryManager
from local_agent.state_manager import StateManager, TaskStatus


@pytest.fixture
def components(tmp_path):
    database_path = tmp_path / "agent.db"
    trace_directory = tmp_path / "traces"

    connection = sqlite3.connect(database_path)

    state_manager = StateManager(connection=connection)

    approval_manager = ApprovalManager(
        connection=connection,
        state_manager=state_manager,
    )

    execution_recorder = ExecutionRecorder(
        database_path,
        trace_directory,
    )

    recovery_manager = RecoveryManager(
        state_manager,
        execution_recorder,
        approval_manager,
    )

    yield state_manager, execution_recorder, recovery_manager

    execution_recorder.close()
    approval_manager.close()
    state_manager.close()
    connection.close()

@pytest.fixture
def running_task(components):
    state_manager, _, _ = components

    task_id = state_manager.create_task("Test recovery")
    state_manager.transition(task_id, TaskStatus.RUNNING)

    return task_id

def test_recovers_successful_execution(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.SUCCEEDED


def test_failed_execution_does_not_fail_task(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.fail_execution(execution_id, "Test error")

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING


def test_running_execution_is_not_recovered(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    recorder.start_execution(running_task)

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING


def test_only_latest_execution_is_considered(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    first_execution = recorder.start_execution(running_task)
    recorder.fail_execution(first_execution, "First attempt failed")

    second_execution = recorder.start_execution(running_task)

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING
    assert recorder.get_status(second_execution) == "RUNNING"


def test_recovery_detects_inconsistent_execution(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    recorder._connection.execute(
        """
        UPDATE execution_events
        SET event_type = 'INVALID_EVENT'
        WHERE execution_id = ?
          AND event_type = 'EXECUTION_FINISHED'
        """,
        (execution_id,),
    )
    recorder._connection.commit()

    with pytest.raises(RecoveryError):
        recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING


def test_recovery_is_idempotent(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    recovery.recover()
    assert state_manager.get_state(running_task) == TaskStatus.SUCCEEDED

    recovery.recover()
    assert state_manager.get_state(running_task) == TaskStatus.SUCCEEDED

def test_running_task_without_executions_remains_running(components):
    state_manager, _, recovery_manager = components

    task_id = state_manager.create_task("Task without execution")
    state_manager.transition(task_id, TaskStatus.RUNNING)

    recovery_manager.recover()

    assert state_manager.get_state(task_id) == TaskStatus.RUNNING

def test_waiting_task_with_pending_approval_remains_waiting(components):
    state_manager, _, recovery_manager = components

    task_id = state_manager.create_task("Task awaiting approval")
    state_manager.transition(task_id, TaskStatus.RUNNING)

    recovery_manager.approval_manager.request_approval(
        task_id,
        "write_file",
        {"path": "example.py"},
    )

    recovery_manager.recover()

    assert state_manager.get_state(task_id) == TaskStatus.WAITING_FOR_APPROVAL

def test_waiting_task_without_pending_approval_is_unresolved(components):
    state_manager, _, recovery_manager = components

    task_id = state_manager.create_task("Task without approval")
    state_manager.transition(task_id, TaskStatus.RUNNING)
    state_manager.transition(task_id, TaskStatus.WAITING_FOR_APPROVAL)

    result = recovery_manager.recover()

    assert state_manager.get_state(task_id) == TaskStatus.WAITING_FOR_APPROVAL
    assert [item.task_id for item in result.unresolved_tasks] == [task_id]
    assert not result.waiting_for_approval_task_ids

def test_running_task_with_pending_approval_is_unresolved(components):
    state_manager, _, recovery_manager = components

    task_id = state_manager.create_task("Inconsistent task")
    state_manager.transition(task_id, TaskStatus.RUNNING)

    recovery_manager.approval_manager.request_approval(
        task_id,
        "write_file",
        {"path": "example.py"},
    )

    state_manager.connection.execute(
        "UPDATE tasks SET status = ? WHERE task_id = ?",
        (TaskStatus.RUNNING.value, task_id),
    )
    state_manager.connection.commit()

    result = recovery_manager.recover()

    assert state_manager.get_state(task_id) == TaskStatus.RUNNING
    assert [item.task_id for item in result.unresolved_tasks] == [task_id]

def test_pending_approval_survives_restart(tmp_path):
    database_path = tmp_path / "agent.db"
    trace_directory = tmp_path / "traces"

    # Первый запуск
    connection = sqlite3.connect(database_path)
    state_manager = StateManager(connection=connection)

    approval_manager = ApprovalManager(
        connection=connection,
        state_manager=state_manager,
    )
    execution_recorder = ExecutionRecorder(
        database_path,
        trace_directory,
    )

    task_id = state_manager.create_task("Persistent approval")
    state_manager.transition(task_id, TaskStatus.RUNNING)

    approval = approval_manager.request_approval(
        task_id,
        "write_file",
        {"path": "example.py"},
    )

    assert state_manager.get_state(task_id) == TaskStatus.WAITING_FOR_APPROVAL

    # Имитируем завершение приложения
    execution_recorder.close()
    approval_manager.close()
    state_manager.close()
    connection.close()

    # Второй запуск — новые соединения и экземпляры менеджеров
    connection = sqlite3.connect(database_path)
    state_manager = StateManager(connection=connection)

    approval_manager = ApprovalManager(
        connection=connection,
        state_manager=state_manager,
    )
    execution_recorder = ExecutionRecorder(
        database_path,
        trace_directory,
    )

    recovery_manager = RecoveryManager(
        state_manager,
        execution_recorder,
        approval_manager,
    )

    try:
        pending = approval_manager.get_pending_approvals(task_id)

        assert len(pending) == 1
        assert pending[0].approval_id == approval.approval_id
        assert pending[0].status == ApprovalStatus.PENDING
        assert (
            state_manager.get_state(task_id)
            == TaskStatus.WAITING_FOR_APPROVAL
        )

        recovery_manager.recover()

        assert (
            state_manager.get_state(task_id)
            == TaskStatus.WAITING_FOR_APPROVAL
        )
    finally:
        execution_recorder.close()
        approval_manager.close()
        state_manager.close()
        connection.close()


def test_latest_failed_execution_does_not_fail_task(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.fail_execution(execution_id, "Test error")

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING


def test_previous_running_execution_is_inconsistent(
    components,
    running_task,
):
    _, recorder, recovery = components

    recorder.start_execution(running_task)
    recorder.start_execution(running_task)

    with pytest.raises(RecoveryError):
        recovery.recover()


def test_failed_execution_followed_by_successful_execution(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    first = recorder.start_execution(running_task)
    recorder.fail_execution(first, "First attempt failed")

    second = recorder.start_execution(running_task)
    recorder.finish_execution(second)

    recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.SUCCEEDED


def test_recovery_detects_unknown_event_type(
    components,
    running_task,
):
    _, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)

    recorder._connection.execute(
        """
        UPDATE execution_events
        SET event_type = 'UNKNOWN_EVENT'
        WHERE execution_id = ?
          AND event_type = 'EXECUTION_STARTED'
        """,
        (execution_id,),
    )
    recorder._connection.commit()

    with pytest.raises(RecoveryError, match="Unknown event type"):
        recovery.recover()


def test_previous_successful_execution_is_inconsistent(
    components,
    running_task,
):
    _, recorder, recovery = components

    first = recorder.start_execution(running_task)
    recorder.finish_execution(first)

    recorder.start_execution(running_task)

    with pytest.raises(RecoveryError):
        recovery.recover()



def test_recover_returns_classification_for_multiple_tasks(components):
    state_manager, recorder, recovery = components

    created_task = state_manager.create_task("Created without approval")

    running_without_execution = state_manager.create_task(
        "Running without execution"
    )
    state_manager.transition(running_without_execution, TaskStatus.RUNNING)

    running_failed = state_manager.create_task("Running after failed attempt")
    state_manager.transition(running_failed, TaskStatus.RUNNING)
    failed_execution = recorder.start_execution(running_failed)
    recorder.fail_execution(failed_execution, "Attempt failed")

    running_incomplete = state_manager.create_task(
        "Running with incomplete execution"
    )
    state_manager.transition(running_incomplete, TaskStatus.RUNNING)
    recorder.start_execution(running_incomplete)

    waiting_task = state_manager.create_task("Waiting for two approvals")
    state_manager.transition(waiting_task, TaskStatus.RUNNING)
    first_approval = recovery.approval_manager.request_approval(
        waiting_task,
        "write_file",
        {"path": "first.txt"},
    )
    second_approval = recovery.approval_manager.request_approval(
        waiting_task,
        "write_file",
        {"path": "second.txt"},
    )

    successful_task = state_manager.create_task("Successfully completed")
    state_manager.transition(successful_task, TaskStatus.RUNNING)
    successful_execution = recorder.start_execution(successful_task)
    recorder.finish_execution(successful_execution)

    result = recovery.recover()

    assert result.recovered_task_ids == (successful_task,)
    assert result.waiting_for_approval_task_ids == ()
    assert {
        item.task_id: (item.status, item.reason)
        for item in result.unresolved_tasks
    } == {
        created_task: (
            TaskStatus.CREATED,
            "Task is still CREATED without an approved plan.",
        ),
        waiting_task: (
            TaskStatus.WAITING_FOR_APPROVAL,
            "Pending approval is not a valid initial plan approval.",
        ),
        running_without_execution: (
            TaskStatus.RUNNING,
            ("Task is RUNNING but has no recorded executions; "
            "its outcome cannot be inferred."),
        ),
        running_failed: (
            TaskStatus.RUNNING,
            ("The latest execution is FAILED; a failed attempt does "
            "not prove that the task itself is terminal."),
        ),
        running_incomplete: (
            TaskStatus.RUNNING,
            ("The latest execution is still RUNNING; its external "
            "effect may be incomplete or uncertain."),
        ),
    }
    assert len(
        recovery.approval_manager.get_pending_approvals(waiting_task)
    ) == 2
    assert {
        first_approval.approval_id,
        second_approval.approval_id,
    } == {
        approval.approval_id
        for approval in recovery.approval_manager.get_pending_approvals(
            waiting_task
        )
    }


def test_recover_reports_pending_approvals_on_non_waiting_task_as_unresolved(
    components,
):
    state_manager, _, recovery = components

    task_id = state_manager.create_task("Inconsistent pending approval")
    state_manager.transition(task_id, TaskStatus.RUNNING)
    approval = recovery.approval_manager.request_approval(
        task_id,
        "write_file",
        {"path": "example.txt"},
    )

    state_manager.connection.execute(
        "UPDATE tasks SET status = ? WHERE task_id = ?",
        (TaskStatus.CREATED.value, task_id),
    )
    state_manager.connection.commit()

    result = recovery.recover()

    assert result.unresolved_tasks[0].task_id == task_id
    assert "conflict" in result.unresolved_tasks[0].reason
    assert recovery.approval_manager.get_approval(
        approval.approval_id
    ).status == ApprovalStatus.PENDING


def test_recovery_error_for_invalid_execution_includes_task_id(
    components,
    running_task,
):
    _, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)
    recorder._connection.execute(
        """
        UPDATE execution_events
        SET event_type = 'INVALID_EVENT'
        WHERE execution_id = ?
          AND event_type = 'EXECUTION_FINISHED'
        """,
        (execution_id,),
    )
    recorder._connection.commit()

    with pytest.raises(
        RecoveryError,
        match=f"Task {running_task}: Unknown event type",
    ):
        recovery.recover()


def test_recover_second_call_does_not_report_recovered_task_again(
    components,
    running_task,
):
    state_manager, recorder, recovery = components

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    executions_before = recorder.get_executions_for_task(running_task)
    events_before = recorder.get_events(execution_id)

    first_result = recovery.recover()
    second_result = recovery.recover()

    assert first_result.recovered_task_ids == (running_task,)
    assert second_result.recovered_task_ids == ()
    assert state_manager.get_state(running_task) == TaskStatus.SUCCEEDED
    assert recorder.get_executions_for_task(running_task) == executions_before
    assert recorder.get_events(execution_id) == events_before



def test_recovery_does_not_change_terminal_tasks(components):
    state_manager, _, recovery = components

    terminal_statuses = {}
    for status in (
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    ):
        task_id = state_manager.create_task(
            f"Already terminal: {status.value}"
        )
        state_manager.transition(task_id, TaskStatus.RUNNING)
        state_manager.transition(task_id, status)
        terminal_statuses[task_id] = status

    result = recovery.recover()

    assert result.recovered_task_ids == ()
    assert {
        task_id: state_manager.get_state(task_id)
        for task_id in terminal_statuses
    } == terminal_statuses



def test_recovery_does_not_invoke_agents_or_tools(
    monkeypatch,
    components,
    running_task,
):
    _, recorder, recovery = components

    def fail_if_called(*args, **kwargs):
        pytest.fail("Recovery must not invoke agents or execution tools")

    monkeypatch.setattr(StubPlanner, "create_plan", fail_if_called)
    monkeypatch.setattr(StubPlanner, "revise_plan", fail_if_called)
    monkeypatch.setattr(StubExecutor, "execute", fail_if_called)
    monkeypatch.setattr(ToolExecutorAdapter, "execute", fail_if_called)
    monkeypatch.setattr(StubReviewer, "review", fail_if_called)
    monkeypatch.setattr(ToolExecutor, "execute", fail_if_called)

    for tool_class in (
        CreateFileTool,
        GetDiffTool,
        ListDirectoryTool,
        ReadFileTool,
        RunCommandTool,
        RunTestsTool,
        WriteFileTool,
    ):
        monkeypatch.setattr(tool_class, "execute", fail_if_called)

    for method_name in (
        "status",
        "branch",
        "head",
        "branches",
        "log",
        "diff",
        "staged_diff",
        "changed_files",
        "prepare_mutation",
        "capture_mutation_snapshot",
        "mutation_lock",
    ):
        monkeypatch.setattr(GitTool, method_name, fail_if_called)

    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    result = recovery.recover()

    assert result.recovered_task_ids == (running_task,)


def test_recovery_keeps_prior_success_when_later_task_history_is_invalid(
    components,
):
    state_manager, recorder, recovery = components

    successful_task = state_manager.create_task("Successful task")
    state_manager.transition(successful_task, TaskStatus.RUNNING)
    successful_execution = recorder.start_execution(successful_task)
    recorder.finish_execution(successful_execution)

    invalid_task = state_manager.create_task("Task with invalid history")
    state_manager.transition(invalid_task, TaskStatus.RUNNING)
    invalid_execution = recorder.start_execution(invalid_task)
    recorder.finish_execution(invalid_execution)

    recorder._connection.execute(
        """
        UPDATE execution_events
        SET event_type = 'INVALID_EVENT'
        WHERE execution_id = ?
          AND event_type = 'EXECUTION_FINISHED'
        """,
        (invalid_execution,),
    )
    recorder._connection.commit()

    with pytest.raises(
        RecoveryError,
        match=f"Task {invalid_task}: Unknown event type",
    ):
        recovery.recover()

    assert state_manager.get_state(successful_task) == TaskStatus.SUCCEEDED
    assert state_manager.get_state(invalid_task) == TaskStatus.RUNNING



def test_durable_plan_progress_prevents_recovering_single_tool_as_task_success(
    components,
    running_task,
):
    state_manager, recorder, recovery = components
    execution_id = recorder.start_execution(running_task)
    recorder.finish_execution(execution_id)

    plan = Plan(
        summary="Plan with a completed first step",
        verification_criteria=[
            {
                "id": "tests",
                "type": "pytest",
                "description": "Run tests",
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
    plan_json = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    plan_hash = hashlib.sha256(plan_json.encode("utf-8")).hexdigest()
    step_signature = [
        "list_directory",
        json.dumps(
            {"path": ".", "max_entries": 5},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
    ]
    source_approval = recovery.approval_manager.request_approval(
        running_task,
        "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )
    recovery.approval_manager.approve(source_approval.approval_id)

    state_manager.save_execution_progress(
        running_task,
        {
            "approval_id": source_approval.approval_id,
            "revision": 0,
            "plan_json": plan_json,
            "plan_hash": plan_hash,
            "next_step": 1,
            "steps_json": json.dumps(
                [
                    {
                        "status": "COMPLETED",
                        "signature": step_signature,
                        "result": {
                            "step_index": 0,
                            "description": "List root",
                            "action": "list_directory",
                            "parameters": {"path": ".", "max_entries": 5},
                            "execution_id": execution_id,
                            "invocation_id": "durable-invocation",
                            "result": {"entries": []},
                        },
                    }
                ],
                sort_keys=True,
                separators=(",", ":"),
            ),
            "status": "COMPLETED",
            "pending_approval_id": None,
        },
    )

    result = recovery.recover()

    assert state_manager.get_state(running_task) == TaskStatus.RUNNING
    assert result.recovered_task_ids == ()
    assert len(result.unresolved_tasks) == 1
    assert "explicit user action" in result.unresolved_tasks[0].reason


def _save_recovery_progress(
    state_manager, task_id, approval, plan, *,
    status, pending_approval_id=None, execution_recorder=None,
):
    plan_json = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    plan_hash = hashlib.sha256(plan_json.encode("utf-8")).hexdigest()
    step = plan.steps[0]
    signature = [
        step.action,
        json.dumps(
            step.parameters, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"),
        ),
    ]
    if status == "COMPLETED":
        next_step = 1
        step_state = {
            "status": "COMPLETED",
            "signature": signature,
            "result": {
                "step_index": 0,
                "description": step.description,
                "action": step.action,
                "parameters": step.parameters,
                "execution_id": "test-execution",
                "invocation_id": "test-invocation",
                "result": {"ok": True},
            },
        }
    else:
        next_step = 0
        step_state = {
            "status": (
                "WAITING_FOR_APPROVAL" if status == "WAITING_FOR_APPROVAL"
                else "IN_PROGRESS" if status == "IN_PROGRESS"
                else "NOT_STARTED"
            ),
            "signature": signature,
            "invocation_id": "test-invocation",
            "result": None,
        }
    if status == "WAITING_FOR_APPROVAL" and execution_recorder is not None:
        execution_recorder.prepare_invocation(
            task_id, "test-invocation", step.action, step.parameters
        )
    state_manager.save_execution_progress(task_id, {
        "approval_id": approval.approval_id,
        "revision": approval.parameters["revision"],
        "plan_json": plan_json,
        "plan_hash": plan_hash,
        "next_step": next_step,
        "steps_json": json.dumps([step_state]),
        "status": status,
        "pending_approval_id": pending_approval_id,
    })

def _recovery_plan():
    return Plan(
        summary="Recoverable plan",
        steps=[{
            "description": "Write output",
            "action": "write_file",
            "parameters": {"path": "out.txt", "content": "safe"},
        }],
        verification_criteria=[{
            "id": "exists",
            "type": "file_exists",
            "description": "Output exists",
            "parameters": {"path": "out.txt"},
        }],
    )


def test_recovery_accepts_initial_pending_plan_approval(components):
    state, _, recovery = components
    task_id = state.create_task("Initial pending plan")
    plan = _recovery_plan()
    approval = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )

    result = recovery.recover()

    assert result.waiting_for_approval_task_ids == (task_id,)
    assert result.unresolved_tasks == ()
    assert recovery.approval_manager.get_approval(
        approval.approval_id
    ).status == ApprovalStatus.PENDING


def test_recovery_accepts_pending_action_approval_with_durable_waiting_progress(
    components,
):
    state, recorder, recovery = components
    task_id = state.create_task("Waiting action")
    plan = _recovery_plan()
    plan_approval = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )
    recovery.approval_manager.approve(plan_approval.approval_id)
    action = recovery.approval_manager.request_approval(
        task_id, "WRITE_FILE", {"path": "out.txt", "content": "safe"},
    )
    _save_recovery_progress(
        state, task_id, plan_approval, plan,
        status="WAITING_FOR_APPROVAL",
        pending_approval_id=action.approval_id,
        execution_recorder=recorder,
    )

    result = recovery.recover()

    assert result.waiting_for_approval_task_ids == (task_id,)
    assert result.unresolved_tasks == ()


def test_recovery_keeps_in_progress_pending_action_crash_window_unresolved(
    components,
):
    state, _, recovery = components
    task_id = state.create_task("Crash during dispatch")
    plan = _recovery_plan()
    plan_approval = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )
    recovery.approval_manager.approve(plan_approval.approval_id)
    action = recovery.approval_manager.request_approval(
        task_id, "WRITE_FILE", {"path": "out.txt", "content": "safe"},
    )
    _save_recovery_progress(
        state, task_id, plan_approval, plan, status="IN_PROGRESS",
    )

    result = recovery.recover()

    assert result.waiting_for_approval_task_ids == ()
    assert len(result.unresolved_tasks) == 1
    assert "uncertain" in result.unresolved_tasks[0].reason.lower()
    assert recovery.approval_manager.get_approval(
        action.approval_id
    ).status == ApprovalStatus.PENDING


def test_recovery_accepts_next_plan_revision_after_completed_progress(
    components,
):
    state, _, recovery = components
    task_id = state.create_task("Next plan revision")
    previous_plan = _recovery_plan()
    previous = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": previous_plan.model_dump(mode="json"), "revision": 0},
    )
    recovery.approval_manager.approve(previous.approval_id)
    _save_recovery_progress(
        state, task_id, previous, previous_plan, status="COMPLETED",
    )
    revised_plan = Plan.model_validate(previous_plan.model_dump(mode="json"))
    revised = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": revised_plan.model_dump(mode="json"), "revision": 1},
    )

    result = recovery.recover()

    assert result.waiting_for_approval_task_ids == (task_id,)
    assert result.unresolved_tasks == ()
    assert revised.status == ApprovalStatus.PENDING


def test_recovery_blocks_waiting_action_when_prepared_invocation_is_missing(
    components,
):
    state, _, recovery = components
    task_id = state.create_task("Missing prepared invocation")
    plan = _recovery_plan()
    plan_approval = recovery.approval_manager.request_approval(
        task_id, "PLAN_APPROVAL",
        {"plan": plan.model_dump(mode="json"), "revision": 0},
    )
    recovery.approval_manager.approve(plan_approval.approval_id)
    action = recovery.approval_manager.request_approval(
        task_id, "WRITE_FILE", {"path": "out.txt", "content": "safe"},
    )
    _save_recovery_progress(
        state, task_id, plan_approval, plan,
        status="WAITING_FOR_APPROVAL",
        pending_approval_id=action.approval_id,
    )

    result = recovery.recover()

    assert result.waiting_for_approval_task_ids == ()
    assert len(result.unresolved_tasks) == 1
    assert "prepared invocation" in result.unresolved_tasks[0].reason.lower()
