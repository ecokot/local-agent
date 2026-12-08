import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from local_agent.execution.models import ToolExecutionStatus
from local_agent.execution.recorder import ExecutionRecorderError
from local_agent.execution.tool_executor import ToolExecutor
from local_agent.models.agent import ExecutionResult
from local_agent.models.plan import Plan, PlanStep
from local_agent.state_manager import StateManager


@dataclass
class _CompletedStep:
    signature: tuple[str, str]
    result: dict[str, Any]
    invocation_id: str = ""


@dataclass
class _TaskProgress:
    plan: Plan
    next_step: int = 0
    step_results: list[dict[str, Any]] = field(default_factory=list)
    completed_steps: list[_CompletedStep] = field(default_factory=list)


class ToolExecutorAdapter:
    """Execute plans while keeping resumable progress in SQLite when supplied.

    Runtime progress is only a cache. The StateManager record is authoritative
    and is deliberately retained when runtime progress is cleared.
    """

    def __init__(
            self,
            tool_executor: ToolExecutor,
            state_manager: StateManager | None = None,
    ) -> None:
        self._tool_executor = tool_executor
        self._state_manager = state_manager
        self._progress: dict[str, _TaskProgress] = {}
        self._approval_context: dict[str, tuple[str, int]] = {}

    def set_plan_approval_context(
            self,
            task_id: str,
            approval_id: str,
            revision: int,
    ) -> None:
        if not isinstance(approval_id, str) or not approval_id:
            raise ValueError("Plan approval ID must be a non-empty string")
        if (
            not isinstance(revision, int)
            or isinstance(revision, bool)
            or revision < 0
        ):
            raise ValueError("Plan revision must be a non-negative integer")
        self._approval_context[task_id] = (approval_id, revision)

    def validate_pending_invocation(
            self,
            task_id: str,
            progress: dict[str, Any],
            plan: Plan,
    ) -> bool:
        """Check that a waiting step still has its original prepared invocation."""
        try:
            step_index = progress["next_step"]
            states = json.loads(progress["steps_json"])
            step = plan.steps[step_index]
            invocation_id = states[step_index].get("invocation_id")
            if not isinstance(invocation_id, str) or not invocation_id:
                return False
            invocation = self._tool_executor.get_invocation(
                task_id, invocation_id, step.action, step.parameters
            )
        except (
            ExecutionRecorderError, IndexError, KeyError, TypeError, ValueError,
            json.JSONDecodeError,
        ):
            return False
        return invocation is not None and invocation["status"] == "PREPARED"

    def execute(self, task_id: str, plan: Plan) -> ExecutionResult:
        if not isinstance(task_id, str) or not task_id.strip():
            return ExecutionResult(
                success=False,
                errors=["Task ID must be a non-empty string"],
            )

        if self._state_manager is None:
            return self._execute_in_memory(task_id, plan)

        approval_id, revision = self._approval_context.get(
            task_id, (None, 0)
        )
        try:
            progress = self._load_or_create_progress(
                task_id, plan, approval_id, revision
            )
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            return ExecutionResult(
                success=False,
                errors=[f"Persisted execution progress is invalid: {exc}"],
            )

        record = self._state_manager.get_execution_progress(task_id)
        step_states = json.loads(record["steps_json"])

        if record["status"] == "WAITING_FOR_APPROVAL":
            step_index = progress.next_step
            step = progress.plan.steps[step_index]
            invocation_id = step_states[step_index].get("invocation_id")
            if not isinstance(invocation_id, str) or not invocation_id:
                return ExecutionResult(
                    success=False,
                    errors=[
                        (
                            "Pending action has no invocation identity; "
                            "dispatch is blocked."
                        )
                    ],
                    step_results=deepcopy(progress.step_results),
                )
            try:
                invocation = self._tool_executor.get_invocation(
                    task_id, invocation_id, step.action, step.parameters
                )
            except (ExecutionRecorderError, ValueError, TypeError):
                invocation = None
            if invocation is None or invocation["status"] != "PREPARED":
                return ExecutionResult(
                    success=False,
                    errors=[
                        (
                            "Pending action has no matching prepared invocation; "
                            "dispatch is blocked."
                        )
                    ],
                    step_results=deepcopy(progress.step_results),
                )

        if record["status"] == "COMPLETED":
            return ExecutionResult(
                success=True,
                output=f"Successfully executed {len(progress.step_results)} steps",
                step_results=deepcopy(progress.step_results),
            )
        if record["status"] == "FAILED":
            return ExecutionResult(
                success=False,
                errors=["Persisted execution is marked FAILED and cannot resume."],
                step_results=deepcopy(progress.step_results),
            )
        if record["status"] == "IN_PROGRESS":
            step_index = progress.next_step
            step = progress.plan.steps[step_index]
            state = step_states[step_index]
            invocation_id = state.get("invocation_id")
            if not isinstance(invocation_id, str) or not invocation_id:
                return ExecutionResult(
                    success=False,
                    errors=[
                        (
                            "Persisted in-progress step has no invocation identity; "
                            "automatic replay is blocked."
                        )
                    ],
                    step_results=deepcopy(progress.step_results),
                )
            replay = self._tool_executor.execute(
                task_id, step.action, step.parameters,
                invocation_id=invocation_id,
                replay_only=True,
            )
            if replay.status != ToolExecutionStatus.SUCCEEDED:
                return ExecutionResult(
                    success=False,
                    errors=[
                        replay.error or
                        "Invocation completion cannot be proven; automatic replay is blocked."
                    ],
                    step_results=deepcopy(progress.step_results),
                )
            result = {
                "step_index": step_index,
                "description": step.description,
                "action": step.action,
                "parameters": deepcopy(step.parameters),
                "execution_id": replay.execution_id,
                "invocation_id": invocation_id,
                "result": deepcopy(replay.result),
            }
            progress.completed_steps.append(
                _CompletedStep(
                    signature=self._step_signature(step),
                    invocation_id=invocation_id,
                    result=deepcopy(result),
                )
            )
            progress.step_results.append(result)
            progress.next_step += 1
            step_states[step_index] = self._completed_state(
                self._step_signature(step), result
            )
            status = (
                "COMPLETED"
                if progress.next_step == len(progress.plan.steps)
                else "RUNNING"
            )
            self._save_progress(
                task_id, progress, approval_id, revision,
                status, None, step_states,
            )
            record = self._state_manager.get_execution_progress(task_id)

        while progress.next_step < len(progress.plan.steps):
            step_index = progress.next_step
            step = progress.plan.steps[step_index]
            signature = self._step_signature(step)

            if (
                step_index < len(progress.completed_steps)
                and progress.completed_steps[step_index].signature == signature
            ):
                completed_step = progress.completed_steps[step_index]
                completed = completed_step.result
                progress.step_results.append(
                    self._result_for_step(
                        step, step_index, completed,
                        invocation_id=completed_step.invocation_id,
                    )
                )
                progress.next_step += 1
                step_states[step_index] = self._completed_state(
                    signature, progress.step_results[-1]
                )
                self._save_progress(
                    task_id, progress, approval_id, revision,
                    "RUNNING", None, step_states,
                )
                continue

            invocation_id = self._invocation_identity(
                task_id, approval_id, revision, step_index
            )
            step_states[step_index] = {
                "status": "IN_PROGRESS",
                "signature": list(signature),
                "invocation_id": invocation_id,
                "result": None,
            }
            self._save_progress(
                task_id, progress, approval_id, revision,
                "IN_PROGRESS", None, step_states,
            )

            # Keep IN_PROGRESS durable if execute raises: the external side
            # effect may have happened even if the process did not receive its result.
            tool_result = self._tool_executor.execute(
                task_id, step.action, step.parameters,
                invocation_id=invocation_id,
            )

            if tool_result.status == ToolExecutionStatus.WAITING_FOR_APPROVAL:
                step_states[step_index] = {
                    "status": "WAITING_FOR_APPROVAL",
                    "signature": list(signature),
                    "invocation_id": invocation_id,
                    "result": None,
                }
                self._save_progress(
                    task_id, progress, approval_id, revision,
                    "WAITING_FOR_APPROVAL", tool_result.approval_id,
                    step_states,
                )
                return ExecutionResult(
                    success=False,
                    waiting_for_approval=True,
                    pending_approval_id=tool_result.approval_id,
                    output=(
                        f"Waiting for approval of step {step_index + 1}: "
                        f"{step.description}"
                    ),
                    step_results=deepcopy(progress.step_results),
                )

            if tool_result.status == ToolExecutionStatus.FAILED:
                error = tool_result.error or (
                    f"Tool failed at step {step_index + 1}: {step.action}"
                )
                step_states[step_index] = {
                    "status": "FAILED",
                    "signature": list(signature),
                    "invocation_id": invocation_id,
                    "result": {"error": error},
                }
                self._save_progress(
                    task_id, progress, approval_id, revision,
                    "FAILED", None, step_states,
                )
                return ExecutionResult(
                    success=False,
                    errors=[error],
                    output=f"Execution failed at step {step_index + 1}",
                    step_results=deepcopy(progress.step_results),
                )

            result = {
                "step_index": step_index,
                "description": step.description,
                "action": step.action,
                "parameters": deepcopy(step.parameters),
                "execution_id": tool_result.execution_id,
                "invocation_id": invocation_id,
                "result": deepcopy(tool_result.result),
            }
            progress.completed_steps.append(
                _CompletedStep(
                    signature=signature,
                    invocation_id=invocation_id,
                    result=deepcopy(result),
                )
            )
            progress.step_results.append(result)
            progress.next_step += 1
            step_states[step_index] = self._completed_state(signature, result)
            status = (
                "COMPLETED"
                if progress.next_step == len(progress.plan.steps)
                else "RUNNING"
            )
            self._save_progress(
                task_id, progress, approval_id, revision,
                status, None, step_states,
            )

        completed_results = deepcopy(progress.step_results)
        return ExecutionResult(
            success=True,
            output=f"Successfully executed {len(completed_results)} steps",
            step_results=completed_results,
        )

    def _load_or_create_progress(
            self,
            task_id: str,
            plan: Plan,
            approval_id: str | None,
            revision: int,
    ) -> _TaskProgress:
        row = self._state_manager.get_execution_progress(task_id)
        if row is None:
            progress = _TaskProgress(plan=plan.model_copy(deep=True))
            self._progress[task_id] = progress
            states = [self._not_started_state(step) for step in plan.steps]
            self._save_progress(
                task_id, progress, approval_id, revision,
                "RUNNING", None, states,
            )
            return progress

        stored_plan_data = json.loads(row["plan_json"])
        stored_plan = Plan.model_validate(stored_plan_data)
        if self._plan_hash(stored_plan) != row["plan_hash"]:
            raise ValueError("plan snapshot hash mismatch")
        states = json.loads(row["steps_json"])
        self._validate_persisted_state(row, stored_plan, states)

        if row["approval_id"] == approval_id and row["revision"] == revision:
            if stored_plan == plan:
                progress = self._progress_from_record(stored_plan, row, states)
                self._progress[task_id] = progress
                return progress
            if approval_id is not None:
                raise ValueError(
                    "approved plan identity was reused with different content"
                )
        elif approval_id is None and row["approval_id"] is not None:
            raise ValueError(
                "the approved plan identity is required to restore progress"
            )
        elif approval_id is not None:
            if row["approval_id"] == approval_id:
                raise ValueError(
                    "plan approval ID was reused with a different revision"
                )
            if (
                row["approval_id"] is None
                or revision != row["revision"] + 1
            ):
                raise ValueError(
                    "new plan approval must advance the stored revision by one"
                )

        if row["status"] in {"WAITING_FOR_APPROVAL", "IN_PROGRESS"}:
            raise ValueError(
                "The plan changed while execution was suspended or "
                "indeterminate; it cannot be replaced."
            )
        if row["status"] != "COMPLETED":
            raise ValueError("only a completed plan can be revised")

        reusable = 0
        for old_step, new_step in zip(stored_plan.steps, plan.steps):
            if (
                reusable >= row["next_step"]
                or self._step_signature(old_step) != self._step_signature(new_step)
            ):
                break
            reusable += 1

        old_progress = self._progress_from_record(stored_plan, row, states)
        reused_steps = old_progress.completed_steps[:reusable]
        progress = _TaskProgress(
            plan=plan.model_copy(deep=True),
            completed_steps=reused_steps,
        )
        new_states = [
            self._not_started_state(step) for step in plan.steps
        ]
        for index, completed in enumerate(reused_steps):
            reused_result = self._result_for_step(
                plan.steps[index], index, completed.result
            )
            progress.step_results.append(reused_result)
            progress.next_step += 1
            new_states[index] = self._completed_state(
                completed.signature, reused_result
            )
        self._progress[task_id] = progress
        status = (
            "COMPLETED"
            if progress.next_step == len(plan.steps)
            else "RUNNING"
        )
        self._save_progress(
            task_id, progress, approval_id, revision,
            status, None, new_states,
        )
        return progress

    def _save_progress(
            self,
            task_id: str,
            progress: _TaskProgress,
            approval_id: str | None,
            revision: int,
            status: str,
            pending_approval_id: str | None,
            step_states: list[dict[str, Any]],
    ) -> None:
        snapshot = progress.plan.model_dump(mode="json")
        persisted_states = deepcopy(step_states)
        for state in persisted_states:
            if state.get("status") != "COMPLETED":
                continue
            completed = state.get("result")
            if isinstance(completed, dict) and "result" in completed:
                completed["result"] = self._encode_persisted_result(
                    completed["result"]
                )
        self._state_manager.save_execution_progress(
            task_id,
            {
                "approval_id": approval_id,
                "revision": revision,
                "plan_json": self._canonical_json(snapshot),
                "plan_hash": self._plan_hash(progress.plan),
                "next_step": progress.next_step,
                "steps_json": self._canonical_json(persisted_states),
                "status": status,
                "pending_approval_id": pending_approval_id,
            },
        )

    @classmethod
    def _progress_from_record(
            cls,
            plan: Plan,
            row: dict[str, Any],
            states: list[dict[str, Any]],
    ) -> _TaskProgress:
        progress = _TaskProgress(plan=plan.model_copy(deep=True))
        for index in range(row["next_step"]):
            state = states[index]
            if state["status"] != "COMPLETED":
                raise ValueError("completed prefix contains a non-completed step")
            result = deepcopy(state["result"])
            result["result"] = cls._decode_persisted_result(
                result["result"]
            )
            step = plan.steps[index]
            invocation_id = result.get("invocation_id")
            if not isinstance(invocation_id, str) or not invocation_id:
                raise ValueError(
                    f"completed step {index} is missing invocation identity; "
                    "legacy progress cannot be replayed automatically"
                )
            progress.completed_steps.append(
                _CompletedStep(
                    signature=cls._step_signature(step),
                    invocation_id=invocation_id,
                    result=deepcopy(result),
                )
            )
            progress.step_results.append(
                cls._result_for_step(
                    step, index, result, invocation_id=invocation_id
                )
            )
        progress.next_step = row["next_step"]
        return progress

    @classmethod
    def _validate_persisted_state(
            cls,
            row: dict[str, Any],
            plan: Plan,
            states: list[dict[str, Any]],
    ) -> None:
        if not isinstance(states, list) or len(states) != len(plan.steps):
            raise ValueError("step state count does not match plan")
        if row["status"] not in {
            "RUNNING", "WAITING_FOR_APPROVAL", "IN_PROGRESS",
            "COMPLETED", "FAILED",
        }:
            raise ValueError("unknown persisted execution status")
        next_step = row["next_step"]
        if (
            not isinstance(next_step, int)
            or isinstance(next_step, bool)
            or next_step < 0
            or next_step > len(plan.steps)
        ):
            raise ValueError("next step is outside the plan")
        for index, state in enumerate(states):
            if not isinstance(state, dict):
                raise TypeError("step state must be an object")
            expected_signature = list(cls._step_signature(plan.steps[index]))
            if state.get("signature") != expected_signature:
                raise ValueError("step signature does not match plan")
            if state.get("status") not in {
                "NOT_STARTED", "IN_PROGRESS", "WAITING_FOR_APPROVAL",
                "COMPLETED", "FAILED",
            }:
                raise ValueError("unknown persisted step status")
            if state.get("status") == "COMPLETED":
                cls._validate_completed_result(
                    state.get("result"), plan.steps[index], index
                )
            if index < next_step and state.get("status") != "COMPLETED":
                raise ValueError("completed prefix is inconsistent")
        if row["status"] == "WAITING_FOR_APPROVAL":
            if next_step >= len(plan.steps):
                raise ValueError("waiting step is outside the plan")
            if not row["pending_approval_id"]:
                raise ValueError("pending approval ID is missing")
            if states[next_step].get("status") != "WAITING_FOR_APPROVAL":
                raise ValueError("waiting step state is inconsistent")
        elif row["pending_approval_id"] is not None:
            raise ValueError("unexpected pending approval ID")
        if row["status"] == "IN_PROGRESS":
            if next_step >= len(plan.steps):
                raise ValueError("in-progress step is outside the plan")
            if states[next_step].get("status") != "IN_PROGRESS":
                raise ValueError("in-progress step state is inconsistent")
        if row["status"] == "COMPLETED" and next_step != len(plan.steps):
            raise ValueError("completed plan has unfinished steps")
        if row["status"] == "RUNNING":
            if next_step == len(plan.steps):
                raise ValueError("running plan has no unfinished step")
            if states[next_step].get("status") != "NOT_STARTED":
                raise ValueError("next running step is not marked NOT_STARTED")
        if row["status"] == "FAILED" and row["pending_approval_id"] is not None:
            raise ValueError("failed execution has a pending approval ID")

    @staticmethod
    def _validate_completed_result(
            result: Any,
            step: PlanStep,
            step_index: int,
    ) -> None:
        if not isinstance(result, dict):
            raise TypeError(
                f"completed step {step_index} has no valid result object"
            )
        required_fields = {
            "step_index", "description", "action", "parameters",
            "execution_id", "result", "invocation_id",
        }
        missing_fields = required_fields - result.keys()
        if missing_fields:
            missing = ", ".join(sorted(missing_fields))
            raise ValueError(
                f"completed step {step_index} result is missing fields: {missing}"
            )
        stored_index = result["step_index"]
        if (
            not isinstance(stored_index, int)
            or isinstance(stored_index, bool)
            or stored_index != step_index
        ):
            raise ValueError(
                f"completed step {step_index} result has a mismatched step_index"
            )
        if result["description"] != step.description:
            raise ValueError(
                f"completed step {step_index} result has a mismatched description"
            )
        if result["action"] != step.action:
            raise ValueError(
                f"completed step {step_index} result has a mismatched action"
            )
        if result["parameters"] != step.parameters:
            raise ValueError(
                f"completed step {step_index} result has mismatched parameters"
            )
        execution_id = result["execution_id"]
        if not isinstance(execution_id, str) or not execution_id.strip():
            raise ValueError(
                f"completed step {step_index} result has an invalid execution_id"
            )
        invocation_id = result["invocation_id"]
        if not isinstance(invocation_id, str) or not invocation_id:
            raise ValueError(
                f"completed step {step_index} result has an invalid invocation_id"
            )
        ToolExecutorAdapter._decode_persisted_result(result["result"])

    @staticmethod
    def _encode_persisted_result(value: Any) -> dict[str, str]:
        if (
            isinstance(value, dict)
            and set(value) == {"$local_agent_result_codec", "payload"}
            and value["$local_agent_result_codec"] == "typed-json-v1"
        ):
            return value
        from local_agent.execution.result_codec import encode_result

        return {
            "$local_agent_result_codec": "typed-json-v1",
            "payload": encode_result(value),
        }

    @staticmethod
    def _decode_persisted_result(value: Any) -> Any:
        if (
            not isinstance(value, dict)
            or set(value) != {"$local_agent_result_codec", "payload"}
        ):
            # Backward compatibility with JSON-native results persisted by 10.B.
            return value
        if value["$local_agent_result_codec"] != "typed-json-v1":
            raise ValueError("unknown persisted tool result codec")
        from local_agent.execution.result_codec import decode_result

        return decode_result(value["payload"])

    @staticmethod
    def _not_started_state(step: PlanStep) -> dict[str, Any]:
        return {
            "status": "NOT_STARTED",
            "signature": list(ToolExecutorAdapter._step_signature(step)),
            "result": None,
        }

    @staticmethod
    def _completed_state(
            signature: tuple[str, str],
            result: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "status": "COMPLETED",
            "signature": list(signature),
            "result": deepcopy(result),
        }

    @staticmethod
    def _canonical_json(value: Any) -> str:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    @classmethod
    def _plan_hash(cls, plan: Plan) -> str:
        payload = cls._canonical_json(plan.model_dump(mode="json"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _execute_in_memory(self, task_id: str, plan: Plan) -> ExecutionResult:
        progress = self._progress.get(task_id)
        if progress is None:
            progress = _TaskProgress(plan=plan.model_copy(deep=True))
            self._progress[task_id] = progress
        elif progress.plan != plan:
            if progress.next_step < len(progress.plan.steps):
                return ExecutionResult(
                    success=False,
                    errors=[
                        (
                            "The plan changed while execution was waiting. "
                            "A new plan cannot replace a suspended execution."
                        )
                    ],
                    step_results=deepcopy(progress.step_results),
                )
            reusable_prefix = 0
            for old_step, new_step in zip(progress.plan.steps, plan.steps):
                if (
                    reusable_prefix >= len(progress.completed_steps)
                    or self._step_signature(old_step)
                    != self._step_signature(new_step)
                ):
                    break
                reusable_prefix += 1
            progress.completed_steps = progress.completed_steps[:reusable_prefix]
            progress.plan = plan.model_copy(deep=True)
            progress.next_step = 0
            progress.step_results = []

        while progress.next_step < len(progress.plan.steps):
            step_index = progress.next_step
            step = progress.plan.steps[step_index]
            signature = self._step_signature(step)
            if (
                step_index < len(progress.completed_steps)
                and progress.completed_steps[step_index].signature == signature
            ):
                completed = progress.completed_steps[step_index].result
                progress.step_results.append(
                    self._result_for_step(step, step_index, completed)
                )
                progress.next_step += 1
                continue
            try:
                tool_result = self._tool_executor.execute(
                    task_id, step.action, step.parameters
                )
            except Exception:
                self._progress.pop(task_id, None)
                raise
            if tool_result.status == ToolExecutionStatus.WAITING_FOR_APPROVAL:
                return ExecutionResult(
                    success=False,
                    waiting_for_approval=True,
                    pending_approval_id=tool_result.approval_id,
                    output=(
                        f"Waiting for approval of step {step_index + 1}: "
                        f"{step.description}"
                    ),
                    step_results=deepcopy(progress.step_results),
                )
            if tool_result.status == ToolExecutionStatus.FAILED:
                return ExecutionResult(
                    success=False,
                    errors=[tool_result.error or (
                        f"Tool failed at step {step_index + 1}: {step.action}"
                    )],
                    output=f"Execution failed at step {step_index + 1}",
                    step_results=deepcopy(progress.step_results),
                )
            result = {
                "step_index": step_index,
                "description": step.description,
                "action": step.action,
                "parameters": deepcopy(step.parameters),
                "execution_id": tool_result.execution_id,
                "result": deepcopy(tool_result.result),
            }
            progress.completed_steps.append(
                _CompletedStep(signature=signature, result=deepcopy(result))
            )
            progress.step_results.append(result)
            progress.next_step += 1
        completed_results = deepcopy(progress.step_results)
        return ExecutionResult(
            success=True,
            output=f"Successfully executed {len(completed_results)} steps",
            step_results=completed_results,
        )

    @staticmethod
    def _step_signature(step: PlanStep) -> tuple[str, str]:
        return (
            step.action,
            json.dumps(
                step.parameters,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ),
        )

    def clear_progress(self, task_id: str) -> None:
        """Release runtime cache without deleting durable SQLite progress."""
        self._progress.pop(task_id, None)
        self._approval_context.pop(task_id, None)

    @staticmethod
    def _invocation_identity(
            task_id: str,
            approval_id: str | None,
            revision: int,
            step_index: int,
    ) -> str:
        identity = (
            f"local-agent:{task_id}:{approval_id or 'unapproved'}:"
            f"{revision}:{step_index}"
        )
        return str(uuid5(NAMESPACE_URL, identity))

    @staticmethod
    def _result_for_step(
        step: PlanStep,
        step_index: int,
        result: dict[str, Any],
        *,
        invocation_id: str | None = None,
    ) -> dict[str, Any]:
        reused = deepcopy(result)
        reused["step_index"] = step_index
        reused["description"] = step.description
        reused["action"] = step.action
        reused["parameters"] = deepcopy(step.parameters)
        if invocation_id is not None:
            reused["invocation_id"] = invocation_id
        return reused
