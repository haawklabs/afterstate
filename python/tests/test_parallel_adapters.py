# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""The final receipt must match both the live gate and the run that produced it."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from afterstate import harbor, inspect, parallel
from afterstate._admission import Gate
from afterstate._journal import Journal


class CompletionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "worker"
        self.owner = "a" * 32
        self.result = SimpleNamespace(_owner=self.owner, summary={"status": "complete"})
        self.runtime = SimpleNamespace(
            recheck=AsyncMock(), _survivors=AsyncMock(return_value=[]), uncertain=False
        )
        identity = {"owner": self.owner, "daemon": "local", "samples": [{}]}
        Journal.create(self.directory, identity, {"result": self.result.summary}).close()
        gate = Gate.create(
            self.directory / "admission", owner=self.owner, daemon="local", contract="fixture"
        )
        try:
            permit = await gate.reserve(1)
            await gate.activate(permit, "b" * 64)
            await gate.begin_disposal(permit)
            await gate.disposed(permit, absent=True)
            gate.finish()
        finally:
            gate.close()

    async def confirm(self, count=1, contract="fixture"):
        with patch.object(parallel, "_recovery_runtime", return_value=self.runtime):
            return await parallel._confirm(self.directory, self.result, count, contract)

    async def test_owner_contract_count_and_stale_result(self):
        self.assertIsNone(await self.confirm(count=2))
        self.assertIsNone(await self.confirm(contract="other"))
        self.result._owner = "c" * 32
        self.assertIsNone(await self.confirm())
        self.result._owner = self.owner
        self.result.summary["status"] = "error"
        self.assertIsNone(await self.confirm())
        self.runtime.recheck.assert_not_awaited()

    async def test_recheck_after_gate_close(self):
        self.assertEqual(await self.confirm(), 1)
        self.runtime.uncertain = True
        self.assertIsNone(await self.confirm())
        self.runtime.uncertain = False
        self.runtime._survivors.return_value = ["remaining"]
        self.assertIsNone(await self.confirm())

    async def test_factory_cannot_disable_disposal_or_change_directory(self):
        for option, value in (
            ("max_samples", 2),
            ("work_dir", "other"),
            ("enforce_disposal", False),
        ):
            with patch.object(inspect, "evaluate_async") as evaluate:
                with self.assertRaises(TypeError):
                    await parallel._inspect_worker(
                        lambda _, config={option: value}: config, 0, self.directory
                    )
                evaluate.assert_not_called()
        with patch.object(harbor, "evaluate_async") as evaluate:
            with self.assertRaises(TypeError):
                await parallel._harbor_worker(
                    lambda _: {"configs": [], "work_dir": "other"}, 0, self.directory
                )
            evaluate.assert_not_called()
