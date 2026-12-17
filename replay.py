# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

"""Recount recorded false alarms on clean controls."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Generator
from contextlib import contextmanager, ExitStack
from pathlib import Path
from typing import Any, NoReturn

MANIFEST = "TREE.json"
INPUT = "observations.json"
REFERENCE = "reference.json"
WORKFLOW = ".github/workflows/reader.yml"
FILES = (
    WORKFLOW,
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    INPUT,
    REFERENCE,
    "replay.py",
    "test_replay.py",
)
COHORTS = ("generated", "retrieved")
GROUPS = frozenset(("sketch", "other_drawing", "other"))
FIELDS = ("controls", "frozen_gray", "frozen_any", "domain_gray", "domain_any")
MAX_BYTES = 32 * 1024
MAX_COUNT = 1_000_000


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def reject_constant(_: str) -> NoReturn:
    raise ValueError("invalid JSON constant")


def decode(blob: bytes) -> Any:
    return json.loads(blob, object_pairs_hook=unique, parse_constant=reject_constant)


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


@contextmanager
def directory(
    name: str, parent: int | None = None, *, require_mode: bool = False
) -> Generator[int, None, None]:
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        if require_mode and stat.S_IMODE(os.fstat(fd).st_mode) != 0o755:
            raise ValueError(f"invalid workflow directory mode: {name}")
        yield fd
    finally:
        os.close(fd)


def read_file(fd: int, name: str) -> bytes:
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(opened, "rb") as stream:
        before = os.fstat(opened)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o644
            or before.st_nlink != 1
            or not 0 < before.st_size <= MAX_BYTES
        ):
            raise ValueError(f"invalid file type, mode, link count, or size: {name}")
        blob = stream.read(MAX_BYTES + 1)
        if (
            len(blob) != before.st_size
            or os.fstat(opened).st_ctime_ns != before.st_ctime_ns
        ):
            raise ValueError(f"file changed while reading: {name}")
    return blob


def manifest_rows(blob: bytes) -> dict[str, tuple[int, str]]:
    obj = decode(blob)
    if (
        not isinstance(obj, dict)
        or set(obj) != {"schema", "files"}
        or type(obj["schema"]) is not int
        or obj["schema"] != 1
        or not isinstance(obj["files"], list)
        or len(obj["files"]) != len(FILES)
    ):
        raise ValueError("invalid manifest schema or file count")
    rows = {}
    for row in obj["files"]:
        if not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"}:
            raise ValueError("invalid manifest row")
        name, length, sha = row["path"], row["bytes"], row["sha256"]
        if (
            not isinstance(name, str)
            or name not in FILES
            or name in rows
            or type(length) is not int
            or not 0 < length <= MAX_BYTES
            or not isinstance(sha, str)
            or re.fullmatch(r"[0-9a-f]{64}", sha) is None
        ):
            raise ValueError("invalid or duplicate manifest member")
        rows[name] = (length, sha)
    if list(rows) != sorted(FILES):
        raise ValueError("manifest members are not in canonical order")
    return rows


def checked(fd: int, name: str, expected: tuple[int, str]) -> bytes:
    blob = read_file(fd, name)
    if (len(blob), digest(blob)) != expected:
        raise ValueError(f"manifest mismatch: {name}")
    return blob


def snapshot(root: Path, pin: str) -> tuple[bytes, dict[str, bytes]]:
    if ".." in root.parts:
        raise ValueError("parent traversal in reader path")
    absolute = root.absolute()
    with ExitStack() as stack:
        fd = stack.enter_context(directory(absolute.anchor))
        for part in absolute.parts[1:]:
            fd = stack.enter_context(directory(part, fd))
        manifest = read_file(fd, MANIFEST)
        if digest(manifest) != pin:
            raise ValueError("manifest does not match trusted pin")
        inventory = manifest_rows(manifest)
        flat = set(FILES) - {WORKFLOW}
        if set(os.listdir(fd)) != flat | {MANIFEST, ".github"}:
            raise ValueError("missing or undeclared top-level member")
        files = {name: checked(fd, name, inventory[name]) for name in sorted(flat)}
        with directory(".github", fd, require_mode=True) as gh:
            if set(os.listdir(gh)) != {"workflows"}:
                raise ValueError("unexpected workflow directory entry")
            with directory("workflows", gh, require_mode=True) as workflows:
                if set(os.listdir(workflows)) != {"reader.yml"}:
                    raise ValueError("unexpected workflow member")
                files[WORKFLOW] = checked(workflows, "reader.yml", inventory[WORKFLOW])
    return manifest, files


def summarize(blob: bytes) -> dict[str, dict[str, int]]:
    observations = decode(blob)
    if not isinstance(observations, dict) or set(observations) != set(COHORTS):
        raise ValueError("unexpected control cohorts")
    result = {}
    for cohort in COHORTS:
        rows = observations[cohort]
        if not isinstance(rows, dict) or not rows or set(rows) - GROUPS:
            raise ValueError("invalid domain groups")
        totals = dict.fromkeys(FIELDS, 0)
        drawing_gray = 0
        sketch_gray = 0
        for group, row in rows.items():
            if not isinstance(row, dict) or set(row) != set(FIELDS):
                raise ValueError("invalid control count fields")
            if any(type(value) is not int or not 0 <= value <= MAX_COUNT for value in row.values()):
                raise ValueError("invalid count bound")
            n = row["controls"]
            if (
                n <= 0
                or not 0 <= row["frozen_gray"] <= row["frozen_any"] <= n
                or not 0 <= row["domain_gray"] <= row["domain_any"] <= n
            ):
                raise ValueError("invalid count or denominator")
            for name in FIELDS:
                totals[name] += row[name]
            if group in ("sketch", "other_drawing"):
                drawing_gray += row["domain_gray"]
            if group == "sketch":
                sketch_gray += row["domain_gray"]
        totals.update(drawing_gray=drawing_gray, sketch_gray=sketch_gray)
        result[cohort] = totals
    return result


def run(root: Path, pin: str, action: str) -> dict[str, object]:
    _, files = snapshot(root, pin)
    result: dict[str, object] = {"files": len(files) + 1, "manifest_sha256": pin}
    if action == "replay":
        observed = summarize(files[INPUT])
        if json.dumps(observed, sort_keys=True) != json.dumps(
            decode(files[REFERENCE]), sort_keys=True
        ):
            raise ValueError("summary differs from frozen reference")
        result["clean_control_counts"] = observed
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "replay"))
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        report = run(
            Path(__file__).absolute().parent, args.manifest_sha256, args.action
        )
    except (OSError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
