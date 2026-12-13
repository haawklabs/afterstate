"""Audit an installed Python inventory against OSV, rejecting incomplete responses."""

import argparse
import datetime
import hashlib
import json
import platform
import re
import subprocess
import sys
import urllib.request
from pathlib import Path


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON response key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("nonstandard JSON response constant")


def inventory(python):
    code = "import importlib.metadata,json; print(json.dumps(sorted((d.metadata['Name'],d.version) for d in importlib.metadata.distributions())))"
    result = subprocess.run(
        [str(python), "-I", "-c", code], check=True, capture_output=True, text=True, timeout=60
    )
    packages = json.loads(result.stdout)
    if not packages:
        raise ValueError("empty installed inventory")
    normalized = []
    for name, version in packages:
        if not isinstance(name, str) or not name or not isinstance(version, str) or not version:
            raise ValueError("invalid installed package metadata")
        normalized.append({"name": re.sub(r"[-_.]+", "-", name).lower(), "version": version})
    if len({p["name"] for p in normalized}) != len(normalized):
        raise ValueError("duplicate installed package metadata")
    return sorted(normalized, key=lambda p: p["name"])


def validate_response(response, packages):
    if not isinstance(response, dict) or set(response) != {"results"}:
        raise ValueError("invalid OSV batch response")
    results = response["results"]
    if not isinstance(results, list) or len(results) != len(packages):
        raise ValueError("incomplete OSV batch response")
    findings = []
    for package, result in zip(packages, results, strict=True):
        if not isinstance(result, dict) or set(result) - {"vulns"}:
            raise ValueError("incomplete, paginated, or unsupported OSV result")
        vulns = result.get("vulns", [])
        if not isinstance(vulns, list):
            raise ValueError("invalid OSV vulnerability list")
        for vuln in vulns:
            if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str) or not vuln["id"]:
                raise ValueError("invalid OSV vulnerability")
            findings.append({**package, "id": vuln["id"]})
    return findings


def audit(python, requirements, output):
    packages = inventory(python)
    # Only this project's local distribution is excluded from the PyPI lookup.
    queried = [p for p in packages if p["name"] != "haawklabs-afterstate"]
    if not queried:
        raise ValueError("no third-party packages to audit")
    report = {
        "status": "incomplete",
        "checked_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "platform": platform.system(),
        "inventory": packages,
        "inventory_sha256": hashlib.sha256(
            json.dumps(packages, sort_keys=True).encode()
        ).hexdigest(),
        "requirements_sha256": hashlib.sha256(Path(requirements).read_bytes()).hexdigest(),
        "queried_count": len(queried),
        "findings": [],
    }
    report["python"] = subprocess.run(
        [str(python), "--version"], check=True, capture_output=True, text=True, timeout=30
    ).stdout.strip()
    try:
        for start in range(0, len(queried), 100):
            batch = queried[start : start + 100]
            request = urllib.request.Request(
                "https://api.osv.dev/v1/querybatch",
                data=json.dumps(
                    {
                        "queries": [
                            {
                                "package": {"ecosystem": "PyPI", "name": p["name"]},
                                "version": p["version"],
                            }
                            for p in batch
                        ]
                    }
                ).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.load(
                    response, object_pairs_hook=unique_object, parse_constant=reject_constant
                )
            report["findings"].extend(validate_response(result, batch))
        report["status"] = "vulnerable" if report["findings"] else "clean"
    finally:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    if report["status"] != "clean":
        raise ValueError("installed dependencies have known advisories; see audit report")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--requirements", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    audit(args.python, args.requirements, args.output)
