# Quickstart

Start with the path that matches your project. You can inspect a report without Docker, or run a small framework task in new local containers. The framework examples use deterministic computation without model or cloud credentials.

## Read a lifecycle report

Install the [released Go CLI](go.md#install-the-command-line-tool) and obtain the [example evidence](https://github.com/haawklabs/afterstate/blob/v0.2.0/examples/evidence/reset-clean.json). With `afterstate` on your `PATH`:

```sh
afterstate evaluate --input reset-clean.json
```

This evaluates committed synthetic evidence. It exercises the evaluator and output format, not a live environment or an independent verification of the supplied evidence.

| Exit | Meaning |
| --- | --- |
| 0 | All required predicates were observed and satisfied |
| 1 | A completed audit found a contract violation |
| 2 | Invalid input, execution error or incomplete cleanup |
| 3 | Required observation coverage is incomplete |

A pass applies to the declared contract. It is not an admission permit or a certificate of tenant isolation. See [how it works](design.md).

### See a failed reset

The sample requires the reset to remove the `tmp_visible` marker. To simulate a surviving marker, run this Python 3 snippet in the directory containing `reset-clean.json`. It checks the original first, then changes only the observed marker state in a temporary copy.

```python
import json
import subprocess
import tempfile
from pathlib import Path

evaluate = ["afterstate", "evaluate", "--input"]
clean = Path("reset-clean.json")
subprocess.run([*evaluate, clean], check=True)

evidence = json.loads(clean.read_text(encoding="utf-8"))
evidence["observed"]["observations"][0]["state"] = "matching"
with tempfile.TemporaryDirectory() as directory:
    copy = Path(directory) / "reset-failed.json"
    copy.write_text(json.dumps(evidence), encoding="utf-8")
    result = subprocess.run([*evaluate, copy])

if result.returncode == 0:
    raise SystemExit("Expected the modified evidence to fail")
if result.returncode != 1:
    raise SystemExit(result.returncode)
```

The first evaluation exits 0. The second exits 1 and reports `"status": "fail"` with reason `owned_object_survives` in `findings`. Look for the `tmp_visible` probe. Its `remove` rule requires an absent marker, but the observation still matches the prepared marker.

The snippet succeeds only for that pair of exit codes. An unexpected pass fails the check, and codes 2 and 3 from the second evaluation propagate to CI.

## Run an Inspect task

Follow [Inspect installation and the runnable example](inspect.md#install-and-run). Install the published package with its pinned Inspect extra and the matching released core executable. The example doubles two integers and scores the answers using Inspect's mock model.

Use the example's `--enforce-disposal` option for the serial admission workflow. It creates a fresh container for every sample and holds the next sample until the prior owned allocations are independently confirmed absent. A clean run has a usable audit and closed admission. Original Inspect logs and scores remain separate private task data.

The ordinary audit-only mode also creates fresh sample containers, but does not add the serial disposal gate. It is not the non-enforcing disposal observer control.

## Run Harbor trials

Follow [the runnable Harbor example](harbor.md#runnable-offline-example). Install the published package with its pinned Harbor extra into Python 3.12. The example's oracle agent aggregates quantities from a CSV file, and the verifier checks the output. This tests integration behavior, not model capability.

Each trial receives a fresh container. A clean two-trial example reports two correct task results and closed admission with two verified disposals. A lifecycle completion flag alone does not establish task correctness.

## Prepare the local runtime

Both framework examples require the documented Linux Docker setup, the pinned dependency versions and an already available digest-pinned image. Use the explicit local daemon configuration in the framework guide. Unset Docker context and TLS overrides. Keep a new private work directory for each run, outside the repository.

The Python distribution on PyPI is `haawklabs-afterstate`; the unrelated `afterstate` distribution is not this project. The Python wheel does not contain the Go executable. Harbor disposal admission does not need that executable; Inspect's solver-boundary audit does.

## Observe and recover

After the admission journal exists, a separate process can read committed state:

```python
from afterstate.live import prometheus, snapshot

current = snapshot(work_dir)
metrics_text = prometheus(current)
```

`work_dir` is the private directory selected for the evaluation. Rendering metrics starts no HTTP listener. A snapshot never grants permission to schedule a task.

After an interruption, use the same installed Python environment and Docker configuration:

```sh
python -m afterstate.recovery verify "$run_dir"
python -m afterstate.recovery recover "$run_dir"
python -m afterstate.recovery verify "$run_dir"
```

Set `run_dir` to that evaluation's existing private work directory. Verification removes nothing; recovery acts only on validated owned allocations. Both refuse an active controller. Recovery preserves the original outcome and does not reopen admission. Use a new directory for a subsequent evaluation.

Read [adoption safety](adoption-safety.md) before using your own tasks, and [troubleshooting](troubleshooting.md) if the run cannot qualify.
