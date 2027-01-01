# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""One fresh process and one private work directory per fixed shard."""

import asyncio
import multiprocessing
import os
from dataclasses import dataclass

from ._journal import _directory

_GRACE = 30


@dataclass(frozen=True)
class WorkerResult:
    """Terminal outcome. Never grants permission to reuse a container."""

    worker: int
    phase: str
    reason: str
    verified: int | None = None


@dataclass(frozen=True)
class ParallelResult:
    """Worker outcomes in assignment order, independent of completion order."""

    workers: tuple[WorkerResult, ...]

    @property
    def complete(self):
        return bool(self.workers) and all(item.phase == "closed" for item in self.workers)


async def _watch_parent(channel, operation):
    # EOF requests cooperative cancellation, including when the coordinator exits.
    task = asyncio.create_task(operation)
    while not task.done():
        if channel.poll():
            task.cancel()
            break
        await asyncio.sleep(0.05)
    return await task


def _child(channel, run, factory, worker, directory):
    with channel:
        if channel.poll():
            return
        try:
            count = asyncio.run(_watch_parent(channel, run(factory, worker, directory)))
            if type(count) is int and 1 <= count <= 1000:
                channel.send_bytes(count.to_bytes(2, "big"))
        except BaseException:
            # Framework exceptions can contain private task data. No receipt means hold.
            return


async def _reap(process):
    # Allow the adapter to finalize. A stuck process cannot report success.
    for action, grace in ((None, _GRACE), (process.terminate, 5)):
        if action is not None and process.is_alive():
            action()
        deadline = asyncio.get_running_loop().time() + grace
        while process.is_alive() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
        if not process.is_alive():
            break
    if process.is_alive():
        process.kill()
    await asyncio.to_thread(process.join)
    process.close()


async def _worker(run, factory, worker, directory, timeout):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_child, args=(child, run, factory, worker, directory))
    try:
        try:
            process.start()
        finally:
            child.close()
        async with asyncio.timeout(timeout):
            while process.is_alive():
                await asyncio.sleep(0.05)
        # A clean exit alone is insufficient, including sys.exit(0) inside a callback.
        if process.exitcode == 0 and parent.poll():
            data = parent.recv_bytes(2)
            count = int.from_bytes(data, "big")
            if len(data) == 2 and 1 <= count <= 1000:
                return WorkerResult(worker, "closed", "finished", count)
    except TimeoutError:
        return WorkerResult(worker, "quarantined", "timeout")
    except Exception:
        pass
    finally:
        parent.close()
        if process.pid is not None:
            cleanup = asyncio.create_task(_reap(process))
            cancellation = None
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError as exc:
                    cancellation = exc
            cleanup.result()
            if cancellation is not None:
                raise cancellation
    return WorkerResult(worker, "quarantined", "worker_unverified")


async def coordinate(run, factory, *, workers, work_dir, timeout):
    """Run fixed assignments once. Never redistribute work from failed workers."""
    if (
        not callable(factory)
        or type(workers) is not int
        or not 1 <= workers <= 16
        or type(timeout) not in (int, float)
        or not 0 < timeout <= 86400
    ):
        raise ValueError("invalid parallel configuration")
    root, fd = _directory(work_dir, create=True)
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(_worker(run, factory, i, root / f"worker-{i:02d}", timeout))
                for i in range(workers)
            ]
        return ParallelResult(tuple(task.result() for task in tasks))
    finally:
        os.close(fd)
