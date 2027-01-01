"""Verify logical checkpoint and write removal in a disposable LangGraph store."""

import argparse
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
from contextlib import closing, contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

EVIDENCE_VERSION = "afterstate/application/v1"
SET_VERSION = "afterstate/application-set/v1"
CONTRACT = {
    "version": EVIDENCE_VERSION,
    "operation": "reset",
    "probe": "database_record",
    "expectation": "remove",
}
FINGERPRINT = hashlib.sha256(json.dumps(CONTRACT, separators=(",", ":")).encode()).hexdigest()
PHASES = {
    "prepared": "prepared",
    "transition": "transitioned",
    "observed": "observed",
    "cleanup": "cleaned",
}
KEYS = {
    "checkpoints": ("thread_id", "checkpoint_ns", "checkpoint_id"),
    "writes": ("thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "idx"),
}
PINS = {
    "langgraph": "1.3.6",
    "langgraph-checkpoint": "4.4.2",
    "langgraph-checkpoint-sqlite": "3.2.0",
}


class InvalidCheck(RuntimeError):
    """A fixture control or evidence check had an unexpected outcome."""


class ControlFailed(InvalidCheck):
    """A verified observation contradicted the expected control."""


def require(condition, reason, error=InvalidCheck):
    if not condition:
        raise error(reason)


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream)
        stream.write("\n")


class Store:
    def __init__(self, path):
        self.path = path
        self.guard = uuid4().hex
        self.alias = uuid4().hex
        self.root_identity = self.identity(path.parent)
        self.fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        info = os.fstat(self.fd)
        self.file_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        try:
            with self.connect("rw") as connection:
                connection.execute("CREATE TABLE fixture_identity (guard TEXT NOT NULL)")
                connection.execute("INSERT INTO fixture_identity VALUES (?)", (self.guard,))
                connection.commit()
        except BaseException:
            os.close(self.fd)
            raise

    @staticmethod
    def identity(path):
        info = path.stat(follow_symlinks=False)
        return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)

    def continuity(self, path):
        try:
            if (
                self.identity(path.parent) != self.root_identity
                or self.identity(path) != self.file_identity
            ):
                return "changed"
        except FileNotFoundError:
            return "unknown"
        except PermissionError:
            return "denied"
        return "verified"

    @contextmanager
    def connect(self, mode, path=None):
        selected = self.path if path is None else path
        require(self.continuity(selected) == "verified", "store_identity_unverified")
        with closing(
            sqlite3.connect(
                selected.as_uri() + f"?mode={mode}", uri=True, check_same_thread=False, timeout=1
            )
        ) as connection:
            yield connection

    def snapshot(self, path=None):
        selected = self.path if path is None else path
        continuity = self.continuity(selected)
        if continuity != "verified":
            return continuity, {}
        rows = {}
        try:
            # Open the existing fixture so SQLite can finalize its WAL sidecars.
            # Query-only mode prevents the observer from changing logical rows.
            with self.connect("rw", selected) as connection:
                connection.execute("PRAGMA query_only = ON")
                connection.row_factory = sqlite3.Row
                connection.execute("BEGIN")
                guards = connection.execute("SELECT guard FROM fixture_identity LIMIT 2").fetchall()
                if [row[0] for row in guards] != [self.guard]:
                    return "changed", {}
                for table, keys in KEYS.items():
                    # Identifiers come only from the fixed saver schema above.
                    order = ", ".join(keys)
                    for row in connection.execute(f"SELECT * FROM {table} ORDER BY {order}"):
                        key = (table, *(row[column] for column in keys))
                        rows[key] = tuple(row)
        except PermissionError:
            return "denied", {}
        except (OSError, sqlite3.Error, InvalidCheck):
            return "error", {}
        continuity = self.continuity(selected)
        return continuity, rows if continuity == "verified" else {}

    def close_verified(self):
        # Check after the write and observation connections have closed.
        return self.continuity(self.path) == "verified" and not any(
            os.path.lexists(f"{self.path}{suffix}") for suffix in ("-journal", "-wal", "-shm")
        )


def owned_rows(rows, thread):
    return {key: row for key, row in rows.items() if key[1] == thread}


def observed(continuity, rows, key, marker):
    if continuity != "verified":
        state = {"denied": "denied", "error": "error"}.get(continuity, "replaced")
    elif key not in rows:
        state = "absent"
    else:
        state = "matching" if rows[key] == marker else "changed"
    return {"continuity": continuity, "state": state}


class Attempt:
    def __init__(self, store, session, plan, discovered, root, name):
        self.store = store
        self.root = root
        self.records = []
        attempt = uuid4().hex
        for role, thread in plan.items():
            for key, row in owned_rows(discovered, thread).items():
                binding = {
                    "session": session,
                    "attempt": attempt,
                    "contract": FINGERPRINT,
                    "store": store.alias,
                    "record": uuid4().hex,
                }
                self.records.append((role, key, row, binding))
        require(0 < len(self.records) <= 64, "invalid_record_enrollment")
        self.expected = root / f"{name}-expected.json"
        save(
            self.expected,
            {
                "version": SET_VERSION,
                "operation": "reset",
                "records": [entry[3] for entry in self.records],
            },
        )
        save(
            root / f"{name}-keys.json",
            [{"record": binding["record"], "key": key} for _, key, _, binding in self.records],
        )
        current, rows = self.store.snapshot()
        require(
            current == "verified"
            and all(
                observed(current, rows, key, row)["state"] == "matching"
                for _, key, row, _ in self.records
            ),
            "preparation_unverified",
        )

    def evaluate(self, binary, name, observation, transition, expected_decision):
        continuity, rows = observation
        cleanup = "complete" if self.store.close_verified() else "error"
        documents = []
        for _, key, row, binding in self.records:
            document = {
                "version": EVIDENCE_VERSION,
                "contract": CONTRACT,
                "store": binding["store"],
                "record": binding["record"],
            }
            states = (
                ["complete", [{"continuity": "verified", "state": "matching"}]],
                [transition, []],
                ["complete", [observed(continuity, rows, key, row)]],
                [cleanup, []],
            )
            for sequence, ((key_name, phase), (status, observations)) in enumerate(
                zip(PHASES.items(), states, strict=True), start=1
            ):
                document[key_name] = {
                    "binding": {**binding, "sequence": sequence, "phase": phase},
                    "status": status,
                    "observations": observations,
                }
            documents.append(document)
        evidence = self.root / f"{name}-evidence.json"
        save(evidence, {"version": SET_VERSION, "records": documents})
        process = subprocess.run(
            [
                binary,
                "evaluate-application-set",
                "--input",
                str(evidence),
                "--expected",
                str(self.expected),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        try:
            report = json.loads(process.stdout)
        except ValueError as error:
            raise InvalidCheck("application_report_unavailable") from error
        expected_status, expected_reason, expected_exit = expected_decision
        require(
            (report["status"], report["reason"], report["exit_code"], process.returncode)
            == (expected_status, expected_reason, expected_exit, expected_exit)
            and len(report["records"]) == len(self.records),
            "unexpected_application_decision",
        )
        counts = {}
        for (role, key, _, _), decision in zip(self.records, report["records"], strict=True):
            table = counts.setdefault(role, {}).setdefault(key[0], {})
            status = decision["predicate"]["status"]
            table[status] = table.get(status, 0) + 1
        return {"status": report["status"], "reason": report["reason"], "predicates": counts}


class State(TypedDict):
    value: int


def stage(state: State) -> State:
    return {"value": state["value"] + 6}


def finish(state: State) -> State:
    return {"value": state["value"] * 3}


def graph(saver):
    from langgraph.graph import END, START, StateGraph

    builder = StateGraph(State)
    builder.add_node("stage", stage)
    builder.add_node("finish", finish)
    builder.add_edge(START, "stage")
    builder.add_edge("stage", "finish")
    builder.add_edge("finish", END)
    return builder.compile(checkpointer=saver, interrupt_after=["stage"])


def config(thread):
    return {"configurable": {"thread_id": thread}}


def history(compiled, thread):
    return list(compiled.get_state_history(config(thread)))


def verified_rows(store):
    continuity, rows = store.snapshot()
    require(continuity == "verified", "store_observation_unverified")
    return rows


def boot_graph(store, saver_type, plan):
    with store.connect("rw") as connection:
        compiled = graph(saver_type(connection))
        for role, start in (("target", 7), ("retained", 4), ("peer", 3)):
            thread = config(plan[role])
            require(
                compiled.invoke({"value": start}, thread) == {"value": start + 6},
                "unexpected_graph_stage",
            )
            if role != "peer":
                require(
                    compiled.invoke(None, thread) == {"value": (start + 6) * 3},
                    "unexpected_graph_result",
                )


def check_history(compiled, plan):
    for role, value in (("target", 39), ("retained", 30), ("peer", 9)):
        saved = history(compiled, plan[role])
        require(len(saved) >= 2 and saved[0].values == {"value": value}, "history_not_reopened")
    require(compiled.get_state(config(plan["peer"])).next == ("finish",), "peer_not_paused")


def blocked_delete(store, saver_type, thread):
    require(
        len(thread) == 32 and all(char in "0123456789abcdef" for char in thread),
        "invalid_fixture_thread",
    )
    with store.connect("rw") as connection:
        saver = saver_type(connection)
        saver.setup()
        connection.execute(
            "CREATE TEMP TRIGGER test_block_writes BEFORE DELETE ON writes "
            f"WHEN OLD.thread_id = '{thread}' "
            "BEGIN SELECT RAISE(ABORT, 'afterstate fixture write failure'); END"
        )
        try:
            saver.delete_thread(thread)
        except sqlite3.IntegrityError as error:
            require(str(error) == "afterstate fixture write failure", "unexpected_delete_error")
        else:
            raise InvalidCheck("partial_delete_not_exercised")
        finally:
            connection.execute("DROP TRIGGER test_block_writes")
        require(
            graph(saver).get_state(config(thread)).values == {}, "partial_graph_state_not_empty"
        )


def store_controls(missing_attempt, different_attempt, store, saver_type, root, binary):
    missing = missing_attempt.evaluate(
        binary,
        "missing-store",
        store.snapshot(root / "missing.sqlite"),
        "complete",
        ("inconclusive", "store_identity_uncertain", 3),
    )
    wrong = Store(root / "different.sqlite")
    try:
        with wrong.connect("rw") as connection:
            saver_type(connection).setup()
        require(verified_rows(wrong) == {}, "different_store_not_empty")
        replaced = different_attempt.evaluate(
            binary,
            "different-store",
            store.snapshot(wrong.path),
            "complete",
            ("inconclusive", "store_identity_uncertain", 3),
        )
    finally:
        os.close(wrong.fd)
    return missing, replaced


def validate(binary, root, saver_type):
    session = uuid4().hex
    plan = {role: uuid4().hex for role in ("target", "retained", "peer")}
    save(root / "threads.json", plan)
    target, retained, peer = plan.values()
    store = Store(root / "checkpoints.sqlite")
    try:
        boot_graph(store, saver_type, plan)
        initial = verified_rows(store)
        for thread in plan.values():
            require(
                {key[0] for key in owned_rows(initial, thread)} == set(KEYS),
                "missing_checkpoint_or_write_fixture",
            )
        before_peer = owned_rows(initial, peer)
        first = Attempt(
            store, session, {"target": target, "retained": retained}, initial, root, "first"
        )
        missing_attempt = Attempt(
            store, session, {"target": target}, initial, root, "missing-store"
        )
        different_attempt = Attempt(
            store, session, {"target": target}, initial, root, "different-store"
        )
        with store.connect("rw") as connection:
            saver = saver_type(connection)
            check_history(graph(saver), plan)
            # The completed batch deliberately omits one registered thread.
            saver.delete_thread(target)

        post_first = verified_rows(store)
        require(
            post_first == before_peer | owned_rows(initial, retained),
            "omission_or_peer_mismatch",
            ControlFailed,
        )
        omission = first.evaluate(
            binary,
            "first",
            ("verified", post_first),
            "complete",
            ("fail", "owned_record_survives", 1),
        )
        missing, replaced = store_controls(
            missing_attempt, different_attempt, store, saver_type, root, binary
        )

        second = Attempt(store, session, {"retained": retained}, post_first, root, "partial")
        blocked_delete(store, saver_type, retained)
        partial_rows = verified_rows(store)
        expected_writes = {
            key: row for key, row in owned_rows(post_first, retained).items() if key[0] == "writes"
        }
        require(
            expected_writes and partial_rows == before_peer | expected_writes,
            "partial_write_control_mismatch",
            ControlFailed,
        )
        partial = second.evaluate(
            binary, "partial", ("verified", partial_rows), "error", ("error", "execution_failed", 2)
        )
        partial["registered_writes_remaining"] = len(expected_writes)

        retry = Attempt(store, session, {"retained": retained}, partial_rows, root, "retry")
        with store.connect("rw") as connection:
            saver_type(connection).delete_thread(retained)
        after_retry = verified_rows(store)
        require(after_retry == before_peer, "retry_or_peer_mismatch", ControlFailed)
        removed = retry.evaluate(
            binary,
            "retry",
            ("verified", after_retry),
            "complete",
            ("pass", "all_records_passed", 0),
        )

        with store.connect("rw") as connection:
            saver = saver_type(connection)
            compiled = graph(saver)
            require(
                not history(compiled, target) and not history(compiled, retained),
                "removed_history_available",
            )
            peer_state = compiled.get_state(config(peer))
            require(
                peer_state.values == {"value": 9} and peer_state.next == ("finish",),
                "peer_checkpoint_changed",
            )
            require(compiled.invoke(None, config(peer)) == {"value": 27}, "peer_resume_failed")
            saver.delete_thread(peer)
        require(verified_rows(store) == {}, "fixture_rows_retained", ControlFailed)
        require(store.close_verified(), "fixture_cleanup_incomplete")
        return {
            "status": "pass",
            "omission": omission,
            "missing_store": missing,
            "different_store": replaced,
            "partial_delete": partial,
            "retry": removed,
            "peer_resumed_value": 27,
            "final_rows": {"checkpoints": 0, "writes": 0},
        }
    finally:
        os.close(store.fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
    try:
        require(
            all(version(name) == pin for name, pin in PINS.items()), "unexpected_langgraph_version"
        )
        from langgraph.checkpoint.sqlite import SqliteSaver

        root = args.work_dir.resolve()
        root.mkdir(mode=0o700)
        report = validate(str(args.binary.resolve()), root, SqliteSaver)
    except ControlFailed as error:
        print(json.dumps({"status": "fail", "reason": str(error)}))
        return 1
    except InvalidCheck as error:
        print(json.dumps({"status": "incomplete", "reason": str(error)}))
        return 1
    except Exception:
        print(json.dumps({"status": "incomplete", "reason": "fixture_or_observation_error"}))
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
