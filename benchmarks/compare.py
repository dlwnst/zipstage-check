"""Compare three pinned revisions on public wheels and generated controls."""

from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.util
import itertools
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# Pin both the commit and the source bytes. The worker imports only this project.
VERSIONS = {
    "size": (
        "b50861a22e8ca16ac8775cc5ca8784cf5b9d8329",
        "076b98afeba3eb27b8544a5edefb175625ac7b04868d12c2b91d947ccf89b4bb",
    ),
    "metadata": (
        "0951945ec664f03393de9cded76c8e19b5f18c22",
        "0471605fe11148567a49765866c5278166131be480ef3b0205dd95090206a908",
    ),
    "bounded": (
        "4f41b5b9ff6ca43a45fdfe468e903e2baae963b9",
        "0c43d5e047173c3c14145c9d237fcae5242efda8d1493f0a6a6a1d5db21920f3",
    ),
}


def public_wheels(cache: Path, fetch: bool) -> list[Path]:
    cache.mkdir(exist_ok=True, parents=True)
    paths = []
    for info in json.loads((HERE / "wheels.json").read_text(encoding="utf-8")):
        path = cache / info["file"]
        if path.parent != cache or not info["url"].startswith("https://files.pythonhosted.org/"):
            raise ValueError("Unexpected input location")
        if not path.is_file():
            if not fetch:
                raise SystemExit(f"Missing {path.name}. Use --fetch to download the wheels.")
            with urllib.request.urlopen(info["url"], timeout=60) as response:
                raw = response.read()
            if hashlib.sha256(raw).hexdigest() != info["sha256"]:
                raise ValueError(f"Download mismatch for {path.name}")
            path.write_bytes(raw)
        if hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(f"Input mismatch for {path.name}")
        paths.append(path.resolve())
    return paths


def controls(directory: Path) -> list[Path]:
    paths = []
    for name, sizes in (
        ("unique-sizes", range(1, 1001)),
        ("small-copies", [1024] * 100),
        ("large-copies", [262144] * 8),
    ):
        path = directory / f"{name}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for i, size in enumerate(sizes):
                info = zipfile.ZipInfo(f"{i}.bin")
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, b"x" * size)
        paths.append(path)
    return paths


def oracle(path: Path) -> dict:
    # Independent full read: keep actual bytes as keys. No metadata filter.
    by_value = defaultdict(list)
    count = 0
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            if not item.is_dir():
                count += 1
                data = archive.read(item)
                if data:
                    by_value[data].append(item.filename)
    return {
        "files": count,
        "groups": sorted(sorted(names) for names in by_value.values() if len(names) > 1),
        "redundant_bytes": sum(len(k) * (len(v) - 1) for k, v in by_value.items()),
    }


def export_revisions(directory: Path) -> dict:
    revisions = {}
    for key, (commit, expected) in VERSIONS.items():
        code = subprocess.check_output(["git", "show", f"{commit}:zipstage_check.py"], cwd=ROOT)
        if hashlib.sha256(code).hexdigest() != expected:
            raise ValueError(f"Wrong source for {commit}")
        path = directory / f"{key}.py"
        path.write_bytes(code)
        revisions[key] = path
    return revisions


class CountedZip(zipfile.ZipFile):
    def __init__(self, path):
        super().__init__(path)
        self.opens = 0

    def open(self, *args, **kwargs):
        self.opens += 1
        return super().open(*args, **kwargs)


def worker(source: Path, inputs: list[Path], profile: bool) -> None:
    spec = importlib.util.spec_from_file_location("checker", source)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    results = {}
    for path in inputs:
        gc.collect()
        if profile:
            tracemalloc.start()
            with CountedZip(path) as archive:
                report = checker.duplicates(archive)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            row = {"opens": archive.opens, "peak_python_bytes": peak}
        else:
            start = time.perf_counter_ns()
            with zipfile.ZipFile(path) as archive:
                report = checker.duplicates(archive)
            elapsed = time.perf_counter_ns() - start
            row = {"elapsed_ns": elapsed}
        results[path.name] = {"report": report, **row}
        del archive, report
    print(json.dumps(results, sort_keys=True))


def compare(paths: list[Path], revisions: dict, rounds: int) -> dict:
    expected = {p.name: oracle(p) for p in paths}
    rows = {}
    for name, report in expected.items():
        rows[name] = {
            "files": report["files"],
            "groups": len(report["groups"]),
            "redundant_bytes": report["redundant_bytes"],
            "report_sha256": hashlib.sha256(
                json.dumps(report, sort_keys=True).encode()
            ).hexdigest(),
            "measurements": {key: {"ns": []} for key in revisions},
        }
    permutations = list(itertools.permutations(revisions))
    orders = []
    for i in range(-1, rounds):
        # First a separate instrumented run. Every six timed rounds use all orders.
        order = list(revisions) if i == -1 else list(permutations[i % len(permutations)])
        if i >= 0:
            orders.append(order)
        offset = i % len(paths)
        inputs = paths[offset:] + paths[:offset]
        for key in order:
            args = [
                sys.executable,
                "-I",
                "-B",
                __file__,
                "_worker",
                str(revisions[key]),
                "profile" if i < 0 else "time",
                *map(str, inputs),
            ]
            got = json.loads(subprocess.check_output(args))
            if got.keys() != expected.keys():
                raise AssertionError("Missing input in worker output")
            for name, row in got.items():
                if row.pop("report") != expected[name]:
                    raise AssertionError(f"Different report for {name}, {key}, round {i}")
                sample = rows[name]["measurements"][key]
                if i < 0:
                    sample.update(row)
                else:
                    sample["ns"].append(row["elapsed_ns"])
    for name, row in rows.items():
        measures = row["measurements"]
        for value in measures.values():
            value["median_ms"] = round(statistics.median(value["ns"]) / 1e6, 4)
        times = [value["median_ms"] for value in measures.values()]
        print(name, *times, f"{times[0] / times[-1]:.2f}x")
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "system": platform.system(),
        "os_version": platform.version(),
        "arch": platform.machine(),
        "commits": {key: value[0] for key, value in VERSIONS.items()},
        "rounds": rounds,
        "orders": orders,
        "all_reports_equal_to_oracle": True,
        "inputs": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="download missing wheels from PyPI")
    parser.add_argument("--cache", type=Path, default=ROOT / ".bench-data")
    parser.add_argument("--controls-only", action="store_true")
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--output", type=Path, default=ROOT / ".bench-data" / "results.json")
    options = parser.parse_args()
    if options.rounds < 1:
        parser.error("--rounds must be positive")
    inputs = [] if options.controls_only else public_wheels(options.cache, options.fetch)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        inputs.extend(controls(directory))
        data = compare(inputs, export_revisions(directory), options.rounds)
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["_worker"]:
        worker(Path(sys.argv[2]), list(map(Path, sys.argv[4:])), sys.argv[3] == "profile")
    else:
        main()
