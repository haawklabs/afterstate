# Dependency risk review

Reviewed on 2026-12-13 for the versions below. Socket's overall score includes capability, heuristic, license, maintenance, and vulnerability signals. A successful scan or a clean CVE result does not establish that every package path is safe. Existing ignored policy actions are not evidence of a completed review.

The base Python wheel has no required third-party packages and vendors neither the Go executable nor the optional frameworks. Installing an extra creates a separate dependency graph. The following review covers selected Socket findings, installed Python 3.12 wheels, and the wrapper's source paths. It is not a whole-program reachability proof or a complete license audit.

| Dependency | Scope of the finding | Treatment and limits |
| --- | --- | --- |
| certifi 2026.11.20 | CA-bundle access and MPL-2.0 classification; direct Harbor dependency and an HTTP dependency of Inspect | Keep TLS verification and upstream notices. The MPL classification is real; it is not a CVE. |
| debugpy 1.8.22 | Inspect dependency with process attachment, code execution, native helpers, and vendored EPL notices | The inspected Inspect CLI activates its listener through an explicit debug option. Afterstate's programmatic wrapper does not enable that option. Attachment helpers remain installed, so this is not a claim that they cannot be invoked by trusted task code. Preserve `ThirdPartyNotices.txt`. |
| numpy 2.5.5 | Inspect dependency with native code, source-build utilities, and composite license notices | Flagged MathJax documentation, vendored Meson helpers, and benchmark files were absent at their corresponding installed-wheel paths. F2PY remains installed; no direct Afterstate invocation was found. Do not run source-build or F2PY inputs from untrusted sources. Python 3.11 can resolve a different compatible NumPy release and needs its own artifact review. |
| inspect-ai 0.3.298 | Notebook execution and host process/network access | The wrapper accepts an existing `Task` with `MemoryDataset`, not a notebook filename. Framework task construction, imports, tools, and hooks remain trusted host code. Source differences from 0.3.297 were checked on 2026-12-26: the Docker sandbox is unchanged, and the wrapper rejects the new Sentinel endpoint option. |
| harbor 0.30.0 | Agent installers, process/network access, and script metrics | The tested offline path uses the oracle agent and `Trial`. Other selected agents and imports can execute host code. Container network settings do not isolate host Python hooks. Source differences from 0.28.0 were checked on 2026-12-26: the environment base, verifier and task models are unchanged. This version adds the `atif` package for trajectory files; the wrapper rejects requests to select or convert trajectory formats. |
| anyio 4.16.0 | Private process-worker transport and callable execution | These are intended cooperating-process capabilities. No direct wrapper use of its pickle-based worker API was found; indirect calls in the full framework graph were not excluded. |
| golang.org/x/sys v0.51.0 | Linux syscalls and a Windows test executable | Linux probes and ownership handling deliberately use `unix`. The flagged Windows executable is test data, not a linked payload. Go binary redistributions must retain the BSD notices. |

## Redistribution

Go releases carry [third-party notices](../THIRD_PARTY_NOTICES.txt) alongside Afterstate's Apache license. The build records exact versions. Release and reproducibility builds disable persisted Go settings and inherited experiment and flag overrides so optional toolchain backends are not silently added.

For a complete Python environment, offline wheelhouse, frozen application, or container image, retain each exact distribution's licenses and source references. Debugpy's MIT metadata alone does not describe its vendored PyDev.Debugger EPL notice. NumPy's project BSD license alone does not describe all wheel components: the inspected wheel also carries OpenBLAS/LAPACK notices and a GCC runtime exception for bundled libgfortran. Do not delete these notices or relabel the dependencies merely to improve a scanner score.

The release builder's notice checks apply to future builds. Previously published development assets are not retroactively rebuilt or re-attested by a source change; consult the release's accompanying materials when redistributing them.

## Re-review triggers

Re-review when a dependency version, wheel/platform, source-build path, debugger setting, selected agent, host hook, or distribution format changes. Review hashes for identity and advisories for known vulnerabilities separately from runtime trust and license obligations. A new lock or clean advisory scan does not resolve heuristic findings automatically.

References: [Socket scores](https://docs.socket.dev/docs/package-scores), [Go license](https://go.dev/LICENSE), [pinned x/sys license](https://github.com/golang/sys/blob/v0.51.0/LICENSE), [Certifi](https://github.com/certifi/python-certifi), [Debugpy notices](https://github.com/microsoft/debugpy/blob/v1.8.22/ThirdPartyNotices.txt), and [NumPy licensing](https://numpy.org/doc/stable/license.html). The actual installed artifact's notices take precedence over a generic project summary.
