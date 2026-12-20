"""Check release ZIPs against a staging tree or find repeated file contents."""

from __future__ import annotations

import argparse
import json
import lzma
import stat
import sys
import zipfile
import zlib
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

__version__ = "0.1.0"
BLOCK = 128 * 1024


class InputError(ValueError):
    """The requested comparison cannot be completed."""


def validate_path(name: str) -> None:
    if (
        "\\" in name
        or "\x00" in name
        or ":" in name
        or any(part in ("", ".", "..") for part in name.split("/"))
    ):
        raise InputError(f"Invalid relative path {name!r}")


def members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """List unambiguous regular files, keeping the original ZipInfo references."""
    files = []
    paths = set()
    dirs = set()
    for item in archive.infolist():
        name = item.orig_filename.removesuffix("/")
        validate_path(name)
        if name in paths:
            raise InputError(f"Repeated member name {name!r}")
        paths.add(name)
        kind = stat.S_IFMT(item.external_attr >> 16) if item.create_system == 3 else 0
        if kind and kind != (stat.S_IFDIR if item.is_dir() else stat.S_IFREG):
            raise InputError(f"Unsupported member type {name!r}")
        if item.flag_bits & 1:
            raise InputError(f"Encrypted entry {name!r}")
        if item.is_dir():
            if item.file_size:
                raise InputError(f"Directory contains data {name!r}")
            dirs.add(name)
            continue
        files.append(item)
    for name in paths:
        parent = name.rpartition("/")[0]
        while parent and parent not in dirs:
            dirs.add(parent)
            parent = parent.rpartition("/")[0]
    for item in files:
        if item.filename in dirs:
            raise InputError(f"Both file and directory {item.filename!r}")
    return files


def staging_files(root: Path) -> dict[str, Path]:
    pending = [root]
    result = {}
    while pending:
        path = pending.pop()
        info = path.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise InputError(f"Linked staging path {str(path)!r}")
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())
        elif path != root and stat.S_ISREG(info.st_mode):
            name = path.relative_to(root).as_posix()
            validate_path(name)
            result[name] = path
        else:
            raise InputError(f"Expected a staging tree of regular files at {str(path)!r}")
    return result


def equal_streams(left: BinaryIO, right: BinaryIO) -> bool:
    while True:
        block = left.read(BLOCK)
        if block != right.read(BLOCK):
            return False
        if not block:
            return True


def verify(archive: zipfile.ZipFile, stage: Path, prefix: str = "") -> dict:
    """Require exactly the staged file paths, including hidden files, and bytes."""
    if prefix:
        prefix = prefix.removesuffix("/")
        validate_path(prefix)
        prefix += "/"
    expected = {prefix + k: v for k, v in staging_files(stage).items()}
    actual = {item.filename: item for item in members(archive)}
    if not expected:
        raise InputError("The staging directory contains no files")
    changed = []
    for name in sorted(expected.keys() & actual.keys()):
        source, item = expected[name], actual[name]
        if source.stat().st_size != item.file_size:
            changed.append(name)
            continue
        with source.open("rb") as left, archive.open(item) as right:
            if not equal_streams(left, right):
                changed.append(name)
    return {
        "files": len(actual),
        "missing": sorted(expected.keys() - actual.keys()),
        "extra": sorted(actual.keys() - expected.keys()),
        "changed": changed,
    }


def candidates(files: list[zipfile.ZipInfo]) -> Iterable[list[zipfile.ZipInfo]]:
    """Group by existing metadata. A matching key still needs a byte comparison."""
    buckets = defaultdict(list)
    for item in files:
        if item.file_size:
            buckets[item.file_size, item.CRC].append(item)
    yield from (group for group in buckets.values() if len(group) > 1)


def partition(archive: zipfile.ZipFile, items: list[zipfile.ZipInfo]) -> list[list]:
    """Read small groups once. Stream larger comparisons in bounded chunks."""
    # A group of two needs no rereads. For larger groups, limit the total
    # uncompressed bytes held as dictionary keys, even when all values differ.
    if len(items) > 2 and sum(item.file_size for item in items) <= BLOCK:
        by_contents = defaultdict(list)
        for item in items:
            by_contents[archive.read(item)].append(item)
        return list(by_contents.values())

    groups = []
    for item in items:
        for group in groups:
            with archive.open(group[0]) as left, archive.open(item) as right:
                match = equal_streams(left, right)
            if match:
                group.append(item)
                break
        else:
            groups.append([item])
    return groups


def duplicates(archive: zipfile.ZipFile) -> dict:
    files = members(archive)
    groups = []
    excess = 0
    for bucket in candidates(files):
        for group in partition(archive, bucket):
            if len(group) > 1:
                groups.append(sorted(item.filename for item in group))
                excess += (len(group) - 1) * group[0].file_size
    return {"files": len(files), "groups": sorted(groups), "redundant_bytes": excess}


def render(data: dict) -> None:
    print(f"{data['files']} files")
    if "groups" in data:
        print(f"{len(data['groups'])} duplicate groups, {data['redundant_bytes']} redundant bytes")
        for group in data["groups"]:
            print("  " + " = ".join(repr(name) for name in group))
    else:
        for status in ("missing", "extra", "changed"):
            for name in data[status]:
                print(f"  {status} {name!r}")
        if not any(data[key] for key in ("missing", "extra", "changed")):
            print("All staged files match.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zipstage-check", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("verify", help="compare a ZIP with a staging folder")
    copies = commands.add_parser("duplicates", help="list identical non-empty files")
    for command in (check, copies):
        command.add_argument("archive", type=Path)
        command.add_argument("--json", action="store_true", help="write a JSON report")
    check.add_argument("stage", type=Path)
    check.add_argument("--prefix", default="", help="required wrapper folder in the ZIP")
    copies.add_argument("--fail-on-duplicates", action="store_true", help="exit 1 if found")
    args = parser.parse_args(argv)
    try:
        with zipfile.ZipFile(args.archive) as archive:
            if args.command == "verify":
                data = verify(archive, args.stage, args.prefix)
                fail = any(data[key] for key in ("missing", "extra", "changed"))
            else:
                data = duplicates(archive)
                fail = args.fail_on_duplicates and bool(data["groups"])
    except (
        OSError,
        ValueError,
        RuntimeError,
        zipfile.BadZipFile,
        EOFError,
        zlib.error,
        lzma.LZMAError,
    ) as exc:
        print(f"zipstage-check failed {str(exc)!a}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(data, sort_keys=True))
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="backslashreplace")
        render(data)
    return int(fail)


if __name__ == "__main__":
    sys.exit(main())
