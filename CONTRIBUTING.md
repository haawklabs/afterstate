# Contributing

Use the [good first issue label](https://github.com/haawklabs/afterstate/labels/good%20first%20issue) to find small tasks. Start with a scoped issue and acceptance criteria, then open one focused pull request with the checks run on the submitted revision. Keep dependent pull requests in draft until their prerequisites merge, then restack and retest.

Start with [development and verification](docs/development.md) for the pinned tools and local commands. Follow [Effective Go](https://go.dev/doc/effective_go), format with `gofmt` and use the repository's [golangci-lint configuration](.golangci.yml). For Python, follow PEP 8 as enforced by [Ruff](pyproject.toml).

New functionality must add automated tests. Bug fixes must add a regression test. Use the [scenario coverage guide](docs/scenarios.md) for integration changes.

Review the pull request diff for correctness, security and privacy, compatibility, test coverage and documentation accuracy. Resolve review feedback before merging. The final revision needs passing required CI and approval from a reviewer with write access other than the author. New pushes require re-approval. Follow the [governance review policy](GOVERNANCE.md#review-and-releases).

Use plain, professional language and concise commit titles. Do not add optional assistant signatures or authorship boilerplate. Use synthetic examples and repository-relative paths. Keep personal data, credentials, private paths, runtime identifiers, raw operational logs and private notes out of public contributions. Keep private journals and snapshots outside the checkout. Preserve licenses, attribution and truthful test provenance. A missing observation must never become a pass.
