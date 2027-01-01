# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Export selected CI environments from the reviewed universal dependency lock."""

import argparse
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILES = {
    "bootstrap": ["--only-group", "bootstrap"],
    "base": ["--only-group", "installer"],
    "build": ["--only-group", "build"],
    "quality": ["--only-group", "quality"],
    "inspect": ["--group", "installer", "--extra", "inspect"],
    "harbor": ["--group", "installer", "--extra", "harbor"],
}


def export(output, refresh_bootstrap=False):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    groups = project["dependency-groups"]
    uv_pin = next(item for item in groups["bootstrap"] if isinstance(item, str))
    version = subprocess.check_output(["uv", "--version"], text=True).strip()
    if version.split()[:2] != uv_pin.split("=="):
        raise ValueError("install the resolver version pinned in the bootstrap group")
    quality = {
        item for name in ("build", "quality") for item in groups[name] if isinstance(item, str)
    }
    if quality != set((ROOT / "tests/quality/requirements.txt").read_text().splitlines()):
        raise ValueError("quality requirements and dependency groups disagree")
    if project["build-system"]["requires"] != [
        item for item in groups["build"] if isinstance(item, str) and item.startswith("hatchling==")
    ]:
        raise ValueError("build backend and locked build tools disagree")
    for name in ("inspect", "harbor"):
        requirements = {
            item.split(";", 1)[0].strip()
            for item in project["project"]["optional-dependencies"][name]
        }
        declared = (ROOT / f"tests/integration/platforms/requirements-{name}.txt").read_text()
        if set(declared.splitlines()) != requirements:
            raise ValueError("framework requirement and optional extra disagree")
    with tempfile.TemporaryDirectory() as temporary:
        generated = Path(temporary)
        for name, selection in PROFILES.items():
            subprocess.run(
                [
                    "uv",
                    "export",
                    "--locked",
                    "--offline",
                    "--no-default-groups",
                    "--no-emit-project",
                    "--no-header",
                    "--no-annotate",
                    "--output-file",
                    str(generated / f"{name}.txt"),
                    *selection,
                ],
                cwd=ROOT,
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=60,
            )
        bootstrap = ROOT / "tests/dependencies/bootstrap.txt"
        content = (generated / "bootstrap.txt").read_bytes()
        if refresh_bootstrap:
            bootstrap.write_bytes(content)
        elif bootstrap.read_bytes() != content:
            raise ValueError("bootstrap export is stale; regenerate it with --refresh-bootstrap")
        output.mkdir(parents=True, exist_ok=True)
        for path in generated.iterdir():
            (output / path.name).write_bytes(path.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--refresh-bootstrap", action="store_true")
    options = parser.parse_args()
    export(options.output, options.refresh_bootstrap)
