# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Validate schemas, public formats, examples and privacy rejection paths."""

import argparse
import hashlib
import importlib.util
import json
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[2]


def check_identifier_patterns(node):
    if isinstance(node, dict):
        pattern = node.get("pattern", "")
        if "[0-9a-f]" in pattern:
            length = 64 if "{64}" in pattern else 32
            validator = jsonschema.Draft202012Validator(node)
            if not validator.is_valid("a" * length):
                raise AssertionError("canonical identifier rejected")
            for invalid in ("a" * length + "\n", "a" * (length - 1), "\n"):
                if validator.is_valid(invalid):
                    raise AssertionError("noncanonical identifier accepted")
        for value in node.values():
            check_identifier_patterns(value)
    elif isinstance(node, list):
        for value in node:
            check_identifier_patterns(value)


def check_application_decisions(binary, sarif):
    schema = json.loads((ROOT / "schemas/afterstate-application-report-v2.schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    evidence = json.loads((ROOT / "examples/evidence/application-removed.json").read_text())
    binding = evidence["prepared"]["binding"]
    private = [binding[key] for key in ("session", "attempt", "contract", "store", "record")]
    absent = ("pass", "owned_record_absent")
    survives = ("fail", "owned_record_survives")
    denied = ("inconclusive", "access_denied")
    unavailable = ("unsupported", "probe_unsupported")
    broken = ("error", "probe_failed")
    for state, transition, cleanup, record, decision, code in (
        ("absent", "complete", "complete", absent, absent, 0),
        ("matching", "complete", "complete", survives, survives, 1),
        ("denied", "complete", "complete", denied, denied, 3),
        ("unsupported", "complete", "complete", unavailable, unavailable, 3),
        ("error", "complete", "complete", broken, broken, 2),
        ("absent", "error", "complete", absent, ("error", "execution_failed"), 2),
        ("absent", "complete", "error", absent, ("error", "cleanup_failed"), 2),
        ("matching", "complete", "unknown", survives, ("error", "cleanup_incomplete"), 2),
        ("error", "error", "unsupported", broken, ("error", "cleanup_incomplete"), 2),
    ):
        evidence["observed"]["observations"][0]["state"] = state
        evidence["transition"]["status"] = transition
        evidence["cleanup"]["status"] = cleanup
        status, reason = decision
        expected_predicate = {"status": record[0], "reason": record[1]}
        for output in ("json", "junit", "sarif"):
            result = subprocess.run(
                [str(binary), "evaluate-application", "--report-version", "2", "--format", output],
                input=json.dumps(evidence).encode(),
                capture_output=True,
                timeout=15,
                check=False,
            )
            if (
                result.returncode != code
                or result.stderr
                or any(value.encode() in result.stdout for value in private)
            ):
                raise AssertionError(
                    "application decision lost the outcome or disclosed the binding"
                )
            if output == "json":
                report = json.loads(result.stdout)
                validator.validate(report)
                if (
                    report["status"],
                    report["reason"],
                    report["predicate"],
                    report["exit_code"],
                ) != (status, reason, expected_predicate, code):
                    raise AssertionError("invalid final JSON decision")
                for invalid in (
                    {**report, "exit_code": 0 if code else 2},
                    {**report, "status": "pass", "exit_code": 0, "reason": "cleanup_failed"},
                    {**report, "status": "pass", "exit_code": 0, "reason": "probe_failed"},
                    {
                        **report,
                        "status": "pass",
                        "reason": "owned_record_absent",
                        "exit_code": 0,
                        "predicate": {"status": "fail", "reason": "owned_record_survives"},
                    },
                    {**report, "predicate": {"status": "error", "reason": "cleanup_failed"}},
                    {**report, "raw_receipts": evidence},
                ):
                    if validator.is_valid(invalid):
                        raise AssertionError("schema accepted an invalid final decision")
            elif output == "junit":
                suite = ET.fromstring(result.stdout)
                cases = suite.findall("testcase")
                if suite.tag != "testsuite" or len(cases) != 1:
                    raise AssertionError("JUnit must contain one final decision")
                diagnostics = dict(
                    line.split("=", 1) for line in cases[0].findtext("system-out").splitlines()
                )
                if diagnostics != {
                    "status": status,
                    "reason": reason,
                    "exit_code": str(code),
                    "predicate.status": record[0],
                    "predicate.reason": record[1],
                }:
                    raise AssertionError("invalid final JUnit decision")
                assert int(suite.attrib["failures"]) == (code == 1)
                assert int(suite.attrib["errors"]) == (code in (2, 3))
                assert int(suite.attrib["skipped"]) == 0
            else:
                document = json.loads(result.stdout)
                jsonschema.validate(document, sarif)
                run = document["runs"][0]
                properties = run["properties"]
                if (properties["status"], properties["reason"], properties["predicate"]) != (
                    status,
                    reason,
                    expected_predicate,
                ):
                    raise AssertionError("invalid final SARIF decision")
                assert run["invocations"][0]["exitCode"] == code
                assert len(run["results"]) == (code != 0)
                if code != 0:
                    assert run["results"][0]["message"]["text"] == reason


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve()
    schema = json.loads((ROOT / "schemas/afterstate-v1.schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    check_identifier_patterns(schema)
    validator = jsonschema.Draft202012Validator(schema)
    application_schema = json.loads(
        (ROOT / "schemas/afterstate-application-v1.schema.json").read_text()
    )
    jsonschema.Draft202012Validator.check_schema(application_schema)
    check_identifier_patterns(application_schema)
    application_validator = jsonschema.Draft202012Validator(application_schema)
    source = json.loads((ROOT / "tests/quality/schema-source.json").read_text())
    with urllib.request.urlopen(source["url"], timeout=30) as response:
        data = response.read(1048576)
    if hashlib.sha256(data).hexdigest() != source["sha256"]:
        raise AssertionError("official SARIF schema identity changed")
    sarif = json.loads(data)
    check_application_decisions(binary, sarif)
    for path in (ROOT / "profiles").glob("*.json"):
        validator.validate(json.loads(path.read_text()))
    for filename, command, document_validator in [
        ("reset-clean.json", "evaluate", validator),
        ("clone-distinct.json", "evaluate-clone", validator),
        ("application-removed.json", "evaluate-application", application_validator),
    ]:
        path = ROOT / "examples/evidence" / filename
        supplied = json.loads(path.read_text())
        document_validator.validate(supplied)
        for output in ("json", "junit", "sarif"):
            result = subprocess.run(
                [str(binary), command, "--input", str(path), "--format", output],
                capture_output=True,
                timeout=15,
                check=False,
            )
            if result.returncode:
                raise AssertionError("synthetic example failed")
            if output == "json":
                document_validator.validate(json.loads(result.stdout))
            elif output == "sarif":
                jsonschema.validate(json.loads(result.stdout), sarif)
            else:
                suite = ET.fromstring(result.stdout)
                if suite.tag != "testsuite" or int(suite.attrib["errors"]) != 0:
                    raise AssertionError("invalid JUnit example")
        supplied["version"] = "confidential-unstructured-value"
        invalid = subprocess.run(
            [str(binary), command],
            input=json.dumps(supplied).encode(),
            capture_output=True,
            timeout=15,
            check=False,
        )
        if (
            invalid.returncode != 2
            or b"confidential-unstructured-value" in invalid.stdout + invalid.stderr
        ):
            raise AssertionError("invalid input was accepted or disclosed")
    module = importlib.util.spec_from_file_location(
        "afterstate_example", ROOT / "examples/python/client.py"
    )
    client = importlib.util.module_from_spec(module)
    module.loader.exec_module(client)
    application = json.loads((ROOT / "examples/evidence/application-removed.json").read_text())
    for state, code in (("absent", 0), ("matching", 1), ("error", 2), ("denied", 3)):
        application["observed"]["observations"][0]["state"] = state
        report = client.evaluate(binary, application, application=True)
        application_validator.validate(report)
        if report["exit_code"] != code:
            raise AssertionError("application client lost the audit outcome")
    for expectation, accepted_state in (("retain", "matching"), ("remove", "absent")):
        application["contract"].update(operation="restore", expectation=expectation)
        fingerprint = hashlib.sha256(
            json.dumps(application["contract"], separators=(",", ":")).encode()
        ).hexdigest()
        for phase in ("prepared", "transition", "observed", "cleanup"):
            application[phase]["binding"]["contract"] = fingerprint
        observation = application["observed"]["observations"][0]
        for continuity, state, code, reason in (
            ("verified", accepted_state, 0, None),
            (
                "verified",
                "changed",
                1,
                "owned_marker_not_retained" if expectation == "retain" else "owned_record_survives",
            ),
            ("unknown", accepted_state, 3, "store_identity_uncertain"),
        ):
            observation.update(continuity=continuity, state=state)
            application_validator.validate(application["contract"])
            application_validator.validate(application)
            for output in ("json", "junit", "sarif"):
                result = subprocess.run(
                    [str(binary), "evaluate-application", "--format", output],
                    input=json.dumps(application).encode(),
                    capture_output=True,
                    timeout=15,
                    check=False,
                )
                if result.returncode != code or result.stderr:
                    raise AssertionError("restore evaluation lost the report or outcome")
                if reason and reason.encode() not in result.stdout:
                    raise AssertionError("restore evaluation lost the finding")
                if output == "json":
                    report = json.loads(result.stdout)
                    application_validator.validate(report)
                    if report["operation"] != "restore":
                        raise AssertionError("restore operation lost in JSON report")
                elif output == "junit":
                    suite = ET.fromstring(result.stdout)
                    if suite.tag != "testsuite":
                        raise AssertionError("invalid restore JUnit report")
                else:
                    jsonschema.validate(json.loads(result.stdout), sarif)
    evidence = json.loads((ROOT / "examples/evidence/reset-clean.json").read_text())
    if client.evaluate(binary, evidence)["exit_code"] != 0:
        raise AssertionError("Python example failed")
    evidence["observed"]["observations"][0]["state"] = "matching"
    if client.evaluate(binary, evidence)["exit_code"] != 1:
        raise AssertionError("Python client lost contract failure")
    evidence["observed"]["observations"] = []
    if client.evaluate(binary, evidence)["exit_code"] != 3:
        raise AssertionError("Python client lost incomplete coverage")
    evidence["cleanup"]["status"] = "error"
    if client.evaluate(binary, evidence)["exit_code"] != 2:
        raise AssertionError("Python client lost execution error")
    result = subprocess.run(
        [
            "sh",
            str(ROOT / "examples/shell/evaluate.sh"),
            str(binary),
            str(ROOT / "examples/evidence/reset-clean.json"),
        ],
        capture_output=True,
        timeout=15,
        check=False,
    )
    if result.returncode:
        raise AssertionError("shell example failed")
    print("Schemas, JSON, JUnit, official SARIF schema, client examples and privacy checks passed.")


if __name__ == "__main__":
    main()
