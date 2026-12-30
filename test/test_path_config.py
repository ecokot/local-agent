from pathlib import Path

import pytest

from local_agent.path_config import (
    ApplicationPaths,
    PathConfigurationError,
    load_application_paths,
)


def _write_config(tmp_path: Path, content: str) -> Path:
    config_directory = tmp_path / "settings"
    config_directory.mkdir(parents=True, exist_ok=True)
    config_path = config_directory / "application.toml"
    config_path.write_text(content, encoding="utf-8")
    return config_path


def test_loads_relative_paths_from_toml_directory(tmp_path):
    config_path = _write_config(
        tmp_path,
        """
[paths]
database_path = "../isolated-data/agent.db"
trace_directory = "../isolated-data/traces"
workspace_path = "../isolated-workspace"
""",
    )

    paths = load_application_paths(config_path)

    assert paths == ApplicationPaths(
        database_path=(tmp_path / "isolated-data/agent.db").resolve(),
        trace_directory=(tmp_path / "isolated-data/traces").resolve(),
        workspace_path=(tmp_path / "isolated-workspace").resolve(),
    )


def test_loads_and_normalizes_absolute_paths(tmp_path):
    database = (tmp_path / "absolute" / ".." / "agent.db").resolve()
    traces = (tmp_path / "absolute" / "traces").resolve()
    workspace = (tmp_path / "absolute" / "workspace").resolve()
    config_path = _write_config(
        tmp_path,
        f"""
[paths]
database_path = "{database.as_posix()}"
trace_directory = "{traces.as_posix()}"
workspace_path = "{workspace.as_posix()}"
""",
    )

    paths = load_application_paths(config_path)

    assert paths.database_path == database
    assert paths.trace_directory == traces
    assert paths.workspace_path == workspace


def test_default_paths_preserve_previous_layout(tmp_path):
    paths = ApplicationPaths.defaults(tmp_path)

    assert paths.database_path == tmp_path.resolve() / "data" / "agent.db"
    assert paths.trace_directory == tmp_path.resolve() / "data" / "traces"
    assert paths.workspace_path == tmp_path.resolve()


def test_create_directories_creates_only_selected_locations(tmp_path):
    paths = ApplicationPaths(
        database_path=tmp_path / "database" / "agent.db",
        trace_directory=tmp_path / "traces",
        workspace_path=tmp_path / "workspace",
    )

    paths.create_directories()

    assert paths.database_path.parent.is_dir()
    assert paths.trace_directory.is_dir()
    assert paths.workspace_path.is_dir()


def test_missing_config_file_is_rejected(tmp_path):
    with pytest.raises(PathConfigurationError, match="Cannot read"):
        load_application_paths(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[paths\ndatabase_path = 'x'", "Cannot read"),
        (
            '[paths]\ndatabase_path = "db"\ntrace_directory = "traces"',
            "Missing required",
        ),
        (
            (
                '[paths]\ndatabase_path = "db"\ntrace_directory = "traces"\n'
                'workspace_path = "workspace"\nextra = "value"'
            ),
            r"Unknown \[paths\] field",
        ),
        (
            (
                '[paths]\ndatabase_path = "db"\ntrace_directory = 12\n'
                'workspace_path = "workspace"'
            ),
            "trace_directory must be a non-empty string",
        ),
        (
            (
                '[paths]\ndatabase_path = ""\ntrace_directory = "traces"\n'
                'workspace_path = "workspace"'
            ),
            "database_path must be a non-empty string",
        ),
        (
            (
                '[paths]\ndatabase_path = "db"\ntrace_directory = "traces"\n'
                'workspace_path = "   "'
            ),
            "workspace_path must be a non-empty string",
        ),
        (
            (
                '[paths]\ndatabase_path = "db"\ntrace_directory = "traces"\n'
                'workspace_path = "workspace"\n\n[other]\nvalue = true'
            ),
            "Configuration must contain"
        ),
    ],
)
def test_rejects_invalid_toml_schema(tmp_path, content, message):
    config_path = _write_config(tmp_path, content)

    with pytest.raises(PathConfigurationError, match=message):
        load_application_paths(config_path)


def test_rejects_non_table_paths_section(tmp_path):
    config_path = _write_config(tmp_path, 'paths = "invalid"')

    with pytest.raises(PathConfigurationError, match=r"\[paths\] must be"):
        load_application_paths(config_path)


def test_loads_paths_with_optional_models_section(tmp_path):
    config_path = _write_config(
        tmp_path,
        """
[paths]
database_path = "db/agent.db"
trace_directory = "db/traces"
workspace_path = "workspace"

[models]
timeout = 90
""",
    )

    paths = load_application_paths(config_path)

    assert paths.database_path == (tmp_path / "settings/db/agent.db").resolve()
    assert paths.trace_directory == (tmp_path / "settings/db/traces").resolve()
    assert paths.workspace_path == (tmp_path / "settings/workspace").resolve()
