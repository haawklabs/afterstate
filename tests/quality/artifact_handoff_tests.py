# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Regression controls for the disposable artifact handoff example."""

import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples/python"))
demo = importlib.import_module("artifact_handoff")


class HandoffTests(unittest.TestCase):
    def test_independent_verdicts(self):
        for marker in (False, True):
            for result in (False, True):
                report = demo.example(marker, result)
                self.assertEqual(
                    report,
                    {
                        "score": 1,
                        "marker": "present" if marker else "absent",
                        "artifact": "readable" if result else "absent",
                        "handoff": "hold" if marker or result else "allow",
                    },
                )
        self.assertEqual(demo.example(False, False, unavailable=True)["handoff"], "hold")
        for verdict in ("unknown", None, "error", "present"):
            for pair in [(verdict, "absent"), ("absent", verdict)]:
                report = demo.decision(0, *pair)
                self.assertEqual(report["score"], 0)
                self.assertEqual(report["handoff"], "hold")

    def test_ambiguous_result_or_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "store"
            root.mkdir()
            path = root / "result"
            with path.open("x+b") as stream:
                stream.write(b"test")
                stream.flush()
                with self.assertRaises(ValueError):
                    with demo.register(path, stream, b"other"):
                        self.fail("accepted unrelated content")
                with demo.register(path, stream, b"test") as read:
                    alias = root / "alias"
                    alias.hardlink_to(path)
                    self.assertEqual(read(), "unknown")
                    alias.unlink()
                    path.write_bytes(b"changed")
                    self.assertEqual(read(), "unknown")
                    path.write_bytes(b"test")
                    path.rename(alias)
                    self.assertEqual(read(), "unknown")
                    path.symlink_to(alias)
                    self.assertEqual(read(), "unknown")
                    path.unlink()
                    os.mkfifo(path)
                    self.assertEqual(read(), "unknown")
                    path.unlink()
                    path.write_bytes(b"test")
                    self.assertEqual(read(), "unknown")
                    path.unlink()
                    alias.unlink()
                    self.assertEqual(read(), "absent")
                    root.rename(root.with_name("old"))
                    self.assertEqual(read(), "unknown")
                    root.mkdir()
                    self.assertEqual(read(), "unknown")
                self.assertEqual(read(), "unknown")

    def test_successor_failure_never_allows_handoff(self):
        for failure in (PermissionError(), subprocess.TimeoutExpired("read", 5)):
            with patch.object(subprocess, "run", side_effect=failure):
                self.assertEqual(demo.example(False, False)["artifact"], "unknown")


if __name__ == "__main__":
    unittest.main()
