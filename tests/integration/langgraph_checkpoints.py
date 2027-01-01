"""Verify LangGraph's real partial deletion, evidence and SQLite end state."""

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/langgraph/local_checkpoints.py"


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(binary, work):
    result = subprocess.run(
        [sys.executable, str(EXAMPLE), "--binary", str(binary), "--work-dir", str(work)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    report = json.loads(result.stdout)
    check(report["status"] == "pass", "the runnable example did not pass")
    partial = report["partial_delete"]
    check(
        partial["status"] == "error" and partial["reason"] == "execution_failed",
        "a failed delete was treated as a complete operation",
    )
    check(
        partial["predicates"]["retained"]
        == {
            "checkpoints": {"pass": 4},
            "writes": {"fail": 5},
        },
        "the collector lost the partial write failure",
    )
    check(
        report["retry"]["predicates"]["retained"] == {"writes": {"pass": 5}},
        "the retry did not prove all remaining writes absent",
    )
    check(report["omission"]["status"] == "fail", "an omitted deletion was accepted")
    for control in ("missing_store", "different_store"):
        check(report[control]["status"] == "inconclusive", "another store proved removal")
    check(report["peer_resumed_value"] == 27, "the peer did not resume")
    check(report["final_rows"] == {"checkpoints": 0, "writes": 0}, "reported rows remain")

    path = work / "checkpoints.sqlite"
    for suffix in ("-wal", "-shm", "-journal"):
        check(not Path(f"{path}{suffix}").exists(), "SQLite journal sidecars remain")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as oracle:
        check(
            oracle.execute("SELECT count(*) FROM checkpoints").fetchone() == (0,),
            "the SQLite file still contains checkpoints",
        )
        check(
            oracle.execute("SELECT count(*) FROM writes").fetchone() == (0,),
            "the SQLite file still contains writes",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        run(args.binary.resolve(), Path(directory) / "fixture")
    print("LangGraph partial deletion, retry, peer resume and SQLite end state passed.")


if __name__ == "__main__":
    main()
