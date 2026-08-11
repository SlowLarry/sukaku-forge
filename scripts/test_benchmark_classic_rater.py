#!/usr/bin/env python3
"""Policy and parser tests for benchmark-classic-rater.py."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("benchmark-classic-rater.py")
SPEC = importlib.util.spec_from_file_location("benchmark_classic_rater", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


class EmbeddedCaseTests(unittest.TestCase):
    def test_cases_are_named_classic_grids_with_frozen_ratings(self) -> None:
        identifiers = set()
        protected = []
        for case in BENCHMARK.CASES:
            self.assertNotIn(case["id"], identifiers)
            identifiers.add(case["id"])
            self.assertEqual(len(case["puzzle"]), 81)
            self.assertTrue(set(case["puzzle"]) <= set(".0123456789"))
            self.assertIsNotNone(
                BENCHMARK.RATING_PATTERN.fullmatch(case["expected_rating"])
            )
            if case.get("major_milestone_only"):
                protected.append(case)
        self.assertEqual(len(protected), 1)
        self.assertEqual(protected[0]["id"], BENCHMARK.PROTECTED_CASE_ID)
        self.assertNotIn(BENCHMARK.PROTECTED_CASE_ID, BENCHMARK.DEFAULT_CASE_IDS)


class ProtectedPolicyTests(unittest.TestCase):
    def protected_arguments(self, *extra: str):
        return BENCHMARK.parse_arguments(
            [
                "--case",
                BENCHMARK.PROTECTED_CASE_ID,
                "--runs",
                "1",
                "--copies",
                "1",
                "--warmup",
                "0",
                *extra,
            ]
        )

    def test_exact_selection_authorization_and_one_shot_are_required(self) -> None:
        arguments = self.protected_arguments("--allow-major-milestone")
        cases = BENCHMARK.selected_cases(arguments.case_ids)
        BENCHMARK.require_benchmark_policy(arguments, cases)

        arguments = self.protected_arguments()
        with self.assertRaisesRegex(ValueError, "exact --case"):
            BENCHMARK.require_benchmark_policy(
                arguments, BENCHMARK.selected_cases(arguments.case_ids)
            )

        for option, value, message in (
            ("--runs", "2", "requires --runs 1"),
            ("--copies", "2", "requires --copies 1"),
            ("--warmup", "1", "requires --warmup 0"),
        ):
            arguments = BENCHMARK.parse_arguments(
                [
                    "--case",
                    BENCHMARK.PROTECTED_CASE_ID,
                    "--allow-major-milestone",
                    "--runs",
                    "1",
                    "--copies",
                    "1",
                    "--warmup",
                    "0",
                    option,
                    value,
                ]
            )
            with self.assertRaisesRegex(ValueError, message):
                BENCHMARK.require_benchmark_policy(
                    arguments, BENCHMARK.selected_cases(arguments.case_ids)
                )

    def test_protected_case_cannot_be_mixed_or_duplicated(self) -> None:
        for selected in (
            [BENCHMARK.PROTECTED_CASE_ID, "dynamic_forcing_chain_plus_9_3"],
            [BENCHMARK.PROTECTED_CASE_ID, BENCHMARK.PROTECTED_CASE_ID],
        ):
            arguments = BENCHMARK.parse_arguments(
                [
                    *sum((["--case", identifier] for identifier in selected), []),
                    "--allow-major-milestone",
                    "--runs",
                    "1",
                    "--copies",
                    "1",
                    "--warmup",
                    "0",
                ]
            )
            with self.assertRaisesRegex(ValueError, "exact --case"):
                BENCHMARK.require_benchmark_policy(
                    arguments, BENCHMARK.selected_cases(arguments.case_ids)
                )

    def test_authorization_is_rejected_for_an_ordinary_run(self) -> None:
        arguments = BENCHMARK.parse_arguments(["--allow-major-milestone"])
        with self.assertRaisesRegex(ValueError, "valid only"):
            BENCHMARK.require_benchmark_policy(
                arguments, BENCHMARK.selected_cases(arguments.case_ids)
            )


class OutputAndCommandTests(unittest.TestCase):
    def test_legacy_fast_rater_is_a_distinct_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [
                    f"--post-rater={rater}",
                    "--rater-mode=legacy-uniqueness",
                ]
            )
            with mock.patch.object(
                BENCHMARK, "run_identification", return_value="0.8.0"
            ):
                engines = BENCHMARK.build_engines(arguments, Path("preferences"))

        self.assertEqual([engine.label for engine in engines], ["post-legacy-uniqueness"])
        self.assertFalse(engines[0].enforce_frozen_rating)
        command = engines[0].command_factory(Path("unused"))
        self.assertEqual(
            command,
            [
                str(rater.resolve()),
                "--format=%r/%p/%d",
                "--input=-",
                "--legacy-uniqueness",
            ],
        )

    def test_all_rater_mode_keeps_existing_profiles_and_adds_legacy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rater = Path(directory) / "sukaku-forge-rate"
            rater.write_bytes(b"test rater")
            arguments = BENCHMARK.parse_arguments(
                [f"--pre-rater={rater}", "--rater-mode=all"]
            )
            with mock.patch.object(
                BENCHMARK, "run_identification", return_value="0.8.0"
            ):
                engines = BENCHMARK.build_engines(arguments, Path("preferences"))

        self.assertEqual(
            [engine.label for engine in engines],
            ["pre-default", "pre-uniqueness", "pre-legacy-uniqueness"],
        )
        self.assertEqual(
            [engine.enforce_frozen_rating for engine in engines],
            [True, True, False],
        )
        self.assertEqual(
            [engine.command_factory(Path("unused"))[-1] for engine in engines],
            ["--input=-", "--allow-uniqueness", "--legacy-uniqueness"],
        )

    def test_sudokumonster_v118_metadata_pins_the_released_jar(self) -> None:
        metadata = BENCHMARK.load_metadata(BENCHMARK.SUDOKUMONSTER_V118_METADATA)
        self.assertEqual(metadata["tag_baseline"], "v1.18.1")
        self.assertEqual(
            metadata["commit"],
            "362854eea4e983017726d406ac9ee8a28909bcc7",
        )
        self.assertEqual(metadata["main_class"], "diuf.sudoku.test.serate")
        self.assertEqual(metadata["jar_size"], 636042)
        self.assertEqual(
            metadata["jar_sha256"],
            "37831647bf1727be02c159f25aefd8602918185d79d4aee73472eff40cd6736c",
        )

    def test_sudokumonster_v118_is_an_unfrozen_single_thread_comparator(self) -> None:
        arguments = BENCHMARK.parse_arguments(
            ["--sudokumonster-v118-jar", "SukakuExplainer.jar"]
        )
        jar = Path("SukakuExplainer.jar").resolve()
        with (
            mock.patch.object(BENCHMARK, "require_artifact", return_value=jar),
            mock.patch.object(
                BENCHMARK, "require_java_runtime", return_value="OpenJDK 17.0.19"
            ),
        ):
            engines = BENCHMARK.build_engines(arguments, Path("preferences"))
        self.assertEqual(len(engines), 1)
        engine = engines[0]
        self.assertEqual(engine.label, "java-sudokumonster-v118")
        self.assertFalse(engine.enforce_frozen_rating)
        self.assertEqual(engine.thread_policy, "single-threaded (--threads=1)")
        self.assertEqual(
            engine.command_factory(Path("fresh-preferences")),
            [
                "java",
                "-Xrs",
                "-Xmx500m",
                "-Djava.util.prefs.userRoot=fresh-preferences",
                "-cp",
                str(jar),
                "diuf.sudoku.test.serate",
                "--threads=1",
                "--format=%r/%p/%d",
                "--input=-",
            ],
        )

    def test_plain_and_generic_rust_ratings_are_parsed_strictly(self) -> None:
        self.assertEqual(
            BENCHMARK.parse_ratings("9.8/9.8/9.5\n", 1, "plain"),
            ["9.8/9.8/9.5"],
        )
        self.assertEqual(
            BENCHMARK.parse_ratings(
                "RESULT\t9.8\t9.8\t9.5\tER\tEP\tED\n", 1, "rust"
            ),
            ["9.8/9.8/9.5"],
        )
        with self.assertRaisesRegex(BENCHMARK.BenchmarkError, "unexpected"):
            BENCHMARK.parse_ratings("diagnostic\n9.8/9.8/9.5\n", 1, "bad")
        with self.assertRaisesRegex(BENCHMARK.BenchmarkError, "expected 2"):
            BENCHMARK.parse_ratings("9.8/9.8/9.5\n", 2, "short")

    def test_pre_post_comparison_rejects_a_rating_change_in_every_mode(self) -> None:
        before = {"rating": "8.3/1.2/1.2"}
        after = {"rating": "7.3/1.2/1.2"}
        for mode in ("default", "uniqueness", "legacy-uniqueness"):
            with self.subTest(mode=mode), self.assertRaisesRegex(
                BENCHMARK.BenchmarkError,
                rf"pre/post {mode} rating mismatch",
            ):
                BENCHMARK.require_matching_pre_post_rating(
                    "unique-rectangle", mode, before, after
                )

    def test_custom_commands_are_tokenized_without_a_shell(self) -> None:
        engine = BENCHMARK.custom_engine(
            "custom=python3 -c 'print(\"7.2/1.2/1.2\")'"
        )
        self.assertEqual(engine.label, "custom")
        self.assertEqual(
            engine.command_factory(Path("unused")),
            ["python3", "-c", 'print("7.2/1.2/1.2")'],
        )
        self.assertFalse(engine.pinned)
        self.assertFalse(engine.enforce_frozen_rating)

    def test_cpu_list_parser_handles_ranges(self) -> None:
        self.assertEqual(BENCHMARK.parse_cpu_list("0-2,5,7-8\n"), {0, 1, 2, 5, 7, 8})

    def test_timed_out_process_group_is_terminated(self) -> None:
        with self.assertRaises(BENCHMARK.BenchmarkTimeout) as caught:
            BENCHMARK.run_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                "",
                0.02,
            )
        self.assertEqual(caught.exception.timeout, 0.02)
        self.assertLess(caught.exception.elapsed, 3.0)

    def test_timeout_terminates_a_descendant_after_the_leader_exits(self) -> None:
        def process_is_running(pid: int) -> bool:
            if os.name == "nt":
                import ctypes

                process_query_limited_information = 0x1000
                still_active = 259
                handle = ctypes.windll.kernel32.OpenProcess(
                    process_query_limited_information, False, pid
                )
                if not handle:
                    return False
                try:
                    exit_code = ctypes.c_ulong()
                    if not ctypes.windll.kernel32.GetExitCodeProcess(
                        handle, ctypes.byref(exit_code)
                    ):
                        return False
                    return exit_code.value == still_active
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            return True

        descendant_pid: int | None = None
        with tempfile.TemporaryDirectory() as directory:
            pid_path = Path(directory) / "descendant.pid"
            child = (
                "import os,time; "
                f"open({str(pid_path)!r}, 'w').write(str(os.getpid())); "
                "time.sleep(30)"
            )
            leader = (
                "import subprocess,sys; "
                f"subprocess.Popen([sys.executable, '-c', {child!r}], "
                "stdout=sys.stdout, stderr=sys.stderr)"
            )
            try:
                with self.assertRaises(BENCHMARK.BenchmarkTimeout):
                    BENCHMARK.run_process([sys.executable, "-c", leader], "", 1.0)
                descendant_pid = int(pid_path.read_text(encoding="ascii"))
                deadline = time.perf_counter() + 3.0
                while process_is_running(descendant_pid) and time.perf_counter() < deadline:
                    time.sleep(0.05)
                self.assertFalse(process_is_running(descendant_pid))
            finally:
                if descendant_pid is not None and process_is_running(descendant_pid):
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/PID", str(descendant_pid), "/F"],
                            check=False,
                            capture_output=True,
                        )
                    else:
                        os.kill(descendant_pid, signal.SIGKILL)

    def test_load_average_is_optional_on_windows(self) -> None:
        with mock.patch.object(BENCHMARK.os, "getloadavg", None, create=True):
            self.assertIsNone(BENCHMARK.load_average())


if __name__ == "__main__":
    unittest.main()
