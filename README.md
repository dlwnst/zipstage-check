# zipstage-check

Check the ZIP you are about to ship. Find a missing license, an extra debug file, a stale asset with the right size, or multiple copies of the same payload. Runs locally on Python 3.11+ with the standard library.

[한국어 안내](README.ko.md) · [Benchmarks and raw data](benchmarks/README.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)

### Try it

From a checkout, run the demo to create a tiny release in a temporary directory. It checks a clean package, then shows the exact differences in a broken one.

```console
python demo.py
```

For your own build, point `verify` at the final ZIP and the folder you intended to ship.

```console
python zipstage_check.py verify release.zip dist
python zipstage_check.py verify release.zip dist --prefix my-app --json
python zipstage_check.py duplicates release.zip
```

With `--prefix my-app`, the file `dist/LICENSE` must appear as `my-app/LICENSE`. Files outside the prefix count as extras. Keep the ZIP outside the staging folder. To install the console command from a checkout, run `python -m pip install .` and replace `python zipstage_check.py` with `zipstage-check`.

### What the report means

| Command | What it checks | Exit status |
| --- | --- | --- |
| `verify` | Exact names and file contents, including hidden files. The report lists missing, extra and changed paths. | 0 on a match, 1 on differences |
| `duplicates` | Groups of non-empty files with identical bytes, with one copy per group excluded from the redundant size. | 0 by default, 1 for matches with `--fail-on-duplicates` |
| Either | Invalid input or a comparison that cannot be completed | 2, diagnostic on stderr |

Add `--json` to either command for stable, sorted paths. An example from the demo follows.

```json
{"changed": ["app.txt"], "extra": ["debug.log"], "files": 4, "missing": ["LICENSE"]}
```

Redundant bytes are **uncompressed**. Some copies are intentional, such as time zone aliases. Review paths before changing a build. Neither command writes to the archive or the staging tree.

### How duplicate detection works

The scanner filters by file size and the CRC recorded in the ZIP, then confirms candidates by comparing actual bytes. Small groups are read once. Large groups use streaming comparisons.

On five public wheels, the scanner opened 894 member streams, down from 4,023 in the original size-and-digest implementation. Median scan time for all five fell from **109.12 to 38.38 ms** on CPython 3.11.9 on Windows. All 270 groups matched a separate full read. Performance varies by archive. [See the measurements, tradeoffs and reproduction steps](benchmarks/README.md).

### Use in CI

After your build step, the composite action can verify a ZIP. It expects Python 3.11+ on PATH. It uses no repository token.

```yaml
- uses: plumspace/zipstage-check@v0.1.0
  with:
    archive: release.zip
    stage: dist
    # prefix: my-app
```

### Limits

Use these checks on your own builds. They inspect the regular files visible to Python's `zipfile` module. Paths are case-sensitive and retain their Unicode spelling. Empty directories, timestamps and permissions are ignored. The verifier rejects an empty staging directory, ambiguous paths, duplicate member names, encrypted entries and links. Reports contain file names.

Duplicate discovery assumes accurate ZIP metadata. It may skip payloads or stop reading after a mismatch. It does not certify the integrity of an archive. The tool imposes no CPU or decompression quota. Keep both inputs stable during comparison.

Maintained by [@plumspace](https://github.com/plumspace). Report reproducible cases in [Issues](https://github.com/plumspace/zipstage-check/issues).
