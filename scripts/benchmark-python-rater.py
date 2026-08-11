#!/usr/bin/env python3
"""Compare the native Python binding with the CLI on an ordered hard corpus."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import time
from typing import Any, Sequence


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = Path(__file__).with_name("hard-puzzle-corpus.json")
DEFAULT_RATER = ROOT / "target" / "rater" / "sukaku-forge-rate"
MAX_RATER_THREADS = 256
RATING_PATTERN = re.compile(r"[0-9]+\.[0-9]/[0-9]+\.[0-9]/[0-9]+\.[0-9]")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


class PythonRaterBenchmarkError(RuntimeError):
    """The corpus, binding, CLI, or emitted rating stream is invalid."""


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--start", type=int, default=1, help="1-based first row")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--rater", type=Path, default=DEFAULT_RATER)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--cli-timeout", type=float, default=1800.0)
    uniqueness = parser.add_mutually_exclusive_group()
    uniqueness.add_argument("--allow-uniqueness", action="store_true")
    uniqueness.add_argument("--legacy-uniqueness", action="store_true")
    return parser.parse_args(argv)


def load_corpus(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PythonRaterBenchmarkError(f"cannot load {path}: {error}") from error
    if not isinstance(document, dict):
        raise PythonRaterBenchmarkError(f"corpus root must be an object in {path}")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise PythonRaterBenchmarkError(f"unsupported corpus schema in {path}")
    cases = document.get("cases")
    if not isinstance(cases, list):
        raise PythonRaterBenchmarkError(f"corpus cases must be an array in {path}")

    puzzles: set[str] = set()
    normalized = bytearray()
    for position, case in enumerate(cases, start=1):
        if not isinstance(case, dict) or set(case) != {"expanded_minlex", "rating"}:
            raise PythonRaterBenchmarkError(
                f"malformed corpus case {position} in {path}"
            )
        puzzle = case["expanded_minlex"]
        rating = case["rating"]
        if (
            not isinstance(puzzle, str)
            or len(puzzle) != 81
            or not set(puzzle) <= set(".123456789")
            or puzzle in puzzles
        ):
            raise PythonRaterBenchmarkError(
                f"invalid or duplicate puzzle at case {position} in {path}"
            )
        if not isinstance(rating, str) or RATING_PATTERN.fullmatch(rating) is None:
            raise PythonRaterBenchmarkError(
                f"invalid rating at case {position} in {path}"
            )
        puzzles.add(puzzle)
        normalized.extend(f"{puzzle}\t{rating}\n".encode("ascii"))

    expected_digest = document.get("cases_sha256")
    actual_digest = hashlib.sha256(normalized).hexdigest()
    if (
        not isinstance(expected_digest, str)
        or SHA256_PATTERN.fullmatch(expected_digest) is None
        or expected_digest != actual_digest
    ):
        raise PythonRaterBenchmarkError(
            f"corpus case digest mismatch in {path}: {actual_digest}"
        )
    return document


def select_cases(
    document: dict[str, Any], start: int, limit: int
) -> list[dict[str, str]]:
    if start < 1 or limit < 1:
        raise ValueError("--start and --limit must be positive")
    cases = document["cases"]
    selected = cases[start - 1 : start - 1 + limit]
    if len(selected) != limit:
        raise ValueError(
            f"requested rows {start}..{start + limit - 1}, corpus has {len(cases)}"
        )
    return selected


def available_cpus() -> list[int]:
    """Return the logical CPUs available under the inherited affinity mask."""
    try:
        return sorted(os.sched_getaffinity(0))
    except AttributeError:
        return list(range(os.cpu_count() or 1))


def validate_policy(arguments: argparse.Namespace) -> list[int]:
    if arguments.threads < 1 or arguments.threads > MAX_RATER_THREADS:
        raise ValueError(
            f"--threads must be between 1 and {MAX_RATER_THREADS}"
        )
    if arguments.runs < 1:
        raise ValueError("--runs must be positive")
    if arguments.cli_timeout <= 0:
        raise ValueError("--cli-timeout must be positive")
    cpus = available_cpus()
    if arguments.threads > len(cpus):
        raise ValueError(
            f"--threads={arguments.threads} exceeds the {len(cpus)} CPUs available "
            "under inherited affinity"
        )
    return cpus


def parse_cli_ratings(output: str, expected_count: int) -> list[str]:
    ratings = [line.strip() for line in output.splitlines() if line.strip()]
    return validate_rating_strings(ratings, expected_count, "CLI")


def format_python_ratings(results: Any, expected_count: int) -> list[str]:
    if isinstance(results, (str, bytes)):
        raise PythonRaterBenchmarkError("Python binding returned a string, not ratings")
    try:
        ratings = [str(result) for result in results]
    except TypeError as error:
        raise PythonRaterBenchmarkError(
            "Python binding returned a non-iterable result"
        ) from error
    return validate_rating_strings(ratings, expected_count, "Python binding")


def validate_rating_strings(
    ratings: Sequence[str], expected_count: int, source: str
) -> list[str]:
    if len(ratings) != expected_count:
        raise PythonRaterBenchmarkError(
            f"{source} emitted {len(ratings)} ratings, expected {expected_count}"
        )
    malformed = [rating for rating in ratings if RATING_PATTERN.fullmatch(rating) is None]
    if malformed:
        raise PythonRaterBenchmarkError(
            f"malformed {source} rating: {malformed[0]!r}"
        )
    return list(ratings)


def require_identical_ratings(
    reference: Sequence[str],
    candidate: Sequence[str],
    *,
    start: int,
    reference_label: str,
    candidate_label: str,
) -> None:
    common = min(len(reference), len(candidate))
    mismatch = next(
        (index for index in range(common) if reference[index] != candidate[index]),
        common,
    )
    if mismatch == common and len(reference) == len(candidate):
        return
    row = start + mismatch
    reference_value = repr(reference[mismatch]) if mismatch < len(reference) else "<missing>"
    candidate_value = repr(candidate[mismatch]) if mismatch < len(candidate) else "<missing>"
    raise PythonRaterBenchmarkError(
        f"ratings differ at corpus row {row}: "
        f"{reference_label}={reference_value}, {candidate_label}={candidate_value}"
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_lines(lines: Sequence[str]) -> str:
    payload = "".join(f"{line}\n" for line in lines).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def cpu_description() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def machine_metadata(cpus: Sequence[int]) -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "python_executable": sys.executable,
        "cpu_model": cpu_description(),
        "logical_cpus": os.cpu_count(),
        "available_cpus": len(cpus),
        "affinity_cpus": list(cpus),
        "affinity": "inherited",
    }


def load_python_binding() -> tuple[Any, Any, Any]:
    try:
        package = importlib.import_module("sukaku_forge")
        facade = importlib.import_module("sukaku_forge._api")
        native = importlib.import_module("sukaku_forge._native")
    except (ImportError, OSError) as error:
        raise PythonRaterBenchmarkError(
            "cannot import the sukaku_forge native package; install the wheel "
            "or run `maturin develop --profile python --locked` first: "
            f"{error}"
        ) from error
    if not hasattr(package, "ClassicRater"):
        raise PythonRaterBenchmarkError(
            "installed sukaku_forge package does not export ClassicRater"
        )
    return package, facade, native


def binding_metadata(package: Any, facade: Any, native: Any) -> dict[str, Any]:
    package_file = Path(package.__file__).resolve()
    facade_file = Path(facade.__file__).resolve()
    native_file = Path(native.__file__).resolve()
    if not package_file.is_file():
        raise PythonRaterBenchmarkError(f"package module not found: {package_file}")
    if not facade_file.is_file():
        raise PythonRaterBenchmarkError(f"facade module not found: {facade_file}")
    if not native_file.is_file():
        raise PythonRaterBenchmarkError(f"native extension not found: {native_file}")
    return {
        "version": str(package.__version__),
        "package_module": str(package_file),
        "package_module_sha256": sha256(package_file),
        "facade_module": str(facade_file),
        "facade_module_sha256": sha256(facade_file),
        "native_extension": str(native_file),
        "native_extension_sha256": sha256(native_file),
    }


def cli_command(
    rater: Path,
    threads: int,
    allow_uniqueness: bool,
    legacy_uniqueness: bool = False,
) -> list[str]:
    if allow_uniqueness and legacy_uniqueness:
        raise ValueError("uniqueness modes are mutually exclusive")
    command = [
        str(rater),
        "--format=%r/%p/%d",
        "--input=-",
        f"--threads={threads}",
    ]
    if allow_uniqueness:
        command.append("--allow-uniqueness")
    elif legacy_uniqueness:
        command.append("--legacy-uniqueness")
    return command


def uniqueness_mode(arguments: argparse.Namespace) -> str:
    if arguments.allow_uniqueness:
        return "corrected"
    if arguments.legacy_uniqueness:
        return "legacy"
    return "disabled"


def run_cli_once(
    command: Sequence[str], payload: str, timeout: float, expected_count: int
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            input=payload,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise PythonRaterBenchmarkError(
            f"CLI exceeded the {timeout:g}s timeout"
        ) from error
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise PythonRaterBenchmarkError(
            f"CLI exited {completed.returncode}: {completed.stderr.strip()}"
        )
    return {
        "ratings": parse_cli_ratings(completed.stdout, expected_count),
        "elapsed_seconds": elapsed,
    }


def run_python_once(
    rater: Any, puzzles: Sequence[str], expected_count: int
) -> dict[str, Any]:
    started = time.perf_counter()
    results = rater.rate_many(puzzles)
    elapsed = time.perf_counter() - started
    return {
        "ratings": format_python_ratings(results, expected_count),
        "elapsed_seconds": elapsed,
    }


def timing_summary(elapsed: Sequence[float], puzzle_count: int) -> dict[str, Any]:
    if not elapsed or any(value <= 0 for value in elapsed):
        raise PythonRaterBenchmarkError("benchmark timings must be positive")
    median = statistics.median(elapsed)
    return {
        "elapsed_seconds": list(elapsed),
        "median_elapsed_seconds": median,
        "median_puzzles_per_second": puzzle_count / median,
    }


def run_benchmark(arguments: argparse.Namespace, cpus: Sequence[int]) -> dict[str, Any]:
    document = load_corpus(arguments.corpus)
    cases = select_cases(document, arguments.start, arguments.limit)
    rater_path = arguments.rater.resolve()
    if not rater_path.is_file():
        raise FileNotFoundError(f"rater not found: {rater_path}")

    package, facade, native = load_python_binding()
    selected_uniqueness_mode = uniqueness_mode(arguments)
    python_rater = package.ClassicRater(
        threads=arguments.threads,
        allow_uniqueness=arguments.allow_uniqueness,
        legacy_uniqueness=arguments.legacy_uniqueness,
    )
    puzzles = [case["expanded_minlex"] for case in cases]
    payload = "".join(f"{puzzle}\n" for puzzle in puzzles)
    command = cli_command(
        rater_path,
        arguments.threads,
        arguments.allow_uniqueness,
        arguments.legacy_uniqueness,
    )
    measurements: dict[str, list[float]] = {"cli": [], "python": []}
    run_order: list[list[str]] = []
    canonical_ratings: list[str] | None = None

    for run_index in range(arguments.runs):
        order = ["cli", "python"] if run_index % 2 == 0 else ["python", "cli"]
        run_order.append(order)
        pair: dict[str, dict[str, Any]] = {}
        for execution_mode in order:
            if execution_mode == "cli":
                pair[execution_mode] = run_cli_once(
                    command, payload, arguments.cli_timeout, len(cases)
                )
            else:
                pair[execution_mode] = run_python_once(
                    python_rater, puzzles, len(cases)
                )

        require_identical_ratings(
            pair["cli"]["ratings"],
            pair["python"]["ratings"],
            start=arguments.start,
            reference_label=f"CLI run {run_index + 1}",
            candidate_label=f"Python run {run_index + 1}",
        )
        if canonical_ratings is None:
            canonical_ratings = list(pair["cli"]["ratings"])
        else:
            for execution_mode in ("cli", "python"):
                require_identical_ratings(
                    canonical_ratings,
                    pair[execution_mode]["ratings"],
                    start=arguments.start,
                    reference_label="CLI run 1",
                    candidate_label=f"{execution_mode} run {run_index + 1}",
                )

        # A timing is accepted only after the paired results and cross-run
        # determinism checks have passed.
        for execution_mode in ("cli", "python"):
            measurements[execution_mode].append(
                pair[execution_mode]["elapsed_seconds"]
            )

    if canonical_ratings is None:
        raise PythonRaterBenchmarkError("benchmark completed no runs")
    cli = timing_summary(measurements["cli"], len(cases))
    python = timing_summary(measurements["python"], len(cases))
    cli_median = cli["median_elapsed_seconds"]
    python_median = python["median_elapsed_seconds"]
    paired_ratios = [
        python_elapsed / cli_elapsed
        for cli_elapsed, python_elapsed in zip(
            measurements["cli"], measurements["python"], strict=True
        )
    ]
    median_paired_ratio = statistics.median(paired_ratios)
    results = []
    for offset, (case, rating) in enumerate(
        zip(cases, canonical_ratings, strict=True)
    ):
        results.append(
            {
                "position": arguments.start + offset,
                "expanded_minlex": case["expanded_minlex"],
                "published_rating": case["rating"],
                "actual_rating": rating,
                "matches": rating == case["rating"],
            }
        )

    corpus_path = arguments.corpus.resolve()
    return {
        "schema_version": 1,
        "benchmark": "python_native_vs_cli_hard_corpus",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": {
            "path": str(corpus_path),
            "file_sha256": sha256(corpus_path),
            "cases_sha256": document["cases_sha256"],
            "selected_puzzles_sha256": digest_lines(puzzles),
        },
        "selection": {"start": arguments.start, "limit": arguments.limit},
        "artifacts": {
            "harness": {
                "path": str(Path(__file__).resolve()),
                "sha256": sha256(Path(__file__).resolve()),
            },
            "cli": {"path": str(rater_path), "sha256": sha256(rater_path)},
            "python": binding_metadata(package, facade, native),
        },
        "machine": machine_metadata(cpus),
        "policy": {
            "threads": arguments.threads,
            "runs": arguments.runs,
            "uniqueness_mode": selected_uniqueness_mode,
            "uniqueness_enabled": selected_uniqueness_mode != "disabled",
            "cli_timeout_seconds": arguments.cli_timeout,
            "timer": "time.perf_counter",
            "run_order": run_order,
            "cli_command": command,
            "fresh_cli_process_per_measurement": True,
            "python_process": "current",
            "python_rater_reused": True,
        },
        "validation": {
            "exact_ordered_ratings_identical": True,
            "rating_count": len(canonical_ratings),
            "ratings_sha256": digest_lines(canonical_ratings),
        },
        "cli": cli,
        "python": python,
        "comparison": {
            "python_to_cli_ratio_of_medians": python_median / cli_median,
            "python_speedup_from_medians": cli_median / python_median,
            "paired_python_to_cli_ratios": paired_ratios,
            "median_paired_python_to_cli_ratio": median_paired_ratio,
            "median_paired_python_overhead_percent": (
                (median_paired_ratio - 1.0) * 100.0
            ),
        },
        "matches": sum(result["matches"] for result in results),
        "results": results,
    }


def print_report(report: dict[str, Any]) -> None:
    print(f"{'row':>4}  {'published':>14}  {'actual':>14}  result")
    for result in report["results"]:
        status = "match" if result["matches"] else "DIFF"
        print(
            f"{result['position']:4d}  {result['published_rating']:>14}  "
            f"{result['actual_rating']:>14}  {status}"
        )
    total = len(report["results"])
    cli = report["cli"]
    python = report["python"]
    comparison = report["comparison"]
    ratio_of_medians = comparison["python_to_cli_ratio_of_medians"]
    paired_ratio = comparison["median_paired_python_to_cli_ratio"]
    print(
        f"{report['matches']}/{total} match published comparison data; "
        f"ordered ratings sha256={report['validation']['ratings_sha256']}"
    )
    print(
        f"CLI median={cli['median_elapsed_seconds']:.3f}s "
        f"({cli['median_puzzles_per_second']:.3f} puzzles/s); "
        f"Python median={python['median_elapsed_seconds']:.3f}s "
        f"({python['median_puzzles_per_second']:.3f} puzzles/s)"
    )
    print(
        f"Python/CLI ratio of medians={ratio_of_medians:.3f}x; "
        f"median paired ratio={paired_ratio:.3f}x "
        f"({comparison['median_paired_python_overhead_percent']:+.1f}%)"
    )


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    cpus = validate_policy(arguments)
    report = run_benchmark(arguments, cpus)
    print_report(report)
    if arguments.json_out is not None:
        arguments.json_out.parent.mkdir(parents=True, exist_ok=True)
        arguments.json_out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"wrote {arguments.json_out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (PythonRaterBenchmarkError, FileNotFoundError, OSError, ValueError) as error:
        raise SystemExit(f"error: {error}") from error
