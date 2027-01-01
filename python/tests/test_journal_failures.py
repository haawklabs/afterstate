# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Failure and retry behavior for durable journal updates."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from afterstate._journal import LIMIT, Journal, JournalError, decode, encode


class JournalFailureTests(unittest.TestCase):
    def test_failed_replace_preserves_old_state_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "run"
            journal = Journal.create(path, {"owner": "fixture"}, {"status": "pending"})
            try:
                prior = (path / "journal.json").read_bytes()
                with patch("afterstate._journal.os.replace", side_effect=OSError):
                    with self.assertRaisesRegex(JournalError, "^journal_write_failed$"):
                        journal.update({"status": "done"})
                self.assertEqual(journal.state, {"status": "pending"})
                self.assertEqual((path / "journal.json").read_bytes(), prior)
                self.assertEqual({entry.name for entry in path.iterdir()}, {"lock", "journal.json"})
                journal.update({"status": "done"})
            finally:
                journal.close()
            reopened = Journal.open(path)
            try:
                self.assertEqual(reopened.state, {"status": "done"})
                self.assertEqual(reopened.identity, {"owner": "fixture"})
            finally:
                reopened.close()

    def test_replaced_lock_fences_off_old_writer(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "run"
            old = Journal.create(path, {}, {"status": "pending"})
            try:
                (path / "lock").rename(path / "old-lock")
                (path / "lock").touch(mode=0o600)
                current = Journal.open(path)
                try:
                    current.update({"status": "done"})
                    with self.assertRaisesRegex(JournalError, "^journal_invalid$"):
                        old.update({"status": "stale"})
                    self.assertEqual(
                        decode(current.read_private("journal.json"))["state"],
                        {"status": "done"},
                    )
                finally:
                    current.close()
            finally:
                old.close()

    def test_ambiguous_nonfinite_and_oversize_values_are_rejected(self):
        for data in (b'{"state":1,"state":2}', b'{"state":NaN}', b" " * (LIMIT + 1)):
            with (
                self.subTest(size=len(data)),
                self.assertRaisesRegex(JournalError, "^journal_invalid$"),
            ):
                decode(data)
        for value in (float("inf"), {"unsupported": object()}, "x" * LIMIT):
            with (
                self.subTest(kind=type(value)),
                self.assertRaisesRegex(JournalError, "^journal_invalid$"),
            ):
                encode(value)
