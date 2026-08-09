.PHONY: build build-native build-pgexplainer build-rater build-rater-native build-se121-oracle build-wasm build-web check check-wasm fetch-sudokumonster-v118 fmt gui-check gui-dev python-check python-dev python-dist python-sdist python-test python-wheel test verify verify-se121-rater verify-se121-rater-slow

PYTHON ?= python3
PYTHON_PACKAGE_VERSION = $(shell $(PYTHON) -c "import tomllib; print(tomllib.load(open('Cargo.toml', 'rb'))['workspace']['package']['version'])")

build:
	cargo build --workspace

# Host-tuned release build for local rating and benchmark runs. Keep it in a
# separate target directory so it cannot replace the portable release binary.
build-native:
	CARGO_TARGET_DIR=target/native RUSTFLAGS="-C target-cpu=native" cargo build --workspace --release

# Dedicated portable and host-tuned SE 1.2.1 classic-only rating binaries.
build-rater:
	cargo build -p sukaku-forge-classic-rater --profile rater

build-rater-native:
	CARGO_TARGET_DIR=target/rater-native RUSTFLAGS="-C target-cpu=native" cargo build -p sukaku-forge-classic-rater --profile rater

# Native CPython binding. Install Maturin 1.14.1 into the active environment
# before using these targets.
python-dev:
	$(PYTHON) -m maturin develop --locked --profile python

python-test: python-dev
	$(PYTHON) -m unittest discover -s python/tests -v

python-wheel:
	$(PYTHON) -m maturin build --locked --profile python --out dist/python

python-sdist:
	$(PYTHON) -m maturin sdist --out dist/python

python-dist: python-wheel python-sdist
	$(PYTHON) scripts/validate-python-distribution.py $(PYTHON_PACKAGE_VERSION) dist/python/*.whl dist/python/*.tar.gz

python-check: python-test
	cargo clippy --locked -p sukaku-forge-python --all-targets --all-features -- -D warnings
	$(PYTHON) -m pip check
	$(PYTHON) -m unittest scripts/test_validate_python_distribution.py -v
	$(PYTHON) -m unittest scripts/test_benchmark_python_rater.py -v

# Build the frozen source-derived SE 1.2.1 oracle from a checkout containing
# the pinned commit. This is intentionally separate from normal verification.
build-se121-oracle:
	test -n "$(SE121_SOURCE)"
	sh scripts/build-se121-oracle.sh "$(SE121_SOURCE)"

# Fetch the exact released SudokuMonster v1.18.1 comparator JAR and verify its
# recorded size and SHA-256 before any benchmark uses it.
fetch-sudokumonster-v118:
	sh scripts/fetch-sudokumonster-v118.sh

verify-se121-rater: build-rater
	python3 scripts/verify-se121-oracle.py --classic-rater target/rater/sukaku-forge-rate

verify-se121-rater-slow: build-rater
	python3 scripts/verify-se121-oracle.py --classic-rater target/rater/sukaku-forge-rate --corpus scripts/se121-classic-slow-corpus.json --timeout 240

build-pgexplainer:
	sh scripts/build-pgexplainer.sh

# Generate wasm-bindgen's web loader and binary in Vite's public asset tree.
# Install the matching CLI once with:
# cargo install wasm-bindgen-cli --version 0.2.126 --locked
build-wasm:
	cargo build -p sukaku-forge-wasm-api --target wasm32-unknown-unknown --release
	mkdir -p apps/gui/public/wasm
	wasm-bindgen --version | grep -Fx "wasm-bindgen 0.2.126"
	wasm-bindgen --target web --out-name sukaku_forge_wasm_api --out-dir apps/gui/public/wasm target/wasm32-unknown-unknown/release/sukaku_forge_wasm_api.wasm

check-wasm: build-wasm
	node scripts/smoke-wasm.mjs

# Reproducible browser release: generate the ignored Rust/WASM assets first,
# then require Vite to copy both bindings into the distributable tree.
build-web: check-wasm
	cd apps/gui && npm run build
	test -s apps/gui/dist/wasm/sukaku_forge_wasm_api.js
	test -s apps/gui/dist/wasm/sukaku_forge_wasm_api_bg.wasm

fmt:
	cargo fmt --all --check

test:
	cargo test --workspace

check:
	cargo clippy --workspace --all-targets -- -D warnings

gui-check:
	cd apps/gui && npm ci && npm run typecheck && npm run lint && npm test && npm run build

gui-dev:
	cd apps/gui && npm run dev -- --host 127.0.0.1

verify: fmt check test build
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_benchmark_classic_rater.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_benchmark_hard_corpus.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_benchmark_java_rust.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_benchmark_python_rater.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_hard_puzzle_corpus.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_verify_protected_trace.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_verify_revised_trace.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_verify_se121_oracle.py
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test_validate_python_distribution.py
	sh scripts/verify-java-topology.sh
	python3 scripts/verify-hidden-single-oracle.py
	python3 scripts/verify-direct-oracle.py
	python3 scripts/verify-ported-prefix-oracle.py
	python3 scripts/verify-revised-trace.py
