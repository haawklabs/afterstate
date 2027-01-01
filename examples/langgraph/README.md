# LangGraph SQLite checkpoint cleanup

Run a deterministic LangGraph graph with the real SQLite checkpointer. The
coordinator checks the checkpoints and pending writes needed for each thread
using a fresh SQLite observer, then evaluates the registered row evidence with
Afterstate. The example creates its own database and uses no model, tracing
service or API key.

## Run locally

Use Linux, Python 3.12, SQLite and an Afterstate build from this checkout.

```sh
make build
work_parent=$(mktemp -d)
python3.12 -m venv "$work_parent/venv"
"$work_parent/venv/bin/python" -m pip install -r examples/langgraph/requirements.txt
"$work_parent/venv/bin/python" examples/langgraph/local_checkpoints.py \
  --binary dist/afterstate --work-dir "$work_parent/run"
```

The work directory must be new. Keep its SQLite files, row keys, expected
bindings and evidence private. The example retains the verified, empty
test databases and evidence in this directory for inspection. It closes
all SQLite sessions and checks for remaining journal sidecars. To rerun
the same cases as an integration test with the pinned packages installed,
run `make platform-langgraph PYTHON="$work_parent/venv/bin/python"`.

## Read the controls

| Case | Required outcome |
| --- | --- |
| Closed then reopened checkpointer | Target and retained histories still have their expected values. The peer is paused at value 9 with one node pending |
| Completed delete with one omitted thread | Target checkpoints and writes are absent. The omitted thread still has both kinds of rows, so the registered set fails |
| Missing store or different empty store | Store continuity is uncertain. Afterstate returns inconclusive despite seeing no matching records |
| Deliberately injected partial deletion | A temporary SQLite trigger aborts the write deletion for the retained thread. Its graph state is empty and its checkpoint rows are absent, but five registered write rows remain. Afterstate reports a failed execution and failed write predicates |
| Retry after removing the trigger | A fresh expected set covers the remaining writes. The retry passes after they are removed, and both target threads have zero rows |
| Peer continuation | The peer's raw rows stay identical through target operations. It resumes from 9 to 27, then the example removes the peer fixture and verifies both tables are empty |

The coordinator declares the three thread IDs before invoking the graph.
The checkpointer assigns concrete row IDs during execution. The coordinator
registers each row key and its attempt binding before making preparation
observations or attempting deletion. To check the operation, the observer
reads committed data from the original file identity and guard marker.
It uses SQLite query-only mode with an existing-file connection so SQLite
can finalize its journal sidecars. Peer checks compare complete rows from
both tables. The observer also checks all thread rows for unexpected keys
outside the registered set.

Exit code 0 means the example observed all expected pass, fail, error
and inconclusive outcomes. The JSON output includes only labels for fixture
roles, statuses and counts. The
[application record set](../../docs/application-state.md#evaluate-a-registered-record-set)
covers logical rows in the pinned
[SqliteSaver schema](https://github.com/langchain-ai/langgraph/blob/09f3f583a0e3acaf57bb9733b2fe888d7f88160e/libs/checkpoint-sqlite/langgraph/checkpoint/sqlite/__init__.py).
The test does not establish physical erasure from SQLite pages, journals or
backups, or cover any other checkpointer or storage service.
