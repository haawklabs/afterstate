# Parallel disposal admission

Use `evaluate_parallel_async` when independent groups of Inspect samples or Harbor trials can progress separately. A worker owns one fixed group, also called a shard. It creates a fresh container for each item. Before it stages another item, the previous container must be gone and disposal independently verified.

Parallel admission requires Afterstate v0.2.0 or later. Use Linux amd64, a local Docker engine and Python 3.12 for both examples. Run these commands from the [v0.2.0 checkout](https://github.com/haawklabs/afterstate/tree/v0.2.0) to build the matching core and use the published Python package in separate environments.

```sh
make build
export DOCKER_HOST=unix:///var/run/docker.sock
docker pull python@sha256:d1f53c761efb83cc3c238a8ee02e85384c7482f2b282fcbc817e5a38e3d55cd7
runs=$(mktemp -d)
python3.12 -m venv "$runs/inspect"
"$runs/inspect/bin/python" -m pip install 'haawklabs-afterstate[inspect]==0.2.0'
"$runs/inspect/bin/python" -I examples/python/parallel_workers.py inspect \
  --binary "$PWD/dist/afterstate" --work-dir "$runs/inspect-run"
python3.12 -m venv "$runs/harbor"
"$runs/harbor/bin/python" -m pip install 'haawklabs-afterstate[harbor]==0.2.0'
"$runs/harbor/bin/python" -I examples/python/parallel_workers.py harbor \
  --work-dir "$runs/harbor-run"
```

The [example](../examples/python/parallel_workers.py) runs two workers with two items each. Inspect uses a mock model. Harbor uses the local oracle. The last line contains one record per worker. Expect both phases to be `closed` with `verified` equal to 2. Exit zero describes lifecycle completion. Read the original scores separately.

## Assign work

Both modules expose the same call. Choose `afterstate.inspect` or `afterstate.harbor` and use a top-level factory in a Python file with an `if __name__ == "__main__"` guard. Each spawned process calls the factory once with a zero-based worker index. Construct framework objects inside that process. The factory and any bound arguments must support Python's multiprocessing spawn method.

```python
result = await evaluate_parallel_async(
    factory, workers=4, work_dir=run_directory, timeout=3600
)
for item in result.workers:
    print(item.worker, item.phase, item.reason, item.verified)
```

The factory returns a dictionary. Partition a fixed input list by worker index before building each nonempty shard. The caller owns assignment and deduplication across shards.

| Adapter | Required keys | Optional keys |
| --- | --- | --- |
| [Inspect](inspect.md) | `task`, `binary`, `contract`, `docker`, `model` | `on_result` |
| [Harbor](harbor.md) | `configs`, `image` | `configure_trial`, `on_result` |

The coordinator supplies each work directory, sets Inspect to one sample at a time and requires disposal enforcement. Existing adapter restrictions apply within each worker. Choose 1 to 16 workers. The timeout applies separately to each started worker and covers its full shard, including callbacks. Shutdown can take additional time for cleanup. The default is 3,600 seconds. The maximum is 86,400 seconds.

The optional async `on_result(result)` receives the adapter's original private result in the worker if the adapter returns. Use it to save scores indexed by worker and sample or trial. It can run before final confirmation, even for an incomplete result. A missing callback is possible after a crash. Keep callback output private. Only a confirmed count crosses the worker's completion channel. Do not treat a score, callback, or live snapshot as authorization to reuse an environment.

## Respond to a hold

`result.workers` follows assignment order. `result.complete` requires every worker to close successfully. If worker 0 loses disposal evidence, its gate holds subsequent work. Worker 1 can continue on its own verified allocations. Work never moves to a peer automatically. A crash, timeout, callback exception or failed final check also produces a quarantined worker. Its verified total is unavailable (`None`). Consult the individual journal for earlier progress.

For worker 0 of the Inspect example, use the following commands once the controller has stopped.

```sh
"$runs/inspect/bin/python" -m afterstate.recovery verify "$runs/inspect-run/worker-00"
"$runs/inspect/bin/python" -m afterstate.recovery recover "$runs/inspect-run/worker-00"
"$runs/inspect/bin/python" -m afterstate.recovery verify "$runs/inspect-run/worker-00"
```

Use [live snapshots](live-admission.md) on each worker directory. The parent directory contains no shared disposal permit. Cancellation requests shutdown of every worker. A stalled worker can be terminated after a 30-second grace period, leaving a container behind. Check the individual directories even if cancellation has returned. A final disposal check can verify absence while the journal still records an interrupted trial. After interruption, treat missing outcomes as unknown and [verify each owned run](crash-recovery.md). A worker that failed before creating a journal has no recorded allocation proof. Recovery cannot restore a score, resume a permit or authorize a retry. Reconcile original outputs before starting a new run in a fresh directory.

Workers share a Docker daemon and host capacity. A daemon failure can affect every worker. Use trusted Python code and private directories. This API does not isolate untrusted host code, distribute work across hosts or reuse live containers.
