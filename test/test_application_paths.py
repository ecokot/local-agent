from types import SimpleNamespace

import local_agent


def test_build_orchestrator_shares_selected_workspace_with_execution_and_verification(
    monkeypatch,
    tmp_path,
):
    captured = {}
    selected_workspace = object()

    def make_workspace_tool(name):
        def factory(workspace):
            captured[name] = workspace
            return object()

        return factory

    monkeypatch.setattr(
        local_agent,
        "Workspace",
        lambda root: captured.update(workspace_root=root) or selected_workspace,
    )
    monkeypatch.setattr(
        local_agent,
        "ExecutionBackend",
        lambda *, workspace: captured.update(
            backend=SimpleNamespace(workspace=workspace)
        ) or captured["backend"],
    )
    monkeypatch.setattr(
        local_agent,
        "RunCommandTool",
        lambda backend: SimpleNamespace(backend=backend),
    )
    monkeypatch.setattr(
        local_agent,
        "RunTestsTool",
        lambda run_command_tool: SimpleNamespace(run_command_tool=run_command_tool),
    )
    for name in (
        "ListDirectoryTool",
        "ReadFileTool",
        "CreateFileTool",
        "WriteFileTool",
        "GetDiffTool",
        "GitTool",
    ):
        monkeypatch.setattr(
            local_agent,
            name,
            make_workspace_tool(name),
        )
    monkeypatch.setattr(
        local_agent,
        "ToolExecutor",
        lambda **kwargs: captured.update(tool_executor=kwargs) or object(),
    )
    monkeypatch.setattr(
        local_agent,
        "ToolExecutorAdapter",
        lambda **kwargs: object(),
    )
    monkeypatch.setattr(
        local_agent,
        "VerificationExecutor",
        lambda **kwargs: captured.update(verification=kwargs) or object(),
    )
    monkeypatch.setattr(local_agent, "ModelPlanner", lambda **kwargs: object())
    monkeypatch.setattr(local_agent, "ModelReviewer", lambda **kwargs: object())
    monkeypatch.setattr(local_agent, "Orchestrator", lambda **kwargs: object())

    local_agent._build_orchestrator(
        workspace_path=tmp_path,
        state_manager=object(),
        approval_manager=object(),
        execution_recorder=object(),
        model_client=object(),
        model_router=object(),
    )

    assert captured["workspace_root"] == tmp_path
    assert captured["backend"].workspace is selected_workspace
    assert captured["verification"]["workspace"] is selected_workspace
    for name in (
        "ListDirectoryTool",
        "ReadFileTool",
        "CreateFileTool",
        "WriteFileTool",
        "GetDiffTool",
        "GitTool",
    ):
        assert captured[name] is selected_workspace
    assert (
        captured["tool_executor"]["run_command"].backend.workspace
        is selected_workspace
    )
