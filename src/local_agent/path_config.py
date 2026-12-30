from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class PathConfigurationError(ValueError):
    """Raised when the application paths configuration is invalid."""


@dataclass(frozen=True)
class ApplicationPaths:
    database_path: Path
    trace_directory: Path
    workspace_path: Path

    @classmethod
    def defaults(cls, project_root: str | Path) -> ApplicationPaths:
        root = Path(project_root).resolve()
        data_directory = root / "data"
        return cls(
            database_path=data_directory / "agent.db",
            trace_directory=data_directory / "traces",
            workspace_path=root,
        )

    def create_directories(self) -> None:
        """Create only the directories explicitly selected by this config."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.trace_directory.mkdir(parents=True, exist_ok=True)
        self.workspace_path.mkdir(parents=True, exist_ok=True)


_REQUIRED_PATH_FIELDS = {
    "database_path",
    "trace_directory",
    "workspace_path",
}


def load_application_paths(config_path: str | Path) -> ApplicationPaths:
    """Load and validate paths; relative values use the TOML folder."""
    supplied_path = Path(config_path).expanduser()
    try:
        resolved_config = supplied_path.resolve(strict=True)
        with resolved_config.open("rb") as config_file:
            data: Any = tomllib.load(config_file)
    except (OSError, RuntimeError, ValueError, tomllib.TOMLDecodeError) as error:
        raise PathConfigurationError(
            f"Cannot read application configuration '{supplied_path}': "
            f"{type(error).__name__}"
        ) from error

    if not isinstance(data, dict) or not {"paths"} <= set(data) or set(data) - {
        "paths", "models"
    }:
        raise PathConfigurationError(
            "Configuration must contain [paths] and optional [models] sections"
        )

    values = data["paths"]
    if not isinstance(values, dict):
        raise PathConfigurationError("[paths] must be a TOML table")

    missing = _REQUIRED_PATH_FIELDS - values.keys()
    unknown = values.keys() - _REQUIRED_PATH_FIELDS
    if missing:
        raise PathConfigurationError(
            "Missing required [paths] field(s): "
            + ", ".join(sorted(missing))
        )
    if unknown:
        raise PathConfigurationError(
            "Unknown [paths] field(s): " + ", ".join(sorted(unknown))
        )

    base_directory = resolved_config.parent
    resolved_values: dict[str, Path] = {}
    for field_name in sorted(_REQUIRED_PATH_FIELDS):
        value = values[field_name]
        if not isinstance(value, str) or not value.strip():
            raise PathConfigurationError(
                f"[paths].{field_name} must be a non-empty string"
            )
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = base_directory / path
        try:
            resolved_values[field_name] = path.resolve()
        except (OSError, RuntimeError, ValueError) as error:
            raise PathConfigurationError(
                f"Cannot resolve [paths].{field_name}: {type(error).__name__}"
            ) from error

    return ApplicationPaths(
        database_path=resolved_values["database_path"],
        trace_directory=resolved_values["trace_directory"],
        workspace_path=resolved_values["workspace_path"],
    )
