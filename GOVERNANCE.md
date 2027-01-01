# Governance

The haawklabs organization owns the repository. Both [maintainers](MAINTAINERS.md) have repository admin access so either can handle repository administration if the other is unavailable. The lead maintainer coordinates releases and security response. Both maintainers triage issues, review changes and maintain all areas of the project.

## Decisions

Proposals start with a scoped issue and acceptance criteria. Discuss changes to contracts, schemas or the threat model before implementation. Maintainers seek consensus. If they cannot agree, the lead maintainer decides and records the rationale in the issue or pull request. Security decisions follow the private reporting process.

## Review and releases

Submit every change to `main` through a pull request, including automated changes. Squash merge only after required CI passes on the final revision and a reviewer with write access other than the author approves it. New pushes require re-approval. Follow [RELEASING.md](RELEASING.md) for releases.

## Security response

The lead maintainer coordinates private triage, fixes and disclosure under [SECURITY.md](SECURITY.md). The other maintainer can handle reports when the lead is unavailable. Keep vulnerability details private until coordinated disclosure.

## Maintainer changes and continuity

Maintainers can nominate contributors with a sustained record of reviewed contributions. They can propose removal when a maintainer steps down, becomes inactive or can no longer fulfill the role. Record the decision through a reviewed pull request updating [MAINTAINERS.md](MAINTAINERS.md) and [CODEOWNERS](.github/CODEOWNERS), and update repository access to match.

If the lead steps down, the remaining maintainer coordinates with haawklabs to appoint a successor. If maintenance stops, document the status in a pinned issue and the README, and arrange a successor or archive the repository.
