#!/bin/sh
# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0
#
# Measure pooled statement coverage of unit tests, the Docker suite and the installed
# Inspect and Harbor acceptance suites. Needs Docker, CONSUMER (a directory outside the
# checkout holding the wheel, binary and acceptance scripts), PYTHON with coverage, and
# disposable INSPECT_PYTHON, HARBOR_PYTHON and RECOVERY_PYTHON environments.
set -eu
: "${CONSUMER:?}" "${PYTHON:?}" "${INSPECT_PYTHON:?}" "${HARBOR_PYTHON:?}" "${RECOVERY_PYTHON:?}"
root=$(pwd)
work=$(mktemp -d)
chmod 700 "$work"
mkdir "$work/data"

make coverage-overall coverage-docker PYTHON="$PYTHON"

cat > "$work/coveragerc" <<RC
[run]
branch = true
parallel = true
sigterm = true
source_pkgs = afterstate
data_file = $work/data/.coverage
[paths]
source =
    $root/python/src/afterstate
    */site-packages/afterstate
RC
for python in "$INSPECT_PYTHON" "$HARBOR_PYTHON" "$RECOVERY_PYTHON"; do
	site=$("$python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
	"$python" -c 'import coverage' 2>/dev/null ||
		"$PYTHON" -m pip --python "$python" install --only-binary=:all: --require-hashes -r tests/quality/requirements-coverage.txt
	echo "import os, coverage; os.environ.setdefault('COVERAGE_PROCESS_START', '$work/coveragerc'); coverage.process_startup()" > "$site/zz_coverage.pth"
done

cd "$CONSUMER"
chmod 700 afterstate
wheel=$PWD/haawklabs_afterstate-0.2.0-py3-none-any.whl
run() {
	name=$1
	shift
	echo "Running $name"
	# Framework output can contain task data, so only the suite name is reported.
	timeout 1500 "$@" > "$work/$name.log" 2>&1 || { echo "$name failed" >&2; exit 1; }
}
run inspect "$INSPECT_PYTHON" -I inspect_acceptance.py --binary "$PWD/afterstate" --docker "$(command -v docker)" \
	--docker-fixture "$PWD/docker_fault.py" --base-python "$RECOVERY_PYTHON" --work-dir "$work/inspect" \
	--output "$work/inspect.json" --forbid-root "$root"
run admission "$INSPECT_PYTHON" -I admission_acceptance.py --binary "$PWD/afterstate" --wheel "$wheel" \
	--work-dir "$work/admission" --output "$work/admission.json" --forbid-root "$root"
run observer "$INSPECT_PYTHON" -I disposal_observer_acceptance.py --work-dir "$work/observer" --output "$work/observer.json"
for fault in clean unknown crash; do
	run "parallel-inspect-$fault" "$INSPECT_PYTHON" -I parallel_acceptance.py inspect "$work/parallel-inspect-$fault" --fault "$fault"
	run "parallel-harbor-$fault" "$HARBOR_PYTHON" -I parallel_acceptance.py harbor "$work/parallel-harbor-$fault" --fault "$fault"
done
run inspect-crash "$INSPECT_PYTHON" -I inspect_crash_acceptance.py --binary "$PWD/afterstate" --wheel "$wheel" \
	--recovery-python "$RECOVERY_PYTHON" --work-dir "$work/inspect-crash" --output "$work/inspect-crash.json" --forbid-root "$root"
run harbor-crash "$HARBOR_PYTHON" -I harbor_crash_acceptance.py --binary "$PWD/afterstate" --wheel "$wheel" \
	--recovery-python "$RECOVERY_PYTHON" --work-dir "$work/harbor-crash" --output "$work/harbor-crash.json" --forbid-root "$root"
run harbor-admission "$HARBOR_PYTHON" -I harbor_admission_acceptance.py --wheel "$wheel" \
	--work-dir "$work/harbor-admission" --output "$work/harbor-admission.json" --forbid-root "$root"
run harbor-write "$HARBOR_PYTHON" -I harbor_write_acceptance.py --wheel "$wheel" \
	--work-dir "$work/harbor-write" --output "$work/harbor-write.json" --forbid-root "$root"
run recovery-measurement "$RECOVERY_PYTHON" -I recovery_measurement_acceptance.py --wheel "$wheel" \
	--work-dir "$work/recovery-measurement" --output "$work/recovery-measurement.json" --forbid-root "$root"
run harbor-example "$HARBOR_PYTHON" -I harbor-example/local_trials.py --work-dir "$work/harbor-example"

cd "$root"
cp dist/python-coverage "$work/data/.coverage.unit"
"$PYTHON" -m coverage combine --rcfile="$work/coveragerc" "$work/data"
"$PYTHON" -m coverage json --rcfile="$work/coveragerc" -o dist/python-coverage-integration.json
"$PYTHON" tests/quality/coverage_totals.py dist/go-coverage.out dist/python-coverage-integration.json \
	--go-extra dist/docker-host-coverage.out --minimum 80
