# Application record checks

Each application evidence document describes one owned synthetic database record. Its store identity is independent of the execution workspace. Recreating an agent workspace does not establish that a database row was removed.

The separate `afterstate/application/v1` contract supports `reset` with `remove`, `resume` with `retain`, and `restore` with either `retain` or `remove`. It does not extend the OS probe vocabulary. Removal means that the registered logical record is absent at its key in the same verified store. It does not mean that database pages, logs, backups or replicas were erased.

## Evaluate supplied evidence

```sh
dist/afterstate evaluate-application \
  --input examples/evidence/application-removed.json
```

The committed example is synthetic. Select `--format junit` or `--format sarif` for CI consumers. The [application schema](../schemas/afterstate-application-v1.schema.json) describes the closed JSON format. The evaluator additionally checks contract fingerprints, receipt identity, phase order and report consistency.

The [Python client](../examples/python/client.py) accepts `application=True`. It returns violations and incomplete results as reports; callers must inspect `exit_code`. Go callers can use `audit.DecodeApplicationEvidence` and `audit.EvaluateApplication`.

## Use the final decision in CI

Request report version 2 so CI can read one final decision that includes required cleanup. Use the expected ledger to bind the report to the active attempt.

```sh
dist/afterstate evaluate-application \
  --input evidence.json --expected expected.json --report-version 2 --format junit
```

The [version 2 JSON report](../schemas/afterstate-application-report-v2.schema.json) has top-level `status`, `reason` and `exit_code` fields for the final decision. The nested `predicate` reports the record and preparation observations separately from operation and cleanup completion. For example, a passing record check with failed cleanup has a final status of `error`, a reason of `cleanup_failed` and exit code 2. Unknown or unsupported cleanup has reason `cleanup_incomplete` and the same exit code.

JUnit uses one test case for the final decision and includes the predicate details in its output. SARIF records the final decision and predicate in the run properties and emits a finding for any non-passing decision. The exit code agrees across formats. Omit `--report-version` to use the version 1 report.

## Bind a check to the active attempt

Register the expected session, attempt, contract fingerprint, store and record before collection. Save the independent ledger entry as a JSON object with the required string fields `session`, `attempt`, `contract`, `store` and `record`. The `contract` field holds the 64-character lowercase hexadecimal fingerprint. Each other field is a 32-character lowercase hexadecimal alias. Do not construct the expected entry from the evidence being checked.

```sh
dist/afterstate evaluate-application \
  --input evidence.json --expected expected.json
```

Either input can come from stdin by using `-` for its path. Use a file for at least one input. The command rejects an unreadable, invalid or mismatched ledger with exit code 2 and emits no report. Restrict access to both inputs. Go integrations can pass the ledger entry to `audit.EvaluateApplicationFor`.

Without `--expected`, any internally consistent evidence can be evaluated, including evidence from a prior attempt. Binding to the active attempt rejects evidence registered to a different attempt. Collector authentication and replay detection within the same attempt are the integration's responsibility.

Receipt observations separate store continuity from record state. A matching preparation, completed transition, verified store and observed absent record are necessary for removal to pass. A different store, unavailable query, denied access or missing observation cannot become a successful empty result. An altered marker still fails removal; a different record incarnation at the same key remains inconclusive.

Cleanup is a separate required phase. Until cleanup completes, the report cannot establish final success, even if its individual record predicate passed. Public output contains fixed findings and counts. Store aliases, keys, markers and raw backend errors remain in private evidence.

## Verify a snapshot restore

Use an evaluator and application schema that both support the `restore` operation. Use a `restore` contract for each registered record that the workflow needs to check. For example, verify that a restore returns record A to its snapshot value and removes record B, which was added after that snapshot.

1. Register separate expected bindings for A with `restore` and `retain`, and B with `restore` and `remove`. Use distinct record aliases and contract fingerprints. Verify A's original marker when capturing the snapshot baseline. Verify that B is absent at the snapshot point, then create B and verify its marker before restoring. To test rollback of a later edit, also verify a controlled change to A after saving the snapshot.
2. Restore the same snapshot and verify that the operation completed. The collector must verify the snapshot identity, the store and the order of these events. Read committed state at each registered key in that store after restore. A must match its snapshot marker. B must be absent. A changed marker in a verified store fails retention. A surviving B with a changed marker still fails removal. Uncertain store or record identity yields an inconclusive result.
3. Verify cleanup independently before finalizing either document. Submit separate preparation, transition, observation and cleanup receipts for each record. Use the snapshot baseline for A's preparation and B's confirmed insertion for B's preparation. Evaluate both documents together using the registered ledger.

## Evaluate a registered record set

Register every required record before gathering evidence. Use an expected set with `version` set to `afterstate/application-set/v1`, an `operation` of `reset`, `resume` or `restore`, and a `records` array of single-record expected binding objects. All entries share the same session and attempt. Each store and record alias pair is unique. The workflow can register records in different logical stores.

Supply a separate evidence set with the same `version` and a `records` array of complete [single-record evidence documents](../schemas/afterstate-application-v1.schema.json). The evaluator requires exactly one document per expected binding and checks each document's operation, fingerprint and receipts. Both inputs use closed JSON objects. They accept between 1 and 64 records and up to 1 MiB (1,048,576 bytes) of input combined, including whitespace. Use a file for at least one input. Either input can use `-` to read from stdin. Keep both inputs private.

For the mixed restore above, `expected-a.json` and `expected-b.json` are the bindings recorded before collection. Assemble the ledger and the resulting evidence separately.

```sh
jq -s '{version:"afterstate/application-set/v1", operation:"restore", records:.}' \
  expected-a.json expected-b.json > expected-set.json

jq -s '{version:"afterstate/application-set/v1", records:.}' \
  evidence-a.json evidence-b.json > evidence-set.json

dist/afterstate evaluate-application-set \
  --input evidence-set.json --expected expected-set.json
```

CI can use the process exit code or the JSON report's `exit_code`. Each entry in the report's `records` array includes the probe, expectation, final status, reason, predicate and exit code. Reports follow the expected ledger order regardless of evidence order and omit all binding aliases, keys, marker contents and raw backend errors. A separate evaluator command accepts individual documents and supports its existing report formats.

The set passes with exit code 0 only if all records pass and all required receipts are complete. Otherwise, the set uses the highest severity per-record status and reason in this order from highest to lowest.

| Status | Exit code |
| --- | --- |
| `error` | 2 |
| `inconclusive` | 3 |
| `unsupported` | 3 |
| `fail` | 1 |

When several records have the same highest severity, the first one in the ledger supplies the reason. A surviving record scheduled for removal fails the set. Unknown observations and incomplete transitions produce incomplete decisions. Incomplete or failed cleanup produces an error even when the record's predicate passes. Invalid, missing, extra, duplicate or mismatched input exits 2 without producing a report.

The ledger binds records to the coordinator's declared attempt and operation. The collector remains responsible for verifying that its receipts refer to the same completed transition and intended snapshot. The evaluator covers only the registered logical records.

## Collector requirements

A collector is trusted code responsible for its observations. It must verify store continuity independently of a workspace identifier, query the exact registered key before comparing record ownership, and read committed current state. A stale transaction can otherwise miss a committed change. A wrong empty store can otherwise look like successful removal.

Reset operations and cleanup must affect only owned fixtures. A separate peer should survive both. Browser storage, arbitrary backend APIs, other database engines and private lab systems require their own tested collectors. The evidence format alone is not proof of compatibility.

## Local Azure Table collector

The [runnable Azure Table example](../examples/azure-table/README.md) uses disposable GlobalStack workers to exercise reset and snapshot restore. It verifies exact registered keys, independently checks account and table identity, and confirms a separate peer survives. The live suite includes surviving records, a same-name replacement table, a wrong store, denied and unavailable reads, and incomplete cleanup.

## SQLite reference collector

The [standard-library Python collector](../examples/python/sqlite_probe.py) creates a new private disposable database. It does not attach to an existing application database. Its `prepare()` method returns evidence and an independently registered expected binding; `observe()` reads the current marker. Call `evaluate_for()` only with the expected binding saved before the operation. Keep cleanup pending until owned fixture removal is independently verified.

Setup exclusively owns the new private directory until construction returns. The collector keeps the connection that creates and confirms the synthetic guard and record. Observations read through that private connection in a fresh transaction, so a temporary pathname replacement cannot redirect a query to an empty copy. Separate connections perform controlled mutations; each observation sees completed commits without retaining an earlier read transaction. Original directory and file checks still make a lasting replacement inconclusive. These checks do not authenticate an inode against hostile same-user changes during setup.

The fixture supports completed operations in SQLite's default rollback-journal mode. WAL mode and unfinished or unknown journal files produce errors rather than removal evidence. Close all mutation connections before cleanup. Cleanup first closes the private reader, then removes registered files through the original directory descriptor. Unknown files and symlinks are preserved, and cleanup ends observation even if ownership checks prevent removal. This disposable fixture does not establish safe concurrent renaming and writing of an arbitrary database.

Run the complete Linux fixture with a fresh private work directory and the compiled binary:

```sh
python3 tests/integration/application.py --binary dist/afterstate \
  --workdir /tmp/afterstate-application
```

The required manifest has 19 live controls, five explicitly injected faults and three binding-rejection controls. Live cases cover deletion, retention, changed markers, owner/incarnation replacement, wrong and copied stores, missing or malformed data/schema, rollback and committed changes from another connection. Every target cleanup must preserve a separate peer's identity and marker. Unknown files, symlinks and partial-construction cleanup have additional local tests.

One live control performs actual Docker workspace recreation and requires all 11 OS predicates to pass. The database remains outside that workspace, so its surviving record must separately fail removal. This demonstrates a state boundary; it does not establish that an external production application was reset.

Denied access, unavailable collection, unknown transition, missing observation and false-success cleanup are injected controls, not claims of platform defects. Native Docker jobs require this suite on Linux amd64 and arm64. Raw records, paths, recovery journals and SQL errors stay private; only normalized reports are uploaded.

## Check a result file before reuse

Run the [Linux handoff example](../examples/python/artifact_handoff.py) with Python 3.11 or later.

```sh
python3 examples/python/artifact_handoff.py
```

The fixture creates a private temporary directory, a synthetic marker and a random result. It prints five decisions, without paths or result data. The score stays separate from the reuse decision.

| Marker | Successor read | Handoff |
| --- | --- | --- |
| Absent | Absent | Allow |
| Absent | Readable | Hold |
| Present | Absent | Hold |
| Present | Readable | Hold |
| Absent | Unavailable | Hold |

A marker observation covers only the declared marker. Before reset, the example pins the directory and original result and checks its contents. A new process then opens the registered name independently. It inherits neither handle. A renamed result, replacement directory, failed read or lost handle cannot prove absence. Treat registration failures as a hold. Keep the workspace quiescent during registration and observation.

The fixture models a local handoff between processes using the same account. Its marker is a stand-in for a validated reset verdict. In a scheduler, require a complete passing marker report for the current attempt and run the read with the successor's permissions. Hold on missing or uncertain evidence. The file check covers one name and one owned result. It cannot rule out copies, concurrent tampering or access through another service. Verified container disposal is a separate lifecycle requirement and does not establish removal from external stores. This example does not change the application schema or install a scheduler hook.

## LangGraph SQLite collector

The [runnable LangGraph example](../examples/langgraph/README.md) checks a
registered set of checkpoint and write rows after deleting synthetic threads.
It includes an omitted deletion, a deliberately injected partial deletion
that leaves writes, a clean retry and a peer that resumes from its checkpoint.
