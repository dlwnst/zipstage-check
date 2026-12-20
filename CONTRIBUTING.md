# Contributing

A failing example usually helps more than a full archive. Please replace private file names and contents with synthetic data. List the OS, Python version, exact command and expected report in an issue. If a change affects the CLI, include its exit status and JSON output.

From a checkout with Python 3.11 or later, run the following commands.

```sh
python -m unittest -v
python demo.py
python package.py
```

For a performance change, compare sorted results with a reference on identical inputs. Include the input versions, timing boundaries and any regressions. Avoid timing thresholds in unit tests.

The maintainer reviews reports, confirms reproducible failures and decides which changes to release. Release checks include the CI matrix, a clean install, verification of the portable archive and a review of the files included in the release.
