# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Create an empty environment, install hashed wheels, and audit its inventory."""

import argparse
import subprocess
import sys
import venv
from pathlib import Path

from dependency_audit import audit


def create(environment, requirements, report, wheel=None):
    environment = Path(environment).resolve()
    if environment.exists():
        raise ValueError("dependency environment must not already exist")
    venv.EnvBuilder(with_pip=False).create(environment)
    python = environment / "bin/python"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "--python",
            str(python),
            "install",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            str(requirements),
        ],
        check=True,
        timeout=600,
    )
    if wheel:
        subprocess.run(
            [str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)],
            check=True,
            timeout=60,
        )
    subprocess.run([str(python), "-m", "pip", "check"], check=True, timeout=60)
    audit(python, requirements, report)
    return python


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--environment", required=True, type=Path)
    parser.add_argument("--requirements", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    create(args.environment, args.requirements, args.report, args.wheel)
