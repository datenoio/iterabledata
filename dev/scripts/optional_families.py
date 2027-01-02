#!/usr/bin/env python3
"""Test the optional format families, each in an environment with only its own extras.

An isolated environment shows that a family works with the extras it documents
and that missing extras skip instead of failing. The environments are made with
uv and the families run at the same time, so the whole set takes about as long
as the slowest family.

Usage:
    python dev/scripts/optional_families.py                  # all families
    python dev/scripts/optional_families.py columnar codecs  # some of them
    python dev/scripts/optional_families.py --list

Requires ``uv``. The ``codecs`` family also needs the LZO and Snappy system
libraries (``liblzo2-dev libsnappy-dev`` on Debian and Ubuntu).

Coverage is advisory: the report of each family is limited to its own modules,
and ``--coverage-dir`` keeps the XML files. The global floor is enforced by the
main test job (see CONTRIBUTING.md "Coverage floors").
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]


class Family(NamedTuple):
    """Extras to install, pytest arguments, and the modules to report coverage for."""

    extras: str
    tests: list[str]
    cov: str


FAMILIES: dict[str, Family] = {
    "columnar": Family(
        "parquet",
        ["tests/test_parquet.py", "tests/test_arrow.py"],
        "*/datatypes/parquet.py,*/datatypes/arrow.py",
    ),
    "geospatial": Family(
        "geospatial,parquet",
        ["tests/test_geoparquet.py"],
        "*/datatypes/geoparquet.py",
    ),
    "bio": Family(
        "alignment,bio",
        ["tests/test_genomic_intervals.py"],
        "*/datatypes/genomic_intervals.py,*/datatypes/genomic_vcf.py",
    ),
    "codecs": Family(
        "compression",
        [
            "tests/test_codec_profiles.py",
            "tests/test_snappy.py",
            "tests/test_lzo.py",
            "tests/test_brotli.py",
            "tests/test_lz4.py",
            "tests/test_zstd.py",
            "tests/test_7z.py",
            "tests/test_zip.py",
        ],
        "*/codecs/*",
    ),
    "scientific": Family(
        "hdf5,netcdf,npy,dxf",
        ["tests/test_numpy.py", "tests/test_named_streams.py"],
        "*/datatypes/numpy.py,*/helpers/streams.py",
    ),
    "database": Family(
        "db",
        ["tests/test_db_engines.py", "-k", "not integration"],
        "*/db/*,*/engines/*",
    ),
    "lakehouse": Family(
        "lakehouse",
        ["tests/test_delta.py", "tests/test_iceberg.py"],
        "*/datatypes/delta.py,*/datatypes/iceberg.py",
    ),
    "rdf": Family(
        "rdf",
        ["tests/test_rdf_formats.py", "tests/test_turtle.py"],
        "*/datatypes/n3.py,*/datatypes/trig.py,*/datatypes/trix.py,*/datatypes/turtle.py",
    ),
    # The main test job covers the standard-library JSON and gzip paths; this family runs the
    # JSON, JSON Lines, CSV and gzip tests with msgspec, orjson and isal installed.
    "fast": Family(
        "fast,parquet",
        [
            "tests/test_json_backend.py",
            "tests/test_jsonl.py",
            "tests/test_json.py",
            "tests/test_json_value_encoding.py",
            "tests/test_gzip_backend.py",
            "tests/test_convert_codec_args.py",
            "tests/test_csv_native_batches.py",
        ],
        "*/helpers/jsonbackend.py,*/datatypes/jsonl.py,*/datatypes/json.py,*/codecs/gzipcodec.py",
    ),
    "spreadsheet": Family(
        "excel,ods",
        [
            "tests/test_spreadsheet_codecs.py",
            "tests/test_xlsx.py",
            "tests/test_xlsx_write.py",
            "tests/test_ods.py",
            "tests/test_ods_write.py",
            "tests/test_office_convert_roundtrip.py",
            "tests/test_cloud_streams.py",
        ],
        "*/datatypes/xlsx.py,*/datatypes/ods.py,*/helpers/sheets.py",
    ),
}


class Result(NamedTuple):
    """Outcome of one family."""

    name: str
    ok: bool
    seconds: float
    output: str


def _run(command: list[str], env: dict[str, str]) -> tuple[bool, str]:
    started = time.monotonic()
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    seconds = time.monotonic() - started
    return done.returncode == 0, f"$ {' '.join(command)}\n{done.stdout}({seconds:.1f}s)"


def build_wheel(directory: Path) -> Path:
    """Build the package once; parallel builds from one source tree would collide."""
    subprocess.run(["uv", "build", "--wheel", "--quiet", "--out-dir", str(directory), str(ROOT)], check=True)
    return next(directory.glob("*.whl"))


def run_family(name: str, wheel: Path, work: Path, coverage_dir: Path, python: str) -> Result:
    """Create the environment of one family, run its tests and report its coverage."""
    family = FAMILIES[name]
    started = time.monotonic()
    venv = work / name
    interpreter = str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    requirement = f"iterabledata[dev,{family.extras}] @ {wheel.as_uri()}"
    env = {**os.environ, "COVERAGE_FILE": str(work / f"{name}.coverage")}
    env.pop("VIRTUAL_ENV", None)
    steps = [
        ["uv", "venv", "--quiet", "--python", python, str(venv)],
        ["uv", "pip", "install", "--quiet", "--python", interpreter, requirement],
        # ``addopts`` is reset because its HTML report would be written by every family at once.
        [interpreter, "-m", "pytest", "-o", "addopts=", "-p", "no:cacheprovider", "-ra", *family.tests]
        + ["--cov=iterable", f"--cov-report=xml:{coverage_dir / f'coverage-{name}.xml'}", "--cov-fail-under=0"],
        [interpreter, "-m", "coverage", "report", f"--include={family.cov}", "--show-missing", "--fail-under=0"],
    ]
    output = []
    ok = True
    for command in steps:
        ok, text = _run(command, env)
        output.append(text)
        if not ok:
            break
    return Result(name, ok, time.monotonic() - started, "\n".join(output))


def _print_result(result: Result) -> None:
    title = f"{'PASS' if result.ok else 'FAIL'} {result.name} ({result.seconds:.0f}s)"
    # Keep passing families folded in the GitHub log and failures open.
    folded = result.ok and os.environ.get("GITHUB_ACTIONS") == "true"
    print(f"::group::{title}" if folded else f"=== {title}")
    print(result.output)
    if folded:
        print("::endgroup::")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    """Run the requested families; return 1 when any of them fails."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("families", nargs="*", metavar="family", help="families to run (default: all)")
    parser.add_argument("--list", action="store_true", help="list the families and exit")
    parser.add_argument("--python", default="3.12", help="Python version of the environments (default: 3.12)")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1), help="families to run at once")
    parser.add_argument("--coverage-dir", type=Path, help="keep the coverage XML files in this directory")
    args = parser.parse_args(argv)

    if args.list:
        for name, family in FAMILIES.items():
            print(f"{name}: .[{family.extras}]")
        return 0
    unknown = sorted(set(args.families) - set(FAMILIES))
    if unknown:
        parser.error(f"unknown families: {', '.join(unknown)} (choose from {', '.join(FAMILIES)})")
    names = args.families or list(FAMILIES)

    with tempfile.TemporaryDirectory(prefix="iterabledata-families-") as directory:
        work = Path(directory)
        coverage_dir = args.coverage_dir.resolve() if args.coverage_dir else work
        coverage_dir.mkdir(parents=True, exist_ok=True)
        wheel = build_wheel(work / "dist")
        results = []
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(run_family, name, wheel, work, coverage_dir, args.python) for name in names]
            for future in as_completed(futures):
                results.append(future.result())
                _print_result(results[-1])

    failed = [result.name for result in results if not result.ok]
    print(f"{len(results) - len(failed)} of {len(results)} families passed")
    if failed:
        print(f"FAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
