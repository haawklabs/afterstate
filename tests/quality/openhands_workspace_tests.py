"""Safety and observation controls for the optional OpenHands example."""

import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples/openhands"))
demo = importlib.import_module("local_workspace")

ID = "1" * 64
PORT = "34721"
COMMAND = [
    "docker",
    "run",
    "-d",
    "--platform",
    "linux/amd64",
    "--rm",
    "--ulimit",
    "nofile=65536:65536",
    "--name",
    "agent-server-12345678-1234-1234-1234-123456789abc",
    "-e",
    "OH_SESSION_API_KEYS_0",
    "-p",
    f"127.0.0.1:{PORT}:8000",
    demo.IMAGE,
    "--host",
    "0.0.0.0",
    "--port",
    "8000",
]


def completed(status, *, stdout="", stderr=""):
    return subprocess.CompletedProcess([], status, stdout, stderr)


class OpenHandsControls(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.record = Path(self.directory) / "owner.json"
        self.docker = Mock(daemon_id="daemon")
        self.run = demo.WorkspaceRun(self.docker, "/afterstate", self.record)

    def test_launch_records_uncertainty_before_dispatch(self):
        def allocate(*args, session_key):
            self.assertEqual(json.loads(self.record.read_text())["allocation"], "unknown")
            self.assertEqual(
                args[:4], ("run", "--pull=never", "--label", f"{demo.LABEL}={self.run.owner}")
            )
            self.assertEqual(session_key, "generated")
            return completed(0, stdout=ID)

        self.assertEqual(json.loads(self.record.read_text())["allocation"], "pending")
        self.docker.run.side_effect = allocate
        self.run.create(COMMAND, {"OH_SESSION_API_KEYS_0": "generated"})
        self.assertEqual(json.loads(self.record.read_text())["allocation"], "settled")
        self.assertEqual(self.run.container_id, ID)
        self.docker.check_identity.assert_called_once()

    def test_launch_rejects_other_bindings_and_mounts(self):
        for args in (
            COMMAND[:13] + [f"{PORT}:8000"] + COMMAND[14:],
            COMMAND[:14] + ["-v", "/:/host"] + COMMAND[14:],
        ):
            with (
                self.subTest(args=args),
                self.assertRaisesRegex(demo.CheckFailed, "unexpected_sdk_launch"),
            ):
                self.run.create(args, {})
        self.docker.run.assert_not_called()
        self.assertEqual(json.loads(self.record.read_text())["allocation"], "pending")

    def test_launch_without_identity_stays_unresolved(self):
        self.docker.run.return_value = completed(0, stdout="malformed")
        with self.assertRaisesRegex(demo.CheckFailed, "launch_unresolved"):
            self.run.create(COMMAND, {"OH_SESSION_API_KEYS_0": "generated"})
        self.assertEqual(json.loads(self.record.read_text())["allocation"], "unknown")
        self.assertIsNone(self.run.container_id)

    def test_exit_zero_inventory_with_match_is_not_removal(self):
        present = {
            "version": "afterstate/docker-inventory/v1",
            "status": "present",
            "counts": {"containers": 1, "networks": 0, "volumes": 0},
        }
        self.run.container_id = ID
        self.docker.inspect.return_value = "absent"
        with (
            patch.object(demo, "process", return_value=completed(0, stdout=json.dumps(present))),
            self.assertRaisesRegex(demo.CheckFailed, "unexpected_inventory"),
        ):
            self.run.removed()

    def test_live_target_is_rejected_before_retry(self):
        self.run.container_id = ID
        self.docker.inspect.return_value = "running"
        with self.assertRaises(demo.WorkspacePresent):
            self.run.removed()
        self.docker.run.assert_not_called()

    def test_stop_requires_verified_ownership(self):
        self.run.container_id = ID
        self.docker.inspect.side_effect = demo.CheckFailed("container_identity_changed")
        with self.assertRaisesRegex(demo.CheckFailed, "container_identity_changed"):
            self.run.sdk_docker(["docker", "stop", ID])
        self.docker.run.assert_not_called()
        self.assertFalse(self.run.stop_completed)

    def test_failed_stop_is_unconfirmed(self):
        self.run.container_id = ID
        self.docker.inspect.return_value = "running"
        self.docker.run.return_value = completed(1)
        self.run.sdk_docker(["docker", "stop", ID])
        self.assertFalse(self.run.stop_completed)

    def test_withheld_sdk_stop_never_reaches_docker(self):
        self.run.container_id = ID
        self.run.hold_stop = True
        self.docker.inspect.return_value = "running"
        with self.assertRaises(demo.StopWithheld):
            self.run.sdk_docker(["docker", "stop", ID])
        self.docker.run.assert_not_called()
        self.assertFalse(self.run.stop_completed)

    def test_inspect_requires_specific_missing_id(self):
        docker = object.__new__(demo.Docker)
        docker.check_identity = Mock()
        docker.run = Mock(return_value=completed(1, stderr="daemon unavailable"))
        with self.assertRaisesRegex(demo.CheckFailed, "container_inspect_unavailable"):
            docker.inspect(ID, self.run.owner, PORT)
        docker.run.return_value = completed(1, stderr=f"Error: No such container: {ID}")
        self.assertEqual(docker.inspect(ID, self.run.owner, PORT), "absent")


if __name__ == "__main__":
    unittest.main()
