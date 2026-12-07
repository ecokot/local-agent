import json
import sqlite3
from pathlib import Path

import pytest

from local_agent.execution import (
    ExecutionEvent,
    ExecutionEventType,
    ExecutionRecorder,
    ExecutionRecorderError,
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
from local_agent.state_manager import StateManager


class FailingConnection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        if "INSERT INTO execution_events" in sql:
            raise sqlite3.OperationalError(
                "Simulated database failure"
            )

        return super().execute(sql, parameters)


@pytest.fixture
def task_id(tmp_path):
    with StateManager(tmp_path / "agent.db") as state:
        return state.create_task("Test task")


@pytest.fixture
def recorder(tmp_path, task_id):
    instance = ExecutionRecorder(
        tmp_path / "agent.db",
        tmp_path / "traces",
    )
    yield instance
    instance.close()


def test_create_event():
    event = ExecutionEvent.create(
        "execution-001",
        "TASK_STARTED",
        {"task": "Create calculator"},
    )

    assert event.execution_id == "execution-001"
    assert event.event_type == "TASK_STARTED"
    assert event.data == {"task": "Create calculator"}
    assert event.event_id
    assert event.timestamp


def test_event_ids_are_unique():
    first = ExecutionEvent.create("execution-001", "STARTED")
    second = ExecutionEvent.create("execution-001", "STARTED")

    assert first.event_id != second.event_id


def test_empty_execution_id_is_rejected():
    with pytest.raises(ValueError):
        ExecutionEvent.create("", "STARTED")


def test_empty_event_type_is_rejected():
    with pytest.raises(ValueError):
        ExecutionEvent.create("execution-001", "")


def test_event_is_immutable():
    event = ExecutionEvent.create("execution-001", "STARTED")

    with pytest.raises(AttributeError):
        event.event_type = "FAILED"


def test_start_execution(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    assert recorder.get_status(execution_id) == "RUNNING"


def test_record_event(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    event = recorder.record_event(
        execution_id,
        "FILE_CREATED",
        {"path": "main.py"},
    )

    events = recorder.get_events(execution_id)

    assert events[-1].event_id == event.event_id
    assert events[-1].event_type == "FILE_CREATED"


def test_finish_execution(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    recorder.finish_execution(
        execution_id,
        {"result": "success"},
    )

    assert recorder.get_status(execution_id) == "SUCCEEDED"


def test_fail_execution(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    recorder.fail_execution(execution_id, "Test error")

    assert recorder.get_status(execution_id) == "FAILED"


def test_cannot_finish_execution_twice(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    recorder.finish_execution(execution_id)

    with pytest.raises(ExecutionRecorderError):
        recorder.finish_execution(execution_id)


def test_incomplete_execution_is_detected(tmp_path, task_id):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)
    recorder.close()

    recorder = ExecutionRecorder(database, traces)

    assert execution_id in recorder.get_incomplete_executions()

    recorder.close()


def test_trace_file_contains_events(recorder, tmp_path, task_id):
    execution_id = recorder.start_execution(task_id)

    recorder.record_event(
        execution_id,
        "TEST_EVENT",
        {"value": 123},
    )

    trace_path = tmp_path / "traces" / f"{execution_id}.jsonl"
    lines = trace_path.read_text(encoding="utf-8").splitlines()

    assert len(lines) == 2
    assert json.loads(lines[1])["event_type"] == "TEST_EVENT"


def test_secrets_are_redacted(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    recorder.record_event(
        execution_id,
        "API_CALL",
        {
            "api_key": "my-secret-key",
            "endpoint": "/users",
            "nested": {
                "password": "12345",
            },
        },
    )

    event = recorder.get_events(execution_id)[-1]

    assert event.data["api_key"] == "***REDACTED***"
    assert event.data["nested"]["password"] == "***REDACTED***"
    assert event.data["endpoint"] == "/users"


def test_unknown_execution_is_rejected(recorder):
    with pytest.raises(ExecutionRecorderError):
        recorder.get_status("00000000-0000-0000-0000-000000000000")


def test_trace_is_recovered_after_write_failure(
        tmp_path,
        monkeypatch,
        task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)

    original_open = type(recorder._trace_path(execution_id)).open
    failed = False

    def failing_open(path, mode="r", *args, **kwargs):
        nonlocal failed

        if mode == "a" and not failed:
            failed = True
            raise OSError("Simulated write failure")

        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(
        type(recorder._trace_path(execution_id)),
        "open",
        failing_open,
    )

    with pytest.raises(ExecutionRecorderError):
        recorder.record_event(execution_id, "TEST_EVENT")

    recorder.close()

    monkeypatch.undo()

    recovered = ExecutionRecorder(database, traces)

    events = recovered.get_events(execution_id)
    trace_path = traces / f"{execution_id}.jsonl"
    trace_events = [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
    ]

    event_id = events[-1].event_id

    assert sum(e["event_id"] == event_id for e in trace_events) == 1

    recovered.close()


def test_recovery_does_not_duplicate_trace_events(
        recorder,
        tmp_path,
        task_id,
):
    execution_id = recorder.start_execution(task_id)

    event = recorder.record_event(execution_id, "TEST_EVENT")

    with recorder._connection:
        recorder._connection.execute(
            """
            UPDATE execution_events
            SET trace_written = 0
            WHERE event_id = ?
            """,
            (event.event_id,),
        )

    recorder._write_pending_traces()

    trace_path = tmp_path / "traces" / f"{execution_id}.jsonl"
    trace_events = [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
    ]

    assert sum(
        item["event_id"] == event.event_id
        for item in trace_events
    ) == 1


def test_start_execution_is_atomic(tmp_path, task_id):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    recorder.close()

    recorder._connection = sqlite3.connect(
        database,
        factory=FailingConnection,
        check_same_thread=False,
    )
    recorder._connection.row_factory = sqlite3.Row
    recorder._connection.execute("PRAGMA foreign_keys = ON")

    with pytest.raises(ExecutionRecorderError):
        recorder.start_execution(task_id)

    executions = recorder._connection.execute(
        "SELECT COUNT(*) FROM executions"
    ).fetchone()[0]

    events = recorder._connection.execute(
        "SELECT COUNT(*) FROM execution_events"
    ).fetchone()[0]

    assert executions == 0
    assert events == 0

    recorder.close()


def test_record_event_rejects_unknown_execution(recorder):
    with pytest.raises(ExecutionRecorderError):
        recorder.record_event(
            "00000000-0000-0000-0000-000000000000",
            "TEST_EVENT",
        )


def test_recovery_repairs_incomplete_last_trace_line(
        tmp_path,
        monkeypatch,
        task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)

    trace_path = traces / f"{execution_id}.jsonl"

    def simulate_crash():
        raise OSError("Simulated crash")

    monkeypatch.setattr(
        recorder,
        "_write_pending_traces",
        simulate_crash,
    )

    with pytest.raises(OSError, match="Simulated crash"):
        recorder.record_event(execution_id, "TEST_EVENT")

    pending = recorder._connection.execute(
        """
        SELECT trace_written
        FROM execution_events
        WHERE event_type = 'TEST_EVENT'
        """
    ).fetchone()

    assert pending["trace_written"] == 0

    with trace_path.open("a", encoding="utf-8") as file:
        file.write('{"event_id": "incomplete')

    recorder._connection.close()

    recovered = ExecutionRecorder(database, traces)

    events = recovered.get_events(execution_id)
    trace_events = [
        json.loads(line)
        for line in trace_path.read_text(encoding="utf-8").splitlines()
    ]

    assert len(events) == 2
    assert len(trace_events) == 2
    assert {event["event_id"] for event in trace_events} == {
        event.event_id for event in events
    }

    recovered.close()


def test_recovery_rejects_corrupted_middle_trace_line(
        tmp_path,
        task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)

    trace_path = traces / f"{execution_id}.jsonl"

    recorder.record_event(execution_id, "EVENT_1")
    recorder.record_event(execution_id, "EVENT_2")
    recorder.close()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE execution_events
            SET trace_written = 0
            WHERE event_type = 'EVENT_2'
            """
        )

    lines = trace_path.read_text(encoding="utf-8").splitlines()
    lines[1] = '{"event_id": "broken"} invalid'

    trace_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(ExecutionRecorderError):
        ExecutionRecorder(database, traces)


def test_recovery_handles_valid_json_without_trailing_newline(
        tmp_path,
        task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)

    trace_path = traces / f"{execution_id}.jsonl"

    recorder.close()

    content = trace_path.read_text(encoding="utf-8").rstrip("\n")
    trace_path.write_text(content, encoding="utf-8")

    recovered = ExecutionRecorder(database, traces)
    recovered.record_event(execution_id, "NEXT_EVENT")

    lines = trace_path.read_text(encoding="utf-8").splitlines()

    assert len(lines) == 2
    assert all(isinstance(json.loads(line), dict) for line in lines)

    recovered.close()


def test_execution_is_linked_to_task(recorder, task_id):
    execution_id = recorder.start_execution(task_id)

    row = recorder._connection.execute(
        """
        SELECT task_id
        FROM executions
        WHERE execution_id = ?
        """,
        (execution_id,),
    ).fetchone()

    assert row["task_id"] == task_id


def test_multiple_executions_can_belong_to_one_task(
        recorder,
        task_id,
):
    first = recorder.start_execution(task_id)
    second = recorder.start_execution(task_id)

    rows = recorder._connection.execute(
        """
        SELECT task_id
        FROM executions
        WHERE execution_id IN (?, ?)
        """,
        (first, second),
    ).fetchall()

    assert len(rows) == 2
    assert all(row["task_id"] == task_id for row in rows)


def test_execution_rejects_unknown_task(recorder):
    with pytest.raises(ExecutionRecorderError):
        recorder.start_execution(
            "00000000-0000-0000-0000-000000000000"
        )

    count = recorder._connection.execute(
        "SELECT COUNT(*) FROM executions"
    ).fetchone()[0]

    assert count == 0


def test_old_database_is_migrated(tmp_path, task_id):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    with sqlite3.connect(database) as connection:
        connection.execute("""
            CREATE TABLE executions (
                execution_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT
            )
        """)

        connection.execute("""
            INSERT INTO executions (
                execution_id,
                status,
                started_at
            )
            VALUES (
                'old-execution',
                'SUCCEEDED',
                '2026-01-01T00:00:00+00:00'
            )
        """)

    recorder = ExecutionRecorder(database, traces)

    try:
        columns = {
            row["name"]
            for row in recorder._connection.execute(
                "PRAGMA table_info(executions)"
            )
        }

        old_execution = recorder._connection.execute(
            """
            SELECT task_id
            FROM executions
            WHERE execution_id = 'old-execution'
            """
        ).fetchone()

        assert "task_id" in columns
        assert old_execution["task_id"] is None

        new_execution = recorder.start_execution(task_id)

        assert recorder.get_status(new_execution) == "RUNNING"

    finally:
        recorder.close()


def test_execution_event_deep_copies_data():
    data = {
        "request": {
            "headers": ["Authorization"],
        }
    }

    event = ExecutionEvent.create(
        "execution-001",
        ExecutionEventType.EXECUTION_STARTED,
        data,
    )

    data["request"]["headers"].append("Content-Type")

    assert event.event_type == "EXECUTION_STARTED"
    assert event.data == {
        "request": {
            "headers": ["Authorization"],
        }
    }


def test_execution_event_to_dict_deep_copies_data() -> None:
    event = ExecutionEvent.create(
        "execution-1",
        "TEST",
        {"nested": {"value": 10}},
    )

    result = event.to_dict()
    result["data"]["nested"]["value"] = 999

    assert event.data["nested"]["value"] == 10


def test_execution_event_from_dict_deep_copies_data() -> None:
    source = {
        "event_id": "event-1",
        "execution_id": "execution-1",
        "event_type": "TEST",
        "timestamp": "2026-11-19T10:00:00+00:00",
        "data": {"nested": {"value": 10}},
    }

    event = ExecutionEvent.from_dict(source)
    source["data"]["nested"]["value"] = 999

    assert event.data["nested"]["value"] == 10


def test_record_event_is_atomic(tmp_path, task_id):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)

    recorder.close()

    recorder._connection = sqlite3.connect(
        database,
        factory=FailingConnection,
        check_same_thread=False,
    )
    recorder._connection.row_factory = sqlite3.Row
    recorder._connection.execute("PRAGMA foreign_keys = ON")

    with pytest.raises(ExecutionRecorderError):
        recorder.record_event(execution_id, "TEST_EVENT")

    events = recorder.get_events(execution_id)

    assert len(events) == 1
    assert events[0].event_type == "EXECUTION_STARTED"

    recorder.close()


class FailingUpdateConnection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        if "UPDATE executions" in sql:
            raise sqlite3.OperationalError(
                "Simulated update failure"
            )

        return super().execute(sql, parameters)


def test_finish_execution_is_atomic(tmp_path, task_id):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)
    recorder.close()

    recorder._connection = sqlite3.connect(
        database,
        factory=FailingUpdateConnection,
        check_same_thread=False,
    )
    recorder._connection.row_factory = sqlite3.Row
    recorder._connection.execute("PRAGMA foreign_keys = ON")

    with pytest.raises(ExecutionRecorderError):
        recorder.finish_execution(execution_id)

    assert recorder.get_status(execution_id) == "RUNNING"

    events = recorder.get_events(execution_id)
    assert len(events) == 1
    assert events[0].event_type == "EXECUTION_STARTED"

    recorder.close()


@pytest.mark.parametrize(
    "invalid_line",
    [
        "[]",
        '"text"',
        '{"type": "TEST_EVENT"}',
    ],
)
def test_invalid_trace_event_is_rejected(
        tmp_path,
        task_id,
        invalid_line,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)
    recorder.close()

    connection = sqlite3.connect(database)
    connection.execute(
        """
        UPDATE execution_events
        SET trace_written = 0
        """
    )
    connection.commit()
    connection.close()

    trace_path = traces / f"{execution_id}.jsonl"
    trace_path.write_text(invalid_line + "\n", encoding="utf-8")

    with pytest.raises(ExecutionRecorderError):
        ExecutionRecorder(database, traces)


def test_invalid_utf8_trace_is_rejected(
        tmp_path,
        task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"

    recorder = ExecutionRecorder(database, traces)
    execution_id = recorder.start_execution(task_id)
    recorder.close()

    connection = sqlite3.connect(database)
    connection.execute(
        """
        UPDATE execution_events
        SET trace_written = 0
        """
    )
    connection.commit()
    connection.close()

    trace_path = traces / f"{execution_id}.jsonl"
    trace_path.write_bytes(b"\xff\xfe\n")

    with pytest.raises(ExecutionRecorderError):
        ExecutionRecorder(database, traces)


def test_invocation_result_and_execution_success_are_persisted_together(
    recorder, task_id,
):
    invocation_id = "invocation-recorder-roundtrip"
    parameters = {"path": "result.txt"}
    recorder.prepare_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    execution_id = recorder.start_execution(task_id)
    recorder.mark_invocation_dispatching(
        task_id, invocation_id, "read_file", parameters, execution_id
    )
    original = {"content": "saved", "nested": (1, None, {"ok": True})}

    recorder.finish_invocation(
        execution_id, invocation_id, "read_file", original
    )

    invocation = recorder.get_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    assert invocation["status"] == "SUCCEEDED"
    assert invocation["execution_id"] == execution_id
    assert recorder.get_status(execution_id) == "SUCCEEDED"
    assert recorder.get_invocation_result(invocation_id) == original


def test_corrupt_durable_invocation_result_is_quarantined(
    recorder, task_id,
):
    invocation_id = "invocation-recorder-corrupt"
    parameters = {"path": "result.txt"}
    recorder.prepare_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    execution_id = recorder.start_execution(task_id)
    recorder.mark_invocation_dispatching(
        task_id, invocation_id, "read_file", parameters, execution_id
    )
    recorder.finish_invocation(
        execution_id, invocation_id, "read_file", {"content": "saved"}
    )
    recorder._connection.execute(
        "UPDATE tool_invocations SET result_json = ? WHERE invocation_id = ?",
        ("{broken-json", invocation_id),
    )
    recorder._connection.commit()

    with pytest.raises(ExecutionRecorderError, match="corrupt"):
        recorder.get_invocation_result(invocation_id)

    invocation = recorder.get_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    assert invocation["status"] == "UNCERTAIN"



def test_finish_invocation_projection_failure_recovers_without_duplicates(
    tmp_path, task_id, monkeypatch,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"
    recorder = ExecutionRecorder(database, traces)
    invocation_id = "invocation-projection-recovery"
    parameters = {"path": "projection.txt"}

    recorder.prepare_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    execution_id = recorder.start_execution(task_id)
    recorder.mark_invocation_dispatching(
        task_id, invocation_id, "read_file", parameters, execution_id
    )

    def fail_projection():
        raise ExecutionRecorderError("simulated JSONL projection failure")

    monkeypatch.setattr(recorder, "_write_pending_traces", fail_projection)
    result = {"content": "durably completed", "metadata": (1, None)}
    recorder.finish_invocation(
        execution_id, invocation_id, "read_file", result
    )

    invocation = recorder.get_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    assert invocation["status"] == "SUCCEEDED"
    assert recorder.get_status(execution_id) == "SUCCEEDED"
    pending = recorder._connection.execute(
        """
        SELECT COUNT(*) AS count
        FROM execution_events
        WHERE execution_id = ? AND trace_written = 0
        """,
        (execution_id,),
    ).fetchone()
    assert pending["count"] == 1

    # Simulate process termination: do not call close(), which normally flushes
    # the pending projection as part of orderly shutdown.
    recorder._connection.close()
    monkeypatch.undo()

    recovered = ExecutionRecorder(database, traces)
    try:
        assert recovered.get_invocation_result(invocation_id) == result
        events = recovered.get_events(execution_id)
        finished = [
            event for event in events
            if event.event_type == "EXECUTION_FINISHED"
        ]
        assert len(finished) == 1

        # A second recovery pass must not append the same event again.
        recovered._write_pending_traces()
        trace_path = traces / f"{execution_id}.jsonl"
        trace_events = [
            json.loads(line)
            for line in trace_path.read_text(encoding="utf-8").splitlines()
        ]
        assert sum(
            item["event_id"] == finished[0].event_id
            for item in trace_events
        ) == 1
        assert recovered.get_status(execution_id) == "SUCCEEDED"
    finally:
        recovered.close()



def test_typed_invocation_result_families_survive_recorder_reopen(
    tmp_path, task_id,
):
    database = tmp_path / "agent.db"
    traces = tmp_path / "traces"
    recorder = ExecutionRecorder(database, traces)
    invocation_id = "invocation-all-result-families"
    parameters = {"request": "typed-results"}

    result = {
        "verification": VerificationReport(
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
        ),
        "listing": DirectoryListing(
            path=".",
            entries=(
                DirectoryEntry(path="src", kind="directory"),
                DirectoryEntry(path="README.md", kind="file"),
            ),
            truncated=False,
        ),
        "command": RunCommandResult(
            command=("python", "-V"),
            exit_code=None,
            stdout="",
            stderr="",
            timed_out=False,
            stdout_truncated=False,
            stderr_truncated=False,
        ),
        "nested": (Path("artifacts/output.txt"), None, ("a", "b")),
    }

    recorder.prepare_invocation(
        task_id, invocation_id, "read_file", parameters
    )
    execution_id = recorder.start_execution(task_id)
    recorder.mark_invocation_dispatching(
        task_id, invocation_id, "read_file", parameters, execution_id
    )
    recorder.finish_invocation(
        execution_id, invocation_id, "read_file", result
    )
    assert recorder.get_status(execution_id) == "SUCCEEDED"
    recorder._connection.close()

    reopened = ExecutionRecorder(database, traces)
    try:
        restored = reopened.get_invocation_result(invocation_id)
        assert restored == result
        assert isinstance(restored["verification"], VerificationReport)
        assert isinstance(restored["listing"], DirectoryListing)
        assert isinstance(restored["command"], RunCommandResult)
        assert restored["command"].exit_code is None
        assert restored["nested"][0] == Path("artifacts/output.txt")
        assert restored["nested"][1] is None
        invocation = reopened.get_invocation(
            task_id, invocation_id, "read_file", parameters
        )
        assert invocation["status"] == "SUCCEEDED"
        assert reopened.get_status(execution_id) == "SUCCEEDED"
    finally:
        reopened.close()
