//! Minimal corrected SE 1.2.1-derived classic 9×9 rating product.
//!
//! The original producer schedule remains recognizable, uniqueness assumptions
//! are opt-in, and corrected behavior is the normal uniqueness profile. A
//! separate legacy profile exists only for auditing confirmed historical
//! Unique Loop and BUG defects.

use std::fmt;
use std::panic::{self, AssertUnwindSafe};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::thread;

use sukaku_forge_core::{ClassicGrid, ParsePuzzleError, Puzzle};
use sukaku_forge_engine::{
    Se121Rating, Se121Solver, Se121Trace, Se121UniquenessMode, Se121VariantError,
};

/// Maximum supported concurrency for independent-puzzle batch rating.
pub const MAX_THREADS: usize = 256;

/// Reusable configuration for the fixed Classic rating kernel.
#[derive(Clone, Debug)]
pub struct ClassicRater {
    uniqueness_mode: Se121UniquenessMode,
}

impl ClassicRater {
    #[must_use]
    pub fn new() -> Self {
        Self {
            uniqueness_mode: Se121UniquenessMode::Disabled,
        }
    }

    /// Enable or disable techniques which assume that the puzzle has exactly
    /// one solution.
    ///
    /// Unique Loops and BUG are disabled by default. Enabling them restores
    /// their positions in the original SE 1.2.1 producer schedule.
    #[must_use]
    pub fn with_uniqueness(mut self, allow_uniqueness: bool) -> Self {
        self.uniqueness_mode = if allow_uniqueness {
            Se121UniquenessMode::Corrected
        } else {
            Se121UniquenessMode::Disabled
        };
        self
    }

    /// Enable or disable the historical SE 1.2.1 implementations of Unique
    /// Loops and BUG.
    ///
    /// This mode exists for differential audits of historical ratings. It
    /// deliberately restores confirmed defects in those two uniqueness
    /// families and must not be used as the corrected production profile.
    #[must_use]
    pub fn with_legacy_uniqueness(mut self, legacy_uniqueness: bool) -> Self {
        self.uniqueness_mode = if legacy_uniqueness {
            Se121UniquenessMode::Legacy
        } else {
            Se121UniquenessMode::Disabled
        };
        self
    }

    /// Whether Unique Loops and BUG are enabled for this rater.
    #[must_use]
    pub const fn allows_uniqueness(&self) -> bool {
        !matches!(self.uniqueness_mode, Se121UniquenessMode::Disabled)
    }

    /// Whether uniqueness techniques use the historical SE 1.2.1 defects.
    #[must_use]
    pub const fn uses_legacy_uniqueness(&self) -> bool {
        matches!(self.uniqueness_mode, Se121UniquenessMode::Legacy)
    }

    /// Configured uniqueness policy.
    #[must_use]
    pub const fn uniqueness_mode(&self) -> Se121UniquenessMode {
        self.uniqueness_mode
    }

    /// Parse and rate one 81-character classic Sudoku value grid.
    pub fn rate_text(&self, text: &str) -> Result<Se121Rating, RateError> {
        let text = text.trim();
        if text.len() != 81 {
            return Err(RateError::InvalidLength { actual: text.len() });
        }
        let puzzle = Puzzle::parse(text).map_err(RateError::Parse)?;
        let grid = ClassicGrid::from_puzzle(&puzzle);
        Se121Solver
            .rate_with_uniqueness_mode(grid, self.uniqueness_mode)
            .map_err(RateError::Variant)
    }

    /// Parse and solve one Classic puzzle while retaining its complete ordered
    /// selected-inference trace.
    ///
    /// Trace collection is opt-in. The ordinary rating path continues to keep
    /// only ER/EP/ED and does not allocate step descriptions or grid snapshots.
    pub fn trace_text(&self, text: &str) -> Result<Se121Trace, RateError> {
        let text = text.trim();
        if text.len() != 81 {
            return Err(RateError::InvalidLength { actual: text.len() });
        }
        let puzzle = Puzzle::parse(text).map_err(RateError::Parse)?;
        let grid = ClassicGrid::from_puzzle(&puzzle);
        Se121Solver
            .trace_with_uniqueness_mode(grid, self.uniqueness_mode)
            .map_err(RateError::Variant)
    }

    /// Rate an in-memory batch of independent classic Sudoku value grids.
    ///
    /// Results retain the exact input order. With more than one worker, jobs
    /// are claimed dynamically so a difficult puzzle does not hold up a fixed
    /// chunk of otherwise independent work. If multiple puzzles are invalid,
    /// the error for the lowest (zero-based) input index is returned,
    /// regardless of the order in which workers finish.
    ///
    /// `threads` must be in `1..=MAX_THREADS`. An empty batch returns an empty
    /// vector after the thread count has been validated.
    pub fn rate_many<S>(
        &self,
        puzzles: &[S],
        threads: usize,
    ) -> Result<Vec<Se121Rating>, BatchRateError>
    where
        S: AsRef<str> + Sync,
    {
        if !(1..=MAX_THREADS).contains(&threads) {
            return Err(BatchRateError::InvalidThreadCount { requested: threads });
        }
        if puzzles.is_empty() {
            return Ok(Vec::new());
        }
        if threads == 1 || puzzles.len() == 1 {
            let mut ordered = Vec::with_capacity(puzzles.len());
            for (index, puzzle) in puzzles.iter().enumerate() {
                match panic::catch_unwind(AssertUnwindSafe(|| self.rate_text(puzzle.as_ref()))) {
                    Ok(Ok(rating)) => ordered.push(rating),
                    Ok(Err(source)) => return Err(BatchRateError::Puzzle { index, source }),
                    Err(_) => {
                        return Err(BatchRateError::WorkerPanicked {
                            worker: 0,
                            index: Some(index),
                        });
                    }
                }
            }
            return Ok(ordered);
        }

        let worker_count = threads.min(puzzles.len());
        let next_index = AtomicUsize::new(0);
        let cancel = AtomicBool::new(false);
        let results = Mutex::new(
            std::iter::repeat_with(|| None)
                .take(puzzles.len())
                .collect::<Vec<Option<BatchItemResult>>>(),
        );

        thread::scope(|scope| {
            let mut workers = Vec::with_capacity(worker_count);
            for worker in 0..worker_count {
                let cancel = &cancel;
                let next_index = &next_index;
                let results = &results;
                let handle = thread::Builder::new()
                    .name(format!("sukaku-rater-batch-{worker}"))
                    .spawn_scoped(scope, move || {
                        while !cancel.load(Ordering::Acquire) {
                            let index = next_index.fetch_add(1, Ordering::Relaxed);
                            if index >= puzzles.len() {
                                break;
                            }
                            let rated = panic::catch_unwind(AssertUnwindSafe(|| {
                                self.rate_text(puzzles[index].as_ref())
                            }));
                            let result = match rated {
                                Ok(Ok(rating)) => BatchItemResult::Rating(rating),
                                Ok(Err(error)) => BatchItemResult::RateError(error),
                                Err(_) => BatchItemResult::Panicked { worker },
                            };
                            results.lock().unwrap_or_else(|error| error.into_inner())[index] =
                                Some(result);
                        }
                    });

                match handle {
                    Ok(handle) => workers.push((worker, handle)),
                    Err(error) => {
                        cancel.store(true, Ordering::Release);
                        for (_, handle) in workers {
                            let _ = handle.join();
                        }
                        return Err(BatchRateError::WorkerSpawn {
                            worker,
                            message: error.to_string(),
                        });
                    }
                }
            }

            let mut panicked_worker = None;
            for (worker, handle) in workers {
                if handle.join().is_err() {
                    cancel.store(true, Ordering::Release);
                    panicked_worker.get_or_insert(worker);
                }
            }
            if let Some(worker) = panicked_worker {
                return Err(BatchRateError::WorkerPanicked {
                    worker,
                    index: None,
                });
            }

            let mut results = results.lock().unwrap_or_else(|error| error.into_inner());
            let mut ordered = Vec::with_capacity(results.len());
            for (index, result) in results.iter_mut().enumerate() {
                match result.take() {
                    Some(BatchItemResult::Rating(rating)) => ordered.push(rating),
                    Some(BatchItemResult::RateError(source)) => {
                        return Err(BatchRateError::Puzzle { index, source });
                    }
                    Some(BatchItemResult::Panicked { worker }) => {
                        return Err(BatchRateError::WorkerPanicked {
                            worker,
                            index: Some(index),
                        });
                    }
                    None => return Err(BatchRateError::WorkerDisconnected { index }),
                }
            }
            Ok(ordered)
        })
    }
}

impl Default for ClassicRater {
    fn default() -> Self {
        Self::new()
    }
}

/// Invalid input at the intentionally narrow classic-rater boundary.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum RateError {
    InvalidLength { actual: usize },
    Parse(ParsePuzzleError),
    Variant(Se121VariantError),
}

impl fmt::Display for RateError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidLength { actual } => {
                write!(
                    formatter,
                    "puzzle must contain exactly 81 values, got {actual}"
                )
            }
            Self::Parse(error) => error.fmt(formatter),
            Self::Variant(error) => error.fmt(formatter),
        }
    }
}

impl std::error::Error for RateError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::InvalidLength { .. } => None,
            Self::Parse(error) => Some(error),
            Self::Variant(error) => Some(error),
        }
    }
}

#[derive(Debug)]
enum BatchItemResult {
    Rating(Se121Rating),
    RateError(RateError),
    Panicked { worker: usize },
}

/// Failure returned by [`ClassicRater::rate_many`].
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum BatchRateError {
    /// The requested worker count was outside `1..=MAX_THREADS`.
    InvalidThreadCount { requested: usize },
    /// One puzzle was invalid. `index` is zero-based and deterministic.
    Puzzle { index: usize, source: RateError },
    /// The operating system refused to start a worker. `worker` is zero-based.
    WorkerSpawn { worker: usize, message: String },
    /// A worker panicked. `index` is present when the panic occurred while
    /// rating a known puzzle.
    WorkerPanicked { worker: usize, index: Option<usize> },
    /// Workers stopped without producing a result for this zero-based index.
    WorkerDisconnected { index: usize },
}

impl BatchRateError {
    /// Zero-based puzzle index associated with this failure, when known.
    #[must_use]
    pub const fn index(&self) -> Option<usize> {
        match self {
            Self::Puzzle { index, .. } | Self::WorkerDisconnected { index } => Some(*index),
            Self::WorkerPanicked { index, .. } => *index,
            Self::InvalidThreadCount { .. } | Self::WorkerSpawn { .. } => None,
        }
    }
}

impl fmt::Display for BatchRateError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidThreadCount { requested } => write!(
                formatter,
                "thread count must be in 1..={MAX_THREADS}, got {requested}"
            ),
            Self::Puzzle { index, source } => {
                write!(formatter, "puzzle at batch index {index}: {source}")
            }
            Self::WorkerSpawn { worker, message } => write!(
                formatter,
                "failed to start rating worker {}: {message}",
                worker + 1
            ),
            Self::WorkerPanicked {
                worker,
                index: Some(index),
            } => write!(
                formatter,
                "rating worker {} panicked while rating puzzle at batch index {index}",
                worker + 1
            ),
            Self::WorkerPanicked {
                worker,
                index: None,
            } => write!(formatter, "rating worker {} panicked", worker + 1),
            Self::WorkerDisconnected { index } => write!(
                formatter,
                "rating workers stopped before producing a result for puzzle at batch index {index}"
            ),
        }
    }
}

impl std::error::Error for BatchRateError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Puzzle { source, .. } => Some(source),
            Self::InvalidThreadCount { .. }
            | Self::WorkerSpawn { .. }
            | Self::WorkerPanicked { .. }
            | Self::WorkerDisconnected { .. } => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{BatchRateError, ClassicRater, MAX_THREADS, RateError};
    use sukaku_forge_engine::{Rating, Se121Rating, Se121UniquenessMode};

    const SOLVED: &str =
        "123456789456789123789123456214365897365897214897214365531642978642978531978531642";
    const BUG_DEPENDENT_CLASSIC: &str =
        "1.3.5..8...67.9.2.............3....7.6.......8...14..55316...7......8....7....6..";
    const UNIQUE_RECTANGLE_TYPE_3_FIX: &str =
        "1........4.6.891...89.3...4.....5..1..7....2.6.....37..7..6......2...9.....843.5.";

    #[test]
    fn accepts_dot_and_zero_value_grids() {
        let rater = ClassicRater::new();
        let dots = SOLVED.replacen('1', ".", 1);
        let zeros = SOLVED.replacen('1', "0", 1);
        assert_eq!(
            rater.rate_text(&dots).unwrap(),
            rater.rate_text(&zeros).unwrap()
        );
    }

    #[test]
    fn uniqueness_techniques_require_an_explicit_opt_in() {
        assert!(!ClassicRater::new().allows_uniqueness());
        assert!(
            ClassicRater::new()
                .with_uniqueness(true)
                .allows_uniqueness()
        );

        assert_eq!(
            ClassicRater::new()
                .rate_text(BUG_DEPENDENT_CLASSIC)
                .unwrap(),
            Se121Rating::new(
                Rating::from_tenths(71),
                Rating::from_tenths(12),
                Rating::from_tenths(12),
            ),
        );
        assert_eq!(
            ClassicRater::new()
                .with_uniqueness(true)
                .rate_text(BUG_DEPENDENT_CLASSIC)
                .unwrap(),
            Se121Rating::new(
                Rating::from_tenths(57),
                Rating::from_tenths(12),
                Rating::from_tenths(12),
            ),
        );
    }

    #[test]
    fn uniqueness_builders_select_exactly_one_mode_and_false_disables_it() {
        let corrected = ClassicRater::new().with_uniqueness(true);
        assert_eq!(corrected.uniqueness_mode(), Se121UniquenessMode::Corrected);
        assert!(corrected.allows_uniqueness());
        assert!(!corrected.uses_legacy_uniqueness());

        let legacy = ClassicRater::new().with_legacy_uniqueness(true);
        assert_eq!(legacy.uniqueness_mode(), Se121UniquenessMode::Legacy);
        assert!(legacy.allows_uniqueness());
        assert!(legacy.uses_legacy_uniqueness());

        assert_eq!(
            corrected.with_uniqueness(false).uniqueness_mode(),
            Se121UniquenessMode::Disabled
        );
        assert_eq!(
            legacy.with_uniqueness(false).uniqueness_mode(),
            Se121UniquenessMode::Disabled
        );
    }

    #[test]
    fn trace_and_rating_paths_agree_in_every_uniqueness_mode() {
        let raters = [
            ClassicRater::new(),
            ClassicRater::new().with_uniqueness(true),
            ClassicRater::new().with_legacy_uniqueness(true),
        ];
        for rater in raters {
            for puzzle in [SOLVED, BUG_DEPENDENT_CLASSIC, UNIQUE_RECTANGLE_TYPE_3_FIX] {
                assert_eq!(
                    rater.trace_text(puzzle).unwrap().rating(),
                    rater.rate_text(puzzle).unwrap(),
                    "trace/rating mismatch in {:?} mode for {puzzle}",
                    rater.uniqueness_mode()
                );
            }
        }
    }

    #[test]
    fn rejects_non_value_and_non_ascii_inputs() {
        let rater = ClassicRater::new();
        assert_eq!(
            rater.rate_text(&".".repeat(80)),
            Err(RateError::InvalidLength { actual: 80 })
        );
        assert!(matches!(
            rater.rate_text(&format!("{}x", &SOLVED[..80])),
            Err(RateError::Parse(_))
        ));
        assert_eq!(
            rater.rate_text(&"123456789".repeat(81)),
            Err(RateError::InvalidLength { actual: 729 })
        );
    }

    #[test]
    fn in_memory_batch_matches_single_rating_and_preserves_order() {
        let puzzles = vec![
            SOLVED.to_owned(),
            BUG_DEPENDENT_CLASSIC.to_owned(),
            SOLVED.replacen('1', ".", 1),
        ];
        let rater = ClassicRater::new();
        let expected = puzzles
            .iter()
            .map(|puzzle| rater.rate_text(puzzle).unwrap())
            .collect::<Vec<_>>();

        assert_eq!(rater.rate_many(&puzzles, 1).unwrap(), expected);
        assert_eq!(rater.rate_many(&puzzles, 3).unwrap(), expected);
    }

    #[test]
    fn in_memory_batch_reports_the_earliest_invalid_index() {
        let invalid_first = ".".repeat(80);
        let invalid_second = format!("{}x", &SOLVED[..80]);
        let puzzles = [
            SOLVED,
            invalid_first.as_str(),
            invalid_second.as_str(),
            SOLVED,
        ];

        for threads in [1, 4] {
            let error = ClassicRater::new()
                .rate_many(&puzzles, threads)
                .unwrap_err();
            assert_eq!(error.index(), Some(1));
            assert_eq!(
                error,
                BatchRateError::Puzzle {
                    index: 1,
                    source: RateError::InvalidLength { actual: 80 },
                }
            );
        }
    }

    #[test]
    fn in_memory_batch_validates_threads_and_accepts_empty_input() {
        let rater = ClassicRater::new();
        let empty: [&str; 0] = [];
        assert!(rater.rate_many(&empty, 1).unwrap().is_empty());
        assert!(rater.rate_many(&empty, MAX_THREADS).unwrap().is_empty());
        assert_eq!(
            rater.rate_many(&empty, 0),
            Err(BatchRateError::InvalidThreadCount { requested: 0 })
        );
        assert_eq!(
            rater.rate_many(&empty, MAX_THREADS + 1),
            Err(BatchRateError::InvalidThreadCount {
                requested: MAX_THREADS + 1,
            })
        );
    }

    #[test]
    fn corrected_nonprotected_corpus_matches_frozen_expectations() {
        let cases = [
            (
                "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79",
                (12, 12, 12),
            ),
            (
                "200080300060070084030500209000105408000000000402706000301007040720040060004010003",
                (12, 12, 12),
            ),
            (
                "000000907000420180000705026100904000050000040000507009920108000034059000507000000",
                (20, 12, 12),
            ),
            (
                "4.....8.5.3..........7......2.....6.....8.4......1.......6.3.7.5..2.....1.4......",
                (26, 12, 12),
            ),
            (
                "100000002520070049009000500000689000000703000090105030640010025010000070900000008",
                (89, 15, 15),
            ),
            (
                "300205000000000010008060200000007604009300000600080000000000920500104006070000005",
                (93, 12, 12),
            ),
            (
                ".3...89.2..2....4.......567...76...34...53........485.96..3....28.41.6.......617.",
                (72, 12, 12),
            ),
            (
                "........1.....2....34..........5..6...17..3..8....9..4...6...7...8..4..9.2..3.5..",
                (98, 98, 95),
            ),
        ];
        let rater = ClassicRater::new().with_uniqueness(true);
        for (puzzle, (er, ep, ed)) in cases {
            assert_eq!(
                rater.rate_text(puzzle).unwrap(),
                Se121Rating::new(
                    Rating::from_tenths(er),
                    Rating::from_tenths(ep),
                    Rating::from_tenths(ed),
                ),
                "corrected Classic rating mismatch for {puzzle}"
            );
        }
    }
}
