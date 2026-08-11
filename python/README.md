# Sukaku Forge for Python

`sukaku-forge` exposes the fast, corrected SE 1.2.1 classic Sudoku rater as a
native Python package. The binding calls the Rust library directly: it does not
start the command-line executable or parse subprocess output.

It requires Python 3.11 or newer.

The native Python package first shipped in `rater-v0.8.0`. That published
package does not accept `legacy_uniqueness`; the keyword is an unreleased
addition in the current source tree. The source still inherits workspace
version `0.8.0`, so a development build reports
`sukaku_forge.__version__ == "0.8.0"` until the next release is prepared.

## Install

The distribution is named `sukaku-forge`; the import package is
`sukaku_forge`. A wheel embeds the Rust rating engine. It neither needs nor
installs `sukaku-forge-rate`, and the CLI archives do not contain the Python
package.

The project is not published to PyPI. Install from a source checkout, or
download a wheel or sdist from GitHub Releases and pass its local filename to
`pip`.

### From the current source checkout

Create a virtual environment, then run from the repository root. A Rust
toolchain is required because this builds the extension locally.

```console
python -m venv .venv
```

Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or
`source .venv/bin/activate` in a POSIX shell, then install and smoke-test:

```console
python -m pip install .
python -c "import sukaku_forge; print(sukaku_forge.__version__)"
```

### From a GitHub Release wheel

Rater releases starting with `rater-v0.8.0` attach two CPython ABI-stable
wheels:

- `sukaku_forge-<version>-cp311-abi3-win_amd64.whl` for Windows x64;
- `sukaku_forge-<version>-cp311-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl`
  for manylinux2014-compatible x86_64 systems.

Download the matching wheel from
[GitHub Releases](https://github.com/SlowLarry/sukaku-forge/releases), then
install that file. A wheel install does not require Rust:

```console
python -m pip install sukaku_forge-X.Y.Z-cp311-abi3-win_amd64.whl
```

The `cp311-abi3` tag supports CPython 3.11 and newer on the named platform and
architecture. Releases also attach `sukaku_forge-<version>.tar.gz` for source
builds.

Installing the sdist builds the same native extension locally and therefore
requires Rust and normal native build tools:

```console
python -m pip install ./sukaku_forge-X.Y.Z.tar.gz
```

There are currently no prebuilt macOS, Arm, musl, or PyPy wheels. Use the
source checkout or sdist when the platform can build the Rust extension.

## Public API

Everything supported for callers is exported from `sukaku_forge`:

| Name | Contract |
| --- | --- |
| `ClassicRater(*, threads=1, allow_uniqueness=False, legacy_uniqueness=False)` | Reusable native rater; `threads` controls `rate_many`, and the two uniqueness policies are mutually exclusive. |
| `Rating` | Immutable ER/EP/ED result with exact decimal and integer-tenths views. |
| `rate(puzzle, *, allow_uniqueness=False, legacy_uniqueness=False)` | Rate one 81-character value grid with a short-lived rater. |
| `rate_many(puzzles, *, threads=1, allow_uniqueness=False, legacy_uniqueness=False)` | Materialize and rate an ordered iterable with a short-lived rater. |
| `MAX_THREADS` | Maximum accepted worker count, currently `256`. |
| `SukakuForgeError` | Base class for package-defined errors. |
| `RaterError` | Native engine or worker failure. |
| `InvalidPuzzleError` | Invalid-grid error with an optional batch `index`; also a `ValueError`. |
| `__version__` | Version inherited from the Rust workspace package. |

## Rate one puzzle

Each input is an 81-character classic 9x9 value grid. Digits `1` through `9`
are clues; `.` and `0` are empty cells.

```python
from sukaku_forge import rate

puzzle = "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79"
result = rate(puzzle)

print(repr(result.er))    # Decimal('1.2')
print(repr(result.ep))    # Decimal('1.2')
print(repr(result.ed))    # Decimal('1.2')
print(result.er_tenths)   # 12
print(result.as_tuple())  # (Decimal('1.2'), Decimal('1.2'), Decimal('1.2'))
print(str(result))        # 1.2/1.2/1.2
```

`Rating.er`, `Rating.ep`, and `Rating.ed` are exact `Decimal` values. Their
`*_tenths` counterparts are exact integers and are useful for sorting, storage,
or interchange without floating-point conversion.

ER is the maximum difficulty across the solve, EP is the maximum difficulty
through the first placement, and ED is the difficulty of the first solving
step. A completed valid grid returns `0.0/0.0/0.0`. Outer whitespace around a
puzzle string is ignored; after that trim, the grid must contain exactly 81
ASCII characters from `1`-`9`, `.` and `0`.

## Reuse a rater and rate batches

```python
from sukaku_forge import ClassicRater

puzzles = [
    "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79",
    "123456789456789123789123456214365897365897214897214365531642978642978531978531642",
]
rater = ClassicRater(threads=8)
results = rater.rate_many(puzzles)
```

`threads` accepts values from 1 through `MAX_THREADS` (`256`) and defaults to
1. It only controls independent puzzles in `rate_many`; rating one puzzle
remains single-threaded. Batch work runs inside the Rust library with the
Python interpreter lock released. Results always follow input order,
regardless of completion order, and an empty input returns `[]`.

Choose no more workers than the CPUs available to the process. If an
application already parallelizes across processes or outer worker threads,
usually set `threads=1` inside each worker to avoid CPU oversubscription.

The input may be any iterable of strings. It is materialized before native work
begins, and every entry is type-checked before the rater is called. This API
does not stream inputs or partial results. For very large or unbounded sources,
submit bounded batches rather than passing the source directly.
Native calls do not expose cancellation or a timeout; use process isolation
when an external hard deadline is required.

There is also a convenience function:

```python
from sukaku_forge import rate_many

solved = "123456789456789123789123456214365897365897214897214365531642978642978531978531642"
results = rate_many([solved, solved], threads=8)
```

For example, this rates every nonempty line in `puzzles.txt` and writes one
ordered `ER/EP/ED` record per puzzle:

```python
from pathlib import Path

from sukaku_forge import ClassicRater

source = Path("puzzles.txt")
puzzles = [
    line.strip()
    for line in source.read_text(encoding="ascii").splitlines()
    if line.strip()
]
ratings = ClassicRater(threads=4).rate_many(puzzles)
Path("ratings.txt").write_text(
    "".join(f"{rating}\n" for rating in ratings),
    encoding="ascii",
)
```

## Uniqueness-dependent techniques

Unique Loops and BUG are disabled by default because they assume that a puzzle
has exactly one solution. The corrected policy is the normal opt-in when that
condition is known:

```python
from sukaku_forge import ClassicRater

corrected = ClassicRater(allow_uniqueness=True, threads=8)
```

For comparison with ratings produced by pristine SE 1.2.1 uniqueness code,
select the legacy audit policy instead:

```python
legacy_audit = ClassicRater(legacy_uniqueness=True, threads=8)
```

`legacy_uniqueness=True` restores only the known old defects of the Unique
Loop and BUG implementations. It does not revert nested-chain, ordering, or
any other Forge correction, so it is not a general pristine-SE mode. Use it to
classify historical rating discrepancies, not as the recommended rating
policy.

`allow_uniqueness` and `legacy_uniqueness` must be actual booleans and cannot
both be true. The same keywords are accepted by `rate()` and `rate_many()`.
Reusable raters expose read-only `allow_uniqueness` and `legacy_uniqueness`
properties that report the selected alternative.

The Python API does not expose solve-path traces. Use
`sukaku-forge-rate --trace` when the CLI trace's tab-separated `STEP` and
`RESULT` records are required.

## Errors

Invalid grids raise `InvalidPuzzleError`, a subclass of both `ValueError` and
the package's `RaterError`. Native worker or runtime failures raise
`RaterError`; both derive from `SukakuForgeError`.

The package is marked with `py.typed`; its public facade has inline annotations
and its private native extension includes a stub. Type checkers therefore do
not need a separate stub package.

```python
from sukaku_forge import InvalidPuzzleError, rate_many

try:
    rate_many(["." * 80], threads=4)
except InvalidPuzzleError as error:
    print(error.index)   # 0; None for a failing rate() call
    print(error.detail)  # native parser/rater diagnostic
```

If several batch entries are invalid, `index` deterministically identifies the
earliest input position, regardless of native worker completion order. No
partial result list is returned. Non-string Python values raise `TypeError`
before native work starts. Invalid thread counts raise `TypeError` or
`ValueError`, as appropriate.

## Performance measurement

The guarded harness compares this direct native API with the standalone CLI
using the same ordered puzzles, worker count, and uniqueness policy. It starts
a fresh CLI process for each measurement, reuses one Python process and
`ClassicRater`, alternates execution order, and accepts a timing pair only
after the complete rating streams match exactly.

```console
python scripts/benchmark-python-rater.py \
  --rater target/rater/sukaku-forge-rate \
  --threads 4 --runs 3 --start 1 --limit 10 \
  --json-out target/benchmarks/python-rater-parallel-4-runs3.json
```

Append `.exe` to the rater path on Windows.

Add either `--allow-uniqueness` or `--legacy-uniqueness` to compare that policy.
The harness passes the choice identically to the CLI and Python rater, rejects
using both, and records `disabled`, `corrected`, or `legacy` in the report.

On 2026-08-09, CPython 3.13.7 on a four-logical-CPU Windows 10 host produced
these results for the first ten retained hard-corpus puzzles with uniqueness
disabled:

| Run | CLI | Python | Python / CLI |
| ---: | ---: | ---: | ---: |
| 1 | 43.793 s | 43.236 s | 0.987x |
| 2 | 55.062 s | 57.414 s | 1.043x |
| 3 | 75.520 s | 75.794 s | 1.004x |
| Median time | 55.062 s | 57.414 s | 1.043x ratio of medians |

The median of the three paired ratios is 1.004x, or 0.4% observed Python
overhead. That paired figure is more representative here because the host
slowed markedly during the sample. All six streams contained the same ten
ordered ratings (SHA-256
`131fde8854ad4db6636a1f942bf12be88fdec0cb535390b5f5c83956486ffaef`).
This is a small whole-machine batch measurement without an explicit warm-up,
not a single-puzzle latency, cross-machine, or statistically robust overhead
claim.

## Development

Create and activate a Python 3.11+ virtual environment, then install the
extension in editable development mode from the repository root:

```console
python -m venv .venv
```

Activate with `.\.venv\Scripts\Activate.ps1` in PowerShell or
`source .venv/bin/activate` in a POSIX shell, then run:

```console
python -m pip install maturin==1.14.1
python -m maturin develop --profile python --locked
python -m unittest discover -s python/tests -v
python -m pip check
```

Build a local wheel instead with:

```console
python -m maturin build --profile python --locked --out dist/python
python -m maturin sdist --out dist/python
```

The sdist command intentionally omits `--locked`; Maturin trims unrelated
workspace members, and the bundled lockfile must be allowed to update and
prune those packages during the PEP 517 source build. On a Unix-like
development shell, `make python-check` runs the API, Clippy,
distribution-validator, benchmark-harness, and environment consistency gates.

The custom `python` Cargo profile uses the same optimized rating kernel, fat
LTO, and single codegen unit as the CLI's `rater` profile. It deliberately uses
`panic = "unwind"`, allowing the binding to translate an unexpected Rust panic
into a Python exception. The standalone CLI uses `panic = "abort"` for its
maximum-throughput release profile.
