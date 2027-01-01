# SWE-bench Lite grade and Docker cleanup

Run the pinned SWE-bench harness against `sympy__sympy-20590` with its published
reference patch. The harness applies the patch, executes the SymPy tests and
produces its normal grade. Afterstate independently inventories the Docker
containers used on the first run and a fresh retry. [SWE-bench harness reference](https://www.swebench.com/SWE-bench/reference/harness/)

## Run locally

Use Linux amd64, Python 3.12, a trusted Docker Engine reachable at
`unix:///var/run/docker.sock`, and an Afterstate build from this checkout.
Allow about 4 GB for the prebuilt instance image. Fetch the pinned inputs in
advance. The run uses a local dataset file and cached image. The evaluation
containers have no network, host mounts, published ports or Docker socket.
No model or API key is needed.

```sh
make build
work_parent=$(mktemp -d)
python3.12 -m venv "$work_parent/venv"
"$work_parent/venv/bin/python" -m pip install -r examples/swebench/requirements.txt
curl --fail --location --output "$work_parent/test.parquet" \
  'https://huggingface.co/datasets/SWE-bench/SWE-bench_Lite/resolve/b0dde1093fe417d83b7184254edf8199c1f0dff5/data/test-00000-of-00001.parquet'
docker --host unix:///var/run/docker.sock pull --platform linux/amd64 \
  swebench/sweb.eval.x86_64.sympy_1776_sympy-20590@sha256:3a282752833ce34730ee0621e22033501c993f45742775ca57f04c9ff27178a0
"$work_parent/venv/bin/python" examples/swebench/local_instance.py \
  --binary dist/afterstate --dataset "$work_parent/test.parquet" --work-dir "$work_parent/run"
```

A fresh private work directory holds the native harness logs, exact-owner
records and separate run IDs. The script verifies the SHA-256 of the
[SWE-bench Lite dataset revision](https://huggingface.co/datasets/SWE-bench/SWE-bench_Lite/tree/b0dde1093fe417d83b7184254edf8199c1f0dff5)
before reading the selected row. The official instance image has checkout
commit `5efaed257c694e4452b4c8361aae1cd9cdefd6d1`. The dataset records base
commit `cffd4e0f86fefd4802349a9f9b19ed70934ea354`. The example verifies the
presence of the base commit and compares the initial bytes of the relevant
implementation and test files with their Git blobs at that base. This
comparison covers those two files.

## Read the controls

| Observation | Expected result |
| --- | --- |
| Native grade on both fresh containers | The reference patch resolves the task, including one fail-to-pass test and 21 pass-to-pass tests |
| Retained first attempt | A removal check rejects the original container after the harness finishes. Exact-label inventory reports `present`, and the captured ID has the applied reference patch |
| First removal and fresh retry | The original ID is absent and its inventory is `empty`. The retry starts at a verified clean checkout with a different ID and its own harness result |
| Peer and image | The separate peer retains its marker and clean checkout throughout the run. The peer and retry inventories are empty after cleanup, and the pinned image remains cached |

A pass requires both grading and inventory checks. The JSON summary keeps
completed grades and Docker inventories in separate fields. Failed controls
return `fail`, and unavailable or unconfirmed checks return `incomplete`.
Keep the private run directory for diagnosis if a check fails.

The coordinator supplies the Docker allocation and teardown hooks around
[the pinned native harness](https://github.com/SWE-bench/SWE-bench/blob/87ab1f6ced28f75ba73ca899dc759b019310944a/swebench/harness/run_evaluation.py).
It selects the verified local image ID, registers exact ownership before
creation and stops or removes only a fresh exact match for the captured
container ID, name and owner. The harness handles patch application,
test execution and grading. No shared cache or image is pruned. The
[Docker inventory](../../docs/docker-inventory.md) can detect additional
resources carrying the exact label, including stopped containers. Unlabeled
Docker resources and state outside this fixture are outside its scope.
