# How much of a ZIP needs to be read to find duplicates?

For five public Python wheels, the final scanner opened **894 member streams** per sweep. The original opened **4,023**. All three revisions returned exactly the same groups, member names and redundant byte counts as grouping every file by its contents.

These measurements cover `zipstage-check duplicates`. The directory comparison in `verify` always compares same-length file contents directly and did not change.

## Results

Elapsed milliseconds per archive, median of 12 runs per revision on CPython 3.11.9, Windows x64, AMD Ryzen 5 7600. Each column includes ZIP opening, metadata checks, candidate selection, decompression, byte comparison, sorting and ZIP close.

| Input | Files | Groups | A · size + digest | B · ZIP metadata | C · bounded grouping | A / C |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Babel 2.17.0 | 1,103 | 25 | 17.179 | 4.694 | 4.714 | 3.64× |
| Django 5.2 | 3,668 | 22 | 49.446 | 16.584 | 15.125 | 3.27× |
| pip 25.1.1 | 440 | 1 | 2.062 | 1.671 | 1.619 | 1.27× |
| tzdata 2025.2 | 633 | 111 | 18.657 | 10.094 | 8.011 | 2.33× |
| pytz 2025.2 | 616 | 111 | 20.460 | 10.999 | 8.162 | 2.51× |
| 1,000 distinct sizes | 1,000 | 0 | 2.737 | 2.773 | 2.624 | 1.04× |
| 100 identical 1 KiB files | 100 | 1 | 4.235 | 2.760 | 1.586 | 2.67× |
| 8 identical 256 KiB files | 8 | 1 | 14.882 | 8.735 | 8.619 | 1.73× |

For each round we added the five wheel times, then took the median across rounds. Generated controls are excluded from these sums.

| Interpreter | A | B | C | A / C | C range |
| --- | ---: | ---: | ---: | ---: | ---: |
| CPython 3.11.9 | 109.12 ms | 45.66 ms | 38.38 ms | 2.84× | 36.20–43.33 ms |
| CPython 3.14.6 | 118.16 ms | 45.88 ms | 39.32 ms | 3.01× | 37.88–58.60 ms |

The wheels contained 6,460 files across five archives. We found 270 groups within those archives and 487,102 redundant uncompressed bytes. A group can be intentional. For example, time zone packages can carry several names for the same rules. This metric does not predict how many compressed bytes a release could save.

## Why fewer reads work

1. [A · size and digest](https://github.com/plumspace/zipstage-check/blob/b50861a22e8ca16ac8775cc5ca8784cf5b9d8329/zipstage_check.py) skips zero-byte entries and unique sizes, reads other files to compute SHA-256, then compares bytes within matching groups. This is the first implementation in this project.
2. [B · metadata filter](https://github.com/plumspace/zipstage-check/blob/0951945ec664f03393de9cded76c8e19b5f18c22/zipstage_check.py) uses the uncompressed length and CRC already recorded in the ZIP central directory. Equal bytes have both values in common in a valid archive. Different bytes can share both values, so every proposed match still needs a byte comparison. This step took the wheel sweep from 4,023 to 1,248 member opens.
3. [C · bounded grouping](https://github.com/plumspace/zipstage-check/blob/4f41b5b9ff6ca43a45fdfe468e903e2baae963b9/zipstage_check.py) avoids reopening the same representative for each match. Each time zone wheel had 146 such reopens. For buckets with at least three members totaling at most 128 KiB, group directly by the bytes read once per entry. Larger buckets keep streaming in 128 KiB blocks. The limit applies to input bytes per small bucket. Python objects, ZIP metadata and decompression buffers consume additional memory.

### Where this helps less

- For distinct sizes, all three versions open zero payloads. Peak traced Python allocations in the 3.11 control rose from about 651 KiB to 707 KiB with the extra tuple keys. The timing difference was small.
- C was slightly slower than B on Babel in both runs. On 3.14 the large-copy control also rose from 1.406 to 1.532 ms. Large groups take the streaming path in both versions. Small timing differences on this host can reflect run-to-run noise.
- A large bucket containing many different byte strings with identical metadata can require repeated pairwise comparisons. This tool is intended for correctly formed release artifacts. Skipped members are never fully validated.
- Interpreter startup, imports, downloads, reporting and extraction to disk are outside the measurements. A single shell invocation includes startup time. Tests used one machine, warm file caches and five wheels, including two related time zone distributions.

## Reproduce

Use a full Git clone and Python 3.11 or later. A source ZIP or shallow clone can lack the three historical commits. Run these from the repository root.

```sh
python -m unittest -v
python benchmarks/compare.py --fetch --rounds 12
```

The harness downloads the [five pinned PyPI wheels](wheels.json) into `.bench-data/` and verifies each file digest. It reads the ZIPs as data without installing or importing the packages. Subsequent runs work offline without `--fetch`. Use `--controls-only` for a fully generated workload. The default report goes to `.bench-data/results.json`.

The harness reads each implementation from its Git commit and checks the source digest. One fresh Python process per revision per round scans all eight inputs. All six possible revision orders occur twice, with a rotating input order shared by the three workers in each round. Every report is compared against a separate full-read reference that groups by raw bytes. One additional untimed process per revision collects member-open counts and peak Python allocations with `tracemalloc`. These peaks exclude native allocations.

Raw results include nanoseconds for all 576 timed reports, input-level report digests, interpreter versions, order, open counts and peak allocations. See [Windows 3.11](windows-311.json) and [Windows 3.14](windows-314.json).
