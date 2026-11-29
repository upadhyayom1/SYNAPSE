import type { GridConfig, GridPresetSize, ScenarioPreset } from '../types/simulation';

export const GRID_ROWS = 16;
export const GRID_COLS = 16;

export const GRID_SIZE_DIMENSIONS: Record<
  Exclude<GridPresetSize, 'custom'>,
  { rows: number; cols: number; label: string }
> = {
  compact: { rows: 12, cols: 12, label: '12 × 12 Compact' },
  standard: { rows: 16, cols: 16, label: '16 × 16 Standard' },
  extended: { rows: 20, cols: 20, label: '20 × 20 Extended' },
};

export const SCENARIO_PRESETS: ScenarioPreset[] = [
  {
    id: 'tight-bottleneck',
    code: 'SEC-01',
    name: 'Ember Foundry',
    theme: 'forge',
    challenge: 'Short cut vs clearance',
    summary:
      'Direct 1-cell central breach yields minimal step distance between heavy bulkhead walls; southern perimeter avenue preserves clean 2–3 cell obstacle clearance.',
    recommendedEfficiency: 45,
    recommendedClearance: 2,
    start: { row: 6, col: 1 },
    goal: { row: 6, col: 14 },
    obstacles: [
      // Upper bulkhead (rows 0..5, cols 6..9)
      [0, 6], [0, 7], [0, 8], [0, 9],
      [1, 6], [1, 7], [1, 8], [1, 9],
      [2, 6], [2, 7], [2, 8], [2, 9],
      [3, 6], [3, 7], [3, 8], [3, 9],
      [4, 6], [4, 7], [4, 8], [4, 9],
      [5, 6], [5, 7], [5, 8], [5, 9],
      // Narrow 1-cell breach at row 6 (cols 6..9 open)
      // Lower machinery block (rows 7..10, cols 6..9)
      [7, 6], [7, 7], [7, 8], [7, 9],
      [8, 6], [8, 7], [8, 8], [8, 9],
      [9, 6], [9, 7], [9, 8], [9, 9],
      [10, 6], [10, 7], [10, 8], [10, 9],
      // Flanking structural pylons
      [2, 3], [3, 3], [4, 3],
      [9, 3], [10, 3],
      [2, 12], [3, 12], [4, 12],
      [9, 12], [10, 12],
    ],
  },
  {
    id: 'obstacle-minefield',
    code: 'SEC-02',
    name: 'Copper Dunes',
    theme: 'dunes',
    challenge: 'Sparse hazards and route choice',
    summary:
      'Dense staggered pylon clusters create narrow 1-cell interior shortcuts alongside wide flanking bypass channels. Ideal for testing strategy revision.',
    recommendedEfficiency: 50,
    recommendedClearance: 2,
    start: { row: 13, col: 1 },
    goal: { row: 2, col: 14 },
    obstacles: [
      // Staggered minefield clusters (2x2 & 1x2 blocks)
      [11, 4], [11, 5], [12, 4], [12, 5],
      [8, 3], [8, 4], [9, 3],
      [5, 5], [5, 6], [6, 5], [6, 6],
      [2, 4], [3, 4],
      [10, 8], [10, 9], [11, 8], [11, 9],
      [6, 9], [7, 9], [7, 10],
      [3, 8], [3, 9], [4, 8],
      [12, 12], [13, 12],
      [8, 12], [8, 13], [9, 12],
      [4, 11], [4, 12], [5, 11],
    ],
  },
  {
    id: 'narrow-corridor',
    code: 'SEC-03',
    name: 'Tidal Docks',
    theme: 'harbor',
    challenge: 'Crossing choices',
    summary:
      'Open dock apron with separated cargo stacks. Route around the stacks through the center or along the shoreline.',
    recommendedEfficiency: 55,
    recommendedClearance: 2,
    start: { row: 2, col: 1 },
    goal: { row: 13, col: 14 },
    obstacles: [
      [4,3],[4,4],[5,3],[5,4],
      [6,7],[6,8],[7,7],[7,8],
      [10,10],[10,11],[11,10],[11,11],
      [3,11],[4,11],[11,4],[12,4],
    ],
  },
  {
    id: 'open-terrain',
    code: 'SEC-04',
    name: 'Glass Garden',
    theme: 'garden',
    challenge: 'Open field baseline',
    summary:
      'Wide staging floor with sparse structural support columns. Benchmarks baseline parity where direct routing already carries generous clearance.',
    recommendedEfficiency: 50,
    recommendedClearance: 1,
    start: { row: 12, col: 2 },
    goal: { row: 3, col: 13 },
    obstacles: [
      [2, 5], [2, 6],
      [3, 5], [3, 6],
      [11, 10], [11, 11],
      [12, 10], [12, 11],
      [1, 10], [13, 5],
    ],
  },
  {
    id: 'no-solution-trap',
    code: 'SEC-05',
    name: 'Quarantine Divide',
    theme: 'quarantine',
    challenge: 'No route verification case',
    summary:
      'Sealed containment partition completely isolates origin from destination. Verifies deterministic rejection without fabricating an invalid route.',
    recommendedEfficiency: 50,
    recommendedClearance: 1,
    start: { row: 7, col: 2 },
    goal: { row: 7, col: 13 },
    obstacles: [
      // Continuous vertical containment bulkhead at col 8
      [0, 8], [1, 8], [2, 8], [3, 8], [4, 8], [5, 8], [6, 8], [7, 8],
      [8, 8], [9, 8], [10, 8], [11, 8], [12, 8], [13, 8], [14, 8], [15, 8],
      // Auxiliary chamber bulkheads
      [4, 4], [5, 4], [10, 4], [11, 4],
      [4, 11], [5, 11], [10, 11], [11, 11],
    ],
  },
  {
    id: 'frost-commons', code: 'SEC-06', name: 'Frost Commons', theme: 'frost',
    challenge: 'Clearance around scattered ice',
    summary: 'An open research floor with isolated ice formations. The direct route is short; wider arcs increase clearance.',
    recommendedEfficiency: 55, recommendedClearance: 1,
    start: { row: 13, col: 2 }, goal: { row: 2, col: 13 },
    obstacles: [[10,4],[10,5],[9,5],[7,7],[7,8],[6,8],[4,10],[4,11],[12,10],[3,5]],
  },
  {
    id: 'neon-switchyard', code: 'SEC-07', name: 'Neon Switchyard', theme: 'circuit',
    challenge: 'Multiple viable passages',
    summary: 'A cybernetic logistics yard with compact machine islands and several competing routes across open lanes.',
    recommendedEfficiency: 60, recommendedClearance: 1,
    start: { row: 8, col: 1 }, goal: { row: 8, col: 14 },
    obstacles: [[4,5],[4,6],[5,5],[5,6],[10,5],[10,6],[11,5],[11,6],[6,9],[7,9],[9,9],[10,9],[2,12],[13,12]],
  },
  {
    id: 'redrock-basin', code: 'SEC-08', name: 'Redrock Basin', theme: 'canyon',
    challenge: 'Distance against exposure',
    summary: 'Scattered rock shelves in a broad basin leave short exposed crossings and longer unobstructed sweeps.',
    recommendedEfficiency: 40, recommendedClearance: 2,
    start: { row: 12, col: 2 }, goal: { row: 3, col: 13 },
    obstacles: [[9,4],[9,5],[8,4],[5,6],[5,7],[6,6],[10,9],[10,10],[4,10],[3,10],[12,12]],
  },
  {
    id: 'orchard-run', code: 'SEC-09', name: 'Verdant Orchard', theme: 'orchard',
    challenge: 'Tree clusters and open diagonals',
    summary: 'Loose planting clusters leave room to compare a direct weave with a clean perimeter route.',
    recommendedEfficiency: 50, recommendedClearance: 2,
    start: { row: 2, col: 2 }, goal: { row: 13, col: 13 },
    obstacles: [[4,4],[4,5],[5,4],[7,7],[7,8],[8,7],[10,10],[10,11],[11,10],[3,11],[12,4]],
  },
  {
    id: 'lunar-relay', code: 'SEC-10', name: 'Lunar Relay', theme: 'lunar',
    challenge: 'Crater avoidance',
    summary: 'A sparse lunar test pad with separated crater rims and a central comms mast. Several routes reach the relay.',
    recommendedEfficiency: 60, recommendedClearance: 1,
    start: { row: 13, col: 1 }, goal: { row: 2, col: 14 },
    obstacles: [[11,4],[11,5],[10,4],[7,7],[7,8],[8,7],[4,10],[4,11],[5,10],[2,5],[12,11]],
  },
  {
    id: 'civic-plaza', code: 'SEC-11', name: 'Aurelian Plaza', theme: 'plaza',
    challenge: 'Monuments with wide bypasses',
    summary: 'A spacious stone plaza with a fountain and small monuments. No forced maze; routes trade turns for distance.',
    recommendedEfficiency: 55, recommendedClearance: 1,
    start: { row: 8, col: 1 }, goal: { row: 8, col: 14 },
    obstacles: [[7,7],[7,8],[8,7],[8,8],[4,4],[4,5],[11,4],[11,5],[4,11],[11,11]],
  },
  {
    id: 'delta-marsh', code: 'SEC-12', name: 'Delta Marsh', theme: 'wetland',
    challenge: 'Island gaps and clearance',
    summary: 'Small reed islands and service platforms break up a mostly open wetland survey area.',
    recommendedEfficiency: 45, recommendedClearance: 2,
    start: { row: 12, col: 1 }, goal: { row: 3, col: 14 },
    obstacles: [[10,4],[9,4],[10,5],[7,6],[7,7],[6,7],[5,10],[5,11],[4,11],[12,10],[2,6]],
  },
];

export function createGridFromPreset(
  preset: ScenarioPreset,
  size: Exclude<GridPresetSize, 'custom'> | { rows: number; cols: number } = 'standard'
): GridConfig {
  const { rows, cols } = typeof size === 'string' ? GRID_SIZE_DIMENSIONS[size] : size;
  if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 8 || cols < 8 || rows > 32 || cols > 32) {
    throw new RangeError('Grid dimensions must be whole numbers from 8 to 32.');
  }
  const obstacles: boolean[][] = Array.from({ length: rows }, () =>
    Array.from({ length: cols }, () => false)
  );

  const rowScale = rows / GRID_ROWS;
  const colScale = cols / GRID_COLS;

  for (const [r, c] of preset.obstacles) {
    const nr = Math.min(rows - 1, Math.max(0, Math.round(r * rowScale)));
    const nc = Math.min(cols - 1, Math.max(0, Math.round(c * colScale)));
    obstacles[nr][nc] = true;
    // Preserve continuous vertical seal for No-Solution Trap at any grid size
    if (preset.id === 'no-solution-trap' && c === 8) {
      for (let rr = 0; rr < rows; rr++) {
        obstacles[rr][nc] = true;
      }
    }
  }

  const start = {
    row: Math.min(rows - 1, Math.max(0, Math.round(preset.start.row * rowScale))),
    col: Math.min(cols - 1, Math.max(0, Math.round(preset.start.col * colScale))),
  };
  const goal = {
    row: Math.min(rows - 1, Math.max(0, Math.round(preset.goal.row * rowScale))),
    col: Math.min(cols - 1, Math.max(0, Math.round(preset.goal.col * colScale))),
  };

  obstacles[start.row][start.col] = false;
  obstacles[goal.row][goal.col] = false;

  return {
    rows,
    cols,
    start,
    goal,
    obstacles,
  };
}

export function cloneGrid(grid: GridConfig): GridConfig {
  return {
    rows: grid.rows,
    cols: grid.cols,
    start: { ...grid.start },
    goal: { ...grid.goal },
    obstacles: grid.obstacles.map((row) => [...row]),
  };
}
