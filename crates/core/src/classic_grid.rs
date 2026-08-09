use std::array;
use std::sync::{Arc, OnceLock};

use crate::grid_state::{GridState, Sealed};
use crate::puzzle::candidate_string;
use crate::topology::{
    CLASSIC_REGION_COUNT, CLASSIC_REGION_TYPE_COUNT, classic_cell_position_in_region,
    classic_cell_region_index, classic_overlap_positions, classic_region_cells,
    classic_region_mask, classic_region_slot, classic_visible_mask, classic_visible_peers,
};
use crate::{
    CandidateMask, CellId, CellMask, ConstraintTopology, Digit, GridStateError, PositionMask,
    Puzzle, RegionId, VariantConfig,
};

type ClassicRegionPositions = [[PositionMask; 10]; CLASSIC_REGION_COUNT];

static CLASSIC_COMPATIBILITY_TOPOLOGY: OnceLock<Arc<ConstraintTopology>> = OnceLock::new();

/// Mutable state specialized for fixed Classic 9x9 Sudoku.
///
/// This representation carries neither a topology tag nor variant caches.
/// Engine code generic over [`GridState`] is monomorphized directly onto its
/// compile-time geometry and fixed block/row/column caches.
#[derive(Debug, Eq, PartialEq)]
pub struct ClassicGrid {
    values: [u8; CellId::COUNT],
    candidates: [CandidateMask; CellId::COUNT],
    candidate_cells: [CellMask; 10],
    givens: CellMask,
    empty_regions: [u8; CLASSIC_REGION_COUNT],
    region_positions: Box<ClassicRegionPositions>,
}

impl Clone for ClassicGrid {
    fn clone(&self) -> Self {
        Self {
            values: self.values,
            candidates: self.candidates,
            candidate_cells: self.candidate_cells,
            givens: self.givens,
            empty_regions: self.empty_regions,
            region_positions: self.region_positions.clone(),
        }
    }

    fn clone_from(&mut self, source: &Self) {
        self.values = source.values;
        self.candidates = source.candidates;
        self.candidate_cells = source.candidate_cells;
        self.givens = source.givens;
        self.empty_regions = source.empty_regions;
        *self.region_positions = *source.region_positions;
    }
}

impl ClassicGrid {
    #[must_use]
    pub fn from_puzzle(puzzle: &Puzzle) -> Self {
        let (values, candidates, givens) = match puzzle {
            Puzzle::Values { values, givens } => {
                let candidates = array::from_fn(|index| {
                    if values[index] == 0 {
                        CandidateMask::ALL
                    } else {
                        CandidateMask::EMPTY
                    }
                });
                (*values, candidates, *givens)
            }
            Puzzle::Pencilmarks(candidates) => ([0; CellId::COUNT], *candidates, CellMask::EMPTY),
        };
        let mut grid = Self {
            values,
            candidates,
            candidate_cells: [CellMask::EMPTY; 10],
            givens,
            empty_regions: [0; CLASSIC_REGION_COUNT],
            region_positions: Box::new([[PositionMask::EMPTY; 10]; CLASSIC_REGION_COUNT]),
        };
        grid.rebuild_empty_regions();
        grid.rebuild_region_positions();
        if matches!(puzzle, Puzzle::Values { .. }) {
            for index in 0_u8..81 {
                let value = grid.values[usize::from(index)];
                if let Some(digit) = Digit::new(value) {
                    grid.remove_conflicting_candidates(
                        CellId::new(index).expect("cell index loop"),
                        digit,
                    );
                }
            }
        }
        grid
    }

    /// Restore an exact Classic Java trace snapshot without recomputing its
    /// candidate masks.
    pub fn from_snapshot(
        values_puzzle: &Puzzle,
        candidates_puzzle: &Puzzle,
    ) -> Result<Self, GridStateError> {
        let Puzzle::Values { values, givens } = values_puzzle else {
            return Err(GridStateError::ExpectedValues);
        };
        let Puzzle::Pencilmarks(display_candidates) = candidates_puzzle else {
            return Err(GridStateError::ExpectedPencilmarks);
        };
        let candidates = array::from_fn(|index| {
            if values[index] == 0 {
                display_candidates[index]
            } else {
                CandidateMask::EMPTY
            }
        });
        let mut grid = Self {
            values: *values,
            candidates,
            candidate_cells: [CellMask::EMPTY; 10],
            givens: *givens,
            empty_regions: [0; CLASSIC_REGION_COUNT],
            region_positions: Box::new([[PositionMask::EMPTY; 10]; CLASSIC_REGION_COUNT]),
        };
        grid.rebuild_empty_regions();
        grid.rebuild_region_positions();
        Ok(grid)
    }

    #[must_use]
    pub fn topology(&self) -> &Arc<ConstraintTopology> {
        CLASSIC_COMPATIBILITY_TOPOLOGY
            .get_or_init(|| Arc::new(ConstraintTopology::new(VariantConfig::default())))
    }

    #[must_use]
    pub const fn is_static_classic(&self) -> bool {
        true
    }

    #[must_use]
    pub fn config(&self) -> VariantConfig {
        VariantConfig::default()
    }

    #[must_use]
    pub const fn is_region_type_active(&self, type_index: usize) -> bool {
        type_index < CLASSIC_REGION_TYPE_COUNT
    }

    #[must_use]
    pub const fn region_count(&self, type_index: usize) -> usize {
        if type_index < 5 {
            9
        } else if type_index < 10 {
            1
        } else {
            0
        }
    }

    #[must_use]
    /// Return the ordered cells of a block, row, or column region.
    pub const fn region_cells(&self, region: RegionId) -> &[u8; 9] {
        classic_region_cells(region)
    }

    #[must_use]
    /// Return the mask of a block, row, or column region.
    pub const fn region_mask(&self, region: RegionId) -> CellMask {
        classic_region_mask(region)
    }

    #[must_use]
    /// Return positions shared by two block, row, or column regions.
    pub fn overlap_positions(&self, subject: RegionId, other: RegionId) -> PositionMask {
        classic_overlap_positions(subject, other)
    }

    #[must_use]
    pub const fn cell_region_index(&self, cell: CellId, type_index: usize) -> Option<u8> {
        classic_cell_region_index(cell, type_index)
    }

    #[must_use]
    pub const fn cell_position_in_region(&self, cell: CellId, type_index: usize) -> Option<u8> {
        classic_cell_position_in_region(cell, type_index)
    }

    #[must_use]
    pub const fn visible_peers(&self, cell: CellId) -> &[u8] {
        classic_visible_peers(cell)
    }

    #[must_use]
    pub const fn visible_mask(&self, cell: CellId) -> CellMask {
        classic_visible_mask(cell)
    }

    #[must_use]
    pub const fn value(&self, cell: CellId) -> u8 {
        self.values[cell.index()]
    }

    #[must_use]
    pub const fn candidates(&self, cell: CellId) -> CandidateMask {
        self.candidates[cell.index()]
    }

    #[must_use]
    pub const fn candidate_cells(&self, digit: Digit) -> CellMask {
        self.candidate_cells[digit.get() as usize]
    }

    #[must_use]
    pub const fn givens(&self) -> CellMask {
        self.givens
    }

    pub fn set_candidates(&mut self, cell: CellId, new_mask: CandidateMask) {
        let old_mask = self.candidates(cell);
        if old_mask == new_mask {
            return;
        }
        self.candidates[cell.index()] = new_mask;
        self.update_region_positions(cell, old_mask, new_mask);
    }

    pub fn remove_candidate(&mut self, cell: CellId, digit: Digit) -> bool {
        let old_mask = self.candidates(cell);
        if !old_mask.contains(digit) {
            return false;
        }
        self.set_candidates(cell, old_mask.without(CandidateMask::of(digit)));
        true
    }

    pub fn remove_candidates(&mut self, cell: CellId, digits: CandidateMask) -> CandidateMask {
        let old_mask = self.candidates(cell);
        let removed = old_mask.intersect(digits);
        if !removed.is_empty() {
            self.set_candidates(cell, old_mask.without(digits));
        }
        removed
    }

    pub fn place(&mut self, cell: CellId, digit: Digit) {
        if self.values[cell.index()] == 0 {
            for type_index in 0..CLASSIC_REGION_TYPE_COUNT {
                let region_index = classic_cell_region_index(cell, type_index)
                    .expect("classic cell belongs to every active family");
                let slot = classic_region_slot(type_index, usize::from(region_index));
                self.empty_regions[slot] -= 1;
            }
        }
        self.values[cell.index()] = digit.get();
        self.set_candidates(cell, CandidateMask::EMPTY);
        self.remove_conflicting_candidates(cell, digit);
    }

    #[must_use]
    pub const fn empty_cell_count(&self, region: RegionId) -> usize {
        self.empty_regions[classic_region_slot(region.type_index(), region.region_index())] as usize
    }

    #[must_use]
    pub fn region_candidate_positions(&self, region: RegionId, digit: Digit) -> PositionMask {
        self.region_positions[classic_region_slot(region.type_index(), region.region_index())]
            [usize::from(digit.get())]
    }

    #[must_use]
    pub fn values_string(&self) -> String {
        self.values
            .iter()
            .map(|value| {
                if *value == 0 {
                    '.'
                } else {
                    char::from(b'0' + value)
                }
            })
            .collect()
    }

    /// Java-compatible 729-character view, including a solved value in its
    /// candidate slot.
    #[must_use]
    pub fn candidate_string(&self) -> String {
        let display_masks = array::from_fn(|index| {
            Digit::new(self.values[index]).map_or(self.candidates[index], CandidateMask::of)
        });
        candidate_string(&display_masks)
    }

    #[must_use]
    pub fn is_solved(&self) -> bool {
        self.values.iter().all(|value| *value != 0)
    }

    fn remove_conflicting_candidates(&mut self, source: CellId, digit: Digit) {
        for &raw_peer in classic_visible_peers(source) {
            self.remove_candidate(CellId::new(raw_peer).expect("classic peer"), digit);
        }
    }

    fn rebuild_empty_regions(&mut self) {
        self.empty_regions = [0; CLASSIC_REGION_COUNT];
        for raw_cell in 0_u8..81 {
            let cell = CellId::new(raw_cell).expect("cell index loop");
            if self.value(cell) != 0 {
                continue;
            }
            for type_index in 0..CLASSIC_REGION_TYPE_COUNT {
                let region_index = classic_cell_region_index(cell, type_index)
                    .expect("classic cell belongs to every active family");
                self.empty_regions[classic_region_slot(type_index, usize::from(region_index))] += 1;
            }
        }
    }

    fn rebuild_region_positions(&mut self) {
        self.candidate_cells = [CellMask::EMPTY; 10];
        self.region_positions.fill([PositionMask::EMPTY; 10]);
        for raw_cell in 0_u8..81 {
            let cell = CellId::new(raw_cell).expect("cell index loop");
            self.update_region_positions(cell, CandidateMask::EMPTY, self.candidates(cell));
        }
    }

    fn update_region_positions(
        &mut self,
        cell: CellId,
        old_mask: CandidateMask,
        new_mask: CandidateMask,
    ) {
        let removed = old_mask.without(new_mask);
        let added = new_mask.without(old_mask);
        if removed.is_empty() && added.is_empty() {
            return;
        }
        for digit in removed.iter() {
            self.candidate_cells[usize::from(digit.get())].remove(cell);
        }
        for digit in added.iter() {
            self.candidate_cells[usize::from(digit.get())].insert(cell);
        }
        update_classic_region_positions(&mut self.region_positions, cell, removed, false);
        update_classic_region_positions(&mut self.region_positions, cell, added, true);
    }
}

#[inline]
fn update_classic_region_positions(
    positions: &mut ClassicRegionPositions,
    cell: CellId,
    digits: CandidateMask,
    add: bool,
) {
    let row = usize::from(cell.row());
    let column = usize::from(cell.column());
    let slots_and_positions = [
        (
            classic_region_slot(0, row / 3 * 3 + column / 3),
            ((row % 3) * 3 + column % 3) as u8,
        ),
        (classic_region_slot(1, row), column as u8),
        (classic_region_slot(2, column), row as u8),
    ];
    for digit in digits.iter() {
        let digit_index = usize::from(digit.get());
        for (slot, position) in slots_and_positions {
            if add {
                positions[slot][digit_index].insert(position);
            } else {
                positions[slot][digit_index].remove(position);
            }
        }
    }
}

impl Sealed for ClassicGrid {}

impl GridState for ClassicGrid {
    const IS_STATIC_CLASSIC: bool = true;

    #[inline]
    fn topology(&self) -> &Arc<ConstraintTopology> {
        self.topology()
    }

    #[inline]
    fn is_static_classic(&self) -> bool {
        true
    }

    #[inline]
    fn config(&self) -> VariantConfig {
        VariantConfig::default()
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

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use super::ClassicGrid;
    use crate::topology::CLASSIC_REGION_TYPE_COUNT;
    use crate::{
        CandidateMask, CellId, ConstraintTopology, Digit, Grid, Puzzle, REGION_TYPE_COUNT,
        RegionId, VariantConfig,
    };

    fn general_grid(puzzle: &Puzzle) -> Grid {
        Grid::from_puzzle(
            Arc::new(ConstraintTopology::new(VariantConfig::default())),
            puzzle,
        )
    }

    fn assert_geometry_equal(general: &Grid, classic: &ClassicGrid) {
        assert_eq!(general.config(), classic.config());
        for type_index in 0..REGION_TYPE_COUNT {
            assert_eq!(
                general.is_region_type_active(type_index),
                classic.is_region_type_active(type_index),
                "active family {type_index}"
            );
            assert_eq!(
                general.region_count(type_index),
                classic.region_count(type_index),
                "region count for family {type_index}"
            );
        }
        for type_index in 0..CLASSIC_REGION_TYPE_COUNT {
            for region_index in 0_u8..9 {
                let region = RegionId::new(type_index as u8, region_index).unwrap();
                assert_eq!(
                    general.region_cells(region),
                    classic.region_cells(region),
                    "cells in {region:?}"
                );
                assert_eq!(
                    general.region_mask(region),
                    classic.region_mask(region),
                    "mask for {region:?}"
                );
                for other_type in 0..CLASSIC_REGION_TYPE_COUNT {
                    for other_index in 0_u8..9 {
                        let other = RegionId::new(other_type as u8, other_index).unwrap();
                        assert_eq!(
                            general.overlap_positions(region, other),
                            classic.overlap_positions(region, other),
                            "overlap {region:?} with {other:?}"
                        );
                    }
                }
            }
        }
        for raw_cell in 0_u8..81 {
            let cell = CellId::new(raw_cell).unwrap();
            assert_eq!(
                general.visible_peers(cell),
                classic.visible_peers(cell),
                "peers for {cell}"
            );
            assert_eq!(general.visible_mask(cell), classic.visible_mask(cell));
            for type_index in 0..CLASSIC_REGION_TYPE_COUNT {
                assert_eq!(
                    general.cell_region_index(cell, type_index),
                    classic.cell_region_index(cell, type_index),
                    "region membership for {cell}, family {type_index}"
                );
                assert_eq!(
                    general.cell_position_in_region(cell, type_index),
                    classic.cell_position_in_region(cell, type_index),
                    "region position for {cell}, family {type_index}"
                );
            }
        }
    }

    fn assert_state_equal(general: &Grid, classic: &ClassicGrid) {
        assert_eq!(general.values_string(), classic.values_string());
        assert_eq!(general.candidate_string(), classic.candidate_string());
        assert_eq!(general.givens(), classic.givens());
        for raw_cell in 0_u8..81 {
            let cell = CellId::new(raw_cell).unwrap();
            assert_eq!(general.value(cell), classic.value(cell), "value at {cell}");
            assert_eq!(
                general.candidates(cell),
                classic.candidates(cell),
                "candidates at {cell}"
            );
        }
        for value in 1_u8..=9 {
            let digit = Digit::new(value).unwrap();
            assert_eq!(
                general.candidate_cells(digit),
                classic.candidate_cells(digit)
            );
            for type_index in 0..CLASSIC_REGION_TYPE_COUNT {
                for region_index in 0_u8..9 {
                    let region = RegionId::new(type_index as u8, region_index).unwrap();
                    assert_eq!(
                        general.region_candidate_positions(region, digit),
                        classic.region_candidate_positions(region, digit),
                        "candidate positions for {region:?}, digit {digit}"
                    );
                    assert_eq!(
                        general.empty_cell_count(region),
                        classic.empty_cell_count(region),
                        "empty count for {region:?}"
                    );
                }
            }
        }
    }

    #[test]
    fn geometry_matches_general_default_topology_exhaustively() {
        let puzzle = Puzzle::parse(&".".repeat(81)).unwrap();
        let general = general_grid(&puzzle);
        let classic = ClassicGrid::from_puzzle(&puzzle);
        assert_geometry_equal(&general, &classic);
    }

    #[test]
    fn state_caches_match_through_mutations_clones_and_rollback() {
        let puzzle = Puzzle::parse(
            "53..7....6..195....98....6.8...6...34..8.3..17...2...6.6....28....419..5....8..79",
        )
        .unwrap();
        let mut general = general_grid(&puzzle);
        let mut classic = ClassicGrid::from_puzzle(&puzzle);
        assert_state_equal(&general, &classic);

        let mut random = 0xd1b5_4a32_d192_ed03_u64;
        for step in 0..2_048 {
            random ^= random << 13;
            random ^= random >> 7;
            random ^= random << 17;
            let cell = CellId::new((random % 81) as u8).unwrap();
            let digit = Digit::new(((random >> 8) % 9 + 1) as u8).unwrap();
            let mask = CandidateMask::from_bits(((random >> 17) as u16 & 0x01ff) << 1);
            match step % 4 {
                0 => assert_eq!(
                    general.remove_candidate(cell, digit),
                    classic.remove_candidate(cell, digit)
                ),
                1 => {
                    general.set_candidates(cell, mask);
                    classic.set_candidates(cell, mask);
                }
                2 => {
                    general.place(cell, digit);
                    classic.place(cell, digit);
                }
                _ => assert_eq!(
                    general.remove_candidates(cell, mask),
                    classic.remove_candidates(cell, mask)
                ),
            }
            assert_state_equal(&general, &classic);
            if step % 127 == 0 {
                assert_state_equal(&general.clone(), &classic.clone());
                let mut target = ClassicGrid::from_puzzle(&puzzle);
                let allocation = target.region_positions.as_ptr();
                target.clone_from(&classic);
                assert_eq!(target.region_positions.as_ptr(), allocation);
                assert_eq!(target, classic);
            }
        }

        for _ in 0..64 {
            let general_before = general.clone();
            let classic_before = classic.clone();
            let mut originals = Vec::with_capacity(32);
            let mut touched = [false; 81];
            for _ in 0..32 {
                random ^= random << 13;
                random ^= random >> 7;
                random ^= random << 17;
                let cell = CellId::new((random % 81) as u8).unwrap();
                let digit = Digit::new(((random >> 8) % 9 + 1) as u8).unwrap();
                if !touched[cell.index()] {
                    touched[cell.index()] = true;
                    originals.push((cell, general.candidates(cell)));
                }
                assert_eq!(
                    general.remove_candidate(cell, digit),
                    classic.remove_candidate(cell, digit)
                );
            }
            assert_state_equal(&general, &classic);
            for &(cell, candidates) in &originals {
                general.set_candidates(cell, candidates);
                classic.set_candidates(cell, candidates);
            }
            assert_eq!(classic, classic_before);
            assert_eq!(general.values_string(), general_before.values_string());
            assert_eq!(
                general.candidate_string(),
                general_before.candidate_string()
            );
            assert_state_equal(&general, &classic);
        }
    }

    #[test]
    fn exact_snapshot_matches_general_representation() {
        let values = Puzzle::parse(
            "1................................................................................",
        )
        .unwrap();
        let mut display = ['.'; 729];
        display[0] = '1';
        display[9 + 4] = '5';
        display[80 * 9 + 8] = '9';
        let candidates = Puzzle::parse(&display.iter().collect::<String>()).unwrap();
        let general = Grid::from_snapshot(
            Arc::new(ConstraintTopology::new(VariantConfig::default())),
            &values,
            &candidates,
        )
        .unwrap();
        let classic = ClassicGrid::from_snapshot(&values, &candidates).unwrap();
        assert_state_equal(&general, &classic);
    }
}
