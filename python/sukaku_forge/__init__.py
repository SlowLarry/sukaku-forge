"""Fast, deterministic corrected SE 1.2.1-derived Sudoku ratings."""

from ._api import (
    MAX_THREADS,
    ClassicRater,
    InvalidPuzzleError,
    RaterError,
    Rating,
    SukakuForgeError,
    __version__,
    rate,
    rate_many,
)

__all__ = [
    "MAX_THREADS",
    "ClassicRater",
    "InvalidPuzzleError",
    "RaterError",
    "Rating",
    "SukakuForgeError",
    "__version__",
    "rate",
    "rate_many",
]
