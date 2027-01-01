# Security review

This was an AI-assisted review using a GPT model. It had no independent human auditor. The review covered source at revision `790ae9d83354` against the [threat model](assurance-case.md).

## Scope and method

Reviewed the Go decoder, boundary evaluator, report writers, Docker adapter, guest filesystem and process helpers, and Python execution, transfer, ownership, journaling, recovery, admission and public observation paths. Inspected CI, CodeQL and release workflow definitions for the checks they configure. Traced untrusted data into parsing, file operations, command execution and output. Compared ownership and failure paths with the tests for invalid identities, cancelled operations, stale evidence, rejected archive members and missing observations.

Go vet and 93 focused Python tests passed locally. The sandbox blocked socket setup in the Go inventory and probe tests. A follow-up outside the sandbox passed all 101 Python tests, the Go tests with the race detector and the nine real Docker scenarios. CRIU controls, hosted scans, release execution and live repository settings were outside this review.

## Findings

| Severity | Finding | Evidence and disposition |
| --- | --- | --- |
| Medium | The Go Docker recovery path could record cleanup as complete while a create request that never returned was still in progress. | Reproduced against a real daemon and fixed in [pull request 258](https://github.com/haawklabs/afterstate/pull/258) with regression tests. A run stays unresolved until the late allocation has been seen and removed. |
| Low | Evidence provenance is a caller obligation. A correctly shaped report can establish consistency with an expected transition only when the data source is trusted. | [Boundary evaluation](../audit/boundary.go) compares transition and generation fields and applies evidence rules. It does not authenticate the producer. Retain the trusted-producer requirement for integrations. |
| Low | Public projections and operational outputs need different handling. The publication check screens tracked text for specific patterns and cannot validate private output exported by an operator. | Compare [report validation](../audit/report_validation.go) and [live metrics](../python/src/afterstate/live.py) with the [publication check](../tests/quality/publication.py). Review the export path when adopting the tool. |
| Informational | The Python process transport covers a trusted direct child. It does not provide process-tree isolation for arbitrary executables. | The [transport](../python/src/afterstate/_process.py) kills and reaps the child on failure or cancellation. Its [tests](../python/tests/test_process.py) cover that contract. Keep the trusted executable requirement. |

## Open items

- Confirm installed wrapper controls and the separate CRIU fixture with the jobs in [CI](../.github/workflows/ci.yml).
- Confirm repository and tag protection settings and review current hosted scanner results before relying on those controls.
- Obtain independent human review. Use the [private reporting channel](../SECURITY.md) for suspected vulnerabilities.
