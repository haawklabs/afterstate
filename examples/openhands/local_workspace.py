"""Run and independently inventory two disposable OpenHands workspaces."""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

SDK_VERSION = "1.73.1"
IMAGE = (
    "ghcr.io/openhands/agent-server@sha256:"
    "557761a266909c9906cedf2ee34a78fa9c20303288604af62ff83dfb5160907c"
)
ENDPOINT = "unix:///var/run/docker.sock"
LABEL = "org.afterstate.example-owner"
CONTAINER_ID = re.compile("[0-9a-f]{64}")
PORT = re.compile(r"127\.0\.0\.1:[1-9][0-9]{3,4}:8000")
NAME = re.compile("agent-server-[0-9a-f-]{36}")
INSPECT = (
    '[{{json .Id}},{{json .State.Running}},{{json (index .Config.Labels "%s")}},'
    "{{json .Image}},{{json .Mounts}},{{json .HostConfig.PortBindings}}]" % LABEL
)


class CheckFailed(RuntimeError):
    """A required observation did not establish the expected state."""


class WorkspacePresent(CheckFailed):
    """The registered container survived a removal check."""


class StopWithheld(CheckFailed):
    """The positive control blocked the SDK stop request before dispatch."""


def require(condition, reason):
    if not condition:
        raise CheckFailed(reason)


def owned_launch(command, owner):
    """Recognize the pinned SDK launch shape before adding Docker options."""
    require(
        len(command) == 19
        and command[:9]
        == [
            "docker",
            "run",
            "-d",
            "--platform",
            "linux/amd64",
            "--rm",
            "--ulimit",
            "nofile=65536:65536",
            "--name",
        ]
        and NAME.fullmatch(command[9])
        and command[10:13] == ["-e", "OH_SESSION_API_KEYS_0", "-p"]
        and PORT.fullmatch(command[13])
        and command[14:] == [IMAGE, "--host", "0.0.0.0", "--port", "8000"],
        "unexpected_sdk_launch",
    )
    return [
        "run",
        "--pull=never",
        "--label",
        f"{LABEL}={owner}",
        "--security-opt=no-new-privileges",
        "--cap-drop=ALL",
        *command[2:],
    ]


def process(args, env=None):
    return subprocess.run(args, capture_output=True, text=True, timeout=180, env=env)


class Docker:
    def __init__(self, config):
        executable = shutil.which("docker")
        require(executable and os.path.isabs(executable), "docker_unavailable")
        self.command = [executable, "--config", str(config), "--host", ENDPOINT]
        self.daemon_id = self.read_daemon_id()
        image = self.run("image", "inspect", "--format", "{{.Id}}", IMAGE)
        self.image_id = image.stdout.strip()
        require(
            image.returncode == 0 and re.fullmatch("sha256:[0-9a-f]{64}", self.image_id),
            "pinned_image_unavailable",
        )

    def run(self, *args, session_key=None):
        # An empty CLI config and a minimal environment prevent proxy and auth injection.
        env = {"PATH": os.defpath, "LC_ALL": "C"}
        if session_key is not None:
            env["OH_SESSION_API_KEYS_0"] = session_key
        return process([*self.command, *args], env=env)

    def read_daemon_id(self):
        result = self.run("info", "--format", "{{.ID}}")
        identifier = result.stdout.strip()
        require(
            result.returncode == 0 and re.fullmatch(r"[!-~]{1,256}", identifier),
            "docker_identity_unavailable",
        )
        return identifier

    def check_identity(self):
        require(self.read_daemon_id() == self.daemon_id, "docker_identity_changed")

    def inspect(self, container_id, owner, host_port):
        self.check_identity()
        result = self.run("container", "inspect", "--format", INSPECT, container_id)
        if result.returncode:
            require(
                result.stderr.strip()
                == f"Error response from daemon: No such container: {container_id}"
                or result.stderr.strip() == f"Error: No such container: {container_id}"
                or result.stderr.strip() == f"Error: No such object: {container_id}",
                "container_inspect_unavailable",
            )
            return "absent"
        try:
            identity, running, observed_owner, image, mounts, ports = json.loads(result.stdout)
        except ValueError as error:
            raise CheckFailed("container_identity_unavailable") from error
        require(identity == container_id and observed_owner == owner, "container_identity_changed")
        require(type(running) is bool, "container_state_unavailable")
        require(
            image == self.image_id
            and mounts == []
            and ports == {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": host_port}]},
            "unexpected_workspace_configuration",
        )
        return "running" if running else "stopped"


class WorkspaceRun:
    def __init__(self, docker, binary, record):
        self.docker = docker
        self.binary = binary
        self.record = record
        self.owner = uuid4().hex
        self.container_id = None
        self.host_port = None
        self.stop_completed = False
        self.hold_stop = False
        self.register("pending")

    def register(self, allocation):
        staged = self.record.with_suffix(".tmp")
        staged.write_text(
            json.dumps(
                {
                    "version": "afterstate/docker-ownership/v1",
                    "daemon_id": self.docker.daemon_id,
                    "label_key": LABEL,
                    "label_value": self.owner,
                    "allocation": allocation,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        staged.replace(self.record)

    def inventory(self, status, containers):
        result = process(
            [self.binary, "inventory", "--endpoint", ENDPOINT, "--ownership", str(self.record)]
        )
        try:
            report = json.loads(result.stdout)
        except ValueError as error:
            raise CheckFailed("inventory_unavailable") from error
        expected = {
            "version": "afterstate/docker-inventory/v1",
            "status": status,
            "counts": {"containers": containers, "networks": 0, "volumes": 0},
        }
        require(
            report == expected
            and result.returncode == (1 if status == "unresolved_allocation" else 0),
            "unexpected_inventory",
        )
        return report

    def create(self, command, env):
        require(self.container_id is None, "repeated_sdk_launch")
        args = owned_launch(command, self.owner)
        self.host_port = command[13].split(":")[1]
        self.docker.check_identity()
        # Preserve uncertainty if the request reaches Docker but the result is lost.
        self.register("unknown")
        result = self.docker.run(*args, session_key=env["OH_SESSION_API_KEYS_0"])
        identifier = result.stdout.strip()
        require(result.returncode == 0 and CONTAINER_ID.fullmatch(identifier), "launch_unresolved")
        self.container_id = identifier
        self.register("settled")
        return result

    def sdk_docker(self, command):
        if command == ["docker", "version"]:
            return self.docker.run("version")
        require(
            command[0] == "docker" and command[-1] == self.container_id,
            "unexpected_sdk_docker_command",
        )
        if command[1:-1] in (["inspect", "-f", "{{.State.Running}}"], ["logs"]):
            return self.docker.run(*command[1:])
        require(command[1:-1] == ["stop"], "unexpected_sdk_docker_command")
        if self.state() == "absent":
            return subprocess.CompletedProcess(command, 0, "", "")
        if self.hold_stop:
            raise StopWithheld("control_stop_withheld")
        result = self.docker.run("stop", self.container_id)
        self.stop_completed = result.returncode == 0
        return result

    def launch(self, sdk):
        run = self

        class OwnedWorkspace(sdk.DockerWorkspace):
            def model_post_init(self, context):
                with (
                    patch.object(sdk, "_run_docker", run.create),
                    patch.object(sdk, "execute_command", run.sdk_docker),
                ):
                    super().model_post_init(context)

            def cleanup(self):
                # Also guard teardown on SDK initialization failure or finalization.
                with patch.object(sdk, "execute_command", run.sdk_docker):
                    super().cleanup()

        return OwnedWorkspace(
            server_image=IMAGE,
            api_key=secrets.token_urlsafe(32),
            public=False,
            forward_env=[],
            volumes=[],
            detach_logs=False,
            cleanup_image=False,
        )

    def state(self):
        require(self.container_id is not None, "container_identity_unavailable")
        return self.docker.inspect(self.container_id, self.owner, self.host_port)

    def present(self):
        require(self.state() == "running", "workspace_not_running")
        return self.inventory("present", 1)

    def removed(self, *, wait=False):
        deadline = time.monotonic() + 5
        while self.state() != "absent":
            if not wait or time.monotonic() >= deadline:
                raise WorkspacePresent("workspace_still_present")
            time.sleep(0.2)
        return self.inventory("empty", 0)

    def check_file(self, marker):
        require(self.state() == "running", "workspace_not_running")
        result = self.docker.run("exec", self.container_id, "cat", "/tmp/afterstate_task.py")
        require(
            result.returncode == 0 and result.stdout == f"def value(x): return x + {marker}\n",
            "workspace_file_mismatch",
        )


def task(workspace, seed):
    # Write a defective function, repair it, then exercise the corrected file.
    command = (
        f"cd /tmp && printf 'def value(x): return x - {seed}\\n' > afterstate_task.py && "
        "sed -i 's/x - /x + /' afterstate_task.py && "
        f"python -c 'from afterstate_task import value; print(value({seed}))'"
    )
    check_command(workspace, command, seed * 2)


def check_command(workspace, command, expected):
    result = workspace.execute_command(command, timeout=20)
    require(
        result.exit_code == 0 and result.stdout.strip() == str(expected),
        "workspace_task_failed",
    )


def validate(binary, work_dir, sdk):
    config = work_dir / "docker-config"
    config.mkdir(mode=0o700)
    docker = Docker(config)
    target = WorkspaceRun(docker, binary, work_dir / "target.json")
    peer = WorkspaceRun(docker, binary, work_dir / "peer.json")
    runs = (target, peer)
    workspaces = {}
    try:
        for run in runs:
            run.inventory("unresolved_allocation", 0)
            workspaces[run] = run.launch(sdk)
            run.present()

        task(workspaces[target], 41)
        task(workspaces[peer], 99)
        with patch.object(target, "hold_stop", True):
            try:
                workspaces[target].cleanup()
            except StopWithheld:
                pass
            else:
                raise CheckFailed("retained_control_not_exercised")
        try:
            target.removed()
        except WorkspacePresent:
            retained = target.present()
        else:
            raise CheckFailed("retained_control_missing")
        target.check_file(41)
        peer.present()

        workspaces[target].cleanup()
        removed = target.removed(wait=True)
        require(target.stop_completed, "target_sdk_stop_unconfirmed")
        peer.present()
        peer.check_file(99)
        check_command(
            workspaces[peer],
            "cd /tmp && python -c 'from afterstate_task import value; print(value(100))'",
            199,
        )

        workspaces[target].cleanup()
        retried = target.removed()
        peer.present()
        check_command(
            workspaces[peer],
            "cd /tmp && python -c 'from afterstate_task import value; print(value(101))'",
            200,
        )
        workspaces[peer].cleanup()
        peer_removed = peer.removed(wait=True)
        require(peer.stop_completed, "peer_sdk_stop_unconfirmed")
        return {
            "status": "pass",
            "task": "pass",
            "retained_control": retained,
            "retained_removal_decision": "hold",
            "target_removed": removed,
            "target_cleanup_idempotent": retried,
            "peer_task_after_target_cleanup": "pass",
            "peer_removed": peer_removed,
        }
    finally:
        active_failure = sys.exc_info()[0] is not None
        cleanup_failure = False
        for run in runs:
            if run.container_id is None:
                continue
            try:
                if run.state() != "absent":
                    # Recovery uses the captured full ID after rechecking exact ownership.
                    docker.run("stop", run.container_id)
                run.removed(wait=True)
            except (CheckFailed, OSError, subprocess.SubprocessError):
                cleanup_failure = True
        if cleanup_failure and not active_failure:
            raise CheckFailed("workspace_recovery_incomplete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        args.work_dir.mkdir(mode=0o700)
        # The pinned SDK automatically forwards this variable if it is present.
        os.environ.pop("OH_SECRET_KEY", None)
        os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
        os.environ["DO_NOT_TRACK"] = "1"
        os.environ["OTEL_SDK_DISABLED"] = "true"
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
        require(version("openhands-workspace") == SDK_VERSION, "unexpected_workspace_version")
        require(version("openhands-sdk") == SDK_VERSION, "unexpected_sdk_version")
        with (
            (args.work_dir / "workspace.log").open("x", encoding="utf-8") as log,
            redirect_stdout(log),
            redirect_stderr(log),
        ):
            from openhands.workspace.docker import workspace as sdk

            report = validate(str(args.binary.resolve()), args.work_dir.resolve(), sdk)
        print(json.dumps(report))
    except WorkspacePresent as error:
        print(json.dumps({"status": "fail", "reason": str(error)}))
        return 1
    except CheckFailed as error:
        print(json.dumps({"status": "incomplete", "reason": str(error)}))
        return 1
    except Exception:
        print(json.dumps({"status": "incomplete", "reason": "workspace_or_observation_error"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
