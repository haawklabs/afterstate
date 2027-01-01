# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Offline release-gate fixtures, independent of a GitHub token."""

import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import builds
import release
from release import protected_tag, trusted_run


class ReleaseTests(unittest.TestCase):
    def test_build_ignores_persisted_go_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "goenv"
            config.write_text("GOFLAGS=-tags=review_probe\nGOEXPERIMENT=boringcrypto\n")
            run = subprocess.run
            with patch.dict(os.environ, {"GOENV": str(config)}):
                with patch.object(builds.subprocess, "run") as mocked:
                    builds.build(
                        "go", Path(directory), Path(directory) / "binary", ("linux", "amd64")
                    )
                    environment = mocked.call_args.kwargs["env"]
                result = run(
                    ["go", "env", "GOFLAGS", "GOEXPERIMENT"],
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=30,
                )
            self.assertEqual(result.stdout.strip(), "")

    def test_notices_match_actual_dependency_licenses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            goroot = root / "go"
            module = root / "module"
            licenses = [
                goroot / "LICENSE",
                goroot / "src/vendor/golang.org/x/net/LICENSE",
                module / "LICENSE",
            ]
            for path in licenses:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("Reviewed license text\n")
            notice = root / "THIRD_PARTY_NOTICES.txt"
            notice.write_text("Components\nReviewed license text\n")

            def command(*args):
                if args == ("go", "env", "GOROOT"):
                    return str(goroot)
                self.assertEqual(args, ("go", "list", "-m", "-json", "golang.org/x/sys"))
                return json.dumps({"Dir": str(module)})

            with patch.object(release, "ROOT", root), patch.object(release, "command", command):
                self.assertEqual(release.third_party_notices(), notice.read_text())
                for path in licenses:
                    path.write_text("New required notice\n")
                    with self.assertRaises(ValueError):
                        release.third_party_notices()
                    path.write_text("Reviewed license text\n")
                notice.write_text("Components only\n")
                with self.assertRaises(ValueError):
                    release.third_party_notices()

    def test_tag_ruleset_enforcement(self):
        valid = {
            "target": "tag",
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
            "rules": [{"type": "update"}, {"type": "deletion"}],
        }
        self.assertTrue(protected_tag("v0.2.0", [valid]))
        self.assertFalse(protected_tag("v0.2.0", []))
        for mutation in (
            "disabled",
            "evaluate",
            "wrong-target",
            "excluded",
            "wrong-ref",
            "missing-rule",
        ):
            invalid = copy.deepcopy(valid)
            if mutation in ("disabled", "evaluate"):
                invalid["enforcement"] = mutation
            elif mutation == "wrong-target":
                invalid["target"] = "branch"
            elif mutation == "excluded":
                invalid["conditions"]["ref_name"]["exclude"] = ["refs/tags/v0.*"]
            elif mutation == "wrong-ref":
                invalid["conditions"]["ref_name"]["include"] = ["refs/tags/stable*"]
            else:
                invalid["rules"].pop()
            self.assertFalse(protected_tag("v0.2.0", [invalid]))

    def test_ci_source_identity(self):
        valid = {
            "head_sha": "a" * 40,
            "head_branch": "main",
            "event": "push",
            "conclusion": "success",
            "head_repository": {"full_name": "haawklabs/afterstate"},
        }
        self.assertTrue(trusted_run(valid, "a" * 40, "haawklabs/afterstate"))
        for field, value in (
            ("head_sha", "b" * 40),
            ("event", "pull_request"),
            ("head_branch", "feature"),
            ("conclusion", "skipped"),
            ("head_repository", {"full_name": "someone/fork"}),
        ):
            invalid = dict(valid)
            invalid[field] = value
            self.assertFalse(trusted_run(invalid, "a" * 40, "haawklabs/afterstate"))

    def test_complete_release_gate(self):
        repository = "haawklabs/afterstate"
        revision = "a" * 40
        environment = {
            "GITHUB_REPOSITORY": repository,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_SHA": revision,
        }
        branch_path = f"repos/{repository}/branches/main"
        rules_path = f"repos/{repository}/rulesets?includes_parents=true&per_page=100"
        detail_path = f"repos/{repository}/rulesets/1"
        runs_path = (
            f"repos/{repository}/actions/workflows/ci.yml/runs"
            f"?head_sha={revision}&branch=main&event=push&status=success"
        )
        jobs_path = f"repos/{repository}/actions/runs/1/jobs?per_page=100"
        responses = {
            branch_path: {"protected": True, "commit": {"sha": revision}},
            rules_path: [{"id": 1}],
            detail_path: {
                "target": "tag",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
                "rules": [{"type": "update"}, {"type": "deletion"}],
            },
            runs_path: {
                "workflow_runs": [
                    {
                        "id": 1,
                        "head_sha": revision,
                        "head_branch": "main",
                        "event": "push",
                        "conclusion": "success",
                        "head_repository": {"full_name": repository},
                    }
                ]
            },
            jobs_path: {
                "jobs": [
                    {"name": name, "status": "completed", "conclusion": "success"}
                    for name in sorted(release.REQUIRED)
                ]
            },
        }

        def check(data, env, tag_revision=revision):
            def command(*args):
                self.assertEqual(args, ("git", "rev-parse", "refs/tags/v0.2.0^{commit}"))
                return tag_revision

            with (
                patch.dict(release.os.environ, env, clear=True),
                patch.object(release, "api", side_effect=lambda path: copy.deepcopy(data[path])),
                patch.object(release, "command", side_effect=command),
            ):
                release.verify("v0.2.0", revision)

        check(responses, environment)
        # Keep the aggregate green while independently withholding consumer evidence.
        for name in (
            "Python consumer (3.11)",
            "Python consumer (3.12)",
            "Inspect consumer (3.11)",
            "Inspect consumer (3.12)",
            "Harbor consumer (3.12)",
            "Admission crash (inspect, 3.12)",
            "Admission crash (harbor, 3.12)",
        ):
            for outcome in ("missing", "failure", "skipped", "cancelled", "in_progress"):
                with self.subTest(job=name, outcome=outcome):
                    data = copy.deepcopy(responses)
                    jobs = data[jobs_path]["jobs"]
                    if outcome == "missing":
                        data[jobs_path]["jobs"] = [job for job in jobs if job["name"] != name]
                    else:
                        for job in jobs:
                            if job["name"] == name:
                                if outcome == "in_progress":
                                    job["status"] = outcome
                                else:
                                    job["conclusion"] = outcome
                    with self.assertRaises(RuntimeError):
                        check(data, environment)
        for case in (
            "main-advanced",
            "unprotected-main",
            "tag-mismatch",
            "unprotected-tag",
            "missing-run",
            "foreign-run",
            "missing-job",
            "skipped-job",
            "wrong-environment",
        ):
            with self.subTest(case=case):
                data, env = copy.deepcopy(responses), dict(environment)
                tag_revision = revision
                if case == "main-advanced":
                    data[branch_path]["commit"]["sha"] = "b" * 40
                elif case == "unprotected-main":
                    data[branch_path]["protected"] = False
                elif case == "tag-mismatch":
                    tag_revision = "b" * 40
                elif case == "unprotected-tag":
                    data[rules_path] = []
                elif case == "missing-run":
                    data[runs_path]["workflow_runs"] = []
                elif case == "foreign-run":
                    data[runs_path]["workflow_runs"][0]["event"] = "pull_request"
                elif case == "missing-job":
                    data[jobs_path]["jobs"].pop()
                elif case == "skipped-job":
                    data[jobs_path]["jobs"][0]["conclusion"] = "skipped"
                else:
                    env["GITHUB_REF"] = "refs/heads/feature"
                with self.assertRaises(RuntimeError):
                    check(data, env, tag_revision)


if __name__ == "__main__":
    unittest.main()
