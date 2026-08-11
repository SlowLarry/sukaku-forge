#!/usr/bin/env python3
"""Focused tests for benchmark-hard-corpus.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("benchmark-hard-corpus.py")
SPEC = importlib.util.spec_from_file_location("benchmark_hard_corpus", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


class HardCorpusBenchmarkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = BENCHMARK.load_corpus(BENCHMARK.DEFAULT_CORPUS)

    def test_default_slice_is_the_first_ten(self) -> None:
        arguments = BENCHMARK.parse_arguments([])
        self.assertEqual(
            arguments.rater,
            BENCHMARK.ROOT / "target" / "rater" / "sukaku-forge-rate",
        )
        selected = BENCHMARK.select_cases(
            self.document, arguments.start, arguments.limit
        )
        self.assertEqual(len(selected), 10)
        self.assertEqual(selected[0]["rating"], "11.9/11.9/3.4")
        self.assertEqual(selected[-1]["rating"], "11.8/11.8/3.4")
        self.assertIsNone(arguments.parallel_threads)
        self.assertEqual(arguments.runs, 1)
        self.assertEqual(BENCHMARK.uniqueness_mode(arguments), "disabled")

    def test_uniqueness_options_are_mutually_exclusive_and_explicit(self) -> None:
        corrected = BENCHMARK.parse_arguments(["--allow-uniqueness"])
        legacy = BENCHMARK.parse_arguments(["--legacy-uniqueness"])
        self.assertEqual(BENCHMARK.uniqueness_mode(corrected), "corrected")
        self.assertEqual(BENCHMARK.uniqueness_mode(legacy), "legacy")
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            BENCHMARK.parse_arguments(
                ["--allow-uniqueness", "--legacy-uniqueness"]
            )

    def test_slice_bounds_are_strict(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            BENCHMARK.select_cases(self.document, 0, 1)
        with self.assertRaisesRegex(ValueError, "corpus has 972"):
            BENCHMARK.select_cases(self.document, 970, 4)

    def test_rating_output_count_and_format_are_strict(self) -> None:
        self.assertEqual(
            BENCHMARK.parse_ratings("11.9/11.9/3.4\n11.8/11.8/3.4\n", 2),
            ["11.9/11.9/3.4", "11.8/11.8/3.4"],
        )
        with self.assertRaisesRegex(BENCHMARK.CorpusBenchmarkError, "expected 2"):
            BENCHMARK.parse_ratings("11.9/11.9/3.4\n", 2)
        with self.assertRaisesRegex(BENCHMARK.CorpusBenchmarkError, "malformed"):
            BENCHMARK.parse_ratings("not-a-rating\n", 1)

    def test_load_rejects_a_tampered_case_without_a_matching_digest(self) -> None:
        tampered = dict(self.document)
        tampered["cases"] = [dict(case) for case in self.document["cases"]]
        tampered["cases"][0]["rating"] = "1.0/1.0/1.0"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tampered.json"
            path.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaisesRegex(
                BENCHMARK.CorpusBenchmarkError, "digest mismatch"
            ):
                BENCHMARK.load_corpus(path)

    def test_load_rejects_a_non_object_document(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "array.json"
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(
                BENCHMARK.CorpusBenchmarkError, "root must be an object"
            ):
                BENCHMARK.load_corpus(path)

    def test_parallel_policy_requires_threads_runs_and_available_affinity(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires --parallel-threads"):
            BENCHMARK.validate_parallel_policy(
                BENCHMARK.parse_arguments(["--runs=2"])
            )
        with self.assertRaisesRegex(ValueError, "at least 2"):
            BENCHMARK.validate_parallel_policy(
                BENCHMARK.parse_arguments(["--parallel-threads=1"])
            )
        with self.assertRaisesRegex(ValueError, "cannot exceed 256"):
            BENCHMARK.validate_parallel_policy(
                BENCHMARK.parse_arguments(["--parallel-threads=257"])
            )
        with self.assertRaisesRegex(ValueError, "--runs must be positive"):
            BENCHMARK.validate_parallel_policy(
                BENCHMARK.parse_arguments(
                    ["--parallel-threads=2", "--runs=0"]
                )
            )
        with (
            mock.patch.object(BENCHMARK, "available_cpus", return_value=[2, 4]),
            self.assertRaisesRegex(ValueError, "exceeds the 2 CPUs available"),
        ):
            BENCHMARK.validate_parallel_policy(
                BENCHMARK.parse_arguments(["--parallel-threads=3"])
            )
        with mock.patch.object(
            BENCHMARK, "available_cpus", return_value=[2, 4, 6]
        ):
            self.assertEqual(
                BENCHMARK.validate_parallel_policy(
                    BENCHMARK.parse_arguments(["--parallel-threads=3"])
                ),
                [2, 4, 6],
            )

    def test_parallel_command_only_adds_the_thread_selection(self) -> None:
        rater = Path("sukaku-forge-rate")
        baseline = BENCHMARK.rater_command(rater, False)
        self.assertEqual(
            baseline,
            [str(rater), "--format=%r/%p/%d", "--input=-"],
        )
        self.assertEqual(
            BENCHMARK.rater_command(rater, False, 8),
            [*baseline, "--threads=8"],
        )
        uniqueness = BENCHMARK.rater_command(rater, True)
        self.assertEqual(
            BENCHMARK.rater_command(rater, True, 4),
            [*uniqueness, "--threads=4"],
        )
        legacy = BENCHMARK.rater_command(
            rater, False, legacy_uniqueness=True
        )
        self.assertEqual(legacy[-1], "--legacy-uniqueness")
        self.assertEqual(
            BENCHMARK.rater_command(rater, False, 4, True),
            [*legacy, "--threads=4"],
        )
        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            BENCHMARK.rater_command(rater, True, legacy_uniqueness=True)

    def test_exact_stdout_comparison_reports_first_changed_row(self) -> None:
        BENCHMARK.require_identical_stdout(
            "1.0/1.0/1.0\n2.0/2.0/2.0\n",
            "1.0/1.0/1.0\n2.0/2.0/2.0\n",
            start=7,
            reference_label="baseline",
            candidate_label="parallel",
        )
        with self.assertRaisesRegex(
            BENCHMARK.CorpusBenchmarkError,
            r"corpus row 8: baseline='2.0/2.0/2.0', parallel='3.0/3.0/3.0'",
        ):
            BENCHMARK.require_identical_stdout(
                "1.0/1.0/1.0\n2.0/2.0/2.0\n",
                "1.0/1.0/1.0\n3.0/3.0/3.0\n",
                start=7,
                reference_label="baseline",
                candidate_label="parallel",
            )
        with self.assertRaisesRegex(
            BENCHMARK.CorpusBenchmarkError, "corpus row 9"
        ):
            BENCHMARK.require_identical_stdout(
                "1.0/1.0/1.0\n2.0/2.0/2.0\n",
                "1.0/1.0/1.0\n2.0/2.0/2.0",
                start=7,
                reference_label="baseline",
                candidate_label="parallel",
            )

    def test_timing_summary_uses_median_throughput(self) -> None:
        summary = BENCHMARK.timing_summary([6.0, 4.0, 5.0], 10)
        self.assertEqual(summary["elapsed_seconds"], [6.0, 4.0, 5.0])
        self.assertEqual(summary["median_elapsed_seconds"], 5.0)
        self.assertEqual(summary["median_puzzles_per_second"], 2.0)
        with self.assertRaisesRegex(
            BENCHMARK.CorpusBenchmarkError, "must be positive"
        ):
            BENCHMARK.timing_summary([0.0], 10)

    def test_single_process_run_keeps_the_schema_one_report_shape(self) -> None:
        rating = self.document["cases"][0]["rating"]
        completed = mock.Mock(returncode=0, stdout=rating + "\n", stderr="")
        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [f"--rater={rater}", "--start=1", "--limit=1"]
            )
            with (
                mock.patch.object(BENCHMARK.subprocess, "run", return_value=completed),
                mock.patch.object(
                    BENCHMARK.time, "perf_counter", side_effect=[10.0, 12.0]
                ),
            ):
                report = BENCHMARK.run_benchmark(arguments)

        self.assertEqual(
            list(report),
            [
                "schema_version",
                "generated_at_utc",
                "corpus",
                "corpus_cases_sha256",
                "rater",
                "rater_sha256",
                "uniqueness_mode",
                "uniqueness_enabled",
                "elapsed_seconds",
                "matches",
                "results",
            ],
        )
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["uniqueness_mode"], "disabled")
        self.assertFalse(report["uniqueness_enabled"])
        self.assertNotIn("baseline", report)
        self.assertNotIn("parallel", report)

    def test_legacy_run_propagates_flag_and_report_mode(self) -> None:
        rating = self.document["cases"][0]["rating"]
        completed = mock.Mock(returncode=0, stdout=rating + "\n", stderr="")
        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--rater={rater}",
                    "--start=1",
                    "--limit=1",
                    "--legacy-uniqueness",
                ]
            )
            with (
                mock.patch.object(
                    BENCHMARK.subprocess, "run", return_value=completed
                ) as run,
                mock.patch.object(
                    BENCHMARK.time, "perf_counter", side_effect=[10.0, 12.0]
                ),
            ):
                report = BENCHMARK.run_benchmark(arguments)

        command = run.call_args.args[0]
        self.assertIn("--legacy-uniqueness", command)
        self.assertNotIn("--allow-uniqueness", command)
        self.assertEqual(report["uniqueness_mode"], "legacy")
        self.assertTrue(report["uniqueness_enabled"])

    def test_parallel_runs_alternate_and_produce_schema_two_metrics(self) -> None:
        ratings = [case["rating"] for case in self.document["cases"][:2]]
        stdout = "".join(rating + "\n" for rating in ratings)
        calls: list[list[str]] = []

        def fake_run(
            command: list[str],
            _payload: str,
            _timeout: float,
            expected_count: int,
        ) -> dict[str, object]:
            self.assertEqual(expected_count, 2)
            calls.append(list(command))
            parallel = "--threads=4" in command
            return {
                "stdout": stdout,
                "ratings": list(ratings),
                "elapsed_seconds": 1.0 if parallel else 4.0,
            }

        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--rater={rater}",
                    "--start=1",
                    "--limit=2",
                    "--parallel-threads=4",
                    "--runs=2",
                ]
            )
            with (
                mock.patch.object(BENCHMARK, "run_rater_once", side_effect=fake_run),
                mock.patch.object(
                    BENCHMARK,
                    "machine_metadata",
                    return_value={"available_cpus": 4},
                ),
            ):
                report = BENCHMARK.run_parallel_benchmark(
                    arguments, [0, 1, 2, 3]
                )

        self.assertEqual(
            ["parallel" if "--threads=4" in command else "baseline" for command in calls],
            ["baseline", "parallel", "parallel", "baseline"],
        )
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["benchmark"], "hard_corpus_parallel_throughput")
        self.assertEqual(
            report["policy"]["run_order"],
            [["baseline", "parallel"], ["parallel", "baseline"]],
        )
        self.assertTrue(report["validation"]["raw_stdout_identical"])
        self.assertEqual(report["baseline"]["elapsed_seconds"], [4.0, 4.0])
        self.assertEqual(report["parallel"]["elapsed_seconds"], [1.0, 1.0])
        self.assertEqual(report["comparison"]["speedup"], 4.0)
        self.assertEqual(report["comparison"]["parallel_efficiency"], 1.0)

    def test_parallel_runs_reject_cross_run_nondeterminism(self) -> None:
        ratings = [case["rating"] for case in self.document["cases"][:1]]
        stable = ratings[0] + "\n"
        changed = "1.0/1.0/1.0\n"
        outputs = iter([stable, stable, changed, changed])

        def fake_run(
            _command: list[str],
            _payload: str,
            _timeout: float,
            _expected_count: int,
        ) -> dict[str, object]:
            stdout = next(outputs)
            return {
                "stdout": stdout,
                "ratings": BENCHMARK.parse_ratings(stdout, 1),
                "elapsed_seconds": 1.0,
            }

        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--rater={rater}",
                    "--start=1",
                    "--limit=1",
                    "--parallel-threads=2",
                    "--runs=2",
                ]
            )
            with mock.patch.object(
                BENCHMARK, "run_rater_once", side_effect=fake_run
            ):
                with self.assertRaisesRegex(
                    BENCHMARK.CorpusBenchmarkError, "baseline run 1"
                ):
                    BENCHMARK.run_parallel_benchmark(arguments, [0, 1])


if __name__ == "__main__":
    unittest.main()
