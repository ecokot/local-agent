from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import local_agent
from local_agent.models.agent import ExecutionResult
from local_agent.models.approval import Approval, ApprovalStatus
from local_agent.models.execution import Execution, ExecutionStatus
from local_agent.models.plan import Plan
from local_agent.state_manager import TaskStatus
from local_agent.user_interface import UserInterface

TASK_ID = "00000000-0000-0000-0000-000000000001"


def make_plan_approval(task_id: str = "task-id") -> Approval:
    plan = Plan(
        summary="Create output",
        steps=[{
            "description": "Create output file",
            "action": "create_file",
            "parameters": {"path": "output.txt", "api_token": "secret-value"},
        }],
        verification_criteria=[{
            "id": "output-file",
            "type": "file_exists",
            "description": "Убедиться, что output.txt существует",
            "parameters": {"path": "output.txt"},
        }],
    )
    return Approval(
        approval_id="plan-approval",
        task_id=task_id,
        action_type="PLAN_APPROVAL",
        parameters={"plan": plan.model_dump(mode="json"), "revision": 0},
        parameters_hash="hash",
        status=ApprovalStatus.PENDING,
        created_at=datetime.now(UTC),
        decided_at=None,
    )


class FakeStateManager:
    def __init__(self, tasks=None):
        self.tasks = tasks or []

    def get_tasks(self):
        return self.tasks

    def get_task(self, task_id):
        if task_id not in {"task-id", TASK_ID}:
            raise ValueError(f"Unknown task: {task_id}")
        return SimpleNamespace(
            task_id=task_id,
            description="A saved task",
            status=TaskStatus.WAITING_FOR_APPROVAL,
        )

    def get_state(self, task_id):
        return TaskStatus.WAITING_FOR_APPROVAL

    def get_review_history(self, task_id):
        return []

    def get_execution_progress(self, task_id):
        return None


class FakeApprovalManager:
    def __init__(self, pending=None):
        self.pending = pending
        self.approved = []
        self.rejected = []
        self.cancelled = []

    def approve(self, approval_id):
        self.approved.append(approval_id)

    def reject(self, approval_id):
        self.rejected.append(approval_id)

    def cancel(self, approval_id):
        self.cancelled.append(approval_id)

    def get_approval(self, approval_id):
        return self.pending

    def get_pending_approvals(self, task_id):
        return []


class FakeOrchestrator:
    def __init__(self, result=None, tasks=None):
        self.state_manager = FakeStateManager(tasks)
        self.result = result or SimpleNamespace(output="", errors=["failed"])
        self.prepared = []
        self.executions = []
        self.rejected_plans = []
        self.cleared = []

    def get_continuation_context(self, task_id):
        return getattr(self, "continuation_context", {
            "available": False, "reason": "Continuation is not configured."
        })

    def prepare_task(self, description):
        self.prepared.append(description)
        return make_plan_approval()

    def reject_plan(self, approval_id):
        self.rejected_plans.append(approval_id)

    def execute_approved_plan(self, approval_id):
        self.executions.append(approval_id)
        return self.result

    def clear_execution_progress(self, task_id):
        self.cleared.append(task_id)


def test_show_plan_displays_verification_criteria(capsys) -> None:
    approval = make_plan_approval()

    UserInterface._show_plan(approval)

    output = capsys.readouterr().out
    assert "Критерии проверки:" in output
    assert "[output-file]" in output
    assert "Убедиться, что output.txt существует" in output
    assert "file_exists" in output
    assert "обязательный" in output
    assert "secret-value" not in output
    assert "Параметры:" not in output


def test_main_menu_lists_empty_tasks_and_exits(monkeypatch, capsys) -> None:
    answers = iter(["2", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(
        FakeOrchestrator(),
        FakeApprovalManager(),
    )

    ui.run()

    output = capsys.readouterr().out
    assert "Новая задача" in output
    assert "Список задач пуст." in output
    assert "Выход." in output



def test_task_list_displays_id_description_and_status(monkeypatch, capsys) -> None:
    task = SimpleNamespace(
        task_id=TASK_ID,
        description="A saved task",
        status=TaskStatus.SUCCEEDED,
    )
    answers = iter(["2", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(
        FakeOrchestrator(tasks=[task]),
        FakeApprovalManager(),
    )

    ui.run()

    output = capsys.readouterr().out
    assert TASK_ID in output
    assert "A saved task" in output
    assert "SUCCEEDED" in output


def test_invalid_menu_input_is_reprompted(monkeypatch, capsys) -> None:
    answers = iter(["", "unknown", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(FakeOrchestrator(), FakeApprovalManager())

    ui.run()

    assert capsys.readouterr().out.count("Неизвестная команда") == 2


def test_create_task_uses_existing_plan_approval_flow(monkeypatch) -> None:
    answers = iter(["1", "do something", "y", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    approvals = FakeApprovalManager()
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert orchestrator.prepared == ["do something"]
    assert approvals.approved == ["plan-approval"]
    assert orchestrator.executions == ["plan-approval"]
    assert orchestrator.rejected_plans == []


def test_invalid_plan_answer_does_not_reject_or_approve(monkeypatch) -> None:
    answers = iter(["1", "do something", "maybe", "y", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    approvals = FakeApprovalManager()
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert approvals.approved == ["plan-approval"]
    assert orchestrator.rejected_plans == []
    assert len(orchestrator.executions) == 1


def test_action_approval_reprompts_and_requires_explicit_cancel(
    monkeypatch,
    capsys,
) -> None:
    pending = SimpleNamespace(
        approval_id="action-approval",
        task_id="task-id",
        action_type="write_file",
        parameters={"path": "output.txt"},
        created_at=datetime.now(UTC),
    )
    answers = iter(["1", "do something", "y", "?", "c", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator(
        ExecutionResult(
            success=False,
            waiting_for_approval=True,
            pending_approval_id="action-approval",
        )
    )
    approvals = FakeApprovalManager(pending)
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert approvals.approved == ["plan-approval"]
    assert approvals.rejected == []
    assert approvals.cancelled == ["action-approval"]
    assert orchestrator.executions == ["plan-approval"]
    assert "Введите y, n или c." in capsys.readouterr().out


@pytest.mark.parametrize("interrupt", [EOFError, KeyboardInterrupt])
def test_interrupt_during_action_approval_does_not_decide_pending_action(
    monkeypatch,
    interrupt,
) -> None:
    pending = SimpleNamespace(
        approval_id="action-approval",
        task_id="task-id",
        action_type="write_file",
        parameters={"path": "output.txt"},
        created_at=datetime.now(UTC),
    )
    answers = iter(["1", "do something", "y"])
    calls = 0

    def read_input(_prompt):
        nonlocal calls
        calls += 1
        if calls <= 3:
            return next(answers)
        raise interrupt

    monkeypatch.setattr("builtins.input", read_input)
    orchestrator = FakeOrchestrator(
        ExecutionResult(
            success=False,
            waiting_for_approval=True,
            pending_approval_id="action-approval",
        )
    )
    approvals = FakeApprovalManager(pending)
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert approvals.approved == ["plan-approval"]
    assert approvals.rejected == []
    assert approvals.cancelled == []
    assert orchestrator.executions == ["plan-approval"]


def test_interrupt_at_main_menu_exits_without_creating_task(monkeypatch) -> None:
    monkeypatch.setattr(
        "builtins.input",
        lambda _: (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    orchestrator = FakeOrchestrator()
    ui = UserInterface(orchestrator, FakeApprovalManager())

    ui.run()

    assert orchestrator.prepared == []
    assert orchestrator.executions == []


def test_task_details_are_read_only_and_handle_missing_history(
    monkeypatch,
    capsys,
) -> None:
    orchestrator = FakeOrchestrator()
    approvals = FakeApprovalManager()
    recorder = SimpleNamespace(
        get_executions_for_task=lambda _task_id: [],
    )
    answers = iter(["3", TASK_ID, "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(orchestrator, approvals, recorder)

    ui.run()

    output = capsys.readouterr().out
    assert "A saved task" in output
    assert "История ревью:" in output
    assert "Записей ревью нет." in output
    assert "Сохранённый прогресс отсутствует." in output
    assert "Ожидающих подтверждений нет." in output
    assert "Выполнений нет." in output
    assert approvals.approved == []
    assert approvals.rejected == []
    assert approvals.cancelled == []
    assert orchestrator.executions == []


def test_task_details_show_pending_approval_without_deciding_it(
    monkeypatch,
    capsys,
) -> None:
    pending = SimpleNamespace(
        approval_id="pending-action",
        task_id="task-id",
        action_type="write_file",
        parameters={"path": "safe.txt", "api_token": "do-not-show"},
        created_at=datetime.now(UTC),
    )
    approvals = FakeApprovalManager(pending)
    approvals.get_pending_approvals = lambda _task_id: [pending]
    orchestrator = FakeOrchestrator()
    recorder = SimpleNamespace(get_executions_for_task=lambda _task_id: [])
    answers = iter(["3", TASK_ID, "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(orchestrator, approvals, recorder)

    ui.run()

    output = capsys.readouterr().out
    assert "write_file" in output
    assert "***REDACTED***" in output
    assert "do-not-show" not in output
    assert approvals.approved == []
    assert approvals.rejected == []
    assert approvals.cancelled == []
    assert orchestrator.executions == []



def test_empty_task_description_does_not_create_task(monkeypatch) -> None:
    answers = iter(["1", "   ", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()

    UserInterface(orchestrator, FakeApprovalManager()).run()

    assert orchestrator.prepared == []


@pytest.mark.parametrize("interrupt", [EOFError, KeyboardInterrupt])
def test_interrupt_during_plan_decision_leaves_plan_pending(
    monkeypatch,
    interrupt,
) -> None:
    answers = iter(["1", "do something"])
    calls = 0

    def read_input(_prompt):
        nonlocal calls
        calls += 1
        if calls <= 2:
            return next(answers)
        raise interrupt

    monkeypatch.setattr("builtins.input", read_input)
    orchestrator = FakeOrchestrator()
    approvals = FakeApprovalManager()

    UserInterface(orchestrator, approvals).run()

    assert orchestrator.prepared == ["do something"]
    assert approvals.approved == []
    assert approvals.rejected == []
    assert approvals.cancelled == []
    assert orchestrator.executions == []


def test_task_details_show_review_progress_and_safe_execution_errors(
    monkeypatch,
    capsys,
) -> None:
    task_id = TASK_ID
    orchestrator = FakeOrchestrator()
    orchestrator.state_manager.get_review_history = lambda _task_id: [{
        "revision": 1,
        "approved": False,
        "feedback": "Add a test",
        "created_at": "2026-12-07T10:00:00+00:00",
    }]
    orchestrator.state_manager.get_execution_progress = lambda _task_id: {
        "status": "WAITING_FOR_APPROVAL",
        "revision": 1,
        "next_step": 2,
        "updated_at": "2026-12-07T10:01:00+00:00",
        "steps_json": '[{"output":"must-not-be-shown"}]',
    }
    recorder = SimpleNamespace(
        get_executions_for_task=lambda _task_id: [
            Execution(
                execution_id="execution-id",
                task_id=task_id,
                status=ExecutionStatus.FAILED,
                started_at="2026-12-07T10:00:00+00:00",
                finished_at="2026-12-07T10:02:00+00:00",
            )
        ],
        get_events=lambda _execution_id: [
            SimpleNamespace(
                event_type="EXECUTION_FAILED",
                timestamp="2026-12-07T10:02:00+00:00",
                data={"error": "must-not-be-shown"},
            )
        ],
    )
    answers = iter(["3", task_id, "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    UserInterface(
        orchestrator,
        FakeApprovalManager(),
        recorder,
    ).run()

    output = capsys.readouterr().out
    assert "Add a test" in output
    assert "WAITING_FOR_APPROVAL" in output
    assert "Следующий шаг: 2" in output
    assert "execution-id" in output
    assert "EXECUTION_FAILED" in output
    assert "must-not-be-shown" not in output
    assert "steps_json" not in output



def patch_application_startup(monkeypatch, recovery_fails=False):
    events = []
    recorder_instance = object()

    class FakePath:
        def __init__(self, *parts):
            self.parts = parts

        def resolve(self):
            return self

        @property
        def parents(self):
            return [self, self, self]

        def __truediv__(self, part):
            return FakePath(*self.parts, part)

        def mkdir(self, *args, **kwargs):
            return None

    class FakeStateManager:
        connection = object()

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeApprovalManager:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeExecutionRecorder:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return recorder_instance

        def __exit__(self, *args):
            return None

    class FakeRecoveryManager:
        def __init__(self, **kwargs):
            pass

        def recover(self):
            events.append("recovery")
            if recovery_fails:
                raise RuntimeError("recovery failed")
            return SimpleNamespace(unresolved_tasks=[])

    class FakeModelClient:
        def __init__(self, **kwargs):
            pass

        def close(self):
            pass

    class FakeUserInterface:
        def __init__(self, **kwargs):
            events.append("ui-created")
            assert kwargs["execution_recorder"] is recorder_instance

        def run(self):
            events.append("ui-run")

    settings = SimpleNamespace(
        base_url="http://localhost:1235/v1",
        api_key="test-key",
        timeout=120.0,
        models={"planner": "test-model", "reviewer": "test-model"},
    )
    fake_paths = SimpleNamespace(
        database_path=FakePath("database", "agent.db"),
        trace_directory=FakePath("traces"),
        workspace_path=FakePath("workspace"),
        create_directories=lambda: None,
    )
    monkeypatch.setattr(
        local_agent.ApplicationPaths,
        "defaults",
        classmethod(lambda cls, _project_root: fake_paths),
    )
    monkeypatch.setattr(local_agent, "Path", FakePath)
    monkeypatch.setattr(local_agent, "StateManager", FakeStateManager)
    monkeypatch.setattr(local_agent, "ApprovalManager", FakeApprovalManager)
    monkeypatch.setattr(local_agent, "ExecutionRecorder", FakeExecutionRecorder)
    monkeypatch.setattr(local_agent, "RecoveryManager", FakeRecoveryManager)
    monkeypatch.setattr(
        local_agent.ModelSettings,
        "from_env",
        classmethod(lambda cls: settings),
    )
    monkeypatch.setattr(local_agent, "ModelClient", FakeModelClient)
    monkeypatch.setattr(local_agent, "ModelRouter", lambda models: object())
    monkeypatch.setattr(
        local_agent,
        "_build_orchestrator",
        lambda **kwargs: object(),
    )
    monkeypatch.setattr(local_agent, "UserInterface", FakeUserInterface)
    return events


@pytest.mark.parametrize("recovery_fails", [False, True])
def test_startup_recovery_precedes_ui_and_blocks_ui_on_error(
    monkeypatch,
    recovery_fails,
) -> None:
    events = patch_application_startup(monkeypatch, recovery_fails)

    if recovery_fails:
        with pytest.raises(RuntimeError, match="recovery failed"):
            local_agent.main([])
        assert events == ["recovery"]
    else:
        local_agent.main([])
        assert events == ["recovery", "ui-created", "ui-run"]


def test_invalid_and_unknown_task_ids_are_handled(monkeypatch, capsys) -> None:
    answers = iter([
        "3", "not-a-uuid", "3",
        "00000000-0000-0000-0000-000000000000", "5",
    ])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    ui = UserInterface(FakeOrchestrator(), FakeApprovalManager())

    ui.run()

    output = capsys.readouterr().out
    assert "Некорректный ID задачи" in output
    assert "не найдена" in output


def test_explicit_continuation_approves_pending_plan_and_uses_saved_id(
    monkeypatch,
):
    approval = make_plan_approval(TASK_ID)
    answers = iter(["4", TASK_ID, "y", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    orchestrator.continuation_context = {
        "available": True, "kind": "plan",
        "plan_approval": approval, "task": orchestrator.state_manager.get_task(TASK_ID),
    }
    approvals = FakeApprovalManager(approval)
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert approvals.approved == [approval.approval_id]
    assert orchestrator.executions == [approval.approval_id]


def test_continuation_does_not_execute_when_user_declines(monkeypatch):
    approval = make_plan_approval(TASK_ID)
    answers = iter(["4", TASK_ID, "n", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    orchestrator.continuation_context = {
        "available": True, "kind": "plan", "plan_approval": approval,
        "task": orchestrator.state_manager.get_task(TASK_ID),
    }
    approvals = FakeApprovalManager(approval)
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    assert approvals.approved == []
    assert orchestrator.executions == []
    assert orchestrator.rejected_plans == [approval.approval_id]


def test_continuation_of_action_approval_masks_parameters(monkeypatch, capsys):
    plan_approval = make_plan_approval(TASK_ID)
    action = SimpleNamespace(
        approval_id="action-approval", task_id=TASK_ID,
        action_type="write_file",
        parameters={"path": "out.txt", "api_token": "must-not-appear"},
    )
    answers = iter(["4", TASK_ID, "y", "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    orchestrator.continuation_context = {
        "available": True, "kind": "action",
        "plan_approval": plan_approval, "action_approval": action,
        "task": orchestrator.state_manager.get_task(TASK_ID),
    }
    approvals = FakeApprovalManager(action)
    ui = UserInterface(orchestrator, approvals)

    ui.run()

    output = capsys.readouterr().out
    assert "must-not-appear" not in output
    assert "***REDACTED***" in output
    assert approvals.approved == ["action-approval"]
    assert orchestrator.executions == [plan_approval.approval_id]


def test_unavailable_continuation_does_not_execute(monkeypatch, capsys):
    answers = iter(["4", TASK_ID, "5"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    orchestrator = FakeOrchestrator()
    orchestrator.continuation_context = {
        "available": False, "reason": "uncertain invocation"
    }
    ui = UserInterface(orchestrator, FakeApprovalManager())

    ui.run()

    assert "uncertain invocation" in capsys.readouterr().out
    assert orchestrator.executions == []
