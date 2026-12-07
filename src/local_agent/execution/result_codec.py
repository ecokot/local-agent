from dataclasses import fields, is_dataclass
from enum import Enum
import math
from pathlib import Path
from typing import Any

from local_agent.execution.tools.create_file import CreateFileResult
from local_agent.execution.tools.get_diff import GetDiffResult
from local_agent.execution.tools.list_directory import (
    DirectoryEntry,
    DirectoryListing,
)
from local_agent.execution.tools.read_file import ReadFileResult
from local_agent.execution.tools.run_command import RunCommandResult
from local_agent.execution.tools.run_tests import RunTestsResult
from local_agent.execution.tools.write_file import WriteFileResult
from local_agent.execution.tools.git import GitBranch, GitCommit, GitStatus
from local_agent.execution.verification import (
    CriterionVerificationResult,
    VerificationDetails,
    VerificationReport,
    VerificationStatus,
)


_ALLOWED_DATACLASSES = {
    cls.__module__ + "." + cls.__qualname__: cls
    for cls in (
        CreateFileResult,
        GetDiffResult,
        DirectoryEntry,
        DirectoryListing,
        ReadFileResult,
        RunCommandResult,
        RunTestsResult,
        WriteFileResult,
        GitBranch,
        GitCommit,
        GitStatus,
        CriterionVerificationResult,
        VerificationDetails,
        VerificationReport,
    )
}
_ALLOWED_ENUMS = {
    VerificationStatus.__module__ + "." + VerificationStatus.__qualname__:
        VerificationStatus,
}


class ResultCodecError(ValueError):
    """Raised when a tool result cannot be safely encoded or decoded."""


def encode_result(value: Any) -> str:
    """Encode a supported tool result into a lossless, tagged JSON value."""
    try:
        encoded = _encode(value)
        return __import__("json").dumps(
            encoded,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError, OverflowError) as error:
        if isinstance(error, ResultCodecError):
            raise
        raise ResultCodecError(f"Unsupported tool result: {error}") from error


def decode_result(payload: str) -> Any:
    """Decode only explicitly allow-listed result types."""
    import json

    try:
        value = json.loads(payload)
        return _decode(value)
    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        if isinstance(error, ResultCodecError):
            raise
        raise ResultCodecError(f"Invalid stored tool result: {error}") from error


def _encode(value: Any) -> Any:
    # StrEnum and IntEnum must be handled before their primitive base classes.
    if isinstance(value, Enum):
        type_name = type(value).__module__ + "." + type(value).__qualname__
        if type_name not in _ALLOWED_ENUMS:
            raise ResultCodecError(f"Unsupported enum type: {type_name}")
        return {
            "$type": "enum",
            "class": type_name,
            "value": _encode(value.value),
        }
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ResultCodecError("Non-finite floats are not supported")
        return value
    if isinstance(value, Path):
        return {"$type": "path", "value": str(value)}
    if is_dataclass(value) and not isinstance(value, type):
        type_name = type(value).__module__ + "." + type(value).__qualname__
        if type_name not in _ALLOWED_DATACLASSES:
            raise ResultCodecError(f"Unsupported dataclass type: {type_name}")
        return {
            "$type": "dataclass",
            "class": type_name,
            "fields": {
                item.name: _encode(getattr(value, item.name))
                for item in fields(value)
            },
        }
    if isinstance(value, tuple):
        return {"$type": "tuple", "items": [_encode(item) for item in value]}
    if isinstance(value, list):
        return {"$type": "list", "items": [_encode(item) for item in value]}
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ResultCodecError("Result dictionaries must have string keys")
        return {
            "$type": "dict",
            "items": {
                key: _encode(item)
                for key, item in value.items()
            },
        }
    raise ResultCodecError(f"Unsupported result value type: {type(value)!r}")


def _decode(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        raise ResultCodecError("Non-finite stored floats are not supported")
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if not isinstance(value, dict):
        raise ResultCodecError("Tagged result value must be an object")
    tag = value.get("$type")
    if tag == "path" and set(value) == {"$type", "value"}:
        if not isinstance(value["value"], str):
            raise ResultCodecError("Invalid path value")
        return Path(value["value"])
    if tag == "tuple" and set(value) == {"$type", "items"}:
        if not isinstance(value["items"], list):
            raise ResultCodecError("Invalid tuple payload")
        return tuple(_decode(item) for item in value["items"])
    if tag == "list" and set(value) == {"$type", "items"}:
        if not isinstance(value["items"], list):
            raise ResultCodecError("Invalid list payload")
        return [_decode(item) for item in value["items"]]
    if tag == "dict" and set(value) == {"$type", "items"}:
        if not isinstance(value["items"], dict):
            raise ResultCodecError("Invalid dictionary payload")
        return {
            key: _decode(item)
            for key, item in value["items"].items()
        }
    if tag == "enum" and set(value) == {"$type", "class", "value"}:
        enum_type = _ALLOWED_ENUMS.get(value["class"])
        if enum_type is None:
            raise ResultCodecError("Stored enum type is not allow-listed")
        return enum_type(_decode(value["value"]))
    if tag == "dataclass" and set(value) == {"$type", "class", "fields"}:
        data_type = _ALLOWED_DATACLASSES.get(value["class"])
        if data_type is None:
            raise ResultCodecError("Stored dataclass type is not allow-listed")
        encoded_fields = value["fields"]
        if not isinstance(encoded_fields, dict):
            raise ResultCodecError("Invalid dataclass fields")
        expected = {item.name for item in fields(data_type)}
        if set(encoded_fields) != expected:
            raise ResultCodecError("Stored dataclass fields do not match type")
        return data_type(**{
            name: _decode(item)
            for name, item in encoded_fields.items()
        })
    raise ResultCodecError("Unknown or malformed tagged result value")
