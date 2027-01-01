# Security assurance case

Afterstate evaluates declared lifecycle evidence and controls disposal admission in supported local wrappers. The assets in scope are the integrity of audit results and admission decisions, unrelated runtime resources, and private task and recovery data. The threat model covers malformed evidence and guest transfer data, mistaken resource identity, unavailable observations, interrupted operations, and accidental disclosure.

## Trust boundaries

| Boundary | Assumptions and enforcement |
| --- | --- |
| Evidence producer to evaluator | Treat documents as untrusted input. The caller trusts the evidence producer for truthfulness. The [strict decoder](../audit/decode.go) validates structure, and the [boundary evaluator](../audit/boundary.go) checks evidence against the coordinator's expected transition and generations. |
| Controller to executables and Docker | Trust the host, Docker daemon, selected executables and framework hooks. The [Go Docker runner](../internal/adapter/docker_linux.go) requires an explicit Unix endpoint. The [Python runtime](../python/src/afterstate/_runtime.py) checks its Docker configuration, daemon identity and resource ownership. A Unix socket may proxy another host. |
| Guest to host | Treat guest observations and Harbor transfer archives as untrusted. The [guest runner](../internal/adapter/docker_linux.go) decodes observations, and [Harbor transfer](../python/src/afterstate/_harbor_transfer.py) limits payloads and extracts supported members beneath an anchored destination. |
| Controller to disk and observers | The operator supplies a private work directory. The [journal](../python/src/afterstate/_journal.py) checks ownership and permissions and locks writes. The [live reader](../python/src/afterstate/live.py) projects committed state without issuing a permit. |

Malicious hosts, daemons, adapters or framework code, guest escapes and hostile same-UID manipulation of local state are outside this model. Afterstate depends on Docker and the OS for isolation. The CRIU fixture uses additional privileges and belongs on disposable infrastructure. See [safety and privacy](security.md).

## Weaknesses and controls

| Weakness | Design principle and evidence |
| --- | --- |
| Ambiguous or oversized input | Validate at the boundary. The [Go decoder](../audit/decode.go) rejects duplicate and unknown fields, malformed text and trailing values, and bounds document size and nested structures. The [Go CI suite](../.github/workflows/ci.yml) runs unit tests, and the quality job runs [decoder fuzzing](../Makefile). |
| Command injection or runaway subprocess output | Use argument vectors and bound execution. The [Go adapter transport](../internal/adapter/command_linux.go) and [Python transport](../python/src/afterstate/_process.py) execute directly and cap captured output. The [Go transport tests](../internal/adapter/command_linux_test.go) and [Python transport tests](../python/tests/test_process.py) cover containment and cancellation within their supported process models. |
| Path traversal, link following or unsafe file types | Constrain filesystem access. The [Linux fixture helpers](../internal/safefile/open_linux.go) resolve beneath an anchored directory and reject symlinks. [Fixture file tests](../internal/safefile/open_linux_test.go) and [Harbor transfer tests](../python/tests/test_harbor_transfer.py) exercise path and file-type checks. |
| Excess privilege or removal of unrelated resources | Scope authority to owned allocations. The [Go Docker runner](../internal/adapter/docker_linux.go) uses a network-disabled container with resource limits and checks ownership labels during recovery. The [Python runtime](../python/src/afterstate/_runtime.py) checks daemon identity, validates container restrictions including no mounts and no privileged mode, and verifies resource identity and ownership before recovery removal. |
| Stale evidence, uncertain disposal or interrupted writes | Fail closed and separate observation from authority. The [boundary tests](../audit/boundary_test.go) cover evidence substitution. The [admission gate](../python/src/afterstate/_admission.py) revokes the active permit before checking disposal and holds on uncertain results. The [journal](../python/src/afterstate/_journal.py) uses atomic replacement, and [CI](../.github/workflows/ci.yml) runs admission crash and recovery controls. |
| Accidental disclosure | Minimize public data. [Report validation](../audit/report_validation.go) constrains published audit fields, and [live output](../python/src/afterstate/live.py) uses validated state and fixed metric labels. [Publication checks](../tests/quality/publication.py) screen tracked files for common private-data patterns. This does not sanitize framework logs or operator-managed exports. |
| Dependency or build tampering | Pin and verify inputs. [CI](../.github/workflows/ci.yml) checks dependencies and scans for secrets. [CodeQL](../.github/workflows/codeql.yml) analyzes Go, Python and Actions. The [release workflow](../.github/workflows/release.yml) checks source and CI, rebuilds from source and verifies artifact provenance before publishing. |

These controls support the scoped claims above. The [security review](security-review.md) records review coverage and open items.
