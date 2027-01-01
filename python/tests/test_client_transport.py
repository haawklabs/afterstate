# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Check client behavior at the bounded subprocess interface."""

import json
import sys
import unittest
from unittest.mock import AsyncMock, patch

from afterstate import AuditError, Client
from afterstate._process import ProcessError


class ClientTransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.transport = AsyncMock(return_value=(0, b"afterstate 0.2.0\n"))
        replacement = patch("afterstate._client.run", self.transport)
        replacement.start()
        self.addCleanup(replacement.stop)
        self.client = await Client.create_async(sys.executable, timeout=2)
        self.transport.assert_awaited_once_with([str(self.client.binary), "version"], timeout=2)
        self.transport.reset_mock()

    async def test_nonzero_assessment_is_data_when_report_agrees(self):
        evidence = {"marker": "a synthetic value"}
        counts = dict.fromkeys(
            ("pass", "fail", "inconclusive", "unsupported", "error", "not_applicable"), 0
        )
        counts["fail"] = 1
        report = {
            "tool_version": self.client.core_version,
            "version": "afterstate/v1",
            "evidence": "supplied",
            "operation": "reset",
            "exit_code": 1,
            "execution": "complete",
            "counts": counts,
            "findings": [
                {
                    "probe": "tmp_visible",
                    "expectation": "remove",
                    "status": "fail",
                    "reason": "owned_object_survives",
                }
            ],
        }
        self.transport.return_value = 1, json.dumps(report).encode()
        self.assertEqual(await self.client.evaluate_async(evidence), report)
        self.transport.assert_awaited_once_with(
            [str(self.client.binary), "evaluate"], b'{"marker":"a synthetic value"}', timeout=2
        )
        counts["fail"] = 0
        self.transport.return_value = 1, json.dumps(report).encode()
        with self.assertRaisesRegex(AuditError, "^invalid report contract$"):
            await self.client.evaluate_async(evidence)

    async def test_invalid_input_never_reaches_transport(self):
        for evidence, error in (
            ({"marker": float("nan")}, "evidence is not valid JSON"),
            ({"marker": "a" * (1 << 20)}, "evidence exceeds the input limit"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(AuditError, f"^{error}$"):
                await self.client.evaluate_async(evidence)
        with self.assertRaisesRegex(AuditError, "^use the asynchronous client"):
            self.client.evaluate({})
        self.transport.assert_not_awaited()

    async def test_transport_errors_have_fixed_diagnostics(self):
        self.transport.side_effect = ProcessError("synthetic diagnostic")
        with self.assertRaisesRegex(AuditError, "^audit execution unavailable$"):
            await self.client.evaluate_async({})
        with self.assertRaisesRegex(AuditError, "^binary compatibility check unavailable$"):
            await Client.create_async(sys.executable)

    async def test_malformed_child_output_never_becomes_a_report(self):
        for output in (b'{"counts":0,"counts":1}', b'{"counts":Infinity}', bytes([255])):
            with (
                self.subTest(output=output),
                self.assertRaisesRegex(AuditError, "^invalid report encoding$"),
            ):
                self.transport.return_value = 0, output
                await self.client.evaluate_async({})

    async def test_invalid_local_configuration_does_not_launch_binary(self):
        for binary, timeout, message in (
            ("relative", 2, "binary must be an absolute executable file path"),
            (sys.executable, True, "timeout must be finite"),
            (sys.executable, float("inf"), "timeout must be finite"),
        ):
            with self.subTest(binary=binary, timeout=timeout):
                with self.assertRaisesRegex(AuditError, "^" + message):
                    await Client.create_async(binary, timeout=timeout)
        self.transport.assert_not_awaited()

    async def test_incompatible_binary_rejected_even_when_it_exits_zero(self):
        self.transport.return_value = 0, b"afterstate 0.1.0\n"
        with self.assertRaisesRegex(AuditError, "^unsupported binary version$"):
            await Client.create_async(sys.executable)
