# OpenHands Docker workspace cleanup

Run two OpenHands Software Agent SDK workspaces on a local Docker Engine. Each
workspace runs a fixed Python repair task through the real Agent Server.
The coordinator checks the result of the repaired function and reads the
repaired file independently from Docker. The task uses no model or model API key.

## Run locally

Use Linux amd64, Python 3.12, Docker Engine with access to
`unix:///var/run/docker.sock`, and an Afterstate build from this checkout.
Prepare the pinned SDK and pre-pull the pinned Agent Server image. The example
uses the image already on the daemon during the run.

```sh
make build
python3.12 -m venv .venv-openhands
.venv-openhands/bin/python -m pip install -r examples/openhands/requirements.txt
docker --host unix:///var/run/docker.sock pull --platform linux/amd64 \
  ghcr.io/openhands/agent-server@sha256:557761a266909c9906cedf2ee34a78fa9c20303288604af62ff83dfb5160907c
work_parent=$(mktemp -d)
.venv-openhands/bin/python examples/openhands/local_workspace.py \
  --binary dist/afterstate --work-dir "$work_parent/run"
```

Use a fresh work directory for every run. The script writes the SDK log, ownership records
and an empty Docker configuration to the new private directory. Keep them private.
Use a trusted local daemon and run only the supplied workload in this example.

## Read the controls

| Check | Expected result |
| --- | --- |
| Before each workspace launch | The exact owner has zero matching resources and allocation is unresolved |
| Retained target after a deliberately blocked SDK stop | The registered container is running with its repaired file. A removal check rejects it and the inventory reports `present` |
| After retrying target SDK cleanup | The original full ID is absent and settled inventory reports `empty`. The separate peer still has its file and runs another command |
| Repeated target cleanup | The target remains absent and the peer runs again |
| After peer cleanup | The original peer ID is absent and its settled inventory reports `empty` |

The example prints a JSON summary. Exit code 0 requires all of the checks in the
table. An individual `inventory` command can exit 0 for both `present` and `empty`.
The example compares the status and all resource counts. If the target survives
an expected removal, the script reports `fail`. An unavailable or unconfirmed
check yields `incomplete`. Recovery in a failed run uses a captured full ID and
rechecks daemon and container ownership before stopping it. It does not change
the reported result to a pass.

The pinned [OpenHands SDK launch and teardown implementation](https://github.com/OpenHands/software-agent-sdk/blob/4193e0421bc7cc2de24375888e46ff2985fbf751/openhands-workspace/openhands/workspace/docker/workspace.py)
has no container label setting. The example adapts its private Docker launch
call in a single-process coordinator, checks the expected command shape and
applies an exact owner label before create. The SDK still starts the real
server, runs the task and requests the stop. Docker inspection and
[Afterstate inventory](../../docs/docker-inventory.md) supply separate observations.

The server listens on a loopback-published port and uses a fresh local session
key. The example supplies no host mounts, model credentials or Docker socket
to the container. The local default bridge is shared, lies outside the run's
ownership and may permit egress. The image remains cached. The checks cover
the labeled workspace containers and would detect additional resources with
those exact labels. They cannot establish the absence of unlabeled resources
or state in an external service. If launch was interrupted, keep the original
ownership record and treat unresolved allocation as an open recovery case.
