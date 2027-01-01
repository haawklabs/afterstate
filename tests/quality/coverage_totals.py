# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Check pooled statement counts from Go and Coverage.py reports."""

import argparse
import json
from pathlib import Path


def go_counts(profile, extra=()):
    mode, *blocks = profile.read_text().splitlines()
    if mode != "mode: set":
        raise ValueError("expected a Go set coverage profile")
    # A block can appear once per test binary with cross-package instrumentation.
    counts = {}
    hits = set()
    for block in blocks:
        location, statements, hit = block.rsplit(" ", 2)
        count = int(statements)
        if counts.setdefault(location, count) != count:
            raise ValueError("inconsistent Go statement count")
        if int(hit):
            hits.add(location)
    # Extra profiles only mark blocks of the main profile as covered.
    for other in extra:
        for block in other.read_text().splitlines()[1:]:
            location, _, hit = block.rsplit(" ", 2)
            if location in counts and int(hit):
                hits.add(location)
    return sum(counts[location] for location in hits), sum(counts.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("go_profile", type=Path)
    parser.add_argument("python_report", type=Path)
    parser.add_argument("--go-extra", type=Path, action="append", default=[])
    parser.add_argument("--minimum", type=int, required=True)
    args = parser.parse_args()

    go_covered, go_total = go_counts(args.go_profile, args.go_extra)
    python = json.loads(args.python_report.read_text())["totals"]
    py_covered = python["covered_lines"]
    py_total = python["num_statements"]
    for label, covered, total in (
        ("Go statements", go_covered, go_total),
        ("Python statements", py_covered, py_total),
        ("Python branches", python["covered_branches"], python["num_branches"]),
        ("Overall statements", go_covered + py_covered, go_total + py_total),
    ):
        if total <= 0:
            raise SystemExit(f"Missing coverage counts for {label}")
        print(f"{label}: {covered}/{total} ({100 * covered / total:.2f}%)")
    if 100 * (go_covered + py_covered) < args.minimum * (go_total + py_total):
        raise SystemExit(f"Overall statement coverage is below {args.minimum}%")


if __name__ == "__main__":
    main()
