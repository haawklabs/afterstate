# Python dependency inputs

The root [uv.lock](../../uv.lock) records the optional frameworks and CI tools. It does not add runtime dependencies to the base library or constrain downstream installations.

Bootstrap the pinned resolver in a private virtual environment:

```sh
python -m pip install --only-binary=:all: --require-hashes -r tests/dependencies/bootstrap.txt
python tests/quality/dependency_exports.py --output dist/dependencies
```

The exporter rejects stale project metadata, a different resolver version, inconsistent direct requirements, or a changed bootstrap export. The generated `base`, `build`, `quality`, `inspect`, and `harbor` requirements include hashes and preserve Python and platform markers. They exclude the local project. Inspect's same export serves Python 3.11 and 3.12; Harbor's supported CI configuration uses Python 3.12. Other marker branches are resolved metadata, not tested compatibility claims.

Install only the selected profile in a fresh environment:

```sh
python -m pip install --only-binary=:all: --require-hashes -r dist/dependencies/inspect.txt
```

Third-party source builds are deliberately excluded. Afterstate's own source-distribution checks use pinned build tools with build isolation disabled. A lockfile alone does not establish that the installed environment matches it or that no vulnerabilities exist. See the CI enforcement section below for the installed-graph audit.

## Updating

Update the relevant direct pin in `pyproject.toml` and its existing quality or framework requirement file together. Refresh the lock with the pinned resolver:

```sh
uv lock --upgrade --default-index https://pypi.org/simple
python tests/quality/dependency_exports.py --output dist/dependencies --refresh-bootstrap
```

Review version and hash changes. Reinstall selected profiles from their hashed exports and run the applicable framework tests before merging. Do not edit generated hashes manually. When changing the resolver pin, install that version first, regenerate the bootstrap export, and verify it in a fresh environment. Only `bootstrap.txt` is committed as an export; the other profiles are generated from the lock.

## CI enforcement

CI exports the lock with `--locked --offline`, installs third-party wheels with required hashes into empty environments, and audits their actual installed inventories through OSV. Missing results, pagination, malformed responses, and service failures stop the job. Reports retain the environment inventory, Python version, requirement and inventory hashes, query count, timestamp, and completion status. The weekly scheduled workflow repeats these checks for the supported Python versions and profiles.

The setup runner's Python bootstraps the pinned installer and resolver. Build, quality, framework, and installed-consumer checks then run in the separate audited environments. Package smoke tests create empty child environments and install only the locally built Afterstate wheel using the audited parent's installer. They do not seed another copy of pip or resolve third-party dependencies.

A clean report means OSV returned no known advisories for that inventory at that time. It does not establish absence of vulnerabilities, review package capabilities or licenses, or cover a different consumer environment. The base package remains dependency-free and optional framework pins remain separate from this CI lock.

CI also audits every PyPI package/version in the universal lock, including marker branches that are absent from the current interpreter. The same audit runs weekly and before release builds. Python versions older than 3.11.5 are excluded because their compatibility branch selected vulnerable Soup Sieve 2.10. The Inspect extra also declares `soupsieve>=4.1.4`, so downstream constraints cannot select the vulnerable selector versions while satisfying the extra. Installed-environment reports alone cannot establish that every lock branch is free of known advisories.
