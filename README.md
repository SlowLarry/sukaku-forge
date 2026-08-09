# Sukaku Forge

Sukaku Forge is a behavior-compatible Rust reimplementation of the original
Sukaku Explainer and
[SudokuMonster v1.18.1](https://github.com/SudokuMonster/SukakuExplainer).
One React interface is shared by the Windows/Tauri and browser/WASM builds.

The project is pre-1.0. Original and Revised compatibility modes preserve the
legacy producer and rating order, while the Forge search policy is an explicit
boundary for future techniques and optimizations.

## Current status

| Area | Current state |
| --- | --- |
| Rust workspace and command-line tools | `0.7.0`, Rust 1.85 minimum, edition 2024 |
| Fast Classic rater | Corrected SE 1.2.1-derived schedule, uniqueness off by default, deterministic stdin batch parallelism in the current unreleased source |
| Native Python fast rater | Unreleased PyO3 binding for Python 3.11+, with exact ratings and deterministic in-process batch parallelism |
| Shared GUI | `0.5.0`, React 19, Tauri 2, Rust/WASM Worker, application protocol v3 |
| Compatibility | Exact ordered regression/oracle gates for the currently ported Classic and supported variant paths; full 1.0 Java parity is not yet declared |

The `--threads` batch scheduler and Python package were added after the
`rater-v0.7.0` tag. The current source, CLI, and Python `__version__` still
report workspace version `0.7.0`, but published `rater-v0.7.0` assets contain
neither feature. They will first appear in a subsequent rater release.

### What happens next

Commit, push, review, and merge this feature before creating a release tag.
After it lands on `main`, prepare a separate version bump—`0.8.0` is the
natural next rater version—then tag that exact commit as `rater-v0.8.0`. Do not
tag the current `0.7.0` feature tree: the existing `rater-v0.7.0` predates both
features, and the release workflow requires the tag and workspace versions to
match. See the [release checklist](docs/RELEASING.md) for the exact commands
and gates.

## Downloads

The browser build is deployed at
[slowlarry.github.io/sukaku-forge](https://slowlarry.github.io/sukaku-forge/).

Windows `.exe` and `.msi` packages are built by the
[Windows desktop workflow](https://github.com/SlowLarry/sukaku-forge/actions/workflows/windows-desktop.yml).
GUI version tags (`v<version>`) publish combined GitHub Releases after the
tagged desktop build and headless-rater validation succeed. Rater-only tags
(`rater-v<version>`) publish portable Windows x64 MSVC and static Linux x64
musl CLI archives, CPython 3.11+ ABI-stable wheels for Windows x64 and
manylinux2014 x86_64, a Python source distribution, and SHA-256 checksums for
all five artifacts. See
[GitHub Releases](https://github.com/SlowLarry/sukaku-forge/releases).

The rater artifact set is:

- `sukaku-forge-rate-<version>-x86_64-pc-windows-msvc.zip`;
- `sukaku-forge-rate-<version>-x86_64-unknown-linux-musl.tar.gz`;
- `sukaku_forge-<version>-cp311-abi3-win_amd64.whl`;
- `sukaku_forge-<version>-cp311-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl`;
- `sukaku_forge-<version>.tar.gz`;
- `sukaku-forge-rate-<version>-SHA256SUMS.txt`, covering the five files above.

Current development packages are unsigned and may trigger Windows SmartScreen.

## Fast Classic rater

`sukaku-forge-rate` is the focused, GUI-less rater for ordinary 9x9 Classic
Sudoku. It uses compile-time Classic geometry, fixed candidate caches, reusable
chain-search storage, and the frozen corrected compatibility schedule.

### Build profiles

The Make targets require GNU Make and a POSIX-compatible shell. On Windows,
use Git Bash, MSYS2, or WSL, or run the equivalent Cargo commands from the
Makefile directly.

```sh
# Portable optimized build used for release artifacts
make build-rater
target/rater/sukaku-forge-rate PUZZLE81

# Host-tuned local build; never distributed
make build-rater-native
target/rater-native/rater/sukaku-forge-rate < puzzles.txt
```

On Windows, append `.exe` to the executable paths. `build-rater-native` adds
`target-cpu=native` and writes to a separate target directory so it cannot
replace the portable build.

### Command-line usage

```text
sukaku-forge-rate [--format=FORMAT] [--input=-] [--threads=N] [--allow-uniqueness] [PUZZLE81]
```

`PUZZLE81` is one Classic value grid: digits `1` through `9` are givens and
`.` or `0` denotes an empty cell. With no positional puzzle, the rater reads
one trimmed puzzle from every nonempty stdin line.

| Option | Default | Meaning |
| --- | --- | --- |
| `--format=FORMAT` | `%r/%p/%d` | Output template using the tokens below. The `=` form is required. |
| `--input=-` | stdin when `PUZZLE81` is omitted | Explicit stdin marker for compatible scripts. |
| `--threads=N` | `1` | Use `1` through `256` workers for independent stdin puzzles. A valid value does not parallelize a positional puzzle. |
| `--allow-uniqueness` | off | Enable Unique Loops and BUG only for puzzles known to have exactly one solution. |
| `-h`, `--help` | | Show usage. |
| `-V`, `--version` | | Show the executable version. |

| Format token | Output |
| --- | --- |
| `%g` | Input puzzle text; stdin lines are trimmed before formatting |
| `%r` | Explainer Rating (ER) |
| `%p` | Pearl Rating (EP) |
| `%d` | Diamond Rating (ED) |
| `%%` | Literal percent sign |

Each successful puzzle writes one newline-terminated record. Parallel mode
produces stdout byte-for-byte identical to one-worker mode and in input order.
Every puzzle has isolated grid and chain-search state; search within one puzzle
remains single-threaded. The coordinator bounds submitted-but-not-emitted work
to twice the worker count.

Blank stdin lines are ignored but still count toward physical error line
numbers. If a batch contains failures, only the successful prefix is written
and the earliest failing physical line is reported deterministically. Empty or
blank-only stdin is an error. Failures write an `error: ...` message to stderr
and exit nonzero.

Examples:

```sh
# One positional puzzle
target/rater/sukaku-forge-rate PUZZLE81

# Echo each grid before ER/EP/ED
target/rater/sukaku-forge-rate --format="%g %r/%p/%d" < puzzles.txt

# Ordered batch throughput on eight available CPUs
target/rater/sukaku-forge-rate --threads=8 < puzzles.txt

# Opt in only when uniqueness is guaranteed
target/rater/sukaku-forge-rate --allow-uniqueness PUZZLE81
```

For `--threads=N`, choose `N` no larger than the CPUs available to the process.

### Current unreleased batch-throughput measurement

On 2026-08-09, the portable optimized development build rated the first ten
retained hard-corpus puzzles on a four-logical-CPU Windows 10 host across three
paired fresh-process runs:

| Workers | Elapsed | Throughput |
| ---: | ---: | ---: |
| 1 | 120.878 s median | 0.083 puzzles/s |
| 4 | 40.955 s median | 0.244 puzzles/s |

The four-worker median was `2.951x` faster, reduced wall time by `66.1%`, and
reached `73.8%` parallel efficiency. All six complete ordered output streams
were identical (SHA-256
`131fde8854ad4db6636a1f942bf12be88fdec0cb535390b5f5c83956486ffaef`). Nine
of ten results matched the third-party published comparison ratings; that
comparison count is separate from the exact sequential/parallel equality
check.

This is a whole-machine batch-throughput measurement, not a single-puzzle
latency or cross-machine claim. It used inherited four-CPU affinity, no
explicit warm-up pass, the portable fat-LTO profile, default-off uniqueness,
alternating baseline/parallel order, and one fresh process per measurement.

```sh
python3 scripts/benchmark-hard-corpus.py \
  --rater target/rater/sukaku-forge-rate \
  --start 1 --limit 10 \
  --parallel-threads 4 --runs 3 \
  --json-out target/benchmarks/hard-corpus-parallel-4-runs3.json
```

The harness alternates execution order across repeated pairs, rejects any
ordered-output difference before accepting timings, and reports median elapsed
time, throughput, speedup, wall-time reduction, and efficiency. Use `.exe` in
the rater path on Windows.

### Retained optimization milestones

These earlier measurements remain separate from the current whole-machine
batch result:

| Milestone | Comparison | Result |
| --- | --- | ---: |
| Native rater 0.5.0 | Protected 11.8 case versus released SudokuMonster v1.18.1 JAR on one pinned Xeon 8370C core | 33.57 s vs 761.22 s (`22.7x`) |
| Native rater 0.6.0 | Hardest-ten batch versus preserved native 0.5.0 | 102.688 s vs 121.453 s (`15.4%` lower) |
| Native rater 0.7.0 | Three-run hardest-ten median versus clean 0.6.0 on the same pinned core | 92.779 s vs 108.328 s (`14.4%` lower) |

All matched comparisons retained identical ER/EP/ED output. The 0.7.0 focused
fresh-process medians improved by `22.1%` on the 9.8 case and `16.3%` on AI
Escargot 10.5; its separately gated protected 11.8 one-shot improved by
`18.4%` and remained `11.8/1.2/1.2`.

See [the Classic-rater documentation](docs/CLASSIC_RATER.md) for the precise
correctness policy, optimized profiles, corpus/oracle provenance, benchmark
methodology, and protected-case gate.

## Native Python fast rater

The current unreleased source also exposes the same corrected Classic kernel
as the `sukaku_forge` Python package. The extension uses PyO3 to call Rust
directly in the current process; it does not launch `sukaku-forge-rate` or
parse subprocess output. Python 3.11 or newer is required.

The distribution name is `sukaku-forge`, while Python code imports
`sukaku_forge`. A wheel embeds the native Rust engine and does not require or
install the standalone CLI. Conversely, a CLI archive does not install the
Python package. The current workflow publishes wheels and an sdist to GitHub
Releases only; `pip install sukaku-forge` from PyPI is not yet a supported
installation path.

Install from a checkout (a Rust toolchain is required for this form):

```sh
python -m pip install .
```

Or download the wheel for the current platform from a future rater release and
install that file without a Rust toolchain:

```sh
python -m pip install sukaku_forge-X.Y.Z-cp311-abi3-win_amd64.whl
# Linux x86_64: use the corresponding manylinux2014 wheel.
```

The public API consists of `ClassicRater`, `Rating`, `rate`, `rate_many`,
`MAX_THREADS`, `SukakuForgeError`, `RaterError`, `InvalidPuzzleError`, and
`__version__`:

```python
from sukaku_forge import ClassicRater, rate

puzzle = "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79"

single = rate(puzzle)
print(single)           # 1.2/1.2/1.2
print(repr(single.er))  # Decimal('1.2')
print(single.er_tenths) # 12

rater = ClassicRater(threads=8)
ordered = rater.rate_many([puzzle, puzzle])
```

`Rating.er`, `.ep`, and `.ed` are exact `Decimal` values; the corresponding
`*_tenths` attributes are exact integers. `threads` defaults to `1` and must
be between `1` and `MAX_THREADS` (`256`). Native rating runs with the Python
interpreter lock released. Batch results preserve input order, and if several
entries are invalid, `InvalidPuzzleError.index` is the deterministic earliest
zero-based input position.

`rate_many` eagerly materializes its input iterable before native work starts,
returns `[]` for an empty input, and does not provide a streaming interface.
Chunk very large or unbounded sources explicitly. Unique Loops and BUG remain
disabled unless `allow_uniqueness=True` is passed for puzzles known to have
exactly one solution.

Native calls have no cancellation or timeout. A Python or async timeout cannot
stop work already executing in Rust; use process isolation when a hard
deadline is required.

The Python extension uses the optimized `python` Cargo profile: like the CLI
`rater` profile it enables fat LTO and one codegen unit, but it retains panic
unwinding so an unexpected native panic can become a Python exception. The CLI
release profile deliberately uses `panic = "abort"`.

### Python integration measurement

On 2026-08-09, the native Python API and portable CLI were compared over the
first ten retained hard-corpus puzzles with four workers, default-off
uniqueness, and three alternating pairs on a four-logical-CPU Windows host.
Every Python and CLI run produced the same ten ordered ratings. CLI elapsed
times were 43.793, 55.062, and 75.520 seconds; Python elapsed times were
43.236, 57.414, and 75.794 seconds. Their medians were 55.062 seconds (0.182
puzzles/second) and 57.414 seconds (0.174 puzzles/second), respectively.

Because the host slowed substantially across the sample, the paired ratios
are the useful boundary-overhead comparison: 0.987x, 1.043x, and 1.004x, with
a 1.004x median (0.4% observed Python overhead). This small whole-machine
sample does not establish a material native-binding overhead or a
cross-machine performance claim. The CLI used a fresh process for every
measurement; one Python process and `ClassicRater` were reused.

```sh
python scripts/benchmark-python-rater.py \
  --rater target/rater/sukaku-forge-rate \
  --threads 4 --runs 3 --start 1 --limit 10 \
  --json-out target/benchmarks/python-rater-parallel-4-runs3.json
```

Append `.exe` to the rater path on Windows.

See [the Python package README](python/README.md) for installation, API,
batching, error, and local development details.

## General solver CLI

The `sukaku-forge` binary is the diagnostic and oracle-facing solver CLI. Use
the focused rater above for maximum Classic batch throughput.

```text
sukaku-forge <inspect|hidden|trace|rate> [OPTIONS] [PUZZLE81]
sukaku-forge batch-rate [OPTIONS] < puzzles.txt
sukaku-forge next [OPTIONS] VALUES81 CANDIDATES729
```

Common options are `--revised`,
`--search-policy=compatibility|forge`, `--FCPlus=0|1|2`, `--anti-knight`,
`--no-blocks`, `--variant-latin`, and `--isNC=0|1|2|3|4`. Non-consecutive modes
are off, orthogonal, orthogonal cyclic, diagonal, and diagonal cyclic,
respectively. `batch-rate` additionally accepts `--quiet`. Legacy Java-style
rating and lkSudoku compatibility aliases remain accepted for oracle scripts.

```sh
cargo run -p sukaku-forge -- trace PUZZLE81
cargo run -p sukaku-forge -- rate --revised PUZZLE81
cargo run -p sukaku-forge -- batch-rate --quiet < puzzles.txt
```

## GUI development

The shared GUI currently provides value-grid import, next/apply workflows,
all-hints browsing, value/candidate entry, undo/redo, themes, Original/Revised
rating, and Classic, Sudoku X, Anti-knight, Anti-king, orthogonal
Non-consecutive, and Disjoint groups presets.

A clean browser checkout needs Node.js 20 or newer (CI uses Node.js 22), npm,
the Rust `wasm32-unknown-unknown` target, and `wasm-bindgen-cli` 0.2.126:

```sh
cd apps/gui
npm ci
cd ../..
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.126 --locked
make check-wasm
make gui-dev
```

Use `make build-web` for a verified production browser bundle and
`make gui-check` for frontend type checking, lint, tests, and the frontend
build without generating WASM. Native Tauri development additionally requires
the platform prerequisites documented by Tauri.

See [the GUI README](apps/gui/README.md) and
[GUI architecture](docs/GUI_ARCHITECTURE.md) for current delivery status and
platform details.

## Verification

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
python3 scripts/test_benchmark_hard_corpus.py

# Native Python package (inside an activated Python 3.11+ virtual environment)
python -m pip install maturin==1.14.1
python -m maturin develop --profile python --locked
python -m unittest discover -s python/tests -v
python -m pip check
```

On a Unix-like shell with all oracle prerequisites available, `make verify`
runs the full ordinary gate. Protected 11.8 verification is intentionally not
part of normal tests or benchmarks.

## Documentation

- [Classic-rater correctness and benchmarks](docs/CLASSIC_RATER.md)
- [Native Python fast rater](python/README.md)
- [Release checklist](docs/RELEASING.md)
- [Compatibility modes](docs/COMPATIBILITY_MODES.md)
- [Engine architecture](docs/ARCHITECTURE.md)
- [GUI architecture](docs/GUI_ARCHITECTURE.md)
- [PGExplainer benchmark](docs/PGEXPLAINER.md)

## License

Sukaku Forge is distributed under the GNU Lesser General Public License,
version 2.1 or later. See [LICENSE](LICENSE).
