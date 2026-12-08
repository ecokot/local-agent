import hashlib
import json
from dataclasses import dataclass
from typing import ClassVar

from local_agent.approval_manager import ApprovalManager
from local_agent.execution.models import ExecutionEventType
from local_agent.execution.recorder import (
    ExecutionRecorder,
    ExecutionRecorderError,
)
from local_agent.models import ApprovalStatus, ExecutionStatus
from local_agent.models.plan import Plan
from local_agent.state_manager import StateManager, TaskStatus


class RecoveryError(Exception):
    """Raised when recovery data is inconsistent."""


@dataclass(frozen=True, slots=True)
class UnresolvedTask:
    """A task whose saved state does not prove a safe terminal outcome."""

    task_id: str
    status: TaskStatus
    reason: str


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    """Summary of the task states classified during recovery."""

    recovered_task_ids: tuple[str, ...]
    waiting_for_approval_task_ids: tuple[str, ...]
    unresolved_tasks: tuple[UnresolvedTask, ...]


class RecoveryManager:
    TERMINAL_EVENTS: ClassVar[dict[ExecutionStatus, str]] = {
        ExecutionStatus.SUCCEEDED: ExecutionEventType.EXECUTION_FINISHED,
        ExecutionStatus.FAILED: ExecutionEventType.EXECUTION_FAILED,
    }

    def __init__(
        self,
        state_manager: StateManager,
        execution_recorder: ExecutionRecorder,
        approval_manager: ApprovalManager,
    ) -> None:
        self.state_manager = state_manager
        self.execution_recorder = execution_recorder
        self.approval_manager = approval_manager

    def _validate_execution(self, execution, is_latest: bool) -> None:
        execution_id = execution.execution_id
        status = execution.status

        events = self.execution_recorder.get_events(execution_id)

        allowed_events = {
            ExecutionEventType.EXECUTION_STARTED,
            ExecutionEventType.EXECUTION_FINISHED,
            ExecutionEventType.EXECUTION_FAILED,
        }

        if any(event.event_type not in allowed_events for event in events):
            raise RecoveryError(
                f"Unknown event type in execution {execution_id}"
            )

        if not events:
            raise RecoveryError(
                f"Execution {execution_id} has no events"
            )

        start_events = [
            event
            for event in events
            if event.event_type == ExecutionEventType.EXECUTION_STARTED
        ]

        terminal_events = [
            event.event_type
            for event in events
            if event.event_type in (
                ExecutionEventType.EXECUTION_FINISHED,
                ExecutionEventType.EXECUTION_FAILED,
            )
        ]

        if (
            len(start_events) != 1
            or events[0].event_type != ExecutionEventType.EXECUTION_STARTED
        ):
            raise RecoveryError(
                f"Invalid start event history for execution {execution_id}"
            )

        if status == ExecutionStatus.RUNNING:
            if terminal_events or not is_latest:
                raise RecoveryError(
                    f"Inconsistent RUNNING execution {execution_id}"
                )
            return

        expected_event = self.TERMINAL_EVENTS.get(status)

        if expected_event is None:
            raise RecoveryError(
                f"Unknown execution status: {status}"
            )

        if (
            len(terminal_events) != 1
            or events[-1].event_type != expected_event
        ):
            raise RecoveryError(
                f"Inconsistent history for execution {execution_id}"
            )

        if not is_latest and status != ExecutionStatus.FAILED:
            raise RecoveryError(
                f"Execution {execution_id} is not FAILED "
                "but a subsequent execution exists"
            )

    @staticmethod
    def _plan_hash(plan: Plan) -> str:
        payload = json.dumps(
            plan.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _revision_matches(value: object, expected: int) -> bool:
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value == expected
        )

    @staticmethod
    def _approval_hash_matches(approval) -> bool:
        try:
            _, digest = ApprovalManager._serialize_parameters(approval.parameters)
        except (TypeError, ValueError):
            return False
        return digest == approval.parameters_hash

    def _validate_plan_provenance(self, task_id: str, progress) -> None:
        approval_id = progress["approval_id"]
        if not isinstance(approval_id, str) or not approval_id:
            raise RecoveryError("durable progress has no source plan approval ID")
        try:
            approval = self.approval_manager.get_approval(approval_id)
        except (KeyError, ValueError) as exc:
            raise RecoveryError("source plan approval does not exist") from exc
        approval_hash_matches = self._approval_hash_matches(approval)
        if (
            approval.task_id != task_id
            or approval.action_type != "PLAN_APPROVAL"
            or approval.status != ApprovalStatus.APPROVED
            or not approval_hash_matches
        ):
            raise RecoveryError("source plan approval provenance is invalid")
        revision = progress["revision"]
        if (
            not isinstance(revision, int)
            or isinstance(revision, bool)
            or revision < 0
            or not self._revision_matches(
                approval.parameters.get("revision"), revision
            )
        ):
            raise RecoveryError("source plan approval revision does not match progress")
        try:
            stored_plan = Plan.model_validate(json.loads(progress["plan_json"]))
            approved_plan = Plan.model_validate(approval.parameters["plan"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RecoveryError("source approved plan snapshot is invalid") from exc
        if (
            stored_plan != approved_plan
            or self._plan_hash(stored_plan) != progress["plan_hash"]
        ):
            raise RecoveryError("source approved plan does not match durable snapshot")
        try:
            states = json.loads(progress["steps_json"])
            from local_agent.agents.tool_executor_adapter import ToolExecutorAdapter

            ToolExecutorAdapter._validate_persisted_state(
                progress, stored_plan, states
            )
            if progress["status"] == "WAITING_FOR_APPROVAL":
                step_index = progress["next_step"]
                step = stored_plan.steps[step_index]
                invocation_id = states[step_index].get("invocation_id")
                if not isinstance(invocation_id, str) or not invocation_id:
                    raise RecoveryError(
                        "waiting step has no invocation identity"
                    )
                invocation = self.execution_recorder.get_invocation(
                    task_id, invocation_id, step.action, step.parameters
                )
                if invocation is None or invocation["status"] != "PREPARED":
                    raise RecoveryError(
                        "waiting step has no matching prepared invocation"
                    )
        except (
            ExecutionRecorderError, KeyError, TypeError, ValueError,
            json.JSONDecodeError,
        ) as exc:
            raise RecoveryError("durable step progress is invalid") from exc

    def recover(self) -> RecoveryResult:
        recovered_task_ids: list[str] = []
        waiting_for_approval_task_ids: list[str] = []
        unresolved_tasks: list[UnresolvedTask] = []

        tasks = self.state_manager.get_tasks()

        for task in tasks:
            task_id = task.task_id
            pending_approvals = self.approval_manager.get_pending_approvals(task_id)
            progress = self.state_manager.get_execution_progress(task_id)

            if task.status == TaskStatus.WAITING_FOR_APPROVAL:
                pending_by_id = {
                    approval.approval_id: approval
                    for approval in pending_approvals
                }

                if progress is None:
                    valid_initial_plan = (
                        len(pending_approvals) == 1
                        and pending_approvals[0].task_id == task_id
                        and pending_approvals[0].action_type == "PLAN_APPROVAL"
                        and self._revision_matches(
                            pending_approvals[0].parameters.get("revision"), 0
                        )
                        and self._approval_hash_matches(pending_approvals[0])
                    )
                    if valid_initial_plan:
                        try:
                            Plan.model_validate(pending_approvals[0].parameters["plan"])
                        except (KeyError, TypeError, ValueError):
                            valid_initial_plan = False
                    if valid_initial_plan:
                        waiting_for_approval_task_ids.append(task_id)
                    else:
                        unresolved_tasks.append(UnresolvedTask(
                            task_id, task.status,
                            "Pending approval is not a valid initial plan approval.",
                        ))
                    continue

                status = progress.get("status")
                if status == "COMPLETED":
                    try:
                        self._validate_plan_provenance(task_id, progress)
                        next_revision = progress["revision"] + 1
                    except (RecoveryError, KeyError, TypeError):
                        unresolved_tasks.append(UnresolvedTask(
                            task_id, task.status,
                            "Previous completed plan has invalid approval provenance.",
                        ))
                        continue
                    valid_revision = (
                        len(pending_approvals) == 1
                        and pending_approvals[0].task_id == task_id
                        and pending_approvals[0].action_type == "PLAN_APPROVAL"
                        and self._revision_matches(
                            pending_approvals[0].parameters.get("revision"),
                            next_revision,
                        )
                        and self._approval_hash_matches(pending_approvals[0])
                    )
                    if valid_revision:
                        try:
                            Plan.model_validate(pending_approvals[0].parameters["plan"])
                        except (KeyError, TypeError, ValueError):
                            valid_revision = False
                    if valid_revision:
                        waiting_for_approval_task_ids.append(task_id)
                    else:
                        unresolved_tasks.append(UnresolvedTask(
                            task_id, task.status,
                            (
                                "Completed progress is not followed by the matching "
                                "next plan revision."
                            ),
                        ))
                    continue

                if status == "WAITING_FOR_APPROVAL":
                    pending_id = progress.get("pending_approval_id")
                    pending_action = pending_by_id.get(pending_id)
                    if (
                        pending_action is not None
                        and len(pending_approvals) == 1
                        and pending_action.task_id == task_id
                        and pending_action.action_type != "PLAN_APPROVAL"
                        and self._approval_hash_matches(pending_action)
                    ):
                        try:
                            self._validate_plan_provenance(task_id, progress)
                        except (RecoveryError, KeyError, TypeError):
                            unresolved_tasks.append(UnresolvedTask(
                                task_id, task.status,
                                (
                                    "Waiting action approval has invalid source "
                                    "plan provenance."
                                ),
                            ))
                        else:
                            waiting_for_approval_task_ids.append(task_id)
                    else:
                        unresolved_tasks.append(UnresolvedTask(
                            task_id, task.status,
                            (
                                "Waiting progress does not match one pending "
                                "action approval."
                            ),
                        ))
                    continue

                if status == "IN_PROGRESS":
                    unresolved_tasks.append(UnresolvedTask(
                        task_id, task.status,
                        (
                            "A crash occurred while an action was being dispatched; "
                            "its outcome is uncertain and it must not be retried "
                            "automatically."
                        ),
                    ))
                    continue

                unresolved_tasks.append(UnresolvedTask(
                    task_id, task.status,
                    f"Unsupported durable progress state for continuation: {status}.",
                ))
                continue

            if pending_approvals:
                unresolved_tasks.append(UnresolvedTask(
                    task_id, task.status,
                    "Pending approvals conflict with the task lifecycle state.",
                ))
                continue

            if task.status == TaskStatus.CREATED:
                unresolved_tasks.append(UnresolvedTask(
                    task_id, task.status,
                    "Task is still CREATED without an approved plan.",
                ))
                continue

            if task.status != TaskStatus.RUNNING:
                continue

            if progress is None:
                try:
                    executions = (
                        self.execution_recorder.get_executions_for_task(task_id)
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    raise RecoveryError(
                        f"Task {task_id} has invalid execution records: {exc}"
                    ) from exc
                if not executions:
                    unresolved_tasks.append(UnresolvedTask(
                        task_id, task.status,
                        (
                            "Task is RUNNING but has no recorded executions; "
                            "its outcome cannot be inferred."
                        ),
                    ))
                    continue
                for index, execution in enumerate(executions):
                    try:
                        self._validate_execution(
                            execution,
                            is_latest=index == len(executions) - 1,
                        )
                    except RecoveryError as exc:
                        raise RecoveryError(f"Task {task_id}: {exc}") from exc
                    except (ValueError, KeyError, TypeError) as exc:
                        raise RecoveryError(
                            (
                                f"Task {task_id} has invalid execution "
                                f"{execution.execution_id}: {exc}"
                            )
                        ) from exc
                latest_execution = executions[-1]
                if latest_execution.status == ExecutionStatus.SUCCEEDED:
                    try:
                        self.state_manager.transition(task_id, TaskStatus.SUCCEEDED)
                    except ValueError as exc:
                        raise RecoveryError(
                            f"Could not recover task {task_id}: {exc}"
                        ) from exc
                    recovered_task_ids.append(task_id)
                    continue
                reason = (
                    (
                        "The latest execution is FAILED; a failed attempt does "
                        "not prove that the task itself is terminal."
                    )
                    if latest_execution.status == ExecutionStatus.FAILED
                    else (
                        "The latest execution is still RUNNING; its external "
                        "effect may be incomplete or uncertain."
                    )
                )
                unresolved_tasks.append(UnresolvedTask(task_id, task.status, reason))
                continue

            try:
                self._validate_plan_provenance(task_id, progress)
            except (RecoveryError, KeyError, TypeError):
                unresolved_tasks.append(UnresolvedTask(
                    task_id, task.status,
                    "Durable progress has no valid approved-plan provenance.",
                ))
                continue

            status = progress.get("status")
            if status == "WAITING_FOR_APPROVAL":
                pending_id = progress.get("pending_approval_id")
                try:
                    pending_action = self.approval_manager.get_approval(pending_id)
                except (KeyError, ValueError):
                    pending_action = None
                if (
                    pending_action is None
                    or pending_action.task_id != task_id
                    or pending_action.status != ApprovalStatus.APPROVED
                    or pending_action.action_type == "PLAN_APPROVAL"
                    or not self._approval_hash_matches(pending_action)
                ):
                    unresolved_tasks.append(UnresolvedTask(
                        task_id, task.status,
                        (
                            "The waiting action approval is missing or its "
                            "approved provenance does not match."
                        ),
                    ))
                    continue
            elif status not in {"RUNNING", "IN_PROGRESS", "COMPLETED"}:
                unresolved_tasks.append(UnresolvedTask(
                    task_id, task.status,
                    f"Unsupported durable progress state for continuation: {status}.",
                ))
                continue

            unresolved_tasks.append(UnresolvedTask(
                task_id, task.status,
                (
                    f"Durable plan progress is {status}; continuation requires "
                    "an explicit user action."
                ),
            ))

        return RecoveryResult(
            recovered_task_ids=tuple(recovered_task_ids),
            waiting_for_approval_task_ids=tuple(waiting_for_approval_task_ids),
            unresolved_tasks=tuple(unresolved_tasks),
        )
