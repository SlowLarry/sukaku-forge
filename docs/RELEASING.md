# Release process

Sukaku Forge has two release channels:

- `rater-vX.Y.Z` publishes the headless Classic CLI and native Python package
  without changing the desktop GUI version;
- `vX.Y.Z` is the combined desktop release path and starts with the Windows
  desktop workflow.

The deterministic batch scheduler and Python integration should use the
rater-only channel. The current automation attaches Python distributions to a
GitHub Release; it does not publish to PyPI.

## 1. Merge the feature first

Do not create a release tag from a feature branch. Commit the complete change,
push it, open a pull request, and wait for all required checks—especially the
`Python fast rater` workflow—to pass. That workflow builds and smoke-tests the
Windows and manylinux wheels and the source distribution, but does not publish
them.

```sh
git status --short
git add --all
git commit -m "feat: add native Python fast rater"
git push -u origin <feature-branch>
```

Merge the pull request before preparing the release.

## 2. Prepare a rater release on top of `main`

Use a separate release-preparation commit or pull request. `0.8.0` is the
natural next version for this milestone; substitute another version only if
that has been decided explicitly. If another version is chosen, replace every
`0.8.0` example in this checklist and in the generated release notes.

Start the release-preparation branch from the merged remote `main`:

```sh
git fetch origin main --tags
git switch main
git merge --ff-only origin/main
git switch -c release/rater-v0.8.0
```

1. Change `[workspace.package].version` in `Cargo.toml` from `0.7.0` to the new
   version. The Python package inherits this version automatically.
2. Refresh both lockfiles without `--locked`, then return to locked commands:

   ```sh
   cargo check --workspace
   cargo check --manifest-path apps/gui/src-tauri/Cargo.toml --no-default-features
   ```

   The second command is required even for a rater-only release. The Tauri
   package remains at `0.5.0`, but its separate lockfile records the versions
   of the Rust workspace crates that it consumes through path dependencies.
3. Update `README.md`, `python/README.md`, `docs/CLASSIC_RATER.md`, and the
   version-status sentence in `apps/gui/README.md` so they say the features
   start with `rater-v0.8.0` and no longer describe the source as version
   `0.7.0` or unreleased. A rater-only release intentionally leaves
   `apps/gui/package.json`,
   `apps/gui/src-tauri/Cargo.toml`, and
   `apps/gui/src-tauri/tauri.conf.json` at `0.5.0`.
4. Add or update the dedicated release-note branch for the new version in
   `.github/workflows/headless-rater-release.yml`. This is the text used when
   an `rater-v*` tag creates its draft release automatically.
5. Run the ordinary and Python gates:

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets --all-features -- -D warnings
cargo test --locked \
  -p sukaku-forge-core \
  -p sukaku-forge-engine \
  -p sukaku-forge-classic-rater \
  -p sukaku-forge-python \
  --all-targets

python -m venv .venv
```

Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or
`source .venv/bin/activate` in a POSIX shell, then continue:

```sh
python -m pip install maturin==1.14.1
python -m maturin develop --locked --profile python
python -m unittest discover -s python/tests -v
python -m unittest scripts/test_validate_python_distribution.py scripts/test_benchmark_python_rater.py -v
python -m pip check
```

Build and inspect local distributions when the host platform permits it. In a
POSIX shell:

```sh
python -m maturin build --locked --profile python --out dist/python
python -m maturin sdist --out dist/python
python scripts/validate-python-distribution.py X.Y.Z \
  dist/python/*.whl dist/python/*.tar.gz
```

PowerShell does not expand those globs for native programs, so pass the
resolved files explicitly there:

```powershell
$artifacts = (Get-ChildItem -LiteralPath dist/python -File | Where-Object {
    $_.Name -like '*.whl' -or $_.Name -like '*.tar.gz'
}).FullName
python scripts/validate-python-distribution.py X.Y.Z $artifacts
```

The sdist command is intentionally not passed `--locked`: Maturin trims
unrelated workspace members in the archive, and its bundled lockfile must be
allowed to prune those packages during a PEP 517 source build.

Review the release-preparation diff before merging. The root lockfile and the
workspace path-dependency entries in the Tauri lockfile should use the new
rater version. The Tauri lockfile's GUI root package—and the three GUI
package/release metadata files—should still use `0.5.0`.

Commit and push the release-preparation branch, open a pull request, and merge
it only after its checks pass:

```sh
git status --short
git add --all
git commit -m "chore: prepare Fast Classic rater v0.8.0"
git push -u origin release/rater-v0.8.0
```

Merge the release-preparation change and confirm `main` is green before
tagging.

## 3. Tag the exact release commit

Start from a clean, up-to-date `main`. The tag version must exactly match the
workspace version or the release workflow will stop. In a POSIX-compatible
shell, these checks also prove that the tag target is the freshly fetched
remote commit rather than a local-only commit:

```sh
git fetch origin main --tags
git switch main
git merge --ff-only origin/main
test -z "$(git status --porcelain)"
release_commit=$(git rev-parse origin/main)
test "$(git rev-parse HEAD)" = "$release_commit"
git tag -a rater-v0.8.0 -m "Fast Classic rater v0.8.0" "$release_commit"
git push origin refs/tags/rater-v0.8.0
```

Pushing a `rater-v*` tag starts the `Fast Classic rater release` workflow. It
creates a draft release, validates and builds every artifact, uploads the
checksummed files, reads them back for size and SHA-256 verification, and only
then publishes the release. Do not create a separate GitHub Release manually.

The expected six release files are five payloads plus one checksum manifest:

- portable Windows x64 and static Linux x64 CLI archives;
- CPython 3.11+ ABI-stable Windows x64 and manylinux2014 x86_64 wheels;
- one Python source distribution;
- one SHA-256 checksum manifest covering those five payload files.

Never move, delete, or reuse any pushed release tag. A transient infrastructure
failure can be rerun against the same immutable tag. If source or metadata must
change, prepare and tag a new patch version instead.

## 4. Verify the published Python package

Download the appropriate wheel and checksum manifest from the GitHub Release,
verify its hash, and install it into a clean virtual environment. On Windows:

```powershell
$wheel = Resolve-Path .\sukaku_forge-0.8.0-cp311-abi3-win_amd64.whl
$manifest = Resolve-Path .\sukaku-forge-rate-0.8.0-SHA256SUMS.txt
$wheelName = [IO.Path]::GetFileName($wheel.Path)
$lines = @(Get-Content $manifest | Where-Object {
    $_.EndsWith($wheelName, [StringComparison]::Ordinal)
})
if ($lines.Count -ne 1) { throw "wheel is missing or duplicated in checksum manifest" }
$expected = ($lines[0] -split '\s+', 2)[0].ToLowerInvariant()
$actual = (Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected) { throw "wheel checksum mismatch" }

py -3.11 -m venv target\release-smoke
.\target\release-smoke\Scripts\python.exe -m pip install --no-deps $wheel
.\target\release-smoke\Scripts\python.exe -m pip check
.\target\release-smoke\Scripts\python.exe -c "import sukaku_forge; assert sukaku_forge.__version__ == '0.8.0'; from sukaku_forge import rate; print(rate('123456789456789123789123456214365897365897214897214365531642978642978531978531642'))"
```

The final command must print `0.0/0.0/0.0`. Repeat the smoke test with the
manylinux wheel in Linux CI or a compatible Linux host. Installing the sdist
also requires a Rust toolchain and access to its pinned build dependency.
