# Sukaku Forge GUI

This is the single React/TypeScript interface shared by the desktop/Tauri and
browser/WASM packages. The board is layered SVG; hint and topology data are
semantic and do not contain paint colors.

## Current status

The GUI package remains at `0.5.0`; the Rust workspace and Fast Classic rater
report `0.8.0`. Rater-only releases do not bump or rebuild the GUI. Both GUI
adapters use application protocol v3 and the same authoritative Rust session
implementation while owning separate runtime instances.

The current interface supports blank puzzles, 81-character value-grid import
(`.` or `0` for empty cells), next/apply/apply-and-next, all-hints browsing,
value and candidate entry, candidate visibility, undo/redo, persistent
light/dark themes, and Original/Revised rating modes. Its session presets are:

- Classic Sudoku;
- Sudoku X;
- Anti-knight;
- Anti-king;
- orthogonal Non-consecutive; and
- Disjoint groups.

Solver settings can be changed only while the session is at its original
puzzle state because a settings change recreates the authoritative Rust
session. Get all hints preserves the legacy tier and producer order, filters
similar outcomes by default, and materializes only the selected proof.

## Frontend checks

Run these commands from `apps/gui`:

```sh
npm ci
npm run typecheck
npm run lint
npm test
npm run build
```

`npm run build` is the build command used by the native shell. It does not
generate or smoke-test the ignored Rust/WASM assets required by a live browser
session; if those assets already exist, Vite copies them into `dist`.

## Browser and WASM

A clean checkout needs Node.js 20 or newer (CI uses Node.js 22), the Rust
`wasm32-unknown-unknown` target, and the matching `wasm-bindgen-cli` version
pinned by the WASM crate and enforced by the Makefile. The Make targets require
GNU Make and a POSIX-compatible shell such as Git Bash, MSYS2, or WSL on
Windows. From the repository root:

```sh
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.126 --locked
make check-wasm
make gui-dev
```

`check-wasm` builds the Rust module, writes the generated JavaScript and
WebAssembly into the ignored `apps/gui/public/wasm` directory, and smoke-tests
the bindings. The browser transport uses a module Worker that owns one Rust
application port. Solver calls remain synchronous inside the Worker;
terminating it destroys the session and is not cooperative cancellation.

Create and verify a complete browser distribution with:

```sh
make build-web
```

The GitHub Pages workflow runs `npm run build:pages` from `apps/gui` after
generating WASM; it sets the `/sukaku-forge/` base path and verifies the
deployable bundle. From the repository root,
`npm --prefix apps/gui run preview` serves an already-built local distribution.

## Native desktop

Install the platform prerequisites documented by Tauri, then run from
`apps/gui`:

```sh
npm run tauri -- dev
npm run tauri -- build
```

The repository's `Windows desktop` GitHub Actions workflow builds both NSIS
`.exe` and WiX `.msi` installers. Pushes to `main` and manual runs retain them
as workflow artifacts; matching `v*` tags also create a draft GitHub Release.
The headless-rater workflow validates that tagged build, adds the portable
rater assets, and publishes the combined release. These packages are unsigned
until Windows Authenticode signing credentials are configured.

## Architecture and safety

Production state comes only from authoritative Rust snapshots through the
validated protocol-v3 `ApplicationPort`. React includes the authoritative
revision in next-hint and mutation requests; Rust rejects stale revisions,
while the controller correlates responses by request ID. The adapters only
transport protocol JSON. The typed Classic fixture and mock reducer remain
test-only renderer, component, and session-view infrastructure; neither is a
Sudoku constraint engine.

Candidate masks use the same wire bits as Rust and Java: digit `d` is `1 << d`
and the full mask is `0x03fe`. Both platform adapters implement the same port:

- Tauri invokes the native Rust engine on a blocking-pool task and bundles the
  `dist` output produced by `npm run build`.
- The browser adapter sends the same versioned requests to a module Worker that
  owns the Rust WebAssembly engine.

Value clearing, filesystem open/save, automatic Solve/Analyze, complete
settings and persistence, generation, cooperative cancellation, committed
browser automation, signed releases, and macOS/Linux packaging remain
follow-up work.

See [DESIGN.md](DESIGN.md) for the design tokens and
[../../docs/GUI_ARCHITECTURE.md](../../docs/GUI_ARCHITECTURE.md) for the full
platform and compatibility plan.
