GO ?= go
PYTHON ?= python3
GOLANGCI ?= golangci-lint

.PHONY: build fmt vet lint test coverage coverage-overall coverage-docker build-coverage fuzz schemas python python-package python-inspect python-harbor integration clone quality tidy workflows cross-build reproducible platform-inspect platform-harbor platform-langgraph

build:
	CGO_ENABLED=0 $(GO) build -trimpath -buildvcs=false -o dist/afterstate ./cmd/afterstate

fmt:
	test -z "$$(gofmt -l audit cmd internal)"

vet:
	$(GO) vet ./...

lint:
	$(GOLANGCI) run ./...

test:
	$(GO) test -race -shuffle=on ./...

coverage:
	mkdir -p dist
	$(GO) test -coverprofile=dist/coverage.out ./audit
	$(GO) tool cover -func=dist/coverage.out | awk '/^total:/ { if (($$3 + 0) < 85) exit 1; found=1 } END { if (!found) exit 1 }'

# Keep the existing audit-only gate alongside the project-wide measurement.
coverage-overall:
	mkdir -p dist
	$(GO) test -coverpkg=./... -covermode=set -coverprofile=dist/go-coverage.out ./...
	export COVERAGE_FILE="$(CURDIR)/dist/python-coverage"; \
	export PYTHONPATH="python/src$${PYTHONPATH:+:$$PYTHONPATH}"; \
	set -e; \
	$(PYTHON) -m coverage run --branch --source=python/src/afterstate -m unittest discover -s python/tests -q; \
	$(PYTHON) -m coverage json -o dist/python-coverage.json
	$(PYTHON) tests/quality/coverage_totals.py dist/go-coverage.out dist/python-coverage.json --minimum 62

build-coverage:
	CGO_ENABLED=0 $(GO) build -cover -covermode=atomic -trimpath -buildvcs=false -o dist/afterstate-cover ./cmd/afterstate

coverage-docker: build-coverage
	set -e; \
	coverdir=$$(mktemp -d); \
	trap 'find "$$coverdir" -depth -delete' EXIT; \
	GOCOVERDIR="$$coverdir" $(PYTHON) tests/integration/docker.py --progress --binary dist/afterstate-cover > dist/docker-report.json; \
	$(GO) tool covdata textfmt -i="$$coverdir" -o=dist/docker-host-coverage.out; \
	test "$$(wc -l < dist/docker-host-coverage.out)" -gt 1; \
	$(GO) tool cover -func=dist/docker-host-coverage.out

fuzz:
	$(GO) test ./audit -run='^$$' -fuzz='^FuzzDecodeEvidence$$' -fuzztime=10s -parallel=2
	$(GO) test ./audit -run='^$$' -fuzz='^FuzzCloneEvidence$$' -fuzztime=10s -parallel=2

schemas: build
	$(PYTHON) tests/quality/formats.py --binary dist/afterstate

python: build
	ruff check examples tests python
	ruff format --check examples tests python
	$(PYTHON) tests/quality/fixture_tests.py
	$(PYTHON) tests/quality/swebench_instance_tests.py
	$(PYTHON) tests/quality/integration_tests.py
	$(PYTHON) tests/quality/dependency_audit_tests.py
	$(PYTHON) tests/quality/release_tests.py
	$(PYTHON) tests/quality/platform_tests.py
	$(PYTHON) tests/quality/inspect_workflow_tests.py
	$(PYTHON) tests/quality/harbor_workflow_tests.py
	$(PYTHON) tests/quality/application_tests.py --binary dist/afterstate
	$(PYTHON) tests/quality/artifact_handoff_tests.py
	$(PYTHON) tests/quality/openhands_workspace_tests.py
	PYTHONPATH=python/src $(PYTHON) -m unittest discover -s python/tests -p 'test_*.py' -q

python-package: build
	$(PYTHON) -m build --no-isolation --wheel --sdist --outdir dist/python
	$(PYTHON) tests/quality/python_package_tests.py --binary dist/afterstate --wheel dist/python/haawklabs_afterstate-0.2.0-py3-none-any.whl --sdist dist/python/haawklabs_afterstate-0.2.0.tar.gz --evidence examples/evidence/reset-clean.json

python-harbor:
	PYTHONPATH=python/src $(PYTHON) tests/quality/harbor_provider_tests.py
	PYTHONPATH=python/src $(PYTHON) tests/quality/harbor_preflight_tests.py
	PYTHONPATH=python/src $(PYTHON) tests/quality/harbor_wrapper_tests.py

python-inspect: build
	PYTHONPATH=python/src $(PYTHON) tests/quality/inspect_consumer_tests.py
	PYTHONPATH=python/src $(PYTHON) tests/quality/inspect_gate_tests.py

platform-inspect: build
	$(PYTHON) tests/integration/platforms/inspect_runner.py --binary dist/afterstate

platform-langgraph: build
	$(PYTHON) tests/integration/langgraph_checkpoints.py --binary dist/afterstate

platform-harbor: build
	$(PYTHON) tests/integration/platforms/harbor_runner.py --binary dist/afterstate

integration: build
	$(PYTHON) tests/integration/docker.py --binary dist/afterstate

clone: build
	docker --host unix:///var/run/docker.sock build -t afterstate-criu:4.3.1 tests/integration/criu
	$(PYTHON) tests/integration/criu/run.py --binary dist/afterstate
	$(PYTHON) tests/integration/criu/cancellation.py --binary dist/afterstate

tidy:
	$(GO) mod tidy -diff
	$(GO) mod verify

workflows:
	actionlint .github/workflows/*.yml
	zizmor --offline .github/workflows

cross-build:
	$(PYTHON) tests/quality/builds.py --go $(GO) --cross

reproducible:
	$(PYTHON) tests/quality/builds.py --go $(GO) --reproducible

quality: publication fmt vet lint test coverage tidy python python-package schemas fuzz cross-build reproducible

publication:
	$(PYTHON) tests/quality/publication.py
