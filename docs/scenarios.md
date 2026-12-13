# Scenario coverage

The scenario definitions below identify R01-R20, C01-C08, S01-S05, I01-I04 and Q01-Q02. Each case requires an oracle. A nonzero process exit alone does not prove a detector found its intended failure.

The [lab challenge matrix](lab-challenges.md) connects reported infrastructure problems to required live and fault-injection controls, with explicit limits.

| Area | Executable checks |
| --- | --- |
| Visible/hidden files, shared memory, queues, unlinked FD and helper service | `tests/integration/docker.py`: no-op, visible-only and all-file controls |
| Correct file removal | File-only contract after fixture cleanup |
| Intentional retention | Pause/resume and persistent-volume contract |
| New destination state | Replacement-container contract |
| Zombie versus live helper | File reset kills the helper; FD/service checks must become absent |
| Concurrent runs | Two simultaneous owned sessions, independently reconciled |
| Cancellation | SIGTERM after allocation, at restoration dispatch, and repeated termination during cleanup; acknowledged interruption, expected exit status and repeated recovery |
| Lost allocation response | Executable adapter creates then exits before responding; phase-failure matrix and repeated recovery |
| Stale/invalid evidence | Go truth tables, malformed corpus, phase binding and fuzz targets |
| Ownership ambiguity | File mutation, replacement, symlinks, unlinked FD identity and process identity tests |
| Reused or unavailable identity | File lifetime metadata, stale process identity and IPC/network namespace changes remain inconclusive |
| Queue inspection | Empty messages, payload and priority survive inspection; failed restoration cannot pass |
| Blocking and malformed inputs | FIFO journals and executable inputs rejected, duplicate Docker observation fields rejected, offline input waits terminate on the first signal |
| Clone provenance | Duplicate handles, wrong snapshots, missing warm state and missing sequences rejected |
| Actual copied resident state | Pinned CRIU dump and four restored continuations |
| Reseeding and fresh-worker controls | Python reseeding, unchanged OpenSSL and kernel controls, four fresh workers |
| Report interoperability | JSON Schema, common JUnit dialect and official SARIF schema validation |
| Privacy | Fixed-vocabulary report types and sentinel rejection paths |

The Docker integration runner requires its complete nine-case manifest and checks each probe's expected status. It cannot succeed by skipping every test or substituting the wrong passing probes. Interruption checks reject already-exited children and require a recorded cancellation acknowledgment. The restoration test targets the dispatch boundary; it does not establish that the signal arrived inside the kernel restore operation. The CRIU fixture returns a nonzero result when restoration is unavailable or an experiment fails; this cannot satisfy the clone coverage claim.

Core verdict tests cover every observation/expectation cell. Metamorphic tests verify order and generated-identity invariance, and that removing required evidence cannot create a pass. Coverage percentages supplement these checks; they do not prove exhaustive corner-case coverage.

Known scope limits include shifted PRNG stream overlap, kernel RNG restoration, remote model sampling, arbitrary queue concurrency, same-privilege adversarial replacement, power-loss cleanup without later recovery, and live cloud-provider behavior. These are not passing checks.

## Scenario definitions

These identifiers describe required behavior. The crosswalk below records the kind of evidence and its scope; a definition alone is not proof that a check ran.

| ID | Scenario | Required behavior | Validation |
| --- | --- | --- | --- |
| R01 | Visible temporary marker persists through no-op reset | Violation when removal required | Real Docker negative control |
| R02 | Hidden temporary marker missed by glob cleanup | Violation, visible marker absent | Real Docker file-only reset |
| R03 | Correct owned-file cleanup | Pass for file rules only | Real Docker positive control |
| R04 | Shared-memory file persists | Violation only for declared removal | Real Docker |
| R05 | SysV segment persists after process exit | Recovered hash proves retention | Real Docker |
| R06 | POSIX queue persists after producer exits | Recovered message hash proves retention | Real Docker |
| R07 | Helper retains unlinked regular file | Read only exact owned FD through pinned process identity | Real Docker |
| R08 | Helper socket survives reset | Owned challenge response proves retention | Real Docker |
| R09 | Helper killed, zombie remains | No live-service claim from PID entry | Real Docker |
| R10 | Pause/resume intentionally preserves state | Pass for retain rules, no reset semantics applied | Real Docker |
| R11 | Recreate drops ephemeral state | Pass for observable absent markers | Real Docker |
| R12 | Persistent mount intentionally retained | Retain rule passes during transition; final teardown removes owned volume | Owned Docker volume |
| R13 | Access denied or missing kernel feature | Inconclusive/unsupported, not absence | Fault fixtures plus real capability detection |
| R14 | Fixture initialization or readback fails | Setup error; no lifecycle verdict for that fixture | Fault injection |
| R15 | PID reused or resource replaced | Identity mismatch is inconclusive; never signal unrelated process | Unit and controlled fixture |
| R16 | Stale receipt, run mismatch or duplicate surface | Reject before evaluation | Parser/property tests |
| R17 | Timeout, cancellation or adapter crash | Error and bounded cleanup of owned resources | Fake adapter plus Docker cancellation |
| R18 | Simultaneous runs | Unique resource names, no cross-run cleanup | Concurrent Docker sessions |
| R19 | Unavailable observation required by policy | Overall incomplete, nonzero strict exit | Contract tests |
| R20 | No rules, unknown fields, trailing JSON, invalid schema | Reject, no vacuous pass | Parser/fuzz tests |
| C01 | Explicit seeded deterministic replay | Equality is expected under replay rule | Worker control and evaluator tests |
| C02 | Fresh independent workers | No repeated blocks observed, limited conclusion | Actual Python workers |
| C03 | One warm worker restored into four sibling instances | Compare same source and sequence offsets | Actual CRIU fixture; unavailable restoration fails the check |
| C04 | Post-restore reseeding | Compare with C03 from same snapshot and versions | Actual CRIU fixture; source-specific reseeding |
| C05 | Kernel and userspace sources differ | Separate rule/result per source, no cross-source comparisons | Worker fixture |
| C06 | Missing clone, duplicate ID, same instance twice or unequal sequences | Reject invalid experiment | Evaluator/adapter tests |
| C07 | Wrong snapshot, fresh-process substitution, missing warm receipt | Inconclusive/error, never claim snapshot validation | Provenance tests |
| C08 | Small sample with no collision | Report no repetition observed, no independence certificate | Report golden tests |
| S01 | Receipt path traversal or symlink destination | Reject unsafe access | Unit plus disposable guest fixtures |
| S02 | Malformed/oversize adapter response, stderr secret, command-like ID | Bound parsing; no shell interpolation or raw diagnostic leak | Adversarial adapter fixtures |
| S03 | Interrupted taint or partial cleanup | Report failed owned cleanup; retain private recovery receipt | Fault injection |
| S04 | Observing queue changes it | Restore any consumed owned message; restoration failure invalidates later conclusions | Queue tests |
| S05 | Runtime content and account identifiers in reports | Public report contains only allowlisted generated identifiers and evidence summaries | Privacy sentinel tests |
| I01 | Go caller and CLI give same verdict | Shared evaluator, versioned types | API/CLI parity test |
| I02 | Python and shell callers consume reports | No model API or framework import needed | Executed examples |
| I03 | JUnit/SARIF/JSON output | Structurally valid, consistent statuses, safe escaping | Schema/parser tests |
| I04 | Unknown adapter capabilities | Negotiate explicitly, fail required operation | Protocol conformance tests |
| Q01 | Static Linux release binaries | CGO disabled; correct architecture; no embedded absolute build paths | Reproducible-build check and binary inspection |
| Q02 | Native amd64/arm64 and controller OS matrix | Native runs distinguished from compile-only checks | CI matrix |

## Scenario crosswalk

| Scenario IDs | Evidence and scope |
| --- | --- |
| R01-R12 | Real Docker controls with expected per-probe outcomes and counts, including resume, replacement, persistent volume and surviving IPC |
| R13-R15 | State truth tables, safe-file and process-identity regressions; runtime access checks remain authoritative |
| R16, R19-R20 | Strict parser corpus, phase binding, invalid/duplicate observations, missing required evidence and fuzzing |
| R17-R18 | Adapter phase-failure matrix, lost create response, real cancellation and concurrent Docker runs |
| C01 | Actual Python workers reset to the same explicit seed and compared, plus replay-contract evaluator tests |
| C02-C05 | Four fresh workers, eight actual restored continuations, Python reseeding, separate Python/OpenSSL/kernel observations |
| C06-C08 | Provenance/geometry rejection, shifted-overlap limitation, aligned-pair truth tables and constrained report reasons |
| S01-S03 | Anchored reads/writes, hostile command output, bounded execution, cancelled cleanup, retained recovery intent |
| S04 | Real queue retention controls and injected restoration failure/priority-preservation regression |
| S05, I01-I04 | Fixed public schema, privacy rejection, CLI/API parity, executed clients, JUnit/SARIF parsing and required-capability rejection |
| Q01 | Six compiled targets, independent clean binary rebuild comparison and ELF linkage inspection |
| Q02 | Required native CI jobs. Their execution results must be checked separately from local compilation |

The fixtures do not enumerate every possible kernel, runtime, cloud or concurrent application state. An unsupported environment needs its own adapter and measured coverage before compatibility is claimed.
