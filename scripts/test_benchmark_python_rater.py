#!/usr/bin/env python3
"""Focused tests for benchmark-python-rater.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("benchmark-python-rater.py")
SPEC = importlib.util.spec_from_file_location("benchmark_python_rater", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


class FakeRating:
    def __init__(self, value: str) -> None:
        self.value = value

    def __str__(self) -> str:
        return self.value


class FakeClassicRater:
    instances: list["FakeClassicRater"] = []

    def __init__(
        self,
        *,
        threads: int,
        allow_uniqueness: bool,
        legacy_uniqueness: bool,
    ) -> None:
        self.threads = threads
        self.allow_uniqueness = allow_uniqueness
        self.legacy_uniqueness = legacy_uniqueness
        self.calls: list[list[str]] = []
        self.__class__.instances.append(self)

    def rate_many(self, puzzles: list[str]) -> list[FakeRating]:
        self.calls.append(list(puzzles))
        return [FakeRating("1.0/1.0/1.0") for _ in puzzles]


class PythonRaterBenchmarkTests(unittest.TestCase):
    def test_argument_defaults_and_cli_command(self) -> None:
        arguments = BENCHMARK.parse_arguments([])
        self.assertEqual(arguments.start, 1)
        self.assertEqual(arguments.limit, 10)
        self.assertEqual(arguments.threads, 1)
        self.assertEqual(arguments.runs, 3)
        self.assertEqual(arguments.cli_timeout, 1800.0)
        self.assertEqual(
            BENCHMARK.cli_command(Path("rate"), 4, False),
            ["rate", "--format=%r/%p/%d", "--input=-", "--threads=4"],
        )
        self.assertEqual(
            BENCHMARK.cli_command(Path("rate"), 4, True)[-1],
            "--allow-uniqueness",
        )
        self.assertEqual(
            BENCHMARK.cli_command(Path("rate"), 4, False, True)[-1],
            "--legacy-uniqueness",
        )
        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            BENCHMARK.cli_command(Path("rate"), 4, True, True)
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

    def test_corpus_and_slice_validation_match_the_retained_corpus(self) -> None:
        document = BENCHMARK.load_corpus(BENCHMARK.DEFAULT_CORPUS)
        selected = BENCHMARK.select_cases(document, 1, 2)
        self.assertEqual(
            [case["rating"] for case in selected],
            ["11.9/11.9/3.4", "11.9/11.9/3.4"],
        )
        with self.assertRaisesRegex(ValueError, "positive"):
            BENCHMARK.select_cases(document, 0, 1)
        with self.assertRaisesRegex(ValueError, "corpus has 972"):
            BENCHMARK.select_cases(document, 972, 2)

    def test_policy_rejects_invalid_threads_runs_timeout_and_affinity(self) -> None:
        for value in (0, 257):
            with self.subTest(threads=value), self.assertRaisesRegex(
                ValueError, "between 1 and 256"
            ):
                BENCHMARK.validate_policy(
                    BENCHMARK.parse_arguments([f"--threads={value}"])
                )
        with self.assertRaisesRegex(ValueError, "--runs must be positive"):
            BENCHMARK.validate_policy(BENCHMARK.parse_arguments(["--runs=0"]))
        with self.assertRaisesRegex(ValueError, "--cli-timeout must be positive"):
            BENCHMARK.validate_policy(
                BENCHMARK.parse_arguments(["--cli-timeout=0"])
            )
        with (
            mock.patch.object(BENCHMARK, "available_cpus", return_value=[2, 4]),
            self.assertRaisesRegex(ValueError, "exceeds the 2 CPUs available"),
        ):
            BENCHMARK.validate_policy(
                BENCHMARK.parse_arguments(["--threads=3"])
            )
        with mock.patch.object(
            BENCHMARK, "available_cpus", return_value=[2, 4, 6]
        ):
            self.assertEqual(
                BENCHMARK.validate_policy(
                    BENCHMARK.parse_arguments(["--threads=3"])
                ),
                [2, 4, 6],
            )

    def test_cli_and_python_rating_parsing_requires_complete_exact_output(self) -> None:
        expected = ["1.0/1.0/1.0", "2.5/2.0/1.2"]
        self.assertEqual(
            BENCHMARK.parse_cli_ratings("\n".join(expected) + "\n", 2),
            expected,
        )
        self.assertEqual(
            BENCHMARK.format_python_ratings(
                [FakeRating(value) for value in expected], 2
            ),
            expected,
        )
        with self.assertRaisesRegex(
            BENCHMARK.PythonRaterBenchmarkError, "expected 2"
        ):
            BENCHMARK.parse_cli_ratings(expected[0] + "\n", 2)
        with self.assertRaisesRegex(
            BENCHMARK.PythonRaterBenchmarkError, "malformed Python binding"
        ):
            BENCHMARK.format_python_ratings([FakeRating("not-a-rating")], 1)
        with self.assertRaisesRegex(
            BENCHMARK.PythonRaterBenchmarkError, "not ratings"
        ):
            BENCHMARK.format_python_ratings("1.0/1.0/1.0", 1)

    def test_exact_equality_reports_the_first_changed_corpus_row(self) -> None:
        BENCHMARK.require_identical_ratings(
            ["1.0/1.0/1.0"],
            ["1.0/1.0/1.0"],
            start=9,
            reference_label="CLI",
            candidate_label="Python",
        )
        with self.assertRaisesRegex(
            BENCHMARK.PythonRaterBenchmarkError,
            r"corpus row 10: CLI='2.0/2.0/2.0', Python='3.0/3.0/3.0'",
        ):
            BENCHMARK.require_identical_ratings(
                ["1.0/1.0/1.0", "2.0/2.0/2.0"],
                ["1.0/1.0/1.0", "3.0/3.0/3.0"],
                start=9,
                reference_label="CLI",
                candidate_label="Python",
            )

    def test_cli_runner_mocks_a_fresh_subprocess_and_timer(self) -> None:
        completed = SimpleNamespace(
            returncode=0, stdout="1.0/1.0/1.0\n", stderr=""
        )
        with (
            mock.patch.object(BENCHMARK.subprocess, "run", return_value=completed) as run,
            mock.patch.object(
                BENCHMARK.time, "perf_counter", side_effect=[10.0, 12.5]
            ),
        ):
            result = BENCHMARK.run_cli_once(
                ["rate", "--input=-"], "puzzle\n", 7.0, 1
            )
        self.assertEqual(result["elapsed_seconds"], 2.5)
        self.assertEqual(result["ratings"], ["1.0/1.0/1.0"])
        run.assert_called_once_with(
            ["rate", "--input=-"],
            input="puzzle\n",
            text=True,
            stdout=BENCHMARK.subprocess.PIPE,
            stderr=BENCHMARK.subprocess.PIPE,
            timeout=7.0,
            check=False,
        )

    def test_python_runner_mocks_native_rate_many_and_timer(self) -> None:
        rater = mock.Mock()
        rater.rate_many.return_value = [FakeRating("1.0/1.0/1.0")]
        with mock.patch.object(
            BENCHMARK.time, "perf_counter", side_effect=[20.0, 20.25]
        ):
            result = BENCHMARK.run_python_once(rater, ["puzzle"], 1)
        self.assertEqual(result["elapsed_seconds"], 0.25)
        self.assertEqual(result["ratings"], ["1.0/1.0/1.0"])
        rater.rate_many.assert_called_once_with(["puzzle"])

    def test_missing_native_package_has_an_actionable_error(self) -> None:
        missing = ModuleNotFoundError("No module named 'sukaku_forge'")
        with (
            mock.patch.object(BENCHMARK.importlib, "import_module", side_effect=missing),
            self.assertRaisesRegex(
                BENCHMARK.PythonRaterBenchmarkError, "maturin develop"
            ),
        ):
            BENCHMARK.load_python_binding()

    def test_binding_metadata_hashes_public_facade_and_native_extension(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package_file = root / "__init__.py"
            facade_file = root / "_api.py"
            native_file = root / "_native.pyd"
            package_file.write_bytes(b"package")
            facade_file.write_bytes(b"facade")
            native_file.write_bytes(b"native")
            metadata = BENCHMARK.binding_metadata(
                SimpleNamespace(__file__=package_file, __version__="0.8.0"),
                SimpleNamespace(__file__=facade_file),
                SimpleNamespace(__file__=native_file),
            )
            self.assertEqual(metadata["version"], "0.8.0")
            self.assertEqual(
                metadata["package_module_sha256"], BENCHMARK.sha256(package_file)
            )
            self.assertEqual(
                metadata["facade_module_sha256"], BENCHMARK.sha256(facade_file)
            )
            self.assertEqual(
                metadata["native_extension_sha256"], BENCHMARK.sha256(native_file)
            )

    def test_paired_runs_alternate_and_build_median_ratio_report(self) -> None:
        rating = "1.0/1.0/1.0"
        case = {"expanded_minlex": "." * 81, "rating": rating}
        document = {"cases_sha256": "a" * 64, "cases": [case]}
        calls: list[str] = []

        def fake_cli(*_arguments: object) -> dict[str, object]:
            calls.append("cli")
            return {"ratings": [rating], "elapsed_seconds": 4.0}

        def fake_python(*_arguments: object) -> dict[str, object]:
            calls.append("python")
            return {"ratings": [rating], "elapsed_seconds": 1.0}

        FakeClassicRater.instances.clear()
        package = SimpleNamespace(ClassicRater=FakeClassicRater)
        facade = SimpleNamespace()
        native = SimpleNamespace()
        with tempfile.TemporaryDirectory() as directory:
            corpus = Path(directory) / "corpus.json"
            corpus.write_text("test corpus", encoding="ascii")
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--corpus={corpus}",
                    f"--rater={rater}",
                    "--limit=1",
                    "--threads=2",
                    "--runs=2",
                    "--allow-uniqueness",
                ]
            )
            with (
                mock.patch.object(BENCHMARK, "load_corpus", return_value=document),
                mock.patch.object(
                    BENCHMARK,
                    "load_python_binding",
                    return_value=(package, facade, native),
                ),
                mock.patch.object(BENCHMARK, "run_cli_once", side_effect=fake_cli),
                mock.patch.object(
                    BENCHMARK, "run_python_once", side_effect=fake_python
                ),
                mock.patch.object(
                    BENCHMARK,
                    "binding_metadata",
                    return_value={"version": "0.8.0", "native_extension_sha256": "b" * 64},
                ),
                mock.patch.object(
                    BENCHMARK,
                    "machine_metadata",
                    return_value={"available_cpus": 2},
                ),
            ):
                report = BENCHMARK.run_benchmark(arguments, [0, 1])

        self.assertEqual(calls, ["cli", "python", "python", "cli"])
        self.assertEqual(
            report["policy"]["run_order"],
            [["cli", "python"], ["python", "cli"]],
        )
        self.assertEqual(report["policy"]["cli_timeout_seconds"], 1800.0)
        self.assertEqual(len(FakeClassicRater.instances), 1)
        self.assertEqual(FakeClassicRater.instances[0].threads, 2)
        self.assertTrue(FakeClassicRater.instances[0].allow_uniqueness)
        self.assertFalse(FakeClassicRater.instances[0].legacy_uniqueness)
        self.assertEqual(report["policy"]["uniqueness_mode"], "corrected")
        self.assertTrue(report["policy"]["uniqueness_enabled"])
        self.assertEqual(report["cli"]["median_elapsed_seconds"], 4.0)
        self.assertEqual(report["python"]["median_elapsed_seconds"], 1.0)
        self.assertEqual(
            report["comparison"]["python_to_cli_ratio_of_medians"], 0.25
        )
        self.assertEqual(report["comparison"]["python_speedup_from_medians"], 4.0)
        self.assertEqual(
            report["comparison"]["paired_python_to_cli_ratios"], [0.25, 0.25]
        )
        self.assertEqual(
            report["comparison"]["median_paired_python_to_cli_ratio"], 0.25
        )
        self.assertEqual(
            report["comparison"]["median_paired_python_overhead_percent"], -75.0
        )
        self.assertTrue(report["validation"]["exact_ordered_ratings_identical"])
        self.assertEqual(report["validation"]["rating_count"], 1)

    def test_legacy_mode_reaches_cli_and_python_rater(self) -> None:
        rating = "1.0/1.0/1.0"
        case = {"expanded_minlex": "." * 81, "rating": rating}
        document = {"cases_sha256": "a" * 64, "cases": [case]}
        observed_commands: list[list[str]] = []

        def fake_cli(command: list[str], *_arguments: object) -> dict[str, object]:
            observed_commands.append(list(command))
            return {"ratings": [rating], "elapsed_seconds": 1.0}

        def fake_python(*_arguments: object) -> dict[str, object]:
            return {"ratings": [rating], "elapsed_seconds": 1.0}

        FakeClassicRater.instances.clear()
        package = SimpleNamespace(ClassicRater=FakeClassicRater)
        with tempfile.TemporaryDirectory() as directory:
            corpus = Path(directory) / "corpus.json"
            corpus.write_text("test corpus", encoding="ascii")
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--corpus={corpus}",
                    f"--rater={rater}",
                    "--limit=1",
                    "--runs=1",
                    "--legacy-uniqueness",
                ]
            )
            with (
                mock.patch.object(BENCHMARK, "load_corpus", return_value=document),
                mock.patch.object(
                    BENCHMARK,
                    "load_python_binding",
                    return_value=(package, SimpleNamespace(), SimpleNamespace()),
                ),
                mock.patch.object(BENCHMARK, "run_cli_once", side_effect=fake_cli),
                mock.patch.object(
                    BENCHMARK, "run_python_once", side_effect=fake_python
                ),
                mock.patch.object(
                    BENCHMARK,
                    "binding_metadata",
                    return_value={"version": "0.8.0"},
                ),
                mock.patch.object(
                    BENCHMARK,
                    "machine_metadata",
                    return_value={"available_cpus": 1},
                ),
            ):
                report = BENCHMARK.run_benchmark(arguments, [0])

        self.assertEqual(len(FakeClassicRater.instances), 1)
        instance = FakeClassicRater.instances[0]
        self.assertFalse(instance.allow_uniqueness)
        self.assertTrue(instance.legacy_uniqueness)
        self.assertIn("--legacy-uniqueness", observed_commands[0])
        self.assertNotIn("--allow-uniqueness", observed_commands[0])
        self.assertEqual(report["policy"]["uniqueness_mode"], "legacy")
        self.assertTrue(report["policy"]["uniqueness_enabled"])

    def test_report_output_includes_throughput_and_ratio(self) -> None:
        report = {
            "results": [
                {
                    "position": 7,
                    "published_rating": "1.0/1.0/1.0",
                    "actual_rating": "1.0/1.0/1.0",
                    "matches": True,
                }
            ],
            "matches": 1,
            "validation": {"ratings_sha256": "c" * 64},
            "cli": {
                "median_elapsed_seconds": 2.0,
                "median_puzzles_per_second": 0.5,
            },
            "python": {
                "median_elapsed_seconds": 1.0,
                "median_puzzles_per_second": 1.0,
            },
            "comparison": {
                "python_to_cli_ratio_of_medians": 0.5,
                "python_speedup_from_medians": 2.0,
                "paired_python_to_cli_ratios": [0.48, 0.5, 0.52],
                "median_paired_python_to_cli_ratio": 0.5,
                "median_paired_python_overhead_percent": -50.0,
            },
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            BENCHMARK.print_report(report)
        rendered = output.getvalue()
        self.assertIn("CLI median=2.000s (0.500 puzzles/s)", rendered)
        self.assertIn("Python median=1.000s (1.000 puzzles/s)", rendered)
        self.assertIn("Python/CLI ratio of medians=0.500x", rendered)
        self.assertIn("median paired ratio=0.500x (-50.0%)", rendered)


if __name__ == "__main__":
    unittest.main()
