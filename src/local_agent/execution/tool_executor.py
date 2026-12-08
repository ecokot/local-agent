import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from local_agent.approval_manager import ApprovalManager
from local_agent.execution.models import (
    ToolExecutionResult,
    ToolExecutionStatus,
)
from local_agent.execution.recorder import (
    ExecutionRecorder,
    ExecutionRecorderError,
)
from local_agent.execution.tools.create_file import CreateFileTool
from local_agent.execution.tools.get_diff import GetDiffTool
from local_agent.execution.tools.git import GitSnapshotChangedError, GitTool
from local_agent.execution.tools.list_directory import ListDirectoryTool
from local_agent.execution.tools.read_file import ReadFileTool
from local_agent.execution.tools.run_command import RunCommandTool
from local_agent.execution.tools.run_tests import RunTestsTool
from local_agent.execution.tools.write_file import WriteFileTool
from local_agent.models import ApprovalStatus


def _blocked_git_mutation_dispatch(**parameters: Any) -> None:
    raise RuntimeError(
        "Git mutations must be dispatched through the ToolExecutor approval flow"
    )


@dataclass(frozen=True, slots=True)
class _ToolDefinition:
    action_type: str
    requires_approval: bool
    execute: Callable[..., Any]
    required_parameters: frozenset[str]
    optional_parameters: frozenset[str]


class ToolExecutor:
    """Единая точка запуска инструментов."""

    def __init__(
            self,
            *,
            approval_manager: ApprovalManager,
            list_directory: ListDirectoryTool,
            read_file: ReadFileTool,
            create_file: CreateFileTool,
            write_file: WriteFileTool,
            get_diff: GetDiffTool,
            run_command: RunCommandTool,
            run_tests: RunTestsTool,
            git_tool: GitTool,
            execution_recorder: ExecutionRecorder,
    ) -> None:
        self._approval_manager = approval_manager
        self._execution_recorder = execution_recorder
        self._git_tool = git_tool
        self._tools = {
            "list_directory": _ToolDefinition(
                action_type="LIST_DIRECTORY",
                requires_approval=False,
                execute=list_directory.execute,
                required_parameters=frozenset(),
                optional_parameters=frozenset({
                    "path",
                    "max_depth",
                    "max_entries",
                }),
            ),
            "read_file": _ToolDefinition(
                action_type="READ_FILE",
                requires_approval=False,
                execute=read_file.execute,
                required_parameters=frozenset({"path"}),
                optional_parameters=frozenset(),
            ),
            "create_file": _ToolDefinition(
                action_type="CREATE_FILE",
                requires_approval=True,
                execute=create_file.execute,
                required_parameters=frozenset({"path", "content"}),
                optional_parameters=frozenset(),
            ),
            "write_file": _ToolDefinition(
                action_type="WRITE_FILE",
                requires_approval=True,
                execute=write_file.execute,
                required_parameters=frozenset({"path", "content"}),
                optional_parameters=frozenset(),
            ),
            "get_diff": _ToolDefinition(
                action_type="GET_DIFF",
                requires_approval=False,
                execute=get_diff.execute,
                required_parameters=frozenset({
                    "path",
                    "original_content",
                }),
                optional_parameters=frozenset(),
            ),
            "run_command": _ToolDefinition(
                action_type="RUN_COMMAND",
                requires_approval=True,
                execute=run_command.execute,
                required_parameters=frozenset({"command"}),
                optional_parameters=frozenset(),
            ),
            "run_tests": _ToolDefinition(
                action_type="RUN_TESTS",
                requires_approval=True,
                execute=run_tests.execute,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_status": _ToolDefinition(
                action_type="GIT_STATUS",
                requires_approval=False,
                execute=git_tool.status,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_branch": _ToolDefinition(
                action_type="GIT_BRANCH",
                requires_approval=False,
                execute=git_tool.branch,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_head": _ToolDefinition(
                action_type="GIT_HEAD",
                requires_approval=False,
                execute=git_tool.head,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_branches": _ToolDefinition(
                action_type="GIT_BRANCHES",
                requires_approval=False,
                execute=git_tool.branches,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_log": _ToolDefinition(
                action_type="GIT_LOG",
                requires_approval=False,
                execute=lambda limit=20: git_tool.log(limit),
                required_parameters=frozenset(),
                optional_parameters=frozenset({"limit"}),
            ),
            "git_diff": _ToolDefinition(
                action_type="GIT_DIFF",
                requires_approval=False,
                execute=lambda paths=None: git_tool.diff(
                    [] if paths is None else paths
                ),
                required_parameters=frozenset(),
                optional_parameters=frozenset({"paths"}),
            ),
            "git_staged_diff": _ToolDefinition(
                action_type="GIT_STAGED_DIFF",
                requires_approval=False,
                execute=lambda paths=None: git_tool.staged_diff(
                    [] if paths is None else paths
                ),
                required_parameters=frozenset(),
                optional_parameters=frozenset({"paths"}),
            ),
            "git_changed_files": _ToolDefinition(
                action_type="GIT_CHANGED_FILES",
                requires_approval=False,
                execute=git_tool.changed_files,
                required_parameters=frozenset(),
                optional_parameters=frozenset(),
            ),
            "git_create_and_switch_branch": _ToolDefinition(
                action_type="GIT_CREATE_AND_SWITCH_BRANCH",
                requires_approval=True,
                execute=_blocked_git_mutation_dispatch,
                required_parameters=frozenset({"branch_name"}),
                optional_parameters=frozenset(),
            ),
            "git_stage": _ToolDefinition(
                action_type="GIT_STAGE",
                requires_approval=True,
                execute=lambda **parameters: None,
                required_parameters=frozenset({"paths"}),
                optional_parameters=frozenset(),
            ),
            "git_commit": _ToolDefinition(
                action_type="GIT_COMMIT",
                requires_approval=True,
                execute=lambda **parameters: None,
                required_parameters=frozenset({"message", "paths"}),
                optional_parameters=frozenset(),
            ),
        }

    def get_invocation(
            self,
            task_id: str,
            invocation_id: str,
            tool_name: str,
            parameters: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Read an invocation without dispatching or changing its state."""
        return self._execution_recorder.get_invocation(
            task_id, invocation_id, tool_name, parameters
        )

    def execute(
            self,
            task_id: str,
            tool_name: str,
            parameters: dict[str, Any],
            *,
            invocation_id: str | None = None,
            replay_only: bool = False,
    ) -> ToolExecutionResult:
        if not isinstance(task_id, str) or not task_id.strip():
            return self._failed("Task ID must be a non-empty string")

        if not isinstance(tool_name, str) or not tool_name:
            return self._failed("Tool name must be a non-empty string")
        if invocation_id is not None:
            if not isinstance(invocation_id, str) or not invocation_id.strip():
                return self._failed("Invocation ID must be a non-empty string")
            try:
                existing = self._execution_recorder.get_invocation(
                    task_id, invocation_id, tool_name, parameters
                )
                if existing is not None and existing["status"] == "SUCCEEDED":
                    self._validate_invocation_approval(existing, task_id)
                    stored_result = self._execution_recorder.get_invocation_result(
                        invocation_id
                    )
                    if tool_name in {
                        "git_create_and_switch_branch", "git_stage", "git_commit"
                    } and isinstance(stored_result, dict):
                        stored_result = {
                            key: value for key, value in stored_result.items()
                            if not key.startswith("_")
                        }
                    return ToolExecutionResult(
                        status=ToolExecutionStatus.SUCCEEDED,
                        execution_id=existing["execution_id"],
                        result=stored_result,
                    )
                if replay_only:
                    state = "MISSING" if existing is None else existing["status"]
                    return self._failed(
                        "Invocation completion cannot be proven "
                        f"(stored state: {state}); automatic replay is blocked."
                    )
                if existing is not None:
                    if existing["status"] in {"DISPATCHING", "UNCERTAIN"}:
                        return self._failed(
                            "Invocation outcome is uncertain; automatic replay is blocked."
                        )
                    if existing["status"] != "PREPARED":
                        return self._failed(
                            f"Invocation cannot be replayed from state {existing['status']}"
                        )
                else:
                    self._execution_recorder.prepare_invocation(
                        task_id, invocation_id, tool_name, parameters
                    )
            except (ExecutionRecorderError, ValueError, TypeError) as error:
                return self._failed(f"Invocation validation failed: {error}")

        definition = self._tools.get(tool_name)

        if definition is None:
            return self._failed(f"Unknown tool: {tool_name}")

        validation_error = self._validate_parameters(
            parameters,
            definition,
        )

        if validation_error is not None:
            if tool_name.startswith("git_"):
                return self._record_validation_failure(
                    task_id,
                    validation_error,
                )
            return self._failed(validation_error)

        if tool_name in {
            "git_create_and_switch_branch", "git_stage", "git_commit"
        }:
            return self._execute_git_mutation(
                task_id, tool_name, parameters, invocation_id=invocation_id
            )

        validation_error = self._validate_git_parameters(
            tool_name,
            parameters,
        )
        if validation_error is not None:
            return self._record_validation_failure(
                task_id,
                validation_error,
            )

        if definition.requires_approval:
            try:
                approval = self._approval_manager.request_approval(
                    task_id=task_id,
                    action_type=definition.action_type,
                    parameters=parameters,
                )
            except (ValueError, TypeError, RuntimeError, OSError) as error:
                return self._failed(
                    f"Approval request failed. "
                    f"The tool was not executed: {error}"
                )

            if approval.status == ApprovalStatus.PENDING:
                return ToolExecutionResult(
                    status=ToolExecutionStatus.WAITING_FOR_APPROVAL,
                    approval_id=approval.approval_id,
                )

            if approval.status != ApprovalStatus.APPROVED:
                return self._failed(
                    f"Action is not approved: {approval.status}"
                )
            if invocation_id is not None:
                self._execution_recorder.prepare_invocation(
                    task_id, invocation_id, tool_name, parameters,
                    approval_id=approval.approval_id,
                    approval_action_type=definition.action_type,
                    approval_parameters=parameters,
                )

        try:
            execution_id = self._execution_recorder.start_execution(
                task_id
            )
        except ExecutionRecorderError as error:
            return self._failed(
                f"Could not start execution record. "
                f"The tool was not executed: {error}"
            )

        try:
            if definition.requires_approval:
                try:
                    is_approved = self._approval_manager.is_approved(
                        task_id=task_id,
                        action_type=definition.action_type,
                        parameters=parameters,
                    )
                except (
                    ValueError,
                    TypeError,
                    RuntimeError,
                    OSError,
                ) as error:
                    raise RuntimeError(
                        "Approval verification failed. "
                        f"The tool was not executed: {error}"
                    ) from error

                if not is_approved:
                    raise RuntimeError(
                        "Approval verification failed. "
                        "The tool was not executed."
                    )

            if invocation_id is not None:
                self._execution_recorder.mark_invocation_dispatching(
                    task_id, invocation_id, tool_name, parameters, execution_id
                )
            result = definition.execute(**parameters)
        # Tool implementations may raise arbitrary exceptions after dispatch.
        except Exception as error:  # noqa: BLE001
            if invocation_id is not None:
                try:
                    self._execution_recorder.mark_invocation_uncertain(
                        invocation_id, execution_id,
                        f"Tool raised after dispatch or dispatch state became uncertain: {error}",
                    )
                except ExecutionRecorderError:
                    pass
                return ToolExecutionResult(
                    status=ToolExecutionStatus.FAILED,
                    execution_id=execution_id,
                    error=f"Tool outcome is uncertain; automatic replay is blocked: {error}",
                )
            try:
                self._execution_recorder.fail_execution(
                    execution_id,
                    str(error),
                )
            except ExecutionRecorderError as recorder_error:
                return ToolExecutionResult(
                    status=ToolExecutionStatus.FAILED,
                    execution_id=execution_id,
                    error=(
                        f"Tool execution failed: {error}. "
                        f"Additionally, execution failure could not "
                        f"be recorded: {recorder_error}"
                    ),
                )

            return ToolExecutionResult(
                status=ToolExecutionStatus.FAILED,
                execution_id=execution_id,
                error=str(error),
            )

        try:
            if invocation_id is not None:
                self._execution_recorder.finish_invocation(
                    execution_id, invocation_id, tool_name, result
                )
            else:
                self._execution_recorder.finish_execution(
                    execution_id,
                    {"tool_name": tool_name},
                )
        except ExecutionRecorderError as error:
            return ToolExecutionResult(
                status=ToolExecutionStatus.FAILED,
                execution_id=execution_id,
                result=result,
                error=(
                    "Tool execution succeeded, but its completion "
                    f"could not be recorded: {error}"
                ),
            )

        return ToolExecutionResult(
            status=ToolExecutionStatus.SUCCEEDED,
            execution_id=execution_id,
            result=result,
        )


    def _latest_git_stage_receipt(self, task_id: str) -> dict | None:
        executions = self._execution_recorder.get_executions_for_task(task_id)
        for execution in reversed(executions):
            if execution.status.value != "SUCCEEDED":
                continue
            for event in reversed(self._execution_recorder.get_events(execution.execution_id)):
                if event.event_type != "EXECUTION_FINISHED":
                    continue
                tool_name = event.data.get("tool_name")
                if tool_name == "git_commit":
                    return None
                if tool_name != "git_stage":
                    continue
                result = event.data.get("result")
                if isinstance(result, dict):
                    receipt = result.get("_stage_receipt")
                    if isinstance(receipt, dict):
                        return receipt
        return None

    def _execute_git_mutation(
        self, task_id: str, tool_name: str, parameters: dict[str, Any],
        *, invocation_id: str | None = None,
    ) -> ToolExecutionResult:
        receipt = self._latest_git_stage_receipt(task_id) if tool_name in {
            "git_stage", "git_commit"
        } else None
        try:
            normalized, snapshot = self._git_tool.prepare_mutation(
                tool_name, parameters, receipt
            )
        except (ValueError, TypeError, RuntimeError, OSError) as error:
            return self._record_validation_failure(task_id, str(error))

        approval_parameters = {
            "operation": tool_name,
            "parameters": normalized,
            "snapshot": snapshot,
            "previous_stage_receipt": receipt,
        }
        action_type = self._tools[tool_name].action_type
        try:
            approval = self._approval_manager.request_approval(
                task_id=task_id,
                action_type=action_type,
                parameters=approval_parameters,
            )
        except (ValueError, TypeError, RuntimeError, OSError) as error:
            return self._failed(
                f"Approval request failed. The Git operation was not executed: {error}"
            )

        if approval.status == ApprovalStatus.PENDING:
            return ToolExecutionResult(
                status=ToolExecutionStatus.WAITING_FOR_APPROVAL,
                approval_id=approval.approval_id,
            )
        if approval.status != ApprovalStatus.APPROVED:
            return self._failed(f"Git action is not approved: {approval.status}")

        git_tool = self._git_tool
        with git_tool.mutation_lock():
            current_receipt = self._latest_git_stage_receipt(task_id) if tool_name in {
                "git_stage", "git_commit"
            } else None
            try:
                current_normalized, current_snapshot = git_tool.capture_mutation_snapshot(
                    tool_name, parameters, current_receipt
                )
            except (ValueError, TypeError, RuntimeError, OSError) as error:
                return self._record_validation_failure(task_id, str(error))

            current_approval_parameters = {
                "operation": tool_name,
                "parameters": current_normalized,
                "snapshot": current_snapshot,
                "previous_stage_receipt": current_receipt,
            }
            if current_approval_parameters != approval_parameters:
                try:
                    refreshed = self._approval_manager.request_approval(
                        task_id=task_id,
                        action_type=action_type,
                        parameters=current_approval_parameters,
                    )
                except (ValueError, TypeError, RuntimeError, OSError) as error:
                    return self._failed(
                        f"Updated Git approval request failed; operation was not executed: {error}"
                    )
                if refreshed.status == ApprovalStatus.PENDING:
                    return ToolExecutionResult(
                        status=ToolExecutionStatus.WAITING_FOR_APPROVAL,
                        approval_id=refreshed.approval_id,
                    )
                return self._failed(
                    "Git repository changed after approval; the original operation was not executed"
                )

            try:
                git_tool._validate_mutation_preconditions(
                    tool_name, current_normalized, current_snapshot, current_receipt
                )
            except (ValueError, TypeError, RuntimeError, OSError) as error:
                return self._record_validation_failure(task_id, str(error))

            try:
                if not self._approval_manager.is_approved(
                    task_id=task_id,
                    action_type=action_type,
                    parameters=current_approval_parameters,
                ):
                    return self._failed(
                        "Git approval verification failed. The operation was not executed."
                    )
            except (ValueError, TypeError, RuntimeError, OSError) as error:
                return self._failed(
                    f"Git approval verification failed. The operation was not executed: {error}"
                )

            execution_id = None
            try:
                if invocation_id is not None:
                    self._execution_recorder.prepare_invocation(
                        task_id, invocation_id, tool_name, parameters,
                        approval_id=approval.approval_id,
                        approval_action_type=action_type,
                        approval_parameters=current_approval_parameters,
                        git_snapshot=current_snapshot,
                    )
                execution_id = self._execution_recorder.start_execution(task_id)
                if invocation_id is not None:
                    self._execution_recorder.mark_invocation_dispatching(
                        task_id, invocation_id, tool_name, parameters, execution_id
                    )
            except (ExecutionRecorderError, ValueError, TypeError) as error:
                if execution_id is not None:
                    if invocation_id is not None:
                        try:
                            self._execution_recorder.mark_invocation_uncertain(
                                invocation_id, execution_id,
                                f"Could not persist dispatch boundary: {error}",
                            )
                        except ExecutionRecorderError:
                            pass
                    else:
                        try:
                            self._execution_recorder.fail_execution(execution_id, str(error))
                        except ExecutionRecorderError:
                            pass
                return self._failed(
                    f"Could not durably prepare Git execution; operation was not executed: {error}"
                )

            try:
                result = git_tool._execute_approved_mutation(
                    tool_name, current_normalized, current_snapshot, current_receipt
                )
            except GitSnapshotChangedError as error:
                message = str(error)
                try:
                    if invocation_id is not None:
                        self._execution_recorder.reset_invocation_after_pre_dispatch_abort(
                            invocation_id, execution_id, message
                        )
                    else:
                        self._execution_recorder.fail_execution(execution_id, message)
                except ExecutionRecorderError as recorder_error:
                    if invocation_id is not None:
                        try:
                            self._execution_recorder.mark_invocation_uncertain(
                                invocation_id, execution_id,
                                f"Could not record pre-dispatch abort: {recorder_error}",
                            )
                        except ExecutionRecorderError:
                            pass
                    return ToolExecutionResult(
                        status=ToolExecutionStatus.FAILED,
                        execution_id=execution_id,
                        error=f"Git snapshot changed before dispatch; recording failed: {recorder_error}",
                    )
                refreshed_parameters = {
                    "operation": tool_name,
                    "parameters": current_normalized,
                    "snapshot": error.snapshot,
                    "previous_stage_receipt": current_receipt,
                }
                try:
                    refreshed = self._approval_manager.request_approval(
                        task_id=task_id,
                        action_type=action_type,
                        parameters=refreshed_parameters,
                    )
                except (ValueError, TypeError, RuntimeError, OSError) as approval_error:
                    return self._failed(
                        "Git snapshot changed before dispatch; "
                        f"new approval could not be requested: {approval_error}"
                    )
                if refreshed.status == ApprovalStatus.PENDING:
                    return ToolExecutionResult(
                        status=ToolExecutionStatus.WAITING_FOR_APPROVAL,
                        approval_id=refreshed.approval_id,
                    )
                return self._failed(
                    "Git snapshot changed before dispatch; retry the action "
                    "to continue with the newly approved snapshot"
                )
            # Every Git dispatch exception must fail closed to avoid unsafe replay.
            except Exception as error:  # noqa: BLE001
                try:
                    if invocation_id is not None:
                        self._execution_recorder.mark_invocation_uncertain(
                            invocation_id, execution_id,
                            f"Git mutation outcome is uncertain: {error}",
                        )
                    else:
                        self._execution_recorder.fail_execution(execution_id, str(error))
                except ExecutionRecorderError as recorder_error:
                    return ToolExecutionResult(
                        status=ToolExecutionStatus.FAILED,
                        execution_id=execution_id,
                        error=f"Git operation outcome is uncertain: {error}; recording failed: {recorder_error}",
                    )
                return ToolExecutionResult(
                    status=ToolExecutionStatus.FAILED,
                    execution_id=execution_id,
                    error=(
                        f"Git operation outcome is uncertain; automatic replay is blocked: {error}"
                        if invocation_id is not None else str(error)
                    ),
                )

            try:
                if invocation_id is not None:
                    self._execution_recorder.finish_invocation(
                        execution_id, invocation_id, tool_name, result
                    )
                else:
                    self._execution_recorder.finish_execution(
                        execution_id,
                        {"tool_name": tool_name, "result": result},
                    )
            except ExecutionRecorderError as error:
                return ToolExecutionResult(
                    status=ToolExecutionStatus.FAILED,
                    execution_id=execution_id,
                    result={key: value for key, value in result.items() if not key.startswith("_")},
                    error=f"Git operation succeeded, but its completion could not be recorded: {error}",
                )

            return ToolExecutionResult(
                status=ToolExecutionStatus.SUCCEEDED,
                execution_id=execution_id,
                result={key: value for key, value in result.items() if not key.startswith("_")},
            )

    def _validate_invocation_approval(
            self,
            invocation: dict[str, Any],
            task_id: str,
    ) -> None:
        approval_id = invocation["approval_id"]
        action_type = invocation["approval_action_type"]
        fingerprint = invocation["approval_fingerprint"]
        definition = self._tools.get(invocation["action"])
        if definition is None:
            raise ExecutionRecorderError(
                "Invocation approval provenance references an unknown action"
            )
        if approval_id is None:
            if (
                definition.requires_approval
                or action_type is not None
                or fingerprint is not None
                or invocation.get("approval_parameters_json") is not None
                or invocation.get("git_snapshot_json") is not None
            ):
                raise ExecutionRecorderError(
                    "Invocation approval provenance is missing or incomplete"
                )
            return
        if not definition.requires_approval:
            raise ExecutionRecorderError(
                "Invocation approval provenance exists for an action that does not require approval"
            )
        if not isinstance(approval_id, str) or not approval_id:
            raise ExecutionRecorderError("Invocation approval ID is invalid")
        if action_type != definition.action_type:
            raise ExecutionRecorderError(
                "Invocation approval action type does not match the executed action"
            )

        try:
            invocation_parameters = json.loads(invocation["parameters_json"])
            approval_parameters = json.loads(
                invocation["approval_parameters_json"]
            )
            git_snapshot = (
                json.loads(invocation["git_snapshot_json"])
                if invocation.get("git_snapshot_json") is not None
                else None
            )
        except (TypeError, ValueError) as error:
            raise ExecutionRecorderError(
                "Invocation approval provenance contains invalid persisted JSON"
            ) from error

        if not isinstance(invocation_parameters, dict) or not isinstance(
            approval_parameters, dict
        ):
            raise ExecutionRecorderError(
                "Invocation approval provenance has an invalid parameter shape"
            )

        approval = self._approval_manager.get_approval(approval_id)
        if (
            approval.task_id != task_id
            or approval.action_type != definition.action_type
            or approval.status != ApprovalStatus.APPROVED
        ):
            raise ExecutionRecorderError(
                "Original invocation approval is missing, changed, or not approved"
            )

        _, actual_fingerprint = self._approval_manager._serialize_parameters(
            approval.parameters
        )
        if actual_fingerprint != fingerprint:
            raise ExecutionRecorderError(
                "Original invocation approval fingerprint does not match"
            )
        if approval.parameters != approval_parameters:
            raise ExecutionRecorderError(
                "Stored approval parameters do not match the referenced approval"
            )

        if invocation["action"] in {
            "git_create_and_switch_branch", "git_stage", "git_commit"
        }:
            if set(approval_parameters) != {
                "operation", "parameters", "snapshot", "previous_stage_receipt"
            }:
                raise ExecutionRecorderError(
                    "Git approval provenance has an invalid parameter shape"
                )
            if approval_parameters["operation"] != invocation["action"]:
                raise ExecutionRecorderError(
                    "Git approval operation does not match the invocation action"
                )
            if not isinstance(approval_parameters["parameters"], dict):
                raise ExecutionRecorderError(
                    "Git approval parameters are invalid"
                )
            if invocation["action"] == "git_create_and_switch_branch":
                normalized_parameters = {
                    "branch_name": invocation_parameters.get("branch_name")
                }
            else:
                try:
                    normalized_parameters = self._git_tool._normalize_mutation_parameters(
                        invocation["action"], invocation_parameters
                    )
                except (ValueError, TypeError, RuntimeError, OSError) as error:
                    raise ExecutionRecorderError(
                        f"Git invocation parameters cannot be validated: {error}"
                    ) from error
            if approval_parameters["parameters"] != normalized_parameters:
                raise ExecutionRecorderError(
                    "Git approved parameters do not match the invocation parameters"
                )
            if (
                not isinstance(git_snapshot, dict)
                or approval_parameters["snapshot"] != git_snapshot
            ):
                raise ExecutionRecorderError(
                    "Git approved snapshot does not match the actual dispatch snapshot"
                )
        else:
            if approval_parameters != invocation_parameters:
                raise ExecutionRecorderError(
                    "Approved parameters do not match the invocation parameters"
                )
            if git_snapshot is not None:
                raise ExecutionRecorderError(
                    "Non-Git invocation contains an unexpected Git dispatch snapshot"
                )

    @staticmethod
    def _validate_parameters(
        parameters: dict[str, Any],
        definition: _ToolDefinition,
    ) -> str | None:
        if not isinstance(parameters, dict):
            return "Tool parameters must be a dictionary"

        if not all(isinstance(key, str) for key in parameters):
            return "Parameter names must be strings"

        actual = set(parameters)
        missing = definition.required_parameters - actual
        unexpected = (
            actual
            - definition.required_parameters
            - definition.optional_parameters
        )

        if missing:
            return f"Missing parameters: {', '.join(sorted(missing))}"

        if unexpected:
            return f"Unexpected parameters: {', '.join(sorted(unexpected))}"

        return None

    @staticmethod
    def _validate_git_parameters(
        tool_name: str,
        parameters: dict[str, Any],
    ) -> str | None:
        if tool_name == "git_log":
            limit = parameters.get("limit", 20)
            if (
                isinstance(limit, bool)
                or not isinstance(limit, int)
                or not 1 <= limit <= 100
            ):
                return "Parameter 'limit' must be an integer between 1 and 100"

        if tool_name in {"git_diff", "git_staged_diff"}:
            paths = parameters.get("paths", [])
            if not isinstance(paths, list):
                return "Parameter 'paths' must be a list"

        return None

    def _record_validation_failure(
        self,
        task_id: str,
        error: str,
    ) -> ToolExecutionResult:
        try:
            execution_id = self._execution_recorder.start_execution(task_id)
        except ExecutionRecorderError as recorder_error:
            return self._failed(
                f"Parameter validation failed: {error}. "
                "Could not start execution record: "
                f"{recorder_error}"
            )

        try:
            self._execution_recorder.fail_execution(execution_id, error)
        except ExecutionRecorderError as recorder_error:
            return ToolExecutionResult(
                status=ToolExecutionStatus.FAILED,
                execution_id=execution_id,
                error=(
                    f"Parameter validation failed: {error}. "
                    "Additionally, validation failure could not be "
                    f"recorded: {recorder_error}"
                ),
            )

        return ToolExecutionResult(
            status=ToolExecutionStatus.FAILED,
            execution_id=execution_id,
            error=error,
        )

    @staticmethod
    def _failed(error: str) -> ToolExecutionResult:
        return ToolExecutionResult(
            status=ToolExecutionStatus.FAILED,
            error=error,
        )
