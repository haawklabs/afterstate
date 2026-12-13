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

Third-party source builds are deliberately excluded. Afterstate's own source-distribution checks use pinned build tools with build isolation disabled. A lockfile alone does not establish that the installed environment matches it or that no vulnerabilities exist. CI enforcement and installed-graph auditing are tracked in [issue 179](https://github.com/haawklabs/afterstate/issues/179).

## Updating

Update the relevant direct pin in `pyproject.toml` and its existing quality or framework requirement file together. Refresh the lock with the pinned resolver:

```sh
uv lock --upgrade --default-index https://pypi.org/simple
python tests/quality/dependency_exports.py --output dist/dependencies --refresh-bootstrap
```

Review version and hash changes. Reinstall selected profiles from their hashed exports and run the applicable framework tests before merging. Do not edit generated hashes manually. When changing the resolver pin, install that version first, regenerate the bootstrap export, and verify it in a fresh environment. Only `bootstrap.txt` is committed as an export; the other profiles are generated from the lock.
