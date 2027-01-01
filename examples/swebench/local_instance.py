"""Run a pinned SWE-bench Lite instance and verify scoped Docker cleanup."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ENDPOINT = "unix:///var/run/docker.sock"
LABEL = "org.afterstate.example-owner"
INSTANCE = "sympy__sympy-20590"
BASE = "cffd4e0f86fefd4802349a9f9b19ed70934ea354"
IMAGE_HEAD = "5efaed257c694e4452b4c8361aae1cd9cdefd6d1"
DATASET_SHA256 = "438e281d80587aa7be470896ce410557002fde02d2ceee3e099331d308f62dd3"
IMAGE = (
    "swebench/sweb.eval.x86_64.sympy_1776_sympy-20590"
    "@sha256:3a282752833ce34730ee0621e22033501c993f45742775ca57f04c9ff27178a0"
)
PEER_FILE = "/tmp/afterstate-peer"
WORKDIR = "/testbed"


class Incomplete(RuntimeError):
    """A required operation or observation could not be confirmed."""


class ControlFailed(RuntimeError):
    """A confirmed observation violated a check."""


def require(condition, reason, error=Incomplete):
    if not condition:
        raise error(reason)


def dataset_row(path):
    from pyarrow import parquet

    with path.open("rb") as source:
        data = source.read(3 * 1024 * 1024)
    require(hashlib.sha256(data).hexdigest() == DATASET_SHA256, "dataset_digest_mismatch")
    rows = parquet.read_table(BytesIO(data), filters=[("instance_id", "=", INSTANCE)]).to_pylist()
    require(len(rows) == 1 and rows[0]["base_commit"] == BASE, "dataset_instance_mismatch")
    row = rows[0]
    require(row["patch"] and not row.get("image_assets"), "unsupported_instance")
    return row


class Run:
    def __init__(self, docker, client, daemon, image_id, binary, directory, role):
        self.docker = docker
        self.client = client
        self.daemon = daemon
        self.image_id = image_id
        self.binary = binary
        self.owner = uuid4().hex
        self.record = directory / f"{role}.json"
        self.container_id = None
        self.name = f"sweb.eval.{INSTANCE}.{self.owner}"
        self.register("pending")

    def register(self, allocation):
        temporary = self.record.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "version": "afterstate/docker-ownership/v1",
                    "daemon_id": self.daemon,
                    "label_key": LABEL,
                    "label_value": self.owner,
                    "allocation": allocation,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.record)

    def check_daemon(self):
        require(self.client.info()["ID"] == self.daemon, "docker_identity_changed")

    def inventory(self, status, count):
        result = subprocess.run(
            [self.binary, "inventory", "--endpoint", ENDPOINT, "--ownership", str(self.record)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        try:
            report = json.loads(result.stdout)
        except ValueError as error:
            raise Incomplete("inventory_unavailable") from error
        require(
            report
            == {
                "version": "afterstate/docker-inventory/v1",
                "status": status,
                "counts": {"containers": count, "networks": 0, "volumes": 0},
            }
            and result.returncode == (1 if status == "unresolved_allocation" else 0),
            "unexpected_inventory",
        )
        return report

    def allocate(self, user):
        require(self.container_id is None, "repeated_allocation")
        self.inventory("unresolved_allocation", 0)
        self.check_daemon()
        self.register("unknown")
        container = self.client.containers.create(
            image=self.image_id,
            name=self.name,
            user=user,
            command=["tail", "-f", "/dev/null"],
            detach=True,
            labels={LABEL: self.owner},
            network_mode="none",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            use_config_proxy=False,
            environment={"PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"},
        )
        require(re.fullmatch("[0-9a-f]{64}", container.id), "launch_unresolved")
        self.container_id = container.id
        self.register("settled")
        return container

    def observe(self):
        self.check_daemon()
        require(self.container_id is not None, "container_identity_missing")
        try:
            container = self.client.containers.get(self.container_id)
        except self.docker.errors.NotFound:
            return None
        config = container.attrs
        require(
            container.id == self.container_id
            and container.name == self.name
            and container.labels.get(LABEL) == self.owner,
            "container_identity_mismatch",
        )
        require(
            config["Image"] == self.image_id
            and config["Mounts"] == []
            and config["HostConfig"]["NetworkMode"] == "none"
            and not config["HostConfig"]["Privileged"]
            and not config["HostConfig"]["CapAdd"],
            "container_configuration_mismatch",
        )
        return container

    def live(self):
        container = self.observe()
        require(container is not None and container.status == "running", "container_not_running")
        self.inventory("present", 1)
        return container

    def removed(self):
        require(self.observe() is None, "owned_container_retained", ControlFailed)
        return self.inventory("empty", 0)

    def stop_and_remove(self):
        container = self.observe()
        if container is not None and container.status == "running":
            container.stop(timeout=10)
        container = self.observe()
        if container is not None:
            container.remove()
        return self.removed()


def read(container, command):
    result = container.exec_run(command, workdir=WORKDIR)
    require(result.exit_code == 0, "workspace_command_failed")
    return result.output.decode().strip()


def check_checkout(container, *, clean):
    require(read(container, ["git", "rev-parse", "HEAD"]) == IMAGE_HEAD, "image_checkout_mismatch")
    read(container, ["git", "cat-file", "-e", f"{BASE}^{{commit}}"])
    if clean:
        require(
            read(container, ["git", "status", "--porcelain"]) == "",
            "checkout_not_clean",
            ControlFailed,
        )
        for path in ("sympy/core/_print_helpers.py", "sympy/core/tests/test_basic.py"):
            base_blob = read(container, ["git", "rev-parse", f"{BASE}:{path}"])
            require(
                read(container, ["git", "hash-object", path]) == base_blob,
                "prepatch_blob_mismatch",
                ControlFailed,
            )
    else:
        read(container, ["git", "apply", "--reverse", "--check", "/tmp/patch.diff"])


def check_grade(result, spec):
    require(result is not None and result[0] == INSTANCE, "native_report_unavailable")
    grade = result[1][INSTANCE]
    require(grade.get("infra_failure") is False, "native_environment_failure")
    require(
        grade.get("resolved") is True and grade.get("patch_successfully_applied") is True,
        "reference_patch_did_not_resolve",
        ControlFailed,
    )
    expected = {
        "FAIL_TO_PASS": {"success": spec.FAIL_TO_PASS, "failure": []},
        "PASS_TO_PASS": {"success": spec.PASS_TO_PASS, "failure": []},
        "FAIL_TO_FAIL": {"success": [], "failure": []},
        "PASS_TO_FAIL": {"success": [], "failure": []},
    }
    require(grade.get("tests_status") == expected, "native_test_status_mismatch", ControlFailed)
    return {
        "resolved": True,
        "fail_to_pass": len(spec.FAIL_TO_PASS),
        "pass_to_pass": len(spec.PASS_TO_PASS),
    }


def run_instance(harness, grade_logs, run, spec, prediction, directory):
    def create(requested_spec, client, run_id, logger):
        require(
            requested_spec is spec and client is run.client and run_id == run.owner,
            "unexpected_harness_create",
        )
        container = run.allocate(harness.CONTAINER_USER)
        start = container.start

        def start_and_check():
            start()
            check_checkout(run.live(), clean=True)

        container.start = start_and_check
        return container

    def cleanup(client, container, logger):
        if container is None:
            return
        require(
            client is run.client and container.id == run.container_id, "unexpected_harness_teardown"
        )
        workspace = run.live()
        check_checkout(workspace, clean=False)
        patch_sum = read(workspace, ["sha256sum", harness.CONTAINER_PATCH_FILE]).split()[0]
        require(
            patch_sum == hashlib.sha256(prediction["model_patch"].encode()).hexdigest(),
            "workspace_patch_mismatch",
            ControlFailed,
        )

    # The harness copies host file modes into the container's tar archives.
    # The private parent directory protects the files on the host.
    old_umask = os.umask(0o022)
    try:
        with (
            patch.object(harness, "RUN_EVALUATION_LOG_DIR", directory),
            patch.object(harness, "create_container", create),
            patch.object(harness, "cleanup_container", cleanup),
        ):
            result = harness.run_instance(spec, prediction, run.client, run.owner, timeout=180)
    finally:
        os.umask(old_umask)
    grade = check_grade(result, spec)
    test_log = directory / run.owner / "reference" / INSTANCE / harness.LOG_TEST_OUTPUT
    observed, parsed = grade_logs(spec, test_log)
    require(
        parsed
        and all(observed.get(case) == "PASSED" for case in spec.FAIL_TO_PASS + spec.PASS_TO_PASS),
        "registered_tests_not_observed",
        ControlFailed,
    )
    return grade


def validate(docker, client, harness, grade_logs, row, binary, directory, report):
    daemon = client.info()["ID"]
    require(re.fullmatch(r"[!-~]{1,256}", daemon), "docker_identity_unavailable")
    image = client.images.get(IMAGE)
    require(
        image.attrs["Architecture"] == "amd64" and image.attrs["Os"] == "linux",
        "image_platform_mismatch",
    )
    runs = [
        Run(docker, client, daemon, image.id, binary, directory, role)
        for role in ("first", "retry", "peer")
    ]
    first, retry, peer = runs
    spec = harness.make_test_spec({**row, "image": IMAGE})
    prediction = {
        "instance_id": INSTANCE,
        "model_patch": row["patch"],
        "model_name_or_path": "reference",
    }
    try:
        peer.allocate(harness.CONTAINER_USER).start()
        check_checkout(peer.live(), clean=True)
        read(peer.live(), ["sh", "-c", f"printf peer > {PEER_FILE}"])

        report["grading"]["first"] = run_instance(
            harness, grade_logs, first, spec, prediction, directory
        )
        try:
            first.removed()
        except ControlFailed:
            report["inventory"]["retained_control"] = first.inventory("present", 1)
        else:
            raise Incomplete("retained_control_missing")
        require(
            read(peer.live(), ["cat", PEER_FILE]) == "peer", "peer_state_changed", ControlFailed
        )

        report["inventory"]["first_removed"] = first.stop_and_remove()
        report["grading"]["retry"] = run_instance(
            harness, grade_logs, retry, spec, prediction, directory
        )
        require(first.container_id != retry.container_id, "retry_did_not_allocate", ControlFailed)
        report["inventory"]["retry_removed"] = retry.stop_and_remove()
        require(
            read(peer.live(), ["cat", PEER_FILE]) == "peer", "peer_state_changed", ControlFailed
        )
        check_checkout(peer.live(), clean=True)
        report["peer_after_retry"] = "pass"
        report["inventory"]["peer_removed"] = peer.stop_and_remove()
        require(client.images.get(IMAGE).id == image.id, "cached_image_changed", ControlFailed)
        report["cached_image"] = "retained"
    finally:
        # Recovery may clean a known ID after an interrupted check. The
        # failed run still reports its original outcome.
        for run in runs:
            if run.container_id is not None:
                try:
                    run.stop_and_remove()
                except (
                    ControlFailed,
                    Incomplete,
                    OSError,
                    subprocess.SubprocessError,
                    docker.errors.DockerException,
                ):
                    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    report = {"status": "incomplete", "instance": INSTANCE, "grading": {}, "inventory": {}}
    try:
        args.work_dir.mkdir(mode=0o700)
        require(
            version("swebench") == "5.0.1" and version("docker") == "7.2.0",
            "unexpected_harness_version",
        )
        with (
            (args.work_dir / "harness.log").open("x", encoding="utf-8") as log,
            redirect_stdout(log),
            redirect_stderr(log),
        ):
            import docker
            from swebench.harness import run_evaluation as harness
            from swebench.harness.grading import get_logs_eval

            client = docker.DockerClient(base_url=ENDPOINT, timeout=30, version="auto")
            try:
                validate(
                    docker,
                    client,
                    harness,
                    get_logs_eval,
                    dataset_row(args.dataset),
                    str(args.binary.resolve()),
                    args.work_dir.resolve(),
                    report,
                )
            finally:
                client.close()
        report["status"] = "pass"
    except ControlFailed as error:
        report.update(status="fail", reason=str(error))
    except Incomplete as error:
        report["reason"] = str(error)
    except Exception:
        report["reason"] = "harness_or_observation_error"
    print(json.dumps(report))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
