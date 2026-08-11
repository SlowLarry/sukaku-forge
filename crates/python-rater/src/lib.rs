//! Native Python bindings for the focused SE 1.2.1 classic rater.

use std::panic::{self, AssertUnwindSafe};

use pyo3::create_exception;
use pyo3::exceptions::{PyException, PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use sukaku_forge_classic_rater::{BatchRateError, ClassicRater, MAX_THREADS};

create_exception!(
    _native,
    _NativeInvalidPuzzleError,
    PyException,
    "Internal invalid-puzzle error; use sukaku_forge.InvalidPuzzleError."
);

/// Python-owned handle to the reusable native rater configuration.
#[pyclass(module = "sukaku_forge._native", name = "_ClassicRater", frozen)]
struct PythonClassicRater {
    inner: ClassicRater,
    allow_uniqueness: bool,
    legacy_uniqueness: bool,
}

#[pymethods]
impl PythonClassicRater {
    #[new]
    #[pyo3(signature = (allow_uniqueness=false, legacy_uniqueness=false))]
    fn new(allow_uniqueness: bool, legacy_uniqueness: bool) -> PyResult<Self> {
        if allow_uniqueness && legacy_uniqueness {
            return Err(PyValueError::new_err(
                "allow_uniqueness and legacy_uniqueness are mutually exclusive",
            ));
        }
        let inner = if legacy_uniqueness {
            ClassicRater::new().with_legacy_uniqueness(true)
        } else {
            ClassicRater::new().with_uniqueness(allow_uniqueness)
        };
        Ok(Self {
            inner,
            allow_uniqueness,
            legacy_uniqueness,
        })
    }

    #[getter]
    fn allow_uniqueness(&self) -> bool {
        self.allow_uniqueness
    }

    #[getter]
    fn legacy_uniqueness(&self) -> bool {
        self.legacy_uniqueness
    }

    /// Rate one puzzle without holding the Python interpreter lock.
    fn rate(&self, py: Python<'_>, puzzle: String) -> PyResult<(u16, u16, u16)> {
        let rating = match py
            .detach(|| panic::catch_unwind(AssertUnwindSafe(|| self.inner.rate_text(&puzzle))))
        {
            Ok(Ok(rating)) => rating,
            Ok(Err(error)) => return Err(native_puzzle_error(None, error.to_string())),
            Err(_) => return Err(PyRuntimeError::new_err("native rater panicked")),
        };
        Ok((
            rating.er().tenths(),
            rating.ep().tenths(),
            rating.ed().tenths(),
        ))
    }

    /// Rate an ordered, materialized batch without holding the interpreter lock.
    fn rate_many(
        &self,
        py: Python<'_>,
        puzzles: Vec<String>,
        threads: usize,
    ) -> PyResult<Vec<(u16, u16, u16)>> {
        validate_threads(threads)?;
        if puzzles.is_empty() {
            return Ok(Vec::new());
        }

        let ratings = match py.detach(|| {
            panic::catch_unwind(AssertUnwindSafe(|| self.inner.rate_many(&puzzles, threads)))
        }) {
            Ok(Ok(ratings)) => ratings,
            Ok(Err(error)) => return Err(batch_error_to_python(error)),
            Err(_) => return Err(PyRuntimeError::new_err("native rater panicked")),
        };
        Ok(ratings
            .into_iter()
            .map(|rating| {
                (
                    rating.er().tenths(),
                    rating.ep().tenths(),
                    rating.ed().tenths(),
                )
            })
            .collect())
    }
}

fn validate_threads(threads: usize) -> PyResult<()> {
    if (1..=MAX_THREADS).contains(&threads) {
        Ok(())
    } else {
        Err(PyValueError::new_err(format!(
            "threads must be between 1 and {MAX_THREADS}, got {threads}"
        )))
    }
}

fn native_puzzle_error(index: Option<usize>, message: String) -> PyErr {
    _NativeInvalidPuzzleError::new_err((index, message))
}

fn batch_error_to_python(error: BatchRateError) -> PyErr {
    match error {
        BatchRateError::Puzzle { index, source } => {
            native_puzzle_error(Some(index), source.to_string())
        }
        BatchRateError::InvalidThreadCount { requested } => PyValueError::new_err(format!(
            "threads must be between 1 and {MAX_THREADS}, got {requested}"
        )),
        other => PyRuntimeError::new_err(other.to_string()),
    }
}

/// Private native module. The stable public API lives in `sukaku_forge`.
#[pymodule]
mod _native {
    use pyo3::prelude::*;

    #[pymodule_export]
    use super::{_NativeInvalidPuzzleError, PythonClassicRater};

    #[pymodule_init]
    fn init(module: &Bound<'_, PyModule>) -> PyResult<()> {
        module.add("MAX_THREADS", super::MAX_THREADS)?;
        module.add("__version__", env!("CARGO_PKG_VERSION"))?;
        Ok(())
    }
}
