# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Process isolation, completion receipts and failure containment."""

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from afterstate._parallel import coordinate


def factory(worker):
    return worker


async def exercise(make, worker, directory):
    directory.mkdir(mode=0o700)
    (directory / "started").touch()
    if worker == 0:
        os._exit(0)
    if worker == 1:
        raise RuntimeError("private failure")
    if worker == 2:
        return True
    return make(worker)


async def blocked(make, worker, directory):
    directory.mkdir(mode=0o700)
    time.sleep(90)


async def pending(make, worker, directory):
    directory.mkdir(mode=0o700)
    try:
        await asyncio.Event().wait()
    finally:
        (directory / "stopped").touch()


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "run"

    async def test_private_failures_and_clean_exit_without_receipt(self):
        result = await coordinate(exercise, factory, workers=4, work_dir=self.root, timeout=30)
        self.assertEqual([r.worker for r in result.workers], list(range(4)))
        self.assertEqual([r.verified for r in result.workers], [None, None, None, 3])
        self.assertEqual([r.phase for r in result.workers], ["quarantined"] * 3 + ["closed"])
        self.assertFalse(result.complete)
        self.assertNotIn("private failure", repr(result))
        self.assertEqual(len(list(self.root.glob("*/started"))), 4)
        with self.assertRaises(FileExistsError):
            await coordinate(exercise, factory, workers=1, work_dir=self.root, timeout=30)

    async def test_invalid_configuration_precedes_creation(self):
        for workers, timeout in [(True, 10), (0, 10), (17, 10), (2, float("nan")), (1, 0)]:
            with self.assertRaises(ValueError):
                await coordinate(
                    exercise, factory, workers=workers, work_dir=self.root, timeout=timeout
                )
        self.assertFalse(self.root.exists())

    async def test_timeout_holds_worker(self):
        result = await coordinate(pending, factory, workers=1, work_dir=self.root, timeout=0.1)
        self.assertEqual(result.workers[0].reason, "timeout")
        self.assertFalse(result.complete)

    async def test_unresponsive_child_is_reaped(self):
        with patch("afterstate._parallel._GRACE", 0.1):
            async with asyncio.timeout(10):
                result = await coordinate(
                    blocked, factory, workers=1, work_dir=self.root, timeout=1
                )
        self.assertEqual(result.workers[0].reason, "timeout")
        self.assertFalse(result.complete)

    async def test_cancel_joins_all_workers(self):
        task = asyncio.create_task(
            coordinate(pending, factory, workers=2, work_dir=self.root, timeout=30)
        )
        async with asyncio.timeout(20):
            while len(list(self.root.glob("worker-*"))) != 2:
                await asyncio.sleep(0.02)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(list(self.root.glob("*/stopped"))), 2)
