# Crash Report Categoriser

A zero-dependency Python CLI that parses mobile crash reports, filters invalid and duplicate entries, groups related reports into stable issues across weekly files, computes issue lifecycle statuses (`new`, `ongoing`, `back`, `quiet`), and ranks issues by current user impact.

## Requirements

- Python 3.10+ (standard library only, no third-party packages required)
- Operating system developed and tested on: Windows 11 (works cross-platform on Linux and macOS)

## Setup

Clone the repository and run commands from the repository root:

```bash
git clone https://github.com/ujjwalkumarcs054-star/assesment_inito.git
cd assesment_inito
python --version
```

No build step or package installation is needed.

## Running on weekly files

State persists in `.categoriser_state.json` by default (override with `--state <path>`).

Process weekly files in order:

```bash
python -m categoriser reset
python -m categoriser ingest path/to/reports-week1.txt
python -m categoriser ingest path/to/reports-week2.txt
python -m categoriser ingest path/to/reports-week3.txt
python -m categoriser ingest path/to/reports-week4.txt
```

Inspect the ranked list or filter by status:

```bash
python -m categoriser list
python -m categoriser list --status back
python -m categoriser list --limit 10 --traces
```

Inspect one issue's full details, example stack trace, and associated reports:

```bash
python -m categoriser show ISS-0005
python -m categoriser show ISS-0005 --all
```

Evaluate grouping accuracy on a labelled dataset:

```bash
python -m categoriser evaluate path/to/labelled-sample.txt
```

Run multiple files in a single interactive session:

```bash
python -m categoriser session
```

Clear state to start over (for example, before running on another app's dataset):

```bash
python -m categoriser reset
```

## Running tests

```bash
python -m unittest discover -s tests -v
```

## Sample results (weeks 1–4)

| File | Added | Duplicates | Invalid | New issues | Total issues | Status breakdown |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `reports-week1.txt` | 5,525 | 54 | 19 | 37 | 37 | `new=37` |
| `reports-week2.txt` | 6,275 | 71 | 19 | 2 | 39 | `ongoing=36, new=2, quiet=1` |
| `reports-week3.txt` | 6,272 | 52 | 19 | 1 | 40 | `ongoing=37, new=1, back=1, quiet=1` |
| `reports-week4.txt` | 6,338 | 76 | 19 | 0 | 40 | `ongoing=36, quiet=4` |

On `labelled-sample.txt` (500 reports, 37 true issues): `precision=1.0`, `recall=1.0`, `f1=1.0`, `tp=6922`, `fp=0`, `fn=0`.

## Project structure

```text
categoriser/
  __init__.py
  __main__.py
  models.py
  parser.py
  fingerprint.py
  ranking.py
  store.py
  cli.py
tests/
  test_parser.py
  test_fingerprint.py
  test_clustering_and_lifecycle.py
  test_cli.py
DESIGN.md
README.md
pyproject.toml
```

## Assumptions

- Files are ingested sequentially in chronological weekly order; each `ingest` call advances the week counter by 1.
- A valid report must contain `=== report <ID> ===`, non-empty `time` (valid ISO-8601 timestamp with timezone), `release`, `device`, `crashed` (`yes`/`no`), and a stack trace with at least one `at <symbol>(` frame.
- `user` is optional. Reports missing `user` contribute to report counts only and not to distinct user counts.
- Report IDs are globally unique across files; any valid report whose ID has already been processed is counted as a duplicate and skipped.
- Malformed or non-report blocks (such as truncated headers, invalid dates, or HTTP gateway error HTML) are counted as invalid and skipped without aborting ingestion.
- Standard JVM, Kotlin, Android, and common third-party library prefixes are filtered out when selecting app frames; no app-specific package name is hardcoded. When a trace has no app frames, the root-cause frames are used as a fallback.

## AI-tool usage

AI coding assistants were used to inspect edge cases in the sample dataset, scaffold and refactor the Python implementation and unit tests, run threshold evaluation sweeps, and draft documentation. Every design choice, threshold, and grouping result was verified directly against `labelled-sample.txt`, `reports-week1.txt`–`reports-week4.txt`, and the unit test suite.
