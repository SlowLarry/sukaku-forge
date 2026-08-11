# Corrected SE 1.2.1-derived classic rater

`sukaku-forge-rate` and the native `sukaku_forge` Python package form a
separate headless product for maximum-throughput rating of ordinary 9×9
Sudoku. The CLI can emit a machine-oriented trace of its one selected solving
path, but the product deliberately does not expose variants, Revised ratings,
interactive hint presentation, all-hints search, sessions, Tauri or WASM. The
Python API does not expose traces.

## Baseline and correctness policy

The source oracle is the pristine `dclamage/SukakuExplainer` tag `v1.2.1.2`:

- commit `a4cdac080393a5a17147ab5794a35ed98a5ef2d2`;
- tree `e48ef86e71237faedc37f80639348b3933dc60b5`;
- application version 1.2.1 and bundled serate source version 1.2.1.3.

There is no trustworthy historical JAR in that source history. The test
oracle is therefore a deterministic build of the pinned tree: the exact
recorded OpenJDK 17.0.19 runtime build, Java 8 bytecode, 90 classes, 163,427
bytes, SHA-256
`6bc0cebb8bf89563d97ee1f7f0525c4fd021cdf0f19a0dc05b55d769f2bb4797`.
Its metadata and a deliberately non-protected baseline corpus live in
`scripts/se121-oracle.json` and `scripts/se121-classic-corpus.json`. The
corpus includes a uniqueness-dependent BUG solve, a Unique Rectangle type 3
correction whose Forge and pristine-oracle ratings are deliberately recorded
as `7.3/1.2/1.2` and `8.3/1.2/1.2`, a 7.2 static forcing chain, an 8.9 solve
beginning with Aligned Pair Exclusion, and 9.3/9.8 Dynamic Forcing Chain (+)
solves; it is not limited to the cheap direct-technique prefix. Each oracle
puzzle runs in a fresh JVM so identity hashes cannot leak between corpus
entries.

A separate slow, still non-protected corpus pins AI Escargot at
`10.5/1.2/1.2`, reaching the original nested-chain tail without making the
ordinary differential gate take several minutes. It is never run by normal
workspace verification.

This historical source oracle is not the
[updated SudokuMonster v1.18.1 release](https://github.com/SudokuMonster/SukakuExplainer)
used as the Java performance comparator, and it is not PGExplainer. PG replaces
the original level-4/level-5 nested tail with three capped level-4 producers
and predates the 2022 chaining-order changes, so it remains only a performance
comparator.

The SE 1.2.1-derived registry contains 30 producers. It excludes Strong
Links, alphabet wings, generalized/variant rules and Revised mode, and retains
exactly one nested producer at each level 2, 3, 4 and 5. The ordinary rater
filters the two uniqueness-dependent producers—Unique Loops and BUG—out of
that registry. Pass `--allow-uniqueness` to restore their original positions
with the corrected implementations when rating puzzles that are known to have
exactly one solution. Pass `--legacy-uniqueness` only when auditing a rating
against the pristine SE 1.2.1 Unique Loop and BUG behavior. The two flags are
mutually exclusive. When the old solver cannot find a hint, ER becomes 20.0
while EP and ED retain their earlier values.

Correctness takes precedence over reproducing confirmed defects. The focused
rater currently applies these deliberate corrections:

- a nested advanced family whose deductions are already present no longer
  prevents the solver from trying the next inner family;
- nested advanced removals are enqueued in deterministic row-major cell and
  ascending-digit order, following the corrected ordering in
  [1to9only/SukakuExplainer `22f2520`](https://github.com/1to9only/SukakuExplainer/commit/22f252019b96ed4d735db711d295a3d3d8112e3b);
- when uniqueness is explicitly enabled, Unique Loops and BUG use the later
  fixes from [Unique Loop commit `130f0de`](https://github.com/dclamage/SukakuExplainer/commit/130f0de200215377cc685fd5ba869730dc59f919)
  and [BUG commit `c09b7b5`](https://github.com/dclamage/SukakuExplainer/commit/c09b7b5ca0738192f51278fb71926268bfea3092).

`--legacy-uniqueness` changes only that last item: it runs Unique Loops and BUG
without those two later fixes. It does not reproduce a wholly pristine engine,
does not undo nested-chain or ordering corrections, and does not change any
non-uniqueness producer. It exists to classify historical SE 1.2.1 rating
discrepancies, not as a recommended rating policy.

We intentionally retain the cumulative SE 1.2.1 nested schedule. The
[1to9only `10a3252` change](https://github.com/1to9only/SukakuExplainer/commit/10a325298db96295fbc6a3ddb14a297e91f95655)
made inner levels mutually exclusive and warned that ratings may change, but
it does not fix the general stale-result pruning defect and can discard valid
lower-family implications.

SE 1.2.1 used identity-hashed `Cell` objects in one nested-chain removal map.
That makes even nested inference order dependent on the exact JVM and process
history. The baseline gate therefore runs the pinned runtime with one fresh
JVM per puzzle. Corpus entries record the pristine oracle rating and the
corrected expected rating separately when a bug fix intentionally changes
ER/EP/ED. The `unique_rectangle_type3_fix_7_3` fixture is the first explicit
uniqueness-fix delta: corrected Forge is `7.3/1.2/1.2`, while the pristine
oracle and Forge's legacy-uniqueness audit mode are `8.3/1.2/1.2`. Expanding
that corpus—especially for nested levels 2–5—is a release gate. Deterministic
step/effect/state traces remain stronger regression gates on fixtures where
the old oracle is stable.

## Usage

GUI version tags (`v<version>`) attach the portable rater builds to the same
[GitHub Release](https://github.com/SlowLarry/sukaku-forge/releases) as the
desktop packages. Rater-only milestones use `rater-v<version>` and publish the
same portable archives without rebuilding a functionally unchanged GUI:

- `sukaku-forge-rate-<version>-x86_64-pc-windows-msvc.zip`;
- `sukaku-forge-rate-<version>-x86_64-unknown-linux-musl.tar.gz`, containing a
  statically linked Linux x64 binary;
- `sukaku_forge-<version>-cp311-abi3-win_amd64.whl`, for CPython 3.11+ on
  Windows x64;
- `sukaku_forge-<version>-cp311-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl`,
  for CPython 3.11+ on manylinux2014-compatible x86_64 systems;
- `sukaku_forge-<version>.tar.gz`, the Python source distribution;
- `sukaku-forge-rate-<version>-SHA256SUMS.txt`, covering both CLI archives,
  both wheels, and the source distribution.

Each CLI archive includes the executable, `LICENSE` and this usage document.
The wheels contain the native extension and typed Python facade; installing a
matching wheel does not require a Rust toolchain or the standalone CLI. The
Python distribution is named `sukaku-forge`, while callers import
`sukaku_forge`. Python artifacts are attached to GitHub Releases; they are not
currently published to PyPI.

Build the portable maximum-optimization profile:

```sh
make build-rater
```

Or build for the current host CPU:

```sh
make build-rater-native
```

The native target sets `target-cpu=native` and may use instructions available
only on the build host. It is intended for local rating and benchmarks, never
for release distribution.

The binary accepts one positional 81-character grid or a batch of nonempty
stdin lines. `.` and `0` are empty cells:

```text
sukaku-forge-rate [--format=FORMAT | --trace] [--input=-] [--threads=N]
                  [--allow-uniqueness | --legacy-uniqueness] [PUZZLE81]
```

Its default output uses serate's layout:

```text
ER/EP/ED
```

Use `--format="%g ED=%r/%p/%d"` when the input grid should be echoed. Supported
substitutions are `%g`, `%r`, `%p`, `%d` and `%%`.

### Batch parallelism

Stdin batches use one worker by default, preserving the historical execution
and output contract. Pass `--threads=N`, from `1` through `256`, to rate
independent puzzles concurrently:

```sh
sukaku-forge-rate --threads=8 < puzzles.txt
```

Only puzzle-level work is parallel. Every puzzle creates isolated grid and
chain-search state, while the ordered search within each puzzle remains
single-threaded. A bounded coordinator keeps at most twice the requested
worker count submitted but not emitted. Completed ratings are buffered within
that window and written by the main thread in the original nonempty-line
order. If several puzzles are invalid, the error for the earliest physical
input line wins deterministically, after any successful earlier output.

A valid `--threads=N` value does not parallelize a single positional puzzle;
the value is still parsed and range-checked. Empty lines remain ignored, and
physical line numbers in errors still include them.

Deterministic `--threads` batch scheduling and the native Python package first
shipped in `rater-v0.8.0`. That published release does not contain `--trace`,
`--legacy-uniqueness`, or the Python `legacy_uniqueness` keyword. These are
unreleased source-tree additions; the source-built CLI and package continue to
report workspace version `0.8.0` until the next release is prepared.

### Solve-path trace

Pass `--trace` with either a positional puzzle or stdin. It is mutually
exclusive with an explicitly supplied `--format` because it replaces the
one-line rating record with these exact tab-separated schemas:

```text
STEP\t<rating>\t<description>\t<post_values81>\t<post_candidates729>
RESULT\t<er>\t<ep>\t<ed>\t<er_name>\t<ep_name>\t<ed_name>
```

Every `STEP` is one selected inference, followed by the complete state after
that inference: an 81-character value grid and the Java-compatible
729-character pencilmark grid. `RESULT` reports ER/EP/ED and the technique
name that established each component; `Beyond solver` names an ER of 20.0.
A completed input can therefore emit only `RESULT`.

For a stdin batch, zero or more `STEP` records followed by `RESULT` form one
puzzle group. There is intentionally no separate puzzle header, so consumers
align groups with the nonempty input lines and use each `RESULT` as the group
terminator. Under `--threads=N`, each complete group is rendered into its own
per-puzzle buffer. The coordinator bounds submitted-but-not-emitted groups to
twice the worker count and emits them in input order. Trace output is therefore
byte-for-byte deterministic across worker counts. Invalid-input handling
retains the ordinary batch contract: only the successful prefix is written,
followed by the earliest physical-line error on stderr.

Trace snapshots are allocated and formatted only in `--trace` mode. The normal
rating path does not collect them.

The trace contains selected inferences, not every rejected internal producer
probe. To investigate a historical delta, run corrected and legacy uniqueness
traces for the same puzzle and compare their first differing `STEP` and
post-state. The two executions differ only at the documented UL/BUG correction
switches. If legacy mode reproduces the historical rating, that counterfactual
isolates the correction family; if it does not, the discrepancy remains
unclassified rather than being attributed to a known uniqueness bug.

Unique Loops (including Unique Rectangles) and Bivalue Universal Grave (BUG)
assume that the puzzle has exactly one solution. They are disabled by default:

```sh
sukaku-forge-rate --allow-uniqueness PUZZLE81
```

The flag restores the two families' positions in the old schedule, but uses
their corrected implementations rather than knowingly restoring the old
bugs. Other contradiction and forcing-chain techniques do not rely on a
uniqueness assumption.

For a targeted historical audit, use the mutually exclusive legacy mode:

```sh
sukaku-forge-rate --legacy-uniqueness PUZZLE81
sukaku-forge-rate --trace --legacy-uniqueness PUZZLE81
```

This restores only the pristine SE 1.2.1 Unique Loop and BUG defects. All
other documented Forge corrections remain active.

The supported input contract covers unsolved 81-character value grids. The old
serate formatter emitted a Java numeric-conversion artifact for an already
solved grid; this focused product normalizes that non-rating case to
`0.0/0.0/0.0`.

### Native Python package

Starting with `rater-v0.8.0`, the `sukaku_forge` package is a PyO3 extension
plus a typed Python facade for Python 3.11 or newer. It calls `ClassicRater`
in the Rust library directly in the embedding process; it never launches the
CLI or parses subprocess output.

Install from a source checkout with a Rust toolchain:

```sh
python -m pip install .
```

Alternatively, download the matching Windows x64 or manylinux2014 x86_64 wheel
from `rater-v0.8.0` or a later rater release and install the file directly:

```sh
python -m pip install sukaku_forge-X.Y.Z-cp311-abi3-win_amd64.whl
```

The `cp311-abi3` wheels support CPython 3.11 and newer on their named platform
and architecture. Other supported build hosts can install the source
distribution or checkout when a Rust compiler is available.

The complete public API is `ClassicRater`, `Rating`, `rate`, `rate_many`,
`MAX_THREADS`, `SukakuForgeError`, `RaterError`, `InvalidPuzzleError`, and
`__version__`:

```python
from sukaku_forge import ClassicRater, rate_many

rater = ClassicRater(threads=8, allow_uniqueness=False, legacy_uniqueness=False)
ratings = rater.rate_many(puzzles)

print(ratings[0].er)        # exact Decimal
print(ratings[0].er_tenths) # exact integer

# Equivalent convenience call with a short-lived rater:
ratings = rate_many(puzzles, threads=8)
```

`Rating` is immutable. Its `er`, `ep`, and `ed` properties are exact
`Decimal` values, while `er_tenths`, `ep_tenths`, and `ed_tenths` expose the
same values as integers. `rate()` rates one puzzle; a reusable `ClassicRater`
avoids rebuilding the Python-side configuration for repeated calls.

`threads` defaults to `1` and accepts `1` through `MAX_THREADS` (`256`). The
native rating call releases the Python interpreter lock, including while an
in-memory batch uses its Rust workers. Results preserve input order. If
several entries are invalid, `InvalidPuzzleError.index` identifies the
earliest zero-based input position deterministically; it is `None` for
`rate()`. The exception derives from both `ValueError` and `RaterError`, while
`RaterError` derives from `SukakuForgeError`.

`rate_many` accepts an iterable of strings but eagerly materializes it before
native rating begins. An empty iterable returns `[]`. There is no streaming
Python API, so callers should split very large or unbounded sources into
bounded batches. Native calls have no cancellation or timeout; callers that
need a hard deadline should isolate the work in a process. Non-string entries
raise `TypeError` before native work begins. As in the CLI, Unique Loops and
BUG remain disabled unless a uniqueness policy is explicitly selected for
puzzles known to have one solution. `allow_uniqueness=True` selects the
corrected implementations; `legacy_uniqueness=True` selects only the pristine
SE 1.2.1 Unique Loop and BUG behavior while preserving all other Forge
corrections. The keywords are mutually exclusive. The Python API has no trace
surface; invoke `sukaku-forge-rate --trace` for selected-path records.

For local extension development, use the repository-pinned Maturin version in
an activated Python 3.11+ virtual environment:

```sh
python -m pip install maturin==1.14.1
python -m maturin develop --profile python --locked
python -m unittest discover -s python/tests -v
python -m pip check
```

The `python` Cargo profile retains the CLI rater profile's optimization level,
fat LTO, and single codegen unit. It changes `panic = "abort"` to
`panic = "unwind"` so an unexpected Rust panic can be translated into a Python
exception rather than terminating the embedding interpreter.

The exact merge, version-bump, tagging, artifact, and post-publication steps
are maintained in the
[release checklist](https://github.com/SlowLarry/sukaku-forge/blob/main/docs/RELEASING.md).
Rater-only milestones use `rater-v<version>`; pushing that tag drives the
validated release workflow, so a GitHub Release should not be created
manually.

Build and run the source-oracle gate with a checkout that contains the pinned
commit:

```sh
make build-se121-oracle SE121_SOURCE=../SukakuExplainer
make verify-se121-rater
make verify-se121-rater-slow
```

The verifier passes `--allow-uniqueness` because the pristine Java registry
always enabled those families. It validates Java against
`expected_oracle_rating` (or `expected_rating` when identical) and corrected
Rust against `expected_rating`, making every intentional rating divergence
explicit. In particular, `unique_rectangle_type3_fix_7_3` records corrected
`7.3/1.2/1.2` separately from pristine `8.3/1.2/1.2`; legacy-uniqueness mode
can reproduce that historical side of the discrepancy without disabling the
unrelated corrections. Such cases opt into the extra gate with an explicit
`expected_legacy_uniqueness_rating` field; a generic oracle delta never causes
the verifier to assume that legacy uniqueness explains it. The oracle build
refuses a different source tree,
archive, JDK, class count, JAR size or JAR hash. It is not part of normal
`make verify`, so contributors do not silently depend on a sibling Java
checkout.

## Performance benchmark

Performance comparisons use the exact released SudokuMonster v1.18.1 JAR,
not the historical SE 1.2.1 correctness oracle. Fetch and verify that artifact
before running the guarded benchmark harness:

```sh
make fetch-sudokumonster-v118
python3 scripts/benchmark-classic-rater.py \
  --post-rater target/rater-native/rater/sukaku-forge-rate \
  --sudokumonster-v118-jar
```

The pin records tag `v1.18.1`, commit
`362854eea4e983017726d406ac9ee8a28909bcc7`, released-JAR size and SHA-256,
and the Java runtime fingerprint. The harness starts fresh processes, pins
both programs to one logical CPU when `taskset` is available, and explicitly
passes Java `--threads=1`. Java is an unfrozen comparator because its updated
technique schedule can legitimately rate a puzzle differently from the
corrected SE 1.2.1-derived headless product.

For focused pre/post comparisons, `--rater-mode=legacy-uniqueness` runs only
the historical uniqueness policy. `--rater-mode=all` runs default-off,
corrected uniqueness, and legacy uniqueness; the existing `both` mode retains
its original default-off/corrected pair. Legacy output is treated as a stable
observed comparator rather than being forced to equal each case's corrected
frozen rating; repeated runs and matching pre/post legacy profiles must still
agree exactly.

The retained 0.5.0 one-shot on the guarded 11.8 case measured 33.57 seconds
for the native rater and 761.22 seconds for SudokuMonster v1.18.1. Both emitted
`11.8/1.2/1.2`, giving a completed `22.7×` ratio for that single case. Each
engine received one fresh process without warm-up on the same pinned Xeon
8370C CPU; this result is not presented as a corpus average.

### 0.6.0 headless optimization measurements

The Java comparison above remains the external SudokuMonster v1.18.1
benchmark. The optimized 0.6.0 code candidate used a preserved native 0.5.0
Rust binary as its baseline, so these numbers measure changes within the
focused headless rater and must not be read as new Rust-versus-Java results.
The isolated and protected candidate artifact was built immediately before the
metadata bump and therefore still identified itself as 0.5.0. The protected
11.8 case was not rerun after that metadata-only change; the hardest-ten batch
was repeated with the final self-identifying 0.6.0 binary.

Four changes were evaluated while preserving the SE ordering and exact grid
state semantics:

- Chain searches now defer `Inference` payload construction and candidate
  removal allocation until the final winning candidate is known. This removed
  912 allocations on the 10.5 case; its measured runtime was neutral.
- The rating session shares exact-state negative forcing-chain cache entries
  and reusable scratch capacity across solver steps. The focused measurement
  improved from 3.559 to 2.644 seconds (`25.7%`) while retaining about 0.57 MiB
  of negative-cache key payload at the observed capacity; hash-table metadata
  and reusable branch arenas are additional memory.
- Nested scans retain a separate removal-event cursor for each inner family
  and revisit only affected houses and digits, without changing Java's family
  or traversal order. This improved the matched measurement from 2.617 to
  2.528 seconds (`3.4%`).
- A fixed 9×9 Classic candidate cache is the safe first phase of a dedicated
  grid representation. It measured about `0.3%` faster on the 9.8 case and
  `1.6%` faster on the 10.5 case.

The combined native build rated the first (hardest) ten entries of the
retained corpus in one reusable process. The preserved 0.5.0 binary took
121.453 seconds and the final 0.6.0 binary took 102.688 seconds in one
same-core batch per binary, a `15.4%` reduction; all ten ER/EP/ED results were
identical between the two builds. The pre-bump protected 11.8 one-shot
moved from 32.891 to 28.949 seconds (`12.0%`) and both builds emitted
`11.8/1.2/1.2`. These are matched Rust-to-Rust measurements, separate from the
retained 33.57-versus-761.22-second Java comparison above.

### 0.7.0 static Classic kernel measurements

The next pass completed that dedicated representation. `ClassicGrid` owns no
per-instance topology or variant cache; it uses compile-time peers, region
cells, masks and overlaps, plus fixed candidate-position and empty-region
caches. The SE 1.2.1 producer path is generic over the sealed `GridState`
interface, so the compiler monomorphizes those searches for `ClassicGrid`
while the public variant-capable `Grid` keeps its established behavior.

The clean `a485cb2` binary and this candidate were both built with Rust 1.97.1,
the `rater` profile, fat LTO, one codegen unit and `target-cpu=native`, then
pinned to CPU 8 on the same Xeon 8370C host. Three hardest-ten reusable-process
runs measured 110.369, 108.069 and 108.328 seconds for the baseline and
92.753, 93.228 and 92.779 seconds for the static kernel. The medians are
108.328 and 92.779 seconds, a `14.4%` reduction; every emitted ER/EP/ED value
was identical between builds.

Five measured fresh-process runs after one warm-up gave median reductions from
0.824 to 0.642 seconds (`22.1%`) on the 9.8 case and from 2.523 to 2.113 seconds
(`16.3%`) on AI Escargot 10.5. The separately authorized one-run, one-copy
protected 11.8 probe moved from 33.136 to 27.026 seconds (`18.4%`); both builds
emitted `11.8/1.2/1.2`.

### Retained hard-puzzle corpus

`scripts/hard-puzzle-corpus.json` is an ordered snapshot of the public
[hard-puzzle Google Sheet](https://docs.google.com/spreadsheets/d/1t-PsJT-pKGQEWjSbbNBXzLcxb5Inmooszntu9ZVCW_M/edit?gid=0#gid=0).
It retains all 972 unique `expanded-minlex` strings and their published
ER/EP/ED ratings, but none of the sheet's dates, solutions or auxiliary
columns. Source and normalized-case SHA-256 digests make accidental corpus
changes visible. The sheet does not state a data license; the snapshot remains
explicitly attributed third-party benchmark data, and the project's LGPL
license should not be read as licensing that corpus.

Rate an ordered slice in one reusable process and optionally retain a JSON
report:

```sh
python3 scripts/benchmark-hard-corpus.py \
  --rater target/rater-native/rater/sukaku-forge-rate \
  --start 1 --limit 10 \
  --json-out target/benchmarks/hard-corpus-first10.json
```

The legacy command above remains a one-worker measurement. To compare
whole-machine batch throughput, run paired sequential and parallel passes over
the same ordered slice:

```sh
python3 scripts/benchmark-hard-corpus.py \
  --rater target/rater/sukaku-forge-rate \
  --start 1 --limit 10 \
  --parallel-threads 4 --runs 3 \
  --json-out target/benchmarks/hard-corpus-parallel-4-runs3.json
```

Choose a worker count no greater than the CPUs available to the process. The
harness accepts timings only after every run produces exactly the same complete
ordered stdout as the single-worker baseline. Parallel comparison runs inherit
the machine's available CPU affinity and measure batch throughput, not
single-puzzle latency; they are therefore separate from the pinned one-core
figures above. The harness accepts mutually exclusive `--allow-uniqueness` and
`--legacy-uniqueness` flags and records the selected `disabled`, `corrected`,
or `legacy` policy explicitly in its JSON report.

The portable fat-LTO development executable was measured on 2026-08-09 with
inherited affinity across four logical CPUs, default-off uniqueness, and three
alternating fresh-process pairs over rows 1 through 10.
The one-worker median was 120.878 seconds (0.083 puzzles/second); the four-worker
median was 40.955 seconds (0.244 puzzles/second), a 2.951x speedup, a 66.1%
reduction in wall time, and 73.8% parallel efficiency. Every complete ordered
output stream matched exactly. This Windows-host measurement is a whole-machine
batch result, not a pinned single-puzzle or cross-machine claim.

### Native Python integration measurement

The direct PyO3 API can be compared with that same portable CLI under an
identical batch policy:

```sh
python scripts/benchmark-python-rater.py \
  --rater target/rater/sukaku-forge-rate \
  --threads 4 --runs 3 --start 1 --limit 10 \
  --json-out target/benchmarks/python-rater-parallel-4-runs3.json
```

Append `.exe` to the rater path on Windows.

The Python comparison harness likewise accepts mutually exclusive
`--allow-uniqueness` and `--legacy-uniqueness` flags. It passes the selected
policy to both implementations and records the explicit mode in the report.

On 2026-08-09, three alternating pairs on the four-logical-CPU Windows host
measured CLI times of 43.793, 55.062, and 75.520 seconds and Python times of
43.236, 57.414, and 75.794 seconds. Median throughput was 0.182 puzzles/second
for the CLI and 0.174 puzzles/second for Python. The paired Python/CLI ratios
were 0.987x, 1.043x, and 1.004x; their 1.004x median represents 0.4% observed
Python overhead. Every ordered rating stream was identical.

The paired ratio is the primary integration comparison because the machine
slowed substantially across the sample. The CLI ran in a fresh process each
time, while the Python process and `ClassicRater` were reused. This was a
small, no-explicit-warm-up whole-machine batch sample, not a single-puzzle,
cross-machine, or statistically robust overhead claim.

Published ratings are comparison data rather than a pass/fail oracle: the
corrected rater, its default-off uniqueness techniques, and later source
versions can intentionally produce different ratings.

## Optimization policy

The dedicated path freezes a static producer array instead of allocating or
gating the general registry each step, passes the top-level grid directly into
the rating loop, and tracks only three numeric ratings without allocating
technique names. Its `ClassicGrid` uses compile-time geometry and fixed state
caches instead of owning a topology. Hidden/set family traversals and Locking
family pairs use static tables and lazy stack-only iterators rather than
allocating order vectors on every probe. The 0.6.0 changes add winner-only
chain payload materialization, rating-session scratch and exact-negative cache
reuse, and delta-aware nested scans; the 0.7.0 static pass monomorphizes the
complete rater path over the dedicated grid.

Further work may replace more implication construction, workspaces and caches.
Each change remains
behind the corrected corpus plus its pinned SE 1.2.1 baselines and is measured
independently in portable and `target-cpu=native` builds. Multithreaded root
search within one puzzle remains deferred; independent stdin puzzles can use
the bounded `--threads=N` batch scheduler described above.

The protected 11.8 puzzle is never part of ordinary tests or benchmarks. It
retains the existing explicit major-milestone, one-run, one-copy gate.
