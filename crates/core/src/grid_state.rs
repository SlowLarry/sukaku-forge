use std::fmt;
use std::sync::Arc;

use crate::{
    CandidateMask, CellId, CellMask, ConstraintTopology, Digit, PositionMask, RegionId,
    VariantConfig,
};

mod private {
    pub trait Sealed {}
}

/// Mutable Sudoku state shared by the general grid and the fixed Classic
/// 9x9 kernel.
///
/// Engine code generic over this sealed trait is monomorphized for its grid
/// representation. Calls made with [`crate::ClassicGrid`] therefore use fixed
/// geometry and caches without testing the general grid's representation.
pub trait GridState: private::Sealed + Clone + fmt::Debug {
    /// Compile-time discriminator for hot-path specialization.
    const IS_STATIC_CLASSIC: bool;

    /// Compatibility escape hatch for variant-only and presentation code.
    fn topology(&self) -> &Arc<ConstraintTopology>;

    #[must_use]
    fn is_static_classic(&self) -> bool;

    #[must_use]
    fn config(&self) -> VariantConfig;

    #[must_use]
    fn is_region_type_active(&self, type_index: usize) -> bool;

    #[must_use]
    fn region_count(&self, type_index: usize) -> usize;

    /// Return the ordered cells for an active region family.
    #[must_use]
    fn region_cells(&self, region: RegionId) -> &[u8; 9];

    /// Return the cells for an active region family as a mask.
    #[must_use]
    fn region_mask(&self, region: RegionId) -> CellMask;

    /// Return positions shared by two active regions.
    #[must_use]
    fn overlap_positions(&self, subject: RegionId, other: RegionId) -> PositionMask;

    #[must_use]
    fn cell_region_index(&self, cell: CellId, type_index: usize) -> Option<u8>;

    #[must_use]
    fn cell_position_in_region(&self, cell: CellId, type_index: usize) -> Option<u8>;

    #[must_use]
    fn visible_peers(&self, cell: CellId) -> &[u8];

    #[must_use]
    fn visible_mask(&self, cell: CellId) -> CellMask;

    #[must_use]
    fn value(&self, cell: CellId) -> u8;

    #[must_use]
    fn candidates(&self, cell: CellId) -> CandidateMask;

    #[must_use]
    fn candidate_cells(&self, digit: Digit) -> CellMask;

    #[must_use]
    fn givens(&self) -> CellMask;

    fn set_candidates(&mut self, cell: CellId, new_mask: CandidateMask);

    fn remove_candidate(&mut self, cell: CellId, digit: Digit) -> bool;

    fn remove_candidates(&mut self, cell: CellId, digits: CandidateMask) -> CandidateMask;

    fn place(&mut self, cell: CellId, digit: Digit);

    #[must_use]
    fn empty_cell_count(&self, region: RegionId) -> usize;

    #[must_use]
    fn region_candidate_positions(&self, region: RegionId, digit: Digit) -> PositionMask;

    #[must_use]
    fn values_string(&self) -> String;

    #[must_use]
    fn candidate_string(&self) -> String;

    #[must_use]
    fn is_solved(&self) -> bool;
}

impl private::Sealed for crate::Grid {}

impl GridState for crate::Grid {
    const IS_STATIC_CLASSIC: bool = false;

    #[inline]
    fn topology(&self) -> &Arc<ConstraintTopology> {
        self.topology()
    }

    #[inline]
    fn is_static_classic(&self) -> bool {
        self.is_static_classic()
    }

    #[inline]
    fn config(&self) -> VariantConfig {
        self.config()
    }

    #[inline]
    fn is_region_type_active(&self, type_index: usize) -> bool {
        self.is_region_type_active(type_index)
    }

    #[inline]
    fn region_count(&self, type_index: usize) -> usize {
        self.region_count(type_index)
    }

    #[inline]
    fn region_cells(&self, region: RegionId) -> &[u8; 9] {
        self.region_cells(region)
    }

    #[inline]
    fn region_mask(&self, region: RegionId) -> CellMask {
        self.region_mask(region)
    }

    #[inline]
    fn overlap_positions(&self, subject: RegionId, other: RegionId) -> PositionMask {
        self.overlap_positions(subject, other)
    }

    #[inline]
    fn cell_region_index(&self, cell: CellId, type_index: usize) -> Option<u8> {
        self.cell_region_index(cell, type_index)
    }

    #[inline]
    fn cell_position_in_region(&self, cell: CellId, type_index: usize) -> Option<u8> {
        self.cell_position_in_region(cell, type_index)
    }

    #[inline]
    fn visible_peers(&self, cell: CellId) -> &[u8] {
        self.visible_peers(cell)
    }

    #[inline]
    fn visible_mask(&self, cell: CellId) -> CellMask {
        self.visible_mask(cell)
    }

    #[inline]
    fn value(&self, cell: CellId) -> u8 {
        self.value(cell)
    }

    #[inline]
    fn candidates(&self, cell: CellId) -> CandidateMask {
        self.candidates(cell)
    }

    #[inline]
    fn candidate_cells(&self, digit: Digit) -> CellMask {
        self.candidate_cells(digit)
    }

    #[inline]
    fn givens(&self) -> CellMask {
        self.givens()
    }

    #[inline]
    fn set_candidates(&mut self, cell: CellId, new_mask: CandidateMask) {
        self.set_candidates(cell, new_mask);
    }

    #[inline]
    fn remove_candidate(&mut self, cell: CellId, digit: Digit) -> bool {
        self.remove_candidate(cell, digit)
    }

    #[inline]
    fn remove_candidates(&mut self, cell: CellId, digits: CandidateMask) -> CandidateMask {
        self.remove_candidates(cell, digits)
    }

    #[inline]
    fn place(&mut self, cell: CellId, digit: Digit) {
        self.place(cell, digit);
    }

    #[inline]
    fn empty_cell_count(&self, region: RegionId) -> usize {
        self.empty_cell_count(region)
    }

    #[inline]
    fn region_candidate_positions(&self, region: RegionId, digit: Digit) -> PositionMask {
        self.region_candidate_positions(region, digit)
    }

    #[inline]
    fn values_string(&self) -> String {
        self.values_string()
    }

    #[inline]
    fn candidate_string(&self) -> String {
        self.candidate_string()
    }

    #[inline]
    fn is_solved(&self) -> bool {
        self.is_solved()
    }
}

pub(crate) use private::Sealed;
