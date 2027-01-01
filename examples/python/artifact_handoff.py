# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Linux fixture for one registered result in a trusted, quiescent workspace."""

import hashlib
import json
import os
import secrets
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

LIMIT = 4096


def identity(info):
    return [info.st_dev, info.st_ino]


def observe(path, store, original, digest):
    """Read through a fresh descriptor in the successor, never the producer handle."""
    if identity(path.parent.stat(follow_symlinks=False)) != store:
        return "unknown"
    try:
        info = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return "absent" if identity(path.parent.stat(follow_symlinks=False)) == store else "unknown"
    if not stat.S_ISREG(info.st_mode) or identity(info) != original or info.st_nlink != 1:
        return "unknown"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if identity(os.fstat(fd)) != original:
            return "unknown"
        data = stream.read(LIMIT + 1)
    return "readable" if hashlib.sha256(data).hexdigest() == digest else "unknown"


@contextmanager
def register(path, producer, expected):
    """Capture the store and result before reset. Keep both pinned across it."""
    path = path.absolute()
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(producer.fileno())
        store = identity(os.fstat(directory))
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or not 0 < len(expected) <= LIMIT
            or os.pread(producer.fileno(), LIMIT + 1, 0) != expected
            or identity(path.stat(follow_symlinks=False)) != identity(info)
        ):
            raise ValueError("unverified result")
        request = [str(path), store, identity(info), hashlib.sha256(expected).hexdigest()]

        def read(*, user=None, group=None, extra_groups=None):
            if directory is None:
                return "unknown"
            return successor(
                request, producer, directory, user=user, group=group, extra_groups=extra_groups
            )

        yield read
    finally:
        os.close(directory)
        directory = None


def successor(request, producer, directory, **credentials):
    """Send only metadata over stdin. No producer descriptors enter the child."""
    try:
        if (
            identity(os.fstat(directory)) != request[1]
            or identity(os.fstat(producer.fileno())) != request[2]
        ):
            return "unknown"
        result = subprocess.run(
            [sys.executable, "-I", __file__, "--read"],
            input=json.dumps(request).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            close_fds=True,
            **credentials,
        )
        if identity(Path(request[0]).parent.stat(follow_symlinks=False)) != request[1]:
            return "unknown"
        if result.returncode == 0:
            if result.stdout == b"absent\n" and os.fstat(producer.fileno()).st_nlink == 0:
                return "absent"
            if result.stdout == b"readable\n":
                return "readable"
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "unknown"


def decision(score, marker, artifact):
    allow = marker == "absent" and artifact == "absent"
    return dict(score=score, marker=marker, artifact=artifact, handoff="allow" if allow else "hold")


def example(keep_marker, keep_result, unavailable=False):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        marker = root / "marker"
        marker.touch(exist_ok=False)
        path = root / "result"
        expected = secrets.token_bytes(32)
        with path.open("x+b") as producer:
            producer.write(expected)
            producer.flush()
            with register(path, producer, expected) as read:
                if not keep_marker:
                    marker.unlink()
                if not keep_result:
                    path.unlink()
                if unavailable:
                    producer.close()
                try:
                    marker.stat(follow_symlinks=False)
                    state = "present"
                except FileNotFoundError:
                    state = "absent"
                except OSError:
                    state = "unknown"
                return decision(1, state, read())


if __name__ == "__main__":
    if sys.argv[1:] == ["--read"]:
        try:
            name, *metadata = json.load(sys.stdin)
            print(observe(Path(name), *metadata))
        except (ValueError, TypeError, OSError):
            print("unknown")
    else:
        for marker in (False, True):
            for result in (False, True):
                print(json.dumps(example(marker, result)))
        print(json.dumps(example(False, False, unavailable=True)))
