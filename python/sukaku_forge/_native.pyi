"""Types for the private native extension."""

from typing import Final

MAX_THREADS: Final[int]
__version__: Final[str]

class _NativeInvalidPuzzleError(Exception): ...

class _ClassicRater:
    def __init__(
        self,
        allow_uniqueness: bool = False,
        legacy_uniqueness: bool = False,
    ) -> None: ...
    @property
    def allow_uniqueness(self) -> bool: ...
    @property
    def legacy_uniqueness(self) -> bool: ...
    def rate(self, puzzle: str) -> tuple[int, int, int]: ...
    def rate_many(
        self, puzzles: list[str], threads: int
    ) -> list[tuple[int, int, int]]: ...
