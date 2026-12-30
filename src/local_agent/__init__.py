import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path

from local_agent.agents.model_planner import ModelPlanner
from local_agent.agents.model_reviewer import ModelReviewer
from local_agent.agents.tool_executor_adapter import ToolExecutorAdapter
from local_agent.approval_manager import ApprovalManager
from local_agent.context_manager import ContextManager
from local_agent.execution.backend import ExecutionBackend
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
from local_agent.execution.verification import VerificationExecutor
from local_agent.execution.workspace import Workspace
from local_agent.model_client import ModelClient
from local_agent.model_config import ModelSettings
from local_agent.model_router import ModelRouter
from local_agent.orchestrator import Orchestrator
from local_agent.path_config import (
    ApplicationPaths,
    PathConfigurationError,
    load_application_paths,
)
from local_agent.recovery_manager import RecoveryManager
from local_agent.state_manager import StateManager
from local_agent.user_interface import UserInterface


def _build_orchestrator(
    *,
    workspace_path: Path,
    state_manager: StateManager,
    approval_manager: ApprovalManager,
    execution_recorder: ExecutionRecorder,
    model_client: ModelClient,
    model_router: ModelRouter,
    model_clients: Mapping[str, ModelClient] | None = None,
) -> Orchestrator:
    """Compose model roles and the existing Python-controlled execution path."""
    workspace = Workspace(workspace_path)
    run_command_tool = RunCommandTool(
        ExecutionBackend(workspace=workspace)
    )
    run_tests_tool = RunTestsTool(run_command_tool)

    tool_executor = ToolExecutor(
        approval_manager=approval_manager,
        list_directory=ListDirectoryTool(workspace),
        read_file=ReadFileTool(workspace),
        create_file=CreateFileTool(workspace),
        write_file=WriteFileTool(workspace),
        get_diff=GetDiffTool(workspace),
        run_command=run_command_tool,
        run_tests=run_tests_tool,
        git_tool=GitTool(workspace),
        execution_recorder=execution_recorder,
    )
    executor = ToolExecutorAdapter(
        tool_executor=tool_executor,
        state_manager=state_manager,
    )
    verification_executor = VerificationExecutor(
        run_tests_tool=run_tests_tool,
        run_command_tool=run_command_tool,
        workspace=workspace,
    )

    planner_client = model_client
    reviewer_client = model_client
    if model_clients is not None and hasattr(model_router, "get_provider"):
        planner_client = model_clients[model_router.get_provider("planner")]
        reviewer_client = model_clients[model_router.get_provider("reviewer")]

    planner = ModelPlanner(
        model_client=planner_client,
        model_router=model_router,
        context_manager=ContextManager(),
    )
    reviewer = ModelReviewer(
        model_client=reviewer_client,
        model_router=model_router,
        context_manager=ContextManager(),
    )

    return Orchestrator(
        state_manager=state_manager,
        approval_manager=approval_manager,
        planner=planner,
        executor=executor,
        reviewer=reviewer,
        verification_executor=verification_executor,
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="local-agent")
    parser.add_argument(
        "--config",
        type=Path,
        help="Path to the TOML application configuration",
    )
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parents[2]
    try:
        application_paths = (
            load_application_paths(args.config)
            if args.config is not None
            else ApplicationPaths.defaults(project_root)
        )
    except PathConfigurationError as error:
        parser.error(str(error))

    settings = (
        ModelSettings.from_toml(args.config)
        if args.config is not None
        else ModelSettings.from_env()
    )

    configured_providers = getattr(settings, "providers", None)
    router = (
        ModelRouter(settings.models, configured_providers)
        if configured_providers
        else ModelRouter(settings.models)
    )
    endpoints = getattr(settings, "endpoints", None)
    if endpoints:
        model_clients: dict[str, ModelClient] = {}
        used_providers = set(configured_providers.values())
        try:
            for provider, endpoint in endpoints.items():
                if provider not in used_providers:
                    continue
                model_clients[provider] = ModelClient(
                    base_url=endpoint.base_url,
                    api_key=endpoint.api_key,
                    timeout=endpoint.timeout,
                )
        except Exception:
            for client in model_clients.values():
                client.close()
            raise
    else:
        model_clients = {
            "default": ModelClient(
                base_url=settings.base_url,
                api_key=settings.api_key,
                timeout=settings.timeout,
            )
        }

    model_client = next(iter(model_clients.values()))
    try:
        application_paths.create_directories()

        with (
            StateManager(application_paths.database_path) as state_manager,
            ApprovalManager(
                connection=state_manager.connection,
                state_manager=state_manager,
            ) as approval_manager,
            ExecutionRecorder(
                application_paths.database_path,
                application_paths.trace_directory,
            ) as execution_recorder,
        ):
            recovery_result = RecoveryManager(
                state_manager=state_manager,
                execution_recorder=execution_recorder,
                approval_manager=approval_manager,
            ).recover()

            for unresolved_task in recovery_result.unresolved_tasks:
                print(
                    "Recovery requires attention: "
                    f"task {unresolved_task.task_id} remains "
                    f"{unresolved_task.status}: {unresolved_task.reason}"
                )

            orchestrator = _build_orchestrator(
                workspace_path=application_paths.workspace_path,
                state_manager=state_manager,
                approval_manager=approval_manager,
                execution_recorder=execution_recorder,
                model_client=model_client,
                model_router=router,
                model_clients=model_clients,
            )
            interface = UserInterface(
                orchestrator=orchestrator,
                approval_manager=approval_manager,
                execution_recorder=execution_recorder,
            )
            interface.run()
    finally:
        for client in model_clients.values():
            client.close()
