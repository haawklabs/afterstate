# Roadmap

## Priorities for the next year

- Maintain the [supported Go and Python interfaces](docs/compatibility.md) and keep examples, schemas and reference documentation consistent with tested behavior.
- Maintain the supported local Docker paths for Inspect and Harbor. Prioritize regression coverage for disposal, interrupted runs, recovery and containment of failures within a parallel worker.
- Maintain strict evidence validation, fixed public report fields and the distinction between task results, audit results and admission. Keep release verification and dependency checks current.

## Outside the next year's scope

- Same-container warm reuse, distributed admission and support for arbitrary cloud providers or existing containers.
- Host cleanup, tenant isolation, remote attestation and claims about entropy or randomness in an external service.
- Expanding platform support without compatible implementations and native validation.

The [compatibility matrix](docs/compatibility.md) and [design](docs/design.md) describe the current support boundaries.
