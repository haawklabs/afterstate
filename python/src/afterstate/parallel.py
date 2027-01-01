# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Fixed, process-isolated admission workers for local Inspect and Harbor runs."""

from contextlib import closing

from ._journal import Journal, encode
from ._parallel import ParallelResult, WorkerResult
from ._runtime import _recovery_runtime
from .live import snapshot

__all__ = ["ParallelResult", "WorkerResult"]


async def _confirm(directory, result, count, contract):
    """Bind completion to the original worker before reporting a verified count."""
    with (
        closing(Journal.open(directory)) as journal,
        closing(Journal.open(directory / "admission")) as gate,
    ):
        identity = journal.identity
        current = snapshot(directory)
        if (
            identity["owner"] != result._owner
            or gate.identity
            != {"owner": result._owner, "daemon": identity["daemon"], "contract": contract}
            or len(identity["samples"]) != count
            or encode(journal.state["result"]) != encode(result.summary)
            or current["phase"] != "closed"
            or current["reason"] != "finished"
            or current["counts"] != {"verified": count, "failed": 0, "unknown": 0}
            or gate.state["ordinal"] != count
            or gate.state["permit"] is not None
        ):
            return None
        runtime = _recovery_runtime(journal)
        await runtime.recheck()
        if await runtime._survivors() or getattr(runtime, "uncertain", False):
            return None
        return count


async def _inspect_worker(factory, worker, directory):
    from .inspect import evaluate_async

    options = dict(factory(worker))
    on_result = options.pop("on_result", None)
    result = await evaluate_async(
        **options, work_dir=directory, max_samples=1, enforce_disposal=True
    )
    if on_result is not None:
        await on_result(result)
    count = len(result.reports)
    if not result.usable or result.admission["completed"] != count:
        return None
    return await _confirm(directory, result, count, "afterstate/disposal/v1")


async def _harbor_worker(factory, worker, directory):
    from .harbor import evaluate_async

    options = dict(factory(worker))
    on_result = options.pop("on_result", None)
    count = len(options["configs"])
    result = await evaluate_async(**options, work_dir=directory)
    if on_result is not None:
        await on_result(result)
    if not result.complete or len(result.trials) != count:
        return None
    return await _confirm(directory, result, count, "verified-disposal/v1")
