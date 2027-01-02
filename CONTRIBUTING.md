# Contributing to IterableData

Thank you for contributing. This project supports both human developers and AI coding agents.

## Getting started

```bash
git clone https://github.com/datenoio/iterabledata.git
cd iterabledata
pip install -e ".[dev]"
pre-commit install
pytest --verbose
```

See **[AGENTS.md](AGENTS.md)** for full setup, code style, testing, and project structure. Pre-commit hooks mirror CI lint/format checks (ruff) and run optional quality scans locally.

## Spec-driven changes

Behavior changes and new capabilities require an OpenSpec proposal before implementation:

1. Read **[openspec/AGENTS.md](openspec/AGENTS.md)** for the workflow.
2. List active changes: `openspec list`
3. Scaffold under `openspec/changes/<change-id>/` with `proposal.md`, `tasks.md`, and spec deltas.
4. Validate: `openspec validate <change-id> --strict`
5. Implement only after proposal approval; mark tasks complete in `tasks.md`.

## Cursor skills

AI assistants in Cursor can use project skills in **`.cursor/skills/`**:

- `iterabledata-development` — core conventions
- `format-implementation` — adding formats
- `testing-patterns` — test conventions
- `openspec-workflows` — proposals and specs
- `database-engine-implementation` — DB engines

## Pull requests

- All tests pass: `pytest --verbose`
- Lint and format: `ruff check iterable tests && ruff format --check iterable tests`
- Include tests for new behavior
- Update docs when changing public APIs
- Add user-visible changes as a fragment in [`changelog.d/`](changelog.d/README.md), not in `CHANGELOG.md`
- Describe changes clearly in the PR

## Continuous integration

`.github/workflows/ci.yml` has two sizes:

| Set | Runs on | Jobs |
| --- | --- | --- |
| Fast | pull requests, pushes to `main` | `quality`, `test` (Linux 3.10 and 3.13, Windows 3.12), `install-variants`, `performance-gate` |
| Full | every night, `gh workflow run ci.yml --ref <branch>` | the fast set, `test` on Linux, macOS and Windows with Python 3.10 to 3.13, `benchmarks` |

- The organization can run 20 jobs at a time, 5 of them on macOS. With 29 jobs for each pull request, ten
  parallel pull requests waited 20 to 50 minutes for runners while no job took longer than 4 minutes. Add a
  check as a step of an existing job, or to the full set, rather than as a new job.
- A new push to a pull request cancels its previous run.
- `docs.yml` builds the documentation site only for pull requests that change `docs/`. `security.yml` makes
  weekly reports; the blocking Bandit and pip-audit checks are in the `quality` job.
- The nightly run can find a failure that the pull request did not show. Run the full set before you merge a
  change that depends on the operating system or the Python version, and before a release.

## LLM / agent consumers

- **[llms.txt](llms.txt)** — short machine-readable index of entry points
- **[llms-full.txt](llms-full.txt)** — copy-paste recipes for coding models
- **[skills/iterabledata/SKILL.md](skills/iterabledata/SKILL.md)** — portable usage skill for other repositories
- **[docs/integrations/](docs/integrations/)** — AI framework integration guides
- **API docs:** https://datenoio.github.io/iterabledata/
- **License:** code is MIT; documentation and data are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Quality and release checks

Committed files under `tests/fixtures/` are read-only inputs. Write tests to
`tmp_path`; the test harness also runs legacy round trips in a disposable copy
and CI fails if tracked fixtures change. For a minimal environment run
`pytest -n auto --no-cov`. `python dev/scripts/optional_families.py` tests the
optional format families, each in an environment with only its own extras.

Before a release, validate the exact artifacts with `python -m build`,
`python -m twine check dist/*`, `check-wheel-contents`, and
`python dev/scripts/verify_dist.py dist/*`. OpenSpec changes must be validated
strictly and their task checklists must reflect only completed work.

## Coverage floors (staged)

Coverage floors rise in reviewed stages; only Stage 1 is enforced today.

- **Stage 1 — global floor 50 (enforced).** `fail_under = 50` in
  `pyproject.toml` `[tool.coverage.report]` is enforced by pytest-cov on the
  Linux, Python 3.13 test job. The family runs pass `--cov-fail-under=0` because
  missing extras make their totals unrepresentative.
- **Stage 2 — per-family targets (advisory, not enforced).** The
  `install-variants` CI job runs `dev/scripts/optional_families.py`, which prints a
  `term-missing` report scoped to the modules of each family. The job uploads the
  XML files as the `coverage-families` artifact. Reference numbers measured locally with
  bounded serial runs (full dev extras installed):

  | family | tests | measured | advisory floor |
  | --- | --- | --- | --- |
  | text | `test_csv.py` + `test_jsonl.py` | 49.5% (csv 55.2%, jsonl 39.3%) | 45 |
  | columnar | `test_parquet.py` + `test_arrow.py` | 60.0% (parquet 54.0%, arrow 67.2%) | 55 |
  | codecs | `test_codec_profiles.py` and the Snappy, LZO, Brotli, LZ4 and Zstandard tests | 66.7% | 30 |
  | spreadsheet | XLSX, ODS and office round-trip tests, `test_spreadsheet_codecs.py` and `test_cloud_streams.py` | 76.3% (xlsx 83.0%, ods 66.7%, sheets helper 92.7%) | 70 |

  Remaining families (geospatial, bio, scientific, database, lakehouse, rdf) get
  their floors from the CI artifact reports before any enforcement.
- **Stage 3 — aspiration.** Raise the global floor toward 60 once the family
  floors hold in CI; bump `fail_under` only after a reviewed measurement.

Coverage works with `pytest -n auto` (xdist) and gives the same result as a
serial run. This depends on `tests/conftest.py` changing to its disposable
runtime root only after pytest-cov and xdist have started; keep that order.

## Static analysis gates and ratchets

- **Mypy core gate (blocking).** `mypy --follow-imports=skip` over the core
  file list in `.github/workflows/ci.yml`; those modules also carry
  `disallow_untyped_defs` in `pyproject.toml`. Expand the list only with files
  verified zero-error under the *exact combined gate command* — checking files
  one at a time misses cross-module errors that appear when the core modules
  are analyzed together.
- **No new typing errors in changed files (advisory in CI).**
  `python dev/scripts/mypy_changed_files.py [BASE_REF]` diffs
  `iterable/*.py` against the base ref (default `origin/main`, fallback
  `main`) and fails if mypy reports errors in the changed files. In CI it is
  `continue-on-error: true` for now and needs full git history
  (`actions/checkout` with `fetch-depth: 0`, already set on the `quality` job).
- **Full-package mypy ratchet (advisory).** `python dev/scripts/mypy_ratchet.py`
  compares against `dev/mypy_baseline.txt`.
- **Pydocstyle gate (blocking in CI).** Findings are cleared to **zero**
  (`pydocstyle iterable`, google convention) — pydocstyle exits nonzero on
  any finding, so any new finding fails CI. (Historical advisory baseline:
  22 findings, cleared when the gate went blocking.)
- **Vulture gate (blocking in CI).** Findings are cleared to **zero**
  (`vulture iterable dev/vulture_whitelist.py --min-confidence 80`) — any new
  finding fails CI. Protocol-required parameter names (`__exit__`/`__aexit__`
  `exc_val`/`exc_tb`, io-style `seek` `whence`) are whitelisted in
  `dev/vulture_whitelist.py`. (Historical advisory baseline: 17 findings.)
