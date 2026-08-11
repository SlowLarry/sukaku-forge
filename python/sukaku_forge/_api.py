"""Stable, typed Python facade over the private native extension."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from . import _native

MAX_THREADS: Final[int] = _native.MAX_THREADS
__version__: Final[str] = _native.__version__


def _tenths_to_decimal(value: int) -> Decimal:
    """Construct one-decimal-place values independently of decimal context."""

    return Decimal(f"{value // 10}.{value % 10}")


class SukakuForgeError(Exception):
    """Base class for errors raised by Sukaku Forge itself."""


class RaterError(RuntimeError, SukakuForgeError):
    """Raised when the native rating engine cannot complete requested work."""


class InvalidPuzzleError(ValueError, RaterError):
    """Raised when a value grid cannot be rated.

    ``index`` is the zero-based position for a failing item passed to
    :meth:`ClassicRater.rate_many`; it is ``None`` for a single puzzle.
    ``detail`` contains the native parser or rater diagnostic without the
    batch-position prefix.
    """

    index: int | None
    detail: str

    def __init__(self, detail: str, *, index: int | None = None) -> None:
        self.index = index
        self.detail = detail
        message = detail if index is None else f"puzzle at index {index}: {detail}"
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class Rating:
    """Exact SE rating (ER), pearl rating (EP), and diamond rating (ED).

    The ``*_tenths`` fields are exact integers. The shorter properties return
    exact :class:`~decimal.Decimal` values and never pass through binary
    floating point.
    """

    er_tenths: int
    ep_tenths: int
    ed_tenths: int

    def __post_init__(self) -> None:
        for name in ("er_tenths", "ep_tenths", "ed_tenths"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an int")
            if not 0 <= value <= 65_535:
                raise ValueError(f"{name} must be between 0 and 65535, got {value}")

    def __str__(self) -> str:
        return f"{self.er}/{self.ep}/{self.ed}"

    def as_tuple(self) -> tuple[Decimal, Decimal, Decimal]:
        """Return ``(ER, EP, ED)`` as exact decimal values."""

        return self.er, self.ep, self.ed

    @property
    def er(self) -> Decimal:
        """Overall SE rating as an exact decimal."""

        return _tenths_to_decimal(self.er_tenths)

    @property
    def ep(self) -> Decimal:
        """Pearl rating as an exact decimal."""

        return _tenths_to_decimal(self.ep_tenths)

    @property
    def ed(self) -> Decimal:
        """Diamond rating as an exact decimal."""

        return _tenths_to_decimal(self.ed_tenths)


class ClassicRater:
    """Reusable native classic 9x9 Sudoku rater.

    Args:
        threads: Worker count for :meth:`rate_many`, from 1 through 256.
        allow_uniqueness: Enable the corrected Unique Loop and BUG
            implementations. These techniques are disabled by default because
            they assume exactly one solution.
        legacy_uniqueness: Enable the original SE 1.2.1 implementations of
            Unique Loops and BUG, including their known legacy behavior.
            Mutually exclusive with ``allow_uniqueness``.
    """

    __slots__ = ("_native", "_threads")

    def __init__(
        self,
        *,
        threads: int = 1,
        allow_uniqueness: bool = False,
        legacy_uniqueness: bool = False,
    ) -> None:
        self._threads = _validate_threads(threads)
        if not isinstance(allow_uniqueness, bool):
            raise TypeError("allow_uniqueness must be a bool")
        if not isinstance(legacy_uniqueness, bool):
            raise TypeError("legacy_uniqueness must be a bool")
        if allow_uniqueness and legacy_uniqueness:
            raise ValueError(
                "allow_uniqueness and legacy_uniqueness are mutually exclusive"
            )
        self._native = _native._ClassicRater(
            allow_uniqueness, legacy_uniqueness
        )

    @property
    def threads(self) -> int:
        """Configured batch worker count."""

        return self._threads

    @property
    def allow_uniqueness(self) -> bool:
        """Whether the corrected uniqueness mode was selected."""

        return self._native.allow_uniqueness

    @property
    def legacy_uniqueness(self) -> bool:
        """Whether legacy uniqueness-dependent implementations are enabled."""

        return self._native.legacy_uniqueness

    def rate(self, puzzle: str) -> Rating:
        """Rate one 81-character value grid."""

        if not isinstance(puzzle, str):
            raise TypeError("puzzle must be a str")
        try:
            return Rating(*self._native.rate(puzzle))
        except _native._NativeInvalidPuzzleError as error:
            _, detail = _native_error_args(error)
            raise InvalidPuzzleError(detail) from None
        except RuntimeError as error:
            raise RaterError(str(error)) from None

    def rate_many(self, puzzles: Iterable[str]) -> list[Rating]:
        """Rate a batch in input order, using the configured worker count.

        The iterable is materialized before native work starts. An empty
        iterable returns ``[]``. If several inputs are invalid, the exception
        identifies the earliest input position deterministically.
        """

        if isinstance(puzzles, str):
            raise TypeError("puzzles must be an iterable of str, not a single str")
        try:
            materialized = list(puzzles)
        except TypeError:
            raise TypeError("puzzles must be an iterable of str") from None
        for index, puzzle in enumerate(materialized):
            if not isinstance(puzzle, str):
                raise TypeError(f"puzzle at index {index} must be a str")
        if not materialized:
            return []
        try:
            return [
                Rating(*native_rating)
                for native_rating in self._native.rate_many(
                    materialized, self._threads
                )
            ]
        except _native._NativeInvalidPuzzleError as error:
            index, detail = _native_error_args(error)
            raise InvalidPuzzleError(detail, index=index) from None
        except RuntimeError as error:
            raise RaterError(str(error)) from None


def rate(
    puzzle: str,
    *,
    allow_uniqueness: bool = False,
    legacy_uniqueness: bool = False,
) -> Rating:
    """Rate one classic 9x9 puzzle with a short-lived native rater."""

    return ClassicRater(
        allow_uniqueness=allow_uniqueness,
        legacy_uniqueness=legacy_uniqueness,
    ).rate(puzzle)


def rate_many(
    puzzles: Iterable[str],
    *,
    threads: int = 1,
    allow_uniqueness: bool = False,
    legacy_uniqueness: bool = False,
) -> list[Rating]:
    """Rate an ordered batch with a short-lived native rater."""

    return ClassicRater(
        threads=threads,
        allow_uniqueness=allow_uniqueness,
        legacy_uniqueness=legacy_uniqueness,
    ).rate_many(puzzles)


def _validate_threads(threads: int) -> int:
    if isinstance(threads, bool) or not isinstance(threads, int):
        raise TypeError("threads must be an int")
    if not 1 <= threads <= MAX_THREADS:
        raise ValueError(f"threads must be between 1 and {MAX_THREADS}, got {threads}")
    return threads


def _native_error_args(error: BaseException) -> tuple[int | None, str]:
    try:
        index, detail = error.args
    except (TypeError, ValueError):
        return None, str(error)
    return index, str(detail)
