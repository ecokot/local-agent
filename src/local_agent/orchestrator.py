import hashlib
import json

from local_agent.agents.protocols import Executor, Planner, Reviewer
from local_agent.approval_manager import ApprovalManager
from local_agent.execution.verification import (
    CriterionVerificationResult,
    VerificationExecutor,
    VerificationReport,
    VerificationStatus,
)
from local_agent.models.agent import ExecutionResult, ReviewResult
from local_agent.models.approval import Approval, ApprovalStatus
from local_agent.models.plan import Plan
from local_agent.state_manager import StateManager, TaskStatus


class Orchestrator:
    MAX_PLAN_REVISIONS = 2

    def __init__(
            self,
            state_manager: StateManager,
            approval_manager: ApprovalManager,
            planner: Planner,
            executor: Executor,
            reviewer: Reviewer,
            verification_executor: VerificationExecutor,
    ) -> None:
        self.state_manager = state_manager
        self.approval_manager = approval_manager
        self.planner = planner
        self.executor = executor
        self.reviewer = reviewer
        self.verification_executor = verification_executor

    def prepare_task(self, description: str) -> Approval:
        task_id = self.state_manager.create_task(description)

        try:
            task = self.state_manager.get_task(task_id)
            plan: Plan = self.planner.create_plan(task)

            return self.approval_manager.request_approval(
                task_id=task_id,
                action_type="PLAN_APPROVAL",
                parameters={
                    "plan": plan.model_dump(mode="json"),
                    "revision": 0,
                },
            )
        except Exception:
            if self.state_manager.get_state(task_id) == TaskStatus.CREATED:
                self.state_manager.transition(task_id, TaskStatus.FAILED)
            raise

    def execute_approved_plan(
            self,
            approval_id: str,
    ) -> Approval | ReviewResult | ExecutionResult:
        approval = self.approval_manager.get_approval(approval_id)

        if approval.action_type != "PLAN_APPROVAL":
            raise ValueError("Approval is not a plan approval")

        if approval.status != ApprovalStatus.APPROVED:
            raise ValueError("Plan has not been approved")

        task_id = approval.task_id
        if self.state_manager.get_state(task_id) != TaskStatus.RUNNING:
            raise ValueError("Task is not in a state that allows execution")

        plan = Plan.model_validate(approval.parameters["plan"])

        set_context = getattr(
            self.executor, "set_plan_approval_context", None
        )
        if callable(set_context):
            set_context(
                task_id,
                approval.approval_id,
                approval.parameters.get("revision", 0),
            )

        try:
            result = self.executor.execute(task_id, plan)
        except Exception:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            raise

        if result.waiting_for_approval:
            # Keep the task and executor progress suspended. Reviewer must not
            # see a partial plan as a completed execution.
            return result

        if not result.success:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            return result

        try:
            verification_report = self.verification_executor.execute(plan)
            self._validate_verification_report(plan, verification_report)
        except Exception:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            raise

        result = result.model_copy(
            update={"verification_report": verification_report}
        )

        try:
            review = self.reviewer.review(plan, result)
            # Keep the Python-produced report authoritative if Reviewer
            # returns a modified result object.
            review = review.model_copy(
                update={"verification_report": verification_report}
            )
        except Exception:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            raise

        revision = approval.parameters.get("revision", 0)
        try:
            self.state_manager.record_review(
                task_id=task_id,
                revision=revision,
                plan=plan.model_dump(mode="json"),
                approved=review.approved,
                feedback=review.feedback,
            )
        except Exception:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            raise

        if review.approved:
            final_status = (
                TaskStatus.SUCCEEDED
                if verification_report.all_required_passed
                else TaskStatus.FAILED
            )
            self.state_manager.transition(task_id, final_status)
            self.clear_execution_progress(task_id)
            return review

        if revision >= self.MAX_PLAN_REVISIONS:
            self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            return review

        try:
            task = self.state_manager.get_task(task_id)
            revised_plan = self.planner.revise_plan(
                task,
                plan,
                review.feedback,
            )
            return self.approval_manager.request_approval(
                task_id=task_id,
                action_type="PLAN_APPROVAL",
                parameters={
                    "plan": revised_plan.model_dump(mode="json"),
                    "revision": revision + 1,
                },
            )
        except Exception:
            if self.state_manager.get_state(task_id) == TaskStatus.RUNNING:
                self.state_manager.transition(task_id, TaskStatus.FAILED)
            self.clear_execution_progress(task_id)
            raise


    @staticmethod
    def _validate_verification_report(
        plan: Plan,
        report: VerificationReport,
    ) -> None:
        if not isinstance(report, VerificationReport):
            raise TypeError(
                "VerificationExecutor must return a VerificationReport"
            )
        criteria = plan.verification_criteria
        if not criteria or not any(item.required for item in criteria):
            raise ValueError("Plan must contain required verification criteria")
        if len(report.results) != len(criteria):
            raise ValueError(
                "Verification report must contain exactly one result "
                "for every plan criterion"
            )

        required_results: list[CriterionVerificationResult] = []
        for criterion, result in zip(criteria, report.results, strict=True):
            if not isinstance(result, CriterionVerificationResult):
                raise TypeError("Invalid criterion verification result")
            if (
                result.criterion_id != criterion.id
                or result.criterion_type != criterion.type
                or result.required is not criterion.required
            ):
                raise ValueError(
                    "Verification result does not match its plan criterion"
                )
            if not isinstance(result.status, VerificationStatus):
                raise TypeError("Verification result has an invalid status")
            if result.passed is not (
                result.status is VerificationStatus.PASSED
            ):
                raise ValueError(
                    "Verification result passed flag conflicts with status"
                )
            if result.required:
                required_results.append(result)

        all_required_passed = all(item.passed for item in required_results)
        if report.all_required_passed is not all_required_passed:
            raise ValueError(
                "Verification report summary conflicts with criterion results"
            )

    @staticmethod
    def _revision_matches(value: object, expected: int) -> bool:
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and value == expected
        )

    @staticmethod
    def _approval_hash_matches(approval: Approval) -> bool:
        try:
            _, digest = ApprovalManager._serialize_parameters(approval.parameters)
        except (TypeError, ValueError):
            return False
        return digest == approval.parameters_hash

    def get_continuation_context(self, task_id: str) -> dict:
        """Return validated, read-only continuation data for an explicit CLI choice."""
        task = self.state_manager.get_task(task_id)
        progress = self.state_manager.get_execution_progress(task_id)
        pending = self.approval_manager.get_pending_approvals(task_id)

        def blocked(reason: str) -> dict:
            return {"available": False, "reason": reason, "task": task}

        def validate_source_plan(saved_progress) -> Approval:
            approval_id = saved_progress.get("approval_id")
            if not isinstance(approval_id, str) or not approval_id:
                raise ValueError("Durable progress has no source plan approval ID")
            approval = self.approval_manager.get_approval(approval_id)
            approval_hash_matches = self._approval_hash_matches(approval)
            if (
                approval.task_id != task_id
                or approval.action_type != "PLAN_APPROVAL"
                or approval.status != ApprovalStatus.APPROVED
                or not approval_hash_matches
            ):
                raise ValueError("Source plan approval provenance is invalid")
            revision = saved_progress.get("revision")
            if (
                not isinstance(revision, int)
                or isinstance(revision, bool)
                or revision < 0
                or not self._revision_matches(
                    approval.parameters.get("revision"), revision
                )
            ):
                raise ValueError(
                    "Source plan approval revision does not match progress"
                )
            try:
                stored_plan = Plan.model_validate(
                    json.loads(saved_progress["plan_json"])
                )
                approved_plan = Plan.model_validate(approval.parameters["plan"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError("Source approved plan snapshot is invalid") from exc
            payload = json.dumps(
                stored_plan.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            expected_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if (
                stored_plan != approved_plan
                or saved_progress.get("plan_hash") != expected_hash
            ):
                raise ValueError("Source approved plan does not match durable snapshot")
            from local_agent.agents.tool_executor_adapter import ToolExecutorAdapter

            states = json.loads(saved_progress["steps_json"])
            ToolExecutorAdapter._validate_persisted_state(
                saved_progress, stored_plan, states
            )
            if saved_progress["status"] == "WAITING_FOR_APPROVAL":
                validate_pending = getattr(
                    self.executor, "validate_pending_invocation", None
                )
                if (
                    not callable(validate_pending)
                    or not validate_pending(task_id, saved_progress, stored_plan)
                ):
                    raise ValueError(
                        "The pending action has no matching prepared invocation"
                    )
            return approval

        if task.status == TaskStatus.WAITING_FOR_APPROVAL:
            if progress is None:
                if (
                    len(pending) != 1
                    or pending[0].task_id != task_id
                    or pending[0].action_type != "PLAN_APPROVAL"
                    or not self._revision_matches(
                        pending[0].parameters.get("revision"), 0
                    )
                ):
                    return blocked("There is no valid initial pending plan approval.")
                try:
                    if not self._approval_hash_matches(pending[0]):
                        raise ValueError("Pending plan approval hash mismatch")
                    Plan.model_validate(pending[0].parameters["plan"])
                except (KeyError, TypeError, ValueError):
                    return blocked(
                        "The pending plan approval contains an invalid plan."
                    )
                return {
                    "available": True, "kind": "plan",
                    "plan_approval": pending[0], "task": task,
                }

            status = progress.get("status")
            if status == "COMPLETED":
                try:
                    source = validate_source_plan(progress)
                except (ValueError, KeyError, TypeError):
                    return blocked(
                        "The completed plan has invalid approval provenance."
                    )
                revision = progress["revision"] + 1
                if (
                    len(pending) != 1
                    or pending[0].task_id != task_id
                    or pending[0].action_type != "PLAN_APPROVAL"
                    or not self._revision_matches(
                        pending[0].parameters.get("revision"), revision
                    )
                ):
                    return blocked(
                        "The next pending plan revision does not match "
                        "completed progress."
                    )
                try:
                    _, pending_hash = ApprovalManager._serialize_parameters(
                        pending[0].parameters
                    )
                    if pending_hash != pending[0].parameters_hash:
                        raise ValueError("Pending plan approval hash mismatch")
                    Plan.model_validate(pending[0].parameters["plan"])
                except (KeyError, TypeError, ValueError):
                    return blocked("The pending revised plan is invalid.")
                return {
                    "available": True, "kind": "plan",
                    "plan_approval": pending[0], "source_plan_approval": source,
                    "task": task,
                }

            if status == "WAITING_FOR_APPROVAL":
                try:
                    source = validate_source_plan(progress)
                except (ValueError, KeyError, TypeError):
                    return blocked(
                        "The waiting action has invalid source plan provenance."
                    )
                action_id = progress.get("pending_approval_id")
                actions = [item for item in pending if item.approval_id == action_id]
                if (
                    len(pending) != 1 or len(actions) != 1
                    or actions[0].task_id != task_id
                    or actions[0].action_type == "PLAN_APPROVAL"
                    or not self._approval_hash_matches(actions[0])
                ):
                    return blocked(
                        "The saved waiting step does not match one pending "
                        "action approval."
                    )
                return {
                    "available": True, "kind": "action",
                    "plan_approval": source, "action_approval": actions[0],
                    "task": task,
                }

            if status == "IN_PROGRESS":
                return blocked(
                    "An action was being dispatched when the process stopped; "
                    "its outcome is uncertain. Automatic retry is blocked."
                )
            return blocked(
                f"Durable progress state {status!r} is not supported for continuation."
            )

        if task.status == TaskStatus.RUNNING:
            if pending:
                return blocked(
                    "Pending approvals conflict with the RUNNING task state."
                )
            if progress is None:
                return blocked("The task has no durable plan progress.")
            try:
                source = validate_source_plan(progress)
            except (ValueError, KeyError, TypeError):
                return blocked(
                    "Durable progress has no valid approved-plan provenance."
                )
            status = progress.get("status")
            if status == "WAITING_FOR_APPROVAL":
                try:
                    action = self.approval_manager.get_approval(
                        progress.get("pending_approval_id")
                    )
                except (KeyError, ValueError):
                    return blocked(
                        "The previously pending action approval cannot be found."
                    )
                if (
                    action.task_id != task_id
                    or action.status != ApprovalStatus.APPROVED
                    or action.action_type == "PLAN_APPROVAL"
                    or not self._approval_hash_matches(action)
                ):
                    return blocked(
                        (
                            "The previously pending action approval is not "
                            "validly approved."
                        )
                    )
            elif status not in {"RUNNING", "IN_PROGRESS", "COMPLETED"}:
                return blocked(
                    (
                        f"Durable progress state {status!r} is not supported "
                        "for continuation."
                    )
                )
            return {
                "available": True, "kind": "running",
                "plan_approval": source, "task": task,
            }

        return blocked(f"Tasks in status {task.status.value} cannot be continued.")

    def reject_plan(self, approval_id: str) -> Approval:
        approval = self.approval_manager.get_approval(approval_id)

        if approval.action_type != "PLAN_APPROVAL":
            raise ValueError("Approval is not a plan approval")

        if approval.status != ApprovalStatus.PENDING:
            raise ValueError("Plan approval is not pending")

        if (
            self.state_manager.get_state(approval.task_id)
            != TaskStatus.WAITING_FOR_APPROVAL
        ):
            raise ValueError("Task is not waiting for plan approval")

        rejected = self.approval_manager.reject(approval_id)
        self.clear_execution_progress(approval.task_id)

        self.state_manager.transition(
            approval.task_id,
            TaskStatus.CANCELLED,
        )
        return rejected

    def clear_execution_progress(self, task_id: str) -> None:
        clear_progress = getattr(self.executor, "clear_progress", None)
        if callable(clear_progress):
            clear_progress(task_id)
