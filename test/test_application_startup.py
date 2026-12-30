import sqlite3
from types import SimpleNamespace

import pytest

import local_agent
from local_agent.recovery_manager import (
    RecoveryError,
    RecoveryResult,
    UnresolvedTask,
)
from local_agent.state_manager import TaskStatus


def _stub_model_dependencies(monkeypatch, app_module):
    settings = SimpleNamespace(
        base_url="http://localhost:1235/v1",
        api_key="test-key",
        timeout=120.0,
        models={"planner": "test-model", "reviewer": "test-model"},
    )
    monkeypatch.setattr(
        app_module.ModelSettings,
        "from_env",
        classmethod(lambda cls: settings),
    )
    monkeypatch.setattr(
        app_module.ModelSettings,
        "from_toml",
        classmethod(lambda cls, path: settings),
    )
    clients = []

    class FakeModelClient:
        def __init__(self, **kwargs):
            self.closed = False
            self.kwargs = kwargs
            clients.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(app_module, "ModelClient", FakeModelClient)
    monkeypatch.setattr(app_module, "ModelRouter", lambda *args: object())
    monkeypatch.setattr(app_module, "_build_orchestrator", lambda **kwargs: object())
    return clients


def _set_project_root(monkeypatch, tmp_path, app_module):
    project_root = tmp_path / "project"
    package_file = project_root / "src" / "local_agent" / "__init__.py"
    package_file.parent.mkdir(parents=True)
    monkeypatch.setattr(app_module, "__file__", str(package_file))
    return project_root


def test_main_recovers_before_ui_and_closes_resources(
    monkeypatch,
    tmp_path,
    capsys,
):
    calls = []
    captured = {}
    project_root = _set_project_root(monkeypatch, tmp_path, local_agent)
    clients = _stub_model_dependencies(monkeypatch, local_agent)

    class FakeRecoveryManager:
        def __init__(
            self,
            *,
            state_manager,
            execution_recorder,
            approval_manager,
        ):
            captured["state_manager"] = state_manager
            captured["execution_recorder"] = execution_recorder
            captured["approval_manager"] = approval_manager

        def recover(self):
            calls.append("recover")
            return RecoveryResult(
                recovered_task_ids=(),
                waiting_for_approval_task_ids=(),
                unresolved_tasks=(
                    UnresolvedTask(
                        task_id="task-123",
                        status=TaskStatus.RUNNING,
                        reason="Execution outcome is unknown.",
                    ),
                ),
            )

    class FakeUserInterface:
        def __init__(self, **kwargs):
            pass

        def run(self):
            assert calls == ["recover"]
            calls.append("ui")

    monkeypatch.setattr(local_agent, "RecoveryManager", FakeRecoveryManager)
    monkeypatch.setattr(local_agent, "UserInterface", FakeUserInterface)

    local_agent.main([])

    state_manager = captured["state_manager"]
    execution_recorder = captured["execution_recorder"]
    approval_manager = captured["approval_manager"]

    assert calls == ["recover", "ui"]
    assert state_manager.database_path == project_root / "data" / "agent.db"
    assert execution_recorder.database_path == str(state_manager.database_path)
    assert execution_recorder.trace_directory == project_root / "data" / "traces"
    assert approval_manager.connection is state_manager.connection
    assert "task-123" in capsys.readouterr().out
    assert len(clients) == 1 and clients[0].closed is True

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        execution_recorder._connection.execute("SELECT 1")


def test_main_does_not_start_ui_when_recovery_fails_and_closes_client(
    monkeypatch,
    tmp_path,
):
    interface_constructed = False
    _set_project_root(monkeypatch, tmp_path, local_agent)
    clients = _stub_model_dependencies(monkeypatch, local_agent)

    class FailingRecoveryManager:
        def __init__(self, **kwargs):
            pass

        def recover(self):
            raise RecoveryError("Task task-456 has inconsistent state")

    class ForbiddenUserInterface:
        def __init__(self, **kwargs):
            nonlocal interface_constructed
            interface_constructed = True

    monkeypatch.setattr(
        local_agent,
        "RecoveryManager",
        FailingRecoveryManager,
    )
    monkeypatch.setattr(
        local_agent,
        "UserInterface",
        ForbiddenUserInterface,
    )

    with pytest.raises(RecoveryError, match="task-456"):
        local_agent.main([])

    assert interface_constructed is False
    assert len(clients) == 1 and clients[0].closed is True


def test_main_closes_recorder_when_recovery_fails(
    monkeypatch,
    tmp_path,
):
    created_recorders = []
    original_recorder = local_agent.ExecutionRecorder
    _set_project_root(monkeypatch, tmp_path, local_agent)
    _stub_model_dependencies(monkeypatch, local_agent)

    class TrackingExecutionRecorder(original_recorder):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.closed = False
            created_recorders.append(self)

        def close(self):
            self.closed = True
            super().close()

    class FailingRecoveryManager:
        def __init__(self, **kwargs):
            pass

        def recover(self):
            raise RecoveryError("Task task-789 has inconsistent state")

    monkeypatch.setattr(
        local_agent,
        "ExecutionRecorder",
        TrackingExecutionRecorder,
    )
    monkeypatch.setattr(
        local_agent,
        "RecoveryManager",
        FailingRecoveryManager,
    )

    with pytest.raises(RecoveryError, match="task-789"):
        local_agent.main([])

    assert len(created_recorders) == 1
    assert created_recorders[0].closed is True
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        created_recorders[0]._connection.execute("SELECT 1")


def test_main_rejects_invalid_model_configuration_before_startup(
    monkeypatch,
    tmp_path,
):
    project_root = _set_project_root(monkeypatch, tmp_path, local_agent)

    def reject_configuration(cls):
        from local_agent.model_config import ModelConfigurationError

        raise ModelConfigurationError("planner model ID is missing")

    monkeypatch.setattr(
        local_agent.ModelSettings,
        "from_env",
        classmethod(reject_configuration),
    )

    class ForbiddenModelClient:
        def __init__(self, **kwargs):
            raise AssertionError("ModelClient must not be created")

    monkeypatch.setattr(local_agent, "ModelClient", ForbiddenModelClient)

    with pytest.raises(ValueError, match="planner model ID"):
        local_agent.main([])

    assert not (project_root / "data").exists()



def test_main_uses_configured_database_traces_and_workspace(
    monkeypatch,
    tmp_path,
):
    project_root = _set_project_root(monkeypatch, tmp_path, local_agent)
    clients = _stub_model_dependencies(monkeypatch, local_agent)
    config_path = tmp_path / "profiles" / "test.toml"
    config_path.parent.mkdir()
    config_path.write_text(
        """
[paths]
database_path = "../isolated/agent.db"
trace_directory = "../isolated/traces"
workspace_path = "../isolated/workspace"
""",
        encoding="utf-8",
    )
    expected_database = (tmp_path / "isolated/agent.db").resolve()
    expected_traces = (tmp_path / "isolated/traces").resolve()
    expected_workspace = (tmp_path / "isolated/workspace").resolve()
    captured = {}

    class FakeRecoveryManager:
        def __init__(
            self,
            *,
            state_manager,
            execution_recorder,
            approval_manager,
        ):
            captured["state_manager"] = state_manager
            captured["execution_recorder"] = execution_recorder
            captured["approval_manager"] = approval_manager

        def recover(self):
            return RecoveryResult(
                recovered_task_ids=(),
                waiting_for_approval_task_ids=(),
                unresolved_tasks=(),
            )

    class FakeUserInterface:
        def __init__(self, **kwargs):
            pass

        def run(self):
            pass

    monkeypatch.setattr(local_agent, "RecoveryManager", FakeRecoveryManager)
    monkeypatch.setattr(local_agent, "UserInterface", FakeUserInterface)
    monkeypatch.setattr(
        local_agent,
        "_build_orchestrator",
        lambda **kwargs: captured.update(kwargs) or object(),
    )

    local_agent.main(["--config", str(config_path)])

    state_manager = captured["state_manager"]
    execution_recorder = captured["execution_recorder"]
    assert state_manager.database_path == expected_database
    assert execution_recorder.database_path == str(expected_database)
    assert execution_recorder.trace_directory == expected_traces
    assert captured["workspace_path"] == expected_workspace
    assert expected_database.parent.is_dir()
    assert expected_traces.is_dir()
    assert expected_workspace.is_dir()
    assert not (project_root / "data").exists()
    assert len(clients) == 1 and clients[0].closed is True


def test_main_rejects_missing_path_config_before_side_effects(
    monkeypatch,
    tmp_path,
):
    project_root = _set_project_root(monkeypatch, tmp_path, local_agent)
    clients = _stub_model_dependencies(monkeypatch, local_agent)

    with pytest.raises(SystemExit) as error:
        local_agent.main(["--config", str(tmp_path / "missing.toml")])

    assert error.value.code == 2
    assert clients == []
    assert not (project_root / "data").exists()


def test_main_creates_and_closes_both_provider_clients(
    monkeypatch,
    tmp_path,
):
    project_root = _set_project_root(monkeypatch, tmp_path, local_agent)
    clients = _stub_model_dependencies(monkeypatch, local_agent)
    config_path = tmp_path / "profile.toml"
    config_path.write_text(
        """
[paths]
database_path = "data/agent.db"
trace_directory = "data/traces"
workspace_path = "workspace"
""",
        encoding="utf-8",
    )
    endpoints = {
        "lm_studio": SimpleNamespace(
            base_url="http://localhost:1235/v1",
            api_key="lm-studio",
            timeout=90,
        ),
        "ollama": SimpleNamespace(
            base_url="http://localhost:11434/v1",
            api_key="ollama",
            timeout=90,
        ),
    }
    settings = SimpleNamespace(
        models={"planner": "planner-model", "reviewer": "reviewer-model"},
        providers={"planner": "lm_studio", "reviewer": "ollama"},
        endpoints=endpoints,
    )
    monkeypatch.setattr(
        local_agent.ModelSettings,
        "from_toml",
        classmethod(lambda cls, path: settings),
    )

    class FakeRecoveryManager:
        def __init__(self, **kwargs):
            pass

        def recover(self):
            return RecoveryResult(
                recovered_task_ids=(),
                waiting_for_approval_task_ids=(),
                unresolved_tasks=(),
            )

    class FakeUserInterface:
        def __init__(self, **kwargs):
            pass

        def run(self):
            pass

    captured = {}
    monkeypatch.setattr(local_agent, "RecoveryManager", FakeRecoveryManager)
    monkeypatch.setattr(local_agent, "UserInterface", FakeUserInterface)
    monkeypatch.setattr(
        local_agent,
        "_build_orchestrator",
        lambda **kwargs: captured.update(kwargs) or object(),
    )

    local_agent.main(["--config", str(config_path)])

    assert len(clients) == 2
    assert {client.kwargs["base_url"] for client in clients} == {
        "http://localhost:1235/v1",
        "http://localhost:11434/v1",
    }
    assert all(client.closed for client in clients)
    assert set(captured["model_clients"]) == {"lm_studio", "ollama"}
    assert not (project_root / "data").exists()
