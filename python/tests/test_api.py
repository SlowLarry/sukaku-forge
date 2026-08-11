from __future__ import annotations

import sys
import threading
import unittest
from decimal import Decimal, localcontext
from importlib.metadata import version

import sukaku_forge


SOLVED = (
    "123456789456789123789123456214365897365897214897214365"
    "531642978642978531978531642"
)
EASY = (
    "53..7....6..195....98....6.8...6...34..8.3..17...2...6."
    "6....28....419..5....8..79"
)
BUG_DEPENDENT = (
    "1.3.5..8...67.9.2.............3....7.6.......8...14..5"
    "5316...7......8....7....6.."
)
UNIQUE_LOOP_FIX_DEPENDENT = (
    "1........4.6.891...89.3...4.....5..1..7....2.6.....37"
    "..7..6......2...9.....843.5."
)
HARD = (
    "........1.....2....34..........5..6...17..3..8....9..4."
    "..6...7...8..4..9.2..3.5.."
)


class RatingTests(unittest.TestCase):
    def test_exact_tenths_and_decimal_properties(self) -> None:
        result = sukaku_forge.rate(EASY)
        self.assertEqual(result, sukaku_forge.Rating(12, 12, 12))
        self.assertEqual(result.er, Decimal("1.2"))
        self.assertEqual(result.ep, Decimal("1.2"))
        self.assertEqual(result.ed, Decimal("1.2"))
        self.assertEqual(result.as_tuple(), (Decimal("1.2"),) * 3)
        self.assertEqual(str(result), "1.2/1.2/1.2")

    def test_rating_is_immutable(self) -> None:
        result = sukaku_forge.rate(SOLVED)
        with self.assertRaises((AttributeError, TypeError)):
            result.er_tenths = 99  # type: ignore[misc]

    def test_tenths_fields_are_validated(self) -> None:
        with self.assertRaises(TypeError):
            sukaku_forge.Rating(True, 12, 12)
        with self.assertRaises(ValueError):
            sukaku_forge.Rating(-1, 12, 12)
        with self.assertRaises(ValueError):
            sukaku_forge.Rating(65_536, 12, 12)

    def test_decimal_properties_ignore_the_callers_rounding_context(self) -> None:
        result = sukaku_forge.Rating(119, 118, 34)
        with localcontext() as context:
            context.prec = 1
            self.assertEqual(
                result.as_tuple(),
                (Decimal("11.9"), Decimal("11.8"), Decimal("3.4")),
            )
            self.assertEqual(str(result), "11.9/11.8/3.4")


class ClassicRaterTests(unittest.TestCase):
    def test_properties_and_uniqueness_opt_in(self) -> None:
        default = sukaku_forge.ClassicRater()
        opted_in = sukaku_forge.ClassicRater(allow_uniqueness=True)
        legacy = sukaku_forge.ClassicRater(legacy_uniqueness=True)
        self.assertEqual(default.threads, 1)
        self.assertFalse(default.allow_uniqueness)
        self.assertFalse(default.legacy_uniqueness)
        self.assertTrue(opted_in.allow_uniqueness)
        self.assertFalse(opted_in.legacy_uniqueness)
        self.assertFalse(legacy.allow_uniqueness)
        self.assertTrue(legacy.legacy_uniqueness)
        self.assertEqual(default.rate(BUG_DEPENDENT).er_tenths, 71)
        self.assertEqual(opted_in.rate(BUG_DEPENDENT).er_tenths, 57)

    def test_legacy_uniqueness_reproduces_the_unique_loop_defect(self) -> None:
        self.assertEqual(
            sukaku_forge.rate(
                UNIQUE_LOOP_FIX_DEPENDENT, allow_uniqueness=True
            ),
            sukaku_forge.Rating(73, 12, 12),
        )
        self.assertEqual(
            sukaku_forge.rate(
                UNIQUE_LOOP_FIX_DEPENDENT, legacy_uniqueness=True
            ),
            sukaku_forge.Rating(83, 12, 12),
        )
        self.assertEqual(
            sukaku_forge.rate_many(
                [UNIQUE_LOOP_FIX_DEPENDENT], legacy_uniqueness=True
            ),
            [sukaku_forge.Rating(83, 12, 12)],
        )

    def test_uniqueness_modes_are_mutually_exclusive(self) -> None:
        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            sukaku_forge.ClassicRater(
                allow_uniqueness=True, legacy_uniqueness=True
            )

        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            sukaku_forge.rate(
                EASY, allow_uniqueness=True, legacy_uniqueness=True
            )

        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            sukaku_forge._native._ClassicRater(True, True)

    def test_uniqueness_mode_types_are_validated(self) -> None:
        for keyword in ("allow_uniqueness", "legacy_uniqueness"):
            with self.subTest(keyword=keyword):
                with self.assertRaises(TypeError):
                    sukaku_forge.ClassicRater(**{keyword: 1})

    def test_parallel_batch_preserves_order_and_matches_single(self) -> None:
        puzzles = [EASY, SOLVED, BUG_DEPENDENT, EASY]
        rater = sukaku_forge.ClassicRater(threads=4)
        self.assertEqual(
            rater.rate_many(iter(puzzles)),
            [rater.rate(puzzle) for puzzle in puzzles],
        )

    def test_python_input_contract_matches_the_rust_boundary(self) -> None:
        expected = sukaku_forge.rate(EASY)
        self.assertEqual(sukaku_forge.rate(f"  {EASY}\r\n"), expected)
        self.assertEqual(sukaku_forge.rate(EASY.replace(".", "0")), expected)

    def test_empty_batch_returns_empty_list(self) -> None:
        self.assertEqual(sukaku_forge.rate_many([], threads=4), [])

    def test_batch_error_uses_earliest_zero_based_index(self) -> None:
        rater = sukaku_forge.ClassicRater(threads=4)
        with self.assertRaises(sukaku_forge.InvalidPuzzleError) as caught:
            rater.rate_many([EASY, "." * 80, "." * 79])
        self.assertEqual(caught.exception.index, 1)
        self.assertIn("got 80", caught.exception.detail)
        self.assertEqual(
            str(caught.exception),
            f"puzzle at index 1: {caught.exception.detail}",
        )

    def test_single_error_has_no_batch_index(self) -> None:
        with self.assertRaises(sukaku_forge.InvalidPuzzleError) as caught:
            sukaku_forge.rate("." * 80)
        self.assertIsNone(caught.exception.index)
        self.assertIn("got 80", str(caught.exception))

    def test_thread_count_contract(self) -> None:
        for invalid in (0, 257, -1):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    sukaku_forge.ClassicRater(threads=invalid)
        for invalid in (True, 1.0, "2"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(TypeError):
                    sukaku_forge.ClassicRater(threads=invalid)  # type: ignore[arg-type]

    def test_non_string_inputs_report_their_position(self) -> None:
        with self.assertRaisesRegex(TypeError, "index 1"):
            sukaku_forge.rate_many([EASY, None])  # type: ignore[list-item]

    def test_a_single_string_is_not_treated_as_a_batch(self) -> None:
        with self.assertRaisesRegex(TypeError, "single str"):
            sukaku_forge.rate_many(EASY)

    def test_public_metadata_and_error_hierarchy(self) -> None:
        self.assertEqual(sukaku_forge.MAX_THREADS, 256)
        self.assertRegex(sukaku_forge.__version__, r"^\d+\.\d+\.\d+")
        self.assertEqual(sukaku_forge.__version__, version("sukaku-forge"))
        self.assertTrue(issubclass(sukaku_forge.InvalidPuzzleError, ValueError))
        self.assertTrue(
            issubclass(sukaku_forge.InvalidPuzzleError, sukaku_forge.RaterError)
        )
        self.assertTrue(issubclass(sukaku_forge.RaterError, RuntimeError))
        self.assertTrue(issubclass(sukaku_forge.RaterError, sukaku_forge.SukakuForgeError))

    def test_native_work_releases_the_gil(self) -> None:
        # Suppress an ordinary interpreter timeslice between signaling the
        # worker and entering Rust. The worker can then progress before the
        # call returns only if native rate_many releases the GIL.
        ready = threading.Event()
        start = threading.Event()
        progressed = threading.Event()

        def python_worker() -> None:
            ready.set()
            start.wait()
            progressed.set()

        worker = threading.Thread(target=python_worker)
        worker.start()
        self.assertTrue(ready.wait(timeout=2))
        previous_interval = sys.getswitchinterval()
        try:
            sys.setswitchinterval(100.0)
            start.set()
            sukaku_forge.rate_many([HARD], threads=1)
            self.assertTrue(progressed.is_set())
        finally:
            sys.setswitchinterval(previous_interval)
            start.set()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()
