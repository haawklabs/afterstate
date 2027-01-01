# Lifecycle evidence reference

This page describes evidence interpretation. See the [schema](../schemas/afterstate-v1.schema.json) for exact fields, the [reference map](reference.md) for APIs, and [scenario coverage](scenarios.md) for validation evidence.

## Reset and resume findings

A `remove` rule requires the exact owned object to be absent in the declared scope. A `retain` rule requires the owned marker to be recovered from the verified object or live service. `observe` records a diagnostic observation without satisfying a removal or retention requirement.

The following table assumes successful marker preparation and completed lifecycle receipts. Preparation and execution failures can override these findings.

| Observation | `remove` | `retain` | `observe` |
| --- | --- | --- | --- |
| Matching marker in the verified object | fail | pass | not_applicable |
| Verified original object with changed bytes | fail | fail | not_applicable |
| Verified absence in the declared scope | pass | fail | not_applicable |
| Replaced object or ambiguous identity | inconclusive | inconclusive | inconclusive |
| Denied access | inconclusive | inconclusive | inconclusive |
| Unsupported probe | unsupported | unsupported | unsupported |
| Probe error | error | error | error |
| Missing observation | inconclusive | inconclusive | inconclusive |

A changed marker does not prove that the original object was removed. A PID entry, boot identifier, clock change, or process exit alone does not prove live-service retention or complete disposal. Scope and verified resource identity remain necessary. [Safety and privacy](security.md) describes the owned probe boundaries.

## Bundled lifecycle profiles

| Profile | Operation | Expected evidence |
| --- | --- | --- |
| [`reset-files.json`](../profiles/reset-files.json) | `reset` | `remove` for six file probes: visible and hidden files in `/tmp`, `/var/tmp`, and the cache directory. |
| [`reset-all.json`](../profiles/reset-all.json) | `reset` | `remove` for all 11 probes: the six file probes and the five checks below. |
| [`recreate-all.json`](../profiles/recreate-all.json) | `recreate` | `remove` for the same 11 probes after recreation. |
| [`resume-all.json`](../profiles/resume-all.json) | `resume` | `retain` for the same 11 probes after resumption. |

The file-only profile leaves out the shared-memory file (`shm_file`), System V
shared memory (`sysv_shm`), POSIX message queue (`posix_mqueue`), unlinked open
file descriptor (`unlinked_fd`), and helper socket (`helper_socket`). Use it when
you only need evidence about the six files. Its results provide no evidence about
the five omitted resources.

## Preparation, transitions, and final cleanup

Preparation must establish the original marker before a post-transition observation can satisfy a lifecycle rule. Unknown or unsupported receipts remain incomplete; execution errors remain errors. The [evaluator](../audit/evaluate.go) applies these phase checks to every finding. Structural inconsistencies are rejected by evidence validation before evaluation.

The final audit also requires completed cleanup. Overall exit precedence is execution error (2), incomplete required evidence (3), contract violation (1), then satisfied requirements (0). Reports retain all finding counts. A diagnostic-only contract cannot produce a successful removal or retention claim.

The [boundary API](../audit/boundary.go) is separate from final cleanup. It compares evidence with a coordinator-supplied expected transition. Matching fields do not authenticate the producer or grant permission to schedule work. [Disposal admission](live-admission.md) has its own ownership checks, pending-operation tracking, and durable decisions.

The [adapter protocol](adapter-protocol.md) defines completion acknowledgements, exact ownership reconciliation, and recovery after lost allocation responses. Imported evidence is labelled supplied evidence; parsing it is not proof that an operation occurred.

## Clone interpretation

Clone evidence uses a separate contract. `replay` requires every compared aligned block to match; `distinct` fails if any compared aligned block repeats within the declared source and sequence geometry. Complete warm-state and transition evidence is required. See the [clone evaluator](../audit/clone.go) and [CRIU fixture](../tests/integration/criu).

A fresh process is not a restored resident process. Snapshot identifiers and response tokens alone do not establish restoration. Fixture provenance binds the warm worker, snapshot, distinct destinations, and measured sequences within the trusted runner's scope.

No repeated blocks observed does not prove entropy or statistical independence. Shifted overlap is outside the aligned-block detector. Process-only CRIU restoration does not restore the host kernel RNG, and guest randomness does not establish how a separate inference service samples model outputs. Reseeding claims are source-specific; the fixture's explicit Python reseed control does not establish OpenSSL reseeding.

## Related work

These mechanisms and contracts have prior art. Afterstate's scope is documented probe coverage and explicit evidence handling, not a claim that state retention or copied random-generator state is a new failure mechanism.

- [Docker Sandbox Kit conformance contract](https://github.com/docker/sandbox-kit-spec/blob/ef96daf4ddccfc39014a379e749336c8190eb22e/docs/spec/conformance.md)
- [Firecracker clone-randomness guidance](https://github.com/firecracker-microvm/firecracker/blob/cc139d86ca393bedd57760e34ee97fa281a5ecae/docs/snapshotting/random-for-clones.md)
- [CRIU command reference](https://github.com/checkpoint-restore/criu/blob/3ce556b7e8291c1bfdca974962f6282d7802b69f/Documentation/criu.txt)
- [Groundhog sequential isolation](https://groundhog.mpi-sws.org/)

The [lab challenge matrix](lab-challenges.md) separately links reported workflow problems to controls and their limits. Neither prior reports nor local fixtures establish affected populations across commercial providers or private labs.
