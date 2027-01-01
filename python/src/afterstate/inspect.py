# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Owned local Docker evaluations for the supported Inspect version."""

import copy
from dataclasses import dataclass, field
from typing import Any

from ._client import AuditError

__all__ = [
    "EvaluationResult",
    "OwnedDocker",
    "evaluate_async",
    "evaluate_parallel_async",
    "recover",
]


@dataclass(frozen=True)
class OwnedDocker:
    """A digest-pinned image for a new, exclusively owned sample container."""

    image: str


@dataclass(frozen=True)
class EvaluationResult:
    """Private original Inspect logs and a separate normalized audit summary."""

    logs: list[Any]
    _summary: dict[str, Any]
    _admission: dict[str, Any] | None = None
    _owner: str | None = field(default=None, repr=False, compare=False)

    @property
    def admission(self):
        return copy.deepcopy(self._admission)

    @property
    def summary(self):
        return copy.deepcopy(self._summary)

    @property
    def reports(self):
        return tuple(copy.deepcopy(self._summary["entries"]))

    @property
    def usable(self):
        entries = self._summary["entries"]
        return (
            self._summary["status"] == "complete"
            and bool(entries)
            and all(entry["eligible"] for entry in entries)
        )


async def evaluate_async(
    task, *, binary, work_dir, contract, docker, model, max_samples=1, enforce_disposal=False
):
    """Audit one ordinary finite Task using Inspect 0.3.298 and local Docker.

    The original solver is the reset/resume operation. Audit findings never
    replace scores. Results are final only after independent owned cleanup.
    enforce_disposal adds a serial pre-staging gate requiring verified disposal
    before replacement. It does not support same-container warm reuse. Streaming
    and interactive connections are unsupported in this mode.
    Inspect logs and the work directory contain private operational evidence.
    """
    import importlib.metadata

    try:
        version = importlib.metadata.version("inspect-ai")
    except importlib.metadata.PackageNotFoundError:
        raise AuditError("install the haawklabs-afterstate[inspect] optional dependency") from None
    if version != "0.3.298":
        raise AuditError("Inspect 0.3.298 is required")
    from ._inspect import evaluate

    return await evaluate(
        task,
        binary=binary,
        work_dir=work_dir,
        contract=contract,
        docker=docker,
        model=model,
        max_samples=max_samples,
        enforce_disposal=enforce_disposal,
    )


async def recover(work_dir):
    """Recover journal-owned allocations without Inspect or the core executable.

    An active run is refused. Recovery never changes the original audit result.
    """
    from ._runtime import recover as recover_owned

    return await recover_owned(work_dir)


async def evaluate_parallel_async(factory, *, workers, work_dir, timeout=3600):
    """Run fixed shards in fresh processes with mandatory per-worker disposal.

    A spawn-compatible factory receives a zero-based worker index and returns
    keyword arguments for task, binary, contract, docker and model.
    An optional async on_result(result) in that mapping receives the private
    framework result inside its worker. The coordinator sets work directories and
    enforces disposal before replacement.
    Timeout is in seconds per worker. Inspect each worker result independently.
    """
    from ._parallel import coordinate
    from .parallel import _inspect_worker

    return await coordinate(
        _inspect_worker, factory, workers=workers, work_dir=work_dir, timeout=timeout
    )
