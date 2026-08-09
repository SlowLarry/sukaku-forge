//! Compact, UI-independent state and topology for Sukaku Forge.

mod candidate_mask;
mod candidate_removals;
mod cell_mask;
mod classic_grid;
mod config;
mod grid;
mod grid_state;
mod ids;
mod puzzle;
mod topology;

pub use candidate_mask::{CandidateMask, DigitIter, PositionIter, PositionMask};
pub use candidate_removals::{CandidateRemoval, CandidateRemovals, CandidateRemovalsBuilder};
pub use cell_mask::{CellIter, CellMask};
pub use classic_grid::ClassicGrid;
pub use config::{NonConsecutiveMode, VariantConfig};
pub use grid::{Grid, GridStateError};
pub use grid_state::GridState;
pub use ids::{CellId, Digit, RegionId};
pub use puzzle::{ParsePuzzleError, Puzzle};
pub use topology::{
    ConstraintTopology, REGION_TYPE_COUNT, SE121_CLASSIC_PEER_COUNT, se121_classic_peers,
    write_all_java_topologies,
};
