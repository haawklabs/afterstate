# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Regression checks for incomplete advisory responses and installed inventories."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from dependency_audit import audit, inventory, locked_inventory, validate_response


class AuditTests(unittest.TestCase):
    packages = [{"name": "example", "version": "1.0"}]

    def test_clean_and_finding(self):
        self.assertEqual(validate_response({"results": [{}]}, self.packages), [])
        self.assertEqual(
            validate_response({"results": [{"vulns": [{"id": "GHSA-test"}]}]}, self.packages),
            [{**self.packages[0], "id": "GHSA-test"}],
        )

    def test_incomplete_is_not_clean(self):
        for response in (
            {},
            {"results": []},
            {"results": [{}, {}]},
            {"results": [{"next_page_token": "more"}]},
            {"results": [{"error": "unavailable"}]},
            {"results": [None]},
            {"results": [{"vulns": [{}]}]},
            {"results": [{"vulns": None}]},
        ):
            with self.subTest(response=response), self.assertRaises(ValueError):
                validate_response(response, self.packages)

    def test_service_failure_records_incomplete(self):
        with tempfile.TemporaryDirectory() as directory:
            requirements = Path(directory) / "requirements.txt"
            requirements.write_text("example==1.0\n")
            output = Path(directory) / "report.json"
            with (
                patch("dependency_audit.inventory", return_value=self.packages),
                patch("dependency_audit.subprocess.run") as run,
                patch(
                    "dependency_audit.urllib.request.urlopen", side_effect=URLError("unavailable")
                ),
            ):
                run.return_value.stdout = "Python 3.12\n"
                with self.assertRaises(URLError):
                    audit("python", requirements, output)
            report = json.loads(output.read_text())
            self.assertEqual(report["status"], "incomplete")
            self.assertEqual(report["queried_count"], 1)
            self.assertEqual(report["inventory"], self.packages)

    def test_ambiguous_service_response_is_incomplete(self):
        values = [
            '{"results":[{"vulns":[{"id":"fixture"}],"vulns":[]}]}',
            '{"results":[{}],"results":[{}]}',
            '{"results":[{"vulns":NaN}]}',
        ]
        for value in values:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                requirements = Path(directory) / "requirements.txt"
                requirements.write_text("example==1.0\n")
                output = Path(directory) / "report.json"
                with (
                    patch("dependency_audit.inventory", return_value=self.packages),
                    patch("dependency_audit.subprocess.run") as run,
                    patch(
                        "dependency_audit.urllib.request.urlopen", return_value=io.StringIO(value)
                    ),
                ):
                    run.return_value.stdout = "Python 3.12\n"
                    with self.assertRaises(ValueError):
                        audit("python", requirements, output)
                self.assertEqual(json.loads(output.read_text())["status"], "incomplete")

    def test_lock_keeps_versions_from_other_marker_branches(self):
        source = {"registry": "https://pypi.org/simple"}
        lock = {
            "package": [
                {"name": "haawklabs-afterstate", "source": {"editable": "."}},
                {
                    "name": "Example",
                    "version": "1.0",
                    "source": source,
                    "resolution-markers": ["python_full_version < '3.12'"],
                },
                {
                    "name": "Example",
                    "version": "2.0",
                    "source": source,
                    "resolution-markers": ["python_full_version >= '3.12'"],
                },
            ]
        }
        packages = locked_inventory(lock)
        self.assertEqual(
            packages, [{"name": "example", "version": "1.0"}, {"name": "example", "version": "2.0"}]
        )
        self.assertEqual(
            validate_response({"results": [{"vulns": [{"id": "fixture-advisory"}]}, {}]}, packages),
            [{"name": "example", "version": "1.0", "id": "fixture-advisory"}],
        )
        for replacement in ({"git": "https://example.invalid/package"}, {"editable": "../package"}):
            lock["package"][1]["source"] = replacement
            with self.assertRaises(ValueError):
                locked_inventory(lock)

    def test_inventory_normalization_and_duplicates(self):
        with patch("dependency_audit.subprocess.run") as run:
            run.return_value.stdout = '[["Example_Package", "1.0"]]'
            self.assertEqual(inventory("python"), [{"name": "example-package", "version": "1.0"}])
            for value in ("[]", '[["example", "1"], ["Example", "2"]]', '[[null, "1"]]'):
                run.return_value.stdout = value
                with self.assertRaises(ValueError):
                    inventory("python")


if __name__ == "__main__":
    unittest.main()
