#!/usr/bin/env python3
"""Rate an ordered slice of the retained public hard-puzzle corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import time
from typing import Any, Sequence


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = Path(__file__).with_name("hard-puzzle-corpus.json")
DEFAULT_RATER = ROOT / "target" / "rater" / "sukaku-forge-rate"
MAX_RATER_THREADS = 256
RATING_PATTERN = re.compile(r"[0-9]+\.[0-9]/[0-9]+\.[0-9]/[0-9]+\.[0-9]")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


class CorpusBenchmarkError(RuntimeError):
    """The corpus, rater, or emitted rating stream is invalid."""


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--rater", type=Path, default=DEFAULT_RATER)
    parser.add_argument("--start", type=int, default=1, help="1-based first row")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=1800.0)
    uniqueness = parser.add_mutually_exclusive_group()
    uniqueness.add_argument("--allow-uniqueness", action="store_true")
    uniqueness.add_argument("--legacy-uniqueness", action="store_true")
    parser.add_argument(
        "--parallel-threads",
        type=int,
        help="compare the default single-worker batch with --threads=N",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="paired fresh-process runs in parallel comparison mode",
    )
    parser.add_argument("--json-out", type=Path)
    return parser.parse_args(argv)


def load_corpus(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CorpusBenchmarkError(f"cannot load {path}: {error}") from error
    if not isinstance(document, dict):
        raise CorpusBenchmarkError(f"corpus root must be an object in {path}")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise CorpusBenchmarkError(f"unsupported corpus schema in {path}")
    cases = document.get("cases")
    if not isinstance(cases, list):
        raise CorpusBenchmarkError(f"corpus cases must be an array in {path}")
    puzzles: set[str] = set()
    normalized = bytearray()
    for position, case in enumerate(cases, start=1):
        if not isinstance(case, dict) or set(case) != {"expanded_minlex", "rating"}:
            raise CorpusBenchmarkError(f"malformed corpus case {position} in {path}")
        puzzle = case["expanded_minlex"]
        rating = case["rating"]
        if (
            not isinstance(puzzle, str)
            or len(puzzle) != 81
            or not set(puzzle) <= set(".123456789")
            or puzzle in puzzles
        ):
            raise CorpusBenchmarkError(f"invalid or duplicate puzzle at case {position} in {path}")
        if not isinstance(rating, str) or RATING_PATTERN.fullmatch(rating) is None:
            raise CorpusBenchmarkError(f"invalid rating at case {position} in {path}")
        puzzles.add(puzzle)
        normalized.extend(f"{puzzle}\t{rating}\n".encode("ascii"))
    expected_digest = document.get("cases_sha256")
    actual_digest = hashlib.sha256(normalized).hexdigest()
    if (
        not isinstance(expected_digest, str)
        or SHA256_PATTERN.fullmatch(expected_digest) is None
        or expected_digest != actual_digest
    ):
        raise CorpusBenchmarkError(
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


def parse_ratings(output: str, expected_count: int) -> list[str]:
    ratings = [line.strip() for line in output.splitlines() if line.strip()]
    if len(ratings) != expected_count:
        raise CorpusBenchmarkError(
            f"rater emitted {len(ratings)} ratings, expected {expected_count}"
        )
    malformed = [rating for rating in ratings if RATING_PATTERN.fullmatch(rating) is None]
    if malformed:
        raise CorpusBenchmarkError(f"malformed rater output: {malformed[0]!r}")
    return ratings


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def available_cpus() -> list[int]:
    """Return the logical CPUs available under the inherited affinity mask."""
    try:
        return sorted(os.sched_getaffinity(0))
    except AttributeError:
        return list(range(os.cpu_count() or 1))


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
        "cpu_model": cpu_description(),
        "logical_cpus": os.cpu_count(),
        "available_cpus": len(cpus),
        "affinity_cpus": list(cpus),
        "affinity": "inherited",
    }


def validate_parallel_policy(arguments: argparse.Namespace) -> list[int] | None:
    threads = arguments.parallel_threads
    if threads is None:
        if arguments.runs != 1:
            raise ValueError("--runs requires --parallel-threads")
        return None
    if threads < 2:
        raise ValueError("--parallel-threads must be at least 2")
    if threads > MAX_RATER_THREADS:
        raise ValueError(
            f"--parallel-threads cannot exceed {MAX_RATER_THREADS}"
        )
    if arguments.runs < 1:
        raise ValueError("--runs must be positive")
    cpus = available_cpus()
    if threads > len(cpus):
        raise ValueError(
            f"--parallel-threads={threads} exceeds the {len(cpus)} CPUs available "
            "under inherited affinity"
        )
    return cpus


def rater_command(
    rater: Path,
    allow_uniqueness: bool,
    threads: int | None = None,
    legacy_uniqueness: bool = False,
) -> list[str]:
    if allow_uniqueness and legacy_uniqueness:
        raise ValueError("uniqueness modes are mutually exclusive")
    command = [str(rater), "--format=%r/%p/%d", "--input=-"]
    if allow_uniqueness:
        command.append("--allow-uniqueness")
    elif legacy_uniqueness:
        command.append("--legacy-uniqueness")
    if threads is not None:
        command.append(f"--threads={threads}")
    return command


def uniqueness_mode(arguments: argparse.Namespace) -> str:
    if arguments.allow_uniqueness:
        return "corrected"
    if arguments.legacy_uniqueness:
        return "legacy"
    return "disabled"


def run_rater_once(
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
        raise CorpusBenchmarkError(
            f"rater exceeded the {timeout:g}s timeout"
        ) from error
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise CorpusBenchmarkError(
            f"rater exited {completed.returncode}: {completed.stderr.strip()}"
        )
    return {
        "stdout": completed.stdout,
        "ratings": parse_ratings(completed.stdout, expected_count),
        "elapsed_seconds": elapsed,
    }


def require_identical_stdout(
    reference: str,
    candidate: str,
    *,
    start: int,
    reference_label: str,
    candidate_label: str,
) -> None:
    if candidate == reference:
        return
    reference_lines = reference.splitlines()
    candidate_lines = candidate.splitlines()
    common = min(len(reference_lines), len(candidate_lines))
    mismatch = next(
        (
            index
            for index in range(common)
            if reference_lines[index] != candidate_lines[index]
        ),
        common,
    )
    row = start + mismatch
    reference_value = (
        repr(reference_lines[mismatch])
        if mismatch < len(reference_lines)
        else "<missing>"
    )
    candidate_value = (
        repr(candidate_lines[mismatch])
        if mismatch < len(candidate_lines)
        else "<missing>"
    )
    if mismatch == common and len(reference_lines) == len(candidate_lines):
        reference_value = repr(reference)
        candidate_value = repr(candidate)
    raise CorpusBenchmarkError(
        f"rating stream differs at corpus row {row}: "
        f"{reference_label}={reference_value}, {candidate_label}={candidate_value}"
    )


def timing_summary(elapsed: Sequence[float], puzzle_count: int) -> dict[str, Any]:
    if not elapsed or any(value <= 0 for value in elapsed):
        raise CorpusBenchmarkError("benchmark timings must be positive")
    median = statistics.median(elapsed)
    return {
        "elapsed_seconds": list(elapsed),
        "median_elapsed_seconds": median,
        "median_puzzles_per_second": puzzle_count / median,
    }


def run_benchmark(arguments: argparse.Namespace) -> dict[str, Any]:
    document = load_corpus(arguments.corpus)
    cases = select_cases(document, arguments.start, arguments.limit)
    rater = arguments.rater.resolve()
    if not rater.is_file():
        raise FileNotFoundError(f"rater not found: {rater}")
    selected_uniqueness_mode = uniqueness_mode(arguments)
    command = rater_command(
        rater,
        arguments.allow_uniqueness,
        legacy_uniqueness=arguments.legacy_uniqueness,
    )
    payload = "".join(case["expanded_minlex"] + "\n" for case in cases)
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            input=payload,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=arguments.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise CorpusBenchmarkError(
            f"rater exceeded the {arguments.timeout:g}s timeout"
        ) from error
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise CorpusBenchmarkError(
            f"rater exited {completed.returncode}: {completed.stderr.strip()}"
        )
    actual = parse_ratings(completed.stdout, len(cases))
    results = []
    for offset, (case, rating) in enumerate(zip(cases, actual, strict=True)):
        results.append(
            {
                "position": arguments.start + offset,
                "expanded_minlex": case["expanded_minlex"],
                "published_rating": case["rating"],
                "actual_rating": rating,
                "matches": rating == case["rating"],
            }
        )
    return {
        "schema_version": 1,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": str(arguments.corpus.resolve()),
        "corpus_cases_sha256": document["cases_sha256"],
        "rater": str(rater),
        "rater_sha256": sha256(rater),
        "uniqueness_mode": selected_uniqueness_mode,
        "uniqueness_enabled": selected_uniqueness_mode != "disabled",
        "elapsed_seconds": elapsed,
        "matches": sum(result["matches"] for result in results),
        "results": results,
    }


def run_parallel_benchmark(
    arguments: argparse.Namespace, cpus: Sequence[int]
) -> dict[str, Any]:
    document = load_corpus(arguments.corpus)
    cases = select_cases(document, arguments.start, arguments.limit)
    rater = arguments.rater.resolve()
    if not rater.is_file():
        raise FileNotFoundError(f"rater not found: {rater}")

    threads = arguments.parallel_threads
    if threads is None:
        raise ValueError("parallel benchmark requires --parallel-threads")
    selected_uniqueness_mode = uniqueness_mode(arguments)
    baseline_command = rater_command(
        rater,
        arguments.allow_uniqueness,
        legacy_uniqueness=arguments.legacy_uniqueness,
    )
    parallel_command = rater_command(
        rater,
        arguments.allow_uniqueness,
        threads,
        arguments.legacy_uniqueness,
    )
    payload = "".join(case["expanded_minlex"] + "\n" for case in cases)
    measurements: dict[str, list[float]] = {"baseline": [], "parallel": []}
    run_order: list[list[str]] = []
    canonical_stdout: str | None = None
    canonical_ratings: list[str] | None = None

    for run_index in range(arguments.runs):
        order = (
            ["baseline", "parallel"]
            if run_index % 2 == 0
            else ["parallel", "baseline"]
        )
        run_order.append(order)
        pair: dict[str, dict[str, Any]] = {}
        for execution_mode in order:
            command = (
                baseline_command
                if execution_mode == "baseline"
                else parallel_command
            )
            result = run_rater_once(
                command, payload, arguments.timeout, len(cases)
            )
            pair[execution_mode] = result
            measurements[execution_mode].append(result["elapsed_seconds"])

        require_identical_stdout(
            pair["baseline"]["stdout"],
            pair["parallel"]["stdout"],
            start=arguments.start,
            reference_label=f"baseline run {run_index + 1}",
            candidate_label=f"parallel run {run_index + 1}",
        )
        if canonical_stdout is None:
            canonical_stdout = pair["baseline"]["stdout"]
            canonical_ratings = pair["baseline"]["ratings"]
        else:
            for execution_mode in ("baseline", "parallel"):
                require_identical_stdout(
                    canonical_stdout,
                    pair[execution_mode]["stdout"],
                    start=arguments.start,
                    reference_label="baseline run 1",
                    candidate_label=f"{execution_mode} run {run_index + 1}",
                )

    if canonical_stdout is None or canonical_ratings is None:
        raise CorpusBenchmarkError("parallel benchmark completed no runs")
    baseline = timing_summary(measurements["baseline"], len(cases))
    parallel = timing_summary(measurements["parallel"], len(cases))
    baseline_median = baseline["median_elapsed_seconds"]
    parallel_median = parallel["median_elapsed_seconds"]
    speedup = baseline_median / parallel_median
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

    return {
        "schema_version": 2,
        "benchmark": "hard_corpus_parallel_throughput",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus": str(arguments.corpus.resolve()),
        "corpus_cases_sha256": document["cases_sha256"],
        "selection": {"start": arguments.start, "limit": arguments.limit},
        "rater": str(rater),
        "rater_sha256": sha256(rater),
        "uniqueness_mode": selected_uniqueness_mode,
        "uniqueness_enabled": selected_uniqueness_mode != "disabled",
        "machine": machine_metadata(cpus),
        "policy": {
            "runs": arguments.runs,
            "baseline_threads": 1,
            "parallel_threads": threads,
            "fresh_process_per_measurement": True,
            "run_order": run_order,
            "baseline_command": baseline_command,
            "parallel_command": parallel_command,
        },
        "validation": {
            "raw_stdout_identical": True,
            "rating_count": len(canonical_ratings),
            "stdout_sha256": hashlib.sha256(
                canonical_stdout.encode("utf-8")
            ).hexdigest(),
        },
        "baseline": baseline,
        "parallel": parallel,
        "comparison": {
            "speedup": speedup,
            "wall_time_reduction_fraction": 1.0
            - parallel_median / baseline_median,
            "parallel_efficiency": speedup / threads,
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
    print(
        f"{report['matches']}/{total} match; "
        f"elapsed={report['elapsed_seconds']:.3f}s"
    )


def print_parallel_report(report: dict[str, Any]) -> None:
    print(f"{'row':>4}  {'published':>14}  {'actual':>14}  result")
    for result in report["results"]:
        status = "match" if result["matches"] else "DIFF"
        print(
            f"{result['position']:4d}  {result['published_rating']:>14}  "
            f"{result['actual_rating']:>14}  {status}"
        )
    total = len(report["results"])
    baseline = report["baseline"]
    parallel = report["parallel"]
    comparison = report["comparison"]
    threads = report["policy"]["parallel_threads"]
    print(
        f"{report['matches']}/{total} match published comparison data; "
        f"ordered output sha256={report['validation']['stdout_sha256']}"
    )
    print(
        f"baseline median={baseline['median_elapsed_seconds']:.3f}s "
        f"({baseline['median_puzzles_per_second']:.3f} puzzles/s); "
        f"parallel({threads}) median={parallel['median_elapsed_seconds']:.3f}s "
        f"({parallel['median_puzzles_per_second']:.3f} puzzles/s)"
    )
    print(
        f"speedup={comparison['speedup']:.3f}x; "
        f"wall-time reduction={comparison['wall_time_reduction_fraction'] * 100.0:.1f}%; "
        f"parallel efficiency={comparison['parallel_efficiency'] * 100.0:.1f}%"
    )


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    if arguments.timeout <= 0:
        raise ValueError("--timeout must be positive")
    cpus = validate_parallel_policy(arguments)
    if arguments.parallel_threads is None:
        report = run_benchmark(arguments)
        print_report(report)
    else:
        if cpus is None:
            raise AssertionError("parallel policy did not return available CPUs")
        report = run_parallel_benchmark(arguments, cpus)
        print_parallel_report(report)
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
    except (CorpusBenchmarkError, FileNotFoundError, OSError, ValueError) as error:
        raise SystemExit(f"error: {error}") from error
