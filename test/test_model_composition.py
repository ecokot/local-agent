import local_agent


def test_composition_wires_model_roles_and_python_executor(monkeypatch, tmp_path):
    captured = {}

    class FakeWorkspace:
        def __init__(self, root):
            captured["workspace_root"] = root

    class FakeModelPlanner:
        def __init__(self, **kwargs):
            captured["planner"] = kwargs

    class FakeModelReviewer:
        def __init__(self, **kwargs):
            captured["reviewer"] = kwargs

    class FakeToolExecutor:
        def __init__(self, **kwargs):
            captured["tool_executor"] = kwargs

    class FakeAdapter:
        def __init__(self, **kwargs):
            captured["adapter"] = kwargs

    class FakeVerificationExecutor:
        def __init__(self, **kwargs):
            captured["verification"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

    class FakeContextManager:
        pass

    monkeypatch.setattr(local_agent, "Workspace", FakeWorkspace)
    monkeypatch.setattr(local_agent, "ExecutionBackend", lambda **kwargs: object())
    monkeypatch.setattr(local_agent, "RunCommandTool", lambda backend: object())
    monkeypatch.setattr(local_agent, "RunTestsTool", lambda command_tool: object())
    for name in (
        "ListDirectoryTool",
        "ReadFileTool",
        "CreateFileTool",
        "WriteFileTool",
        "GetDiffTool",
        "GitTool",
    ):
        monkeypatch.setattr(local_agent, name, lambda workspace: object())
    monkeypatch.setattr(local_agent, "ToolExecutor", FakeToolExecutor)
    monkeypatch.setattr(local_agent, "ToolExecutorAdapter", FakeAdapter)
    monkeypatch.setattr(local_agent, "VerificationExecutor", FakeVerificationExecutor)
    monkeypatch.setattr(local_agent, "ModelPlanner", FakeModelPlanner)
    monkeypatch.setattr(local_agent, "ModelReviewer", FakeModelReviewer)
    monkeypatch.setattr(local_agent, "ContextManager", FakeContextManager)
    monkeypatch.setattr(local_agent, "Orchestrator", FakeOrchestrator)

    state_manager = object()
    approval_manager = object()
    execution_recorder = object()
    model_client = object()
    model_router = object()

    result = local_agent._build_orchestrator(
        workspace_path=tmp_path,
        state_manager=state_manager,
        approval_manager=approval_manager,
        execution_recorder=execution_recorder,
        model_client=model_client,
        model_router=model_router,
    )

    planner = captured["planner"]
    reviewer = captured["reviewer"]
    executor = captured["orchestrator"]["executor"]

    assert result is not None
    assert planner["model_client"] is model_client
    assert reviewer["model_client"] is model_client
    assert planner["model_router"] is model_router
    assert reviewer["model_router"] is model_router
    assert planner["context_manager"] is not reviewer["context_manager"]
    assert captured["tool_executor"]["approval_manager"] is approval_manager
    assert captured["tool_executor"]["execution_recorder"] is execution_recorder
    assert captured["adapter"]["state_manager"] is state_manager
    assert executor is not model_client
    assert isinstance(executor, FakeAdapter)
    assert captured["verification"]["workspace"] is not None


def test_composition_uses_client_selected_for_each_role(monkeypatch, tmp_path):
    captured = {}

    class FakeWorkspace:
        def __init__(self, root):
            pass

    class FakeModelPlanner:
        def __init__(self, **kwargs):
            captured["planner"] = kwargs

    class FakeModelReviewer:
        def __init__(self, **kwargs):
            captured["reviewer"] = kwargs

    class FakeRouter:
        def get_provider(self, role):
            return {"planner": "lm_studio", "reviewer": "ollama"}[role]

    class FakeToolExecutor:
        def __init__(self, **kwargs):
            pass

    class FakeAdapter:
        def __init__(self, **kwargs):
            pass

    class FakeVerificationExecutor:
        def __init__(self, **kwargs):
            pass

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            pass

    class FakeContextManager:
        pass

    monkeypatch.setattr(local_agent, "Workspace", FakeWorkspace)
    monkeypatch.setattr(local_agent, "ExecutionBackend", lambda **kwargs: object())
    monkeypatch.setattr(local_agent, "RunCommandTool", lambda backend: object())
    monkeypatch.setattr(local_agent, "RunTestsTool", lambda command_tool: object())
    for name in (
        "ListDirectoryTool", "ReadFileTool", "CreateFileTool",
        "WriteFileTool", "GetDiffTool", "GitTool",
    ):
        monkeypatch.setattr(local_agent, name, lambda workspace: object())
    monkeypatch.setattr(local_agent, "ToolExecutor", FakeToolExecutor)
    monkeypatch.setattr(local_agent, "ToolExecutorAdapter", FakeAdapter)
    monkeypatch.setattr(local_agent, "VerificationExecutor", FakeVerificationExecutor)
    monkeypatch.setattr(local_agent, "ModelPlanner", FakeModelPlanner)
    monkeypatch.setattr(local_agent, "ModelReviewer", FakeModelReviewer)
    monkeypatch.setattr(local_agent, "ContextManager", FakeContextManager)
    monkeypatch.setattr(local_agent, "Orchestrator", FakeOrchestrator)

    planner_client = object()
    reviewer_client = object()
    local_agent._build_orchestrator(
        workspace_path=tmp_path,
        state_manager=object(),
        approval_manager=object(),
        execution_recorder=object(),
        model_client=planner_client,
        model_router=FakeRouter(),
        model_clients={
            "lm_studio": planner_client,
            "ollama": reviewer_client,
        },
    )

    assert captured["planner"]["model_client"] is planner_client
    assert captured["reviewer"]["model_client"] is reviewer_client
