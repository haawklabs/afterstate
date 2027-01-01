"""Safety and grading controls for the optional SWE-bench Lite example."""

import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples/swebench"))
demo = importlib.import_module("local_instance")


class NotFound(RuntimeError):
    pass


class SWEBenchControls(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = Mock()
        self.client.info.return_value = {"ID": "daemon"}
        docker = SimpleNamespace(errors=SimpleNamespace(NotFound=NotFound))
        self.run = demo.Run(docker, self.client, "daemon", "image", "afterstate", directory, "run")
        self.spec = SimpleNamespace(FAIL_TO_PASS=["fail-test"], PASS_TO_PASS=["pass-test"])

    def test_resolved_requires_all_registered_results(self):
        tests = {
            "FAIL_TO_PASS": {"success": self.spec.FAIL_TO_PASS, "failure": []},
            "PASS_TO_PASS": {"success": self.spec.PASS_TO_PASS, "failure": []},
            "FAIL_TO_FAIL": {"success": [], "failure": []},
            "PASS_TO_FAIL": {"success": [], "failure": []},
        }
        grade = {
            "resolved": True,
            "patch_successfully_applied": True,
            "infra_failure": False,
            "tests_status": tests,
        }
        result = (demo.INSTANCE, {demo.INSTANCE: grade})
        self.assertEqual(demo.check_grade(result, self.spec)["fail_to_pass"], 1)
        tests["PASS_TO_PASS"]["success"] = []
        with self.assertRaisesRegex(demo.ControlFailed, "native_test_status_mismatch"):
            demo.check_grade(result, self.spec)

    def test_pending_registration_precedes_ambiguous_create(self):
        self.assertEqual(json.loads(self.run.record.read_text())["allocation"], "pending")

        def create(**config):
            self.assertEqual(json.loads(self.run.record.read_text())["allocation"], "unknown")
            self.assertEqual(config["labels"], {demo.LABEL: self.run.owner})
            self.assertEqual(config["network_mode"], "none")
            self.assertEqual(config["cap_drop"], ["ALL"])
            raise OSError("response lost")

        self.client.containers.create.side_effect = create
        with patch.object(self.run, "inventory"), self.assertRaises(OSError):
            self.run.allocate("root")
        self.assertIsNone(self.run.container_id)
        self.assertEqual(json.loads(self.run.record.read_text())["allocation"], "unknown")

    def test_mismatched_owner_cannot_be_stopped_or_removed(self):
        self.run.container_id = "1" * 64
        other = Mock(id=self.run.container_id, labels={demo.LABEL: "other-owner"})
        other.name = self.run.name
        self.client.containers.get.return_value = other
        with self.assertRaisesRegex(demo.Incomplete, "container_identity_mismatch"):
            self.run.stop_and_remove()
        other.stop.assert_not_called()
        other.remove.assert_not_called()

    def test_absent_id_still_needs_settled_empty_inventory(self):
        self.run.container_id = "1" * 64
        self.client.containers.get.side_effect = NotFound()
        report = {
            "version": "afterstate/docker-inventory/v1",
            "status": "present",
            "counts": {"containers": 1, "networks": 0, "volumes": 0},
        }
        process = subprocess.CompletedProcess([], 0, json.dumps(report), "")
        with (
            patch.object(demo.subprocess, "run", return_value=process),
            self.assertRaisesRegex(demo.Incomplete, "unexpected_inventory"),
        ):
            self.run.removed()


if __name__ == "__main__":
    unittest.main()
