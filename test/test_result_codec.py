from pathlib import Path

import pytest

from local_agent.execution.result_codec import (
    ResultCodecError,
    decode_result,
    encode_result,
)
from local_agent.execution.tools.list_directory import (
    DirectoryEntry,
    DirectoryListing,
)
from local_agent.execution.tools.run_command import RunCommandResult
from local_agent.execution.verification import (
    CriterionVerificationResult,
    VerificationDetails,
    VerificationReport,
    VerificationStatus,
)


def test_codec_round_trips_nested_dataclasses_and_tuples():
    original = VerificationReport(
        results=(
            CriterionVerificationResult(
                criterion_id="tests",
                criterion_type="pytest",
                required=True,
                passed=True,
                status=VerificationStatus.PASSED,
                details=VerificationDetails(
                    command=("uv", "run", "pytest"),
                    file_path=Path("reports/result.txt"),
                ),
            ),
        ),
        all_required_passed=True,
    )

    assert decode_result(encode_result(original)) == original


def test_codec_round_trips_directory_listing_with_nested_tuple():
    original = DirectoryListing(
        path=".",
        entries=(
            DirectoryEntry(path="src", kind="directory"),
            DirectoryEntry(path="README.md", kind="file"),
        ),
        truncated=False,
    )

    assert decode_result(encode_result(original)) == original


def test_codec_round_trips_optional_fields_and_none():
    original = RunCommandResult(
        command=("python", "-V"),
        exit_code=None,
        stdout="",
        stderr="",
        timed_out=False,
        stdout_truncated=False,
        stderr_truncated=False,
    )

    assert decode_result(encode_result(original)) == original
    assert decode_result(encode_result(None)) is None


def test_codec_rejects_unknown_dataclass_type():
    payload = (
        '{"$type":"dataclass","class":"builtins.object","fields":{}}'
    )

    with pytest.raises(ResultCodecError, match="allow-listed"):
        decode_result(payload)


def test_codec_rejects_unsupported_values():
    with pytest.raises(ResultCodecError, match="Unsupported"):
        encode_result(object())
