# Inventory possible Docker leftovers

On Linux amd64 or arm64, run a read-only inventory for one externally coordinated run:

```sh
afterstate inventory --endpoint unix:///var/run/docker.sock --ownership "$record"
```

The endpoint must be an explicit local Unix socket connected to the original Linux Docker daemon. The command ignores Docker CLI contexts and environment variables. It sends only Engine API reads and leaves the ownership record and Docker resources unchanged.

The coordinator supplies the ownership record. Before dispatching any create, record the daemon ID from the intended endpoint and assign a fresh, run-specific owner value. Apply that exact key and value to each container, network and volume allocated for the run. Keep the record under the coordinator's control in a private directory with owner-only permissions. The Docker socket and anyone who can change its resources or the ownership record are in the trust boundary.

For example, a shell coordinator can prepare its pending record before running Docker Compose. This example uses `jq` and `openssl`. Set `record` to a new file in a private run directory.

```sh
set -eu
umask 077
endpoint=unix:///var/run/docker.sock
RUN_OWNER=$(openssl rand -hex 16)
export RUN_OWNER
daemon_id=$(docker --host "$endpoint" info --format '{{.ID}}')
jq -n --arg daemon "$daemon_id" --arg owner "$RUN_OWNER" '{
  version: "afterstate/docker-ownership/v1",
  daemon_id: $daemon,
  label_key: "org.example.run-owner",
  label_value: $owner,
  allocation: "pending"
}' > "$record"
```

Apply the same label to each resource used in the run. A Compose file can attach the label to a service's containers, its network and its volume:

```yaml
services:
  task:
    image: ${TASK_IMAGE:?set the workload image}
    labels:
      org.example.run-owner: ${RUN_OWNER:?set the run owner}
    networks: [run]
    volumes: [data:/data]

networks:
  run:
    labels:
      org.example.run-owner: ${RUN_OWNER:?set the run owner}

volumes:
  data:
    labels:
      org.example.run-owner: ${RUN_OWNER:?set the run owner}
```

Use the selected socket for Compose as well. Assign a fresh project name to each run so Compose cannot reuse another run’s network or volume. Keep `allocation` as `pending` while a create is outstanding. Use `unknown` if a request could have reached the daemon and its outcome could not be established. Update it to `settled` only when the coordinator has established that all create requests have finished and no later create can complete for this run. Preserve the original endpoint, daemon ID and label across that update. Never generate a replacement ownership record from whatever daemon happens to be available after an interruption.

The record must have exactly the five fields shown above. The label key starts with an ASCII alphanumeric character and allows letters, digits, dots, underscores and hyphens, up to 128 characters. The label value and daemon ID are each 1 to 256 visible ASCII characters without whitespace.

## Read the result

Output is one JSON object with version `afterstate/docker-inventory/v1`, a `status` and `counts`. Counts cover containers including stopped containers, networks and volumes. Resource IDs, names, labels, endpoint details and daemon errors stay private.

| Status | Meaning | Exit |
| --- | --- | ---: |
| `empty` | The scan completed with zero matches and allocation is settled | 0 |
| `present` | The scan completed with matches and allocation is settled | 0 |
| `unresolved_allocation` | The scan completed, but allocation is pending or unknown | 1 |
| `unavailable` | The endpoint or a required observation was unavailable | 2 |
| `oversize` | A response exceeded 1 MiB or a resource type exceeded 64 matches | 2 |
| `ambiguous_identity` | The daemon response did not establish exact resource or daemon identity | 2 |
| `daemon_mismatch` | The daemon ID differed from the coordinator's record | 2 |
| `invalid_ownership`, `invalid_endpoint` | The ownership record or selected endpoint failed validation | 2 |

A completed scan reports integer counts for all three resource types. An incomplete scan reports `"counts":null`. A completed empty scan with unresolved allocation remains unresolved.

The lists are read in sequence and cover matches at the times of those reads. An empty scan cannot establish whether removed resources once existed, whether resources were created without the label, or whether the environment is safe to reuse. For runs managed by the Inspect or Harbor integration, see [crash recovery](crash-recovery.md).
