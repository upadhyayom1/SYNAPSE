import type { GridConfig, GridPresetSize, ScenarioPreset } from '../types/simulation';

export const GRID_ROWS = 16;
export const GRID_COLS = 16;

export const GRID_SIZE_DIMENSIONS: Record<
  GridPresetSize,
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
    name: 'Tight Bottleneck',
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
    name: 'Obstacle Minefield',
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
    name: 'Narrow Corridor',
    summary:
      'Constrained industrial tunnel network with a razor-tight central service duct and wider outer maintenance conduits.',
    recommendedEfficiency: 55,
    recommendedClearance: 2,
    start: { row: 2, col: 1 },
    goal: { row: 13, col: 14 },
    obstacles: [
      // Upper corridor wall
      [4, 0], [4, 1], [4, 2], [4, 3], [4, 4], [4, 5], [4, 6], [4, 7], [4, 8], [4, 9], [4, 10],
      [5, 3], [5, 4], [5, 5], [5, 6], [5, 7], [5, 8], [5, 9], [5, 10],
      // Central duct gap at col 11, rows 4..5 vs wider passage at cols 13..15
      [4, 12], [5, 12],
      // Lower corridor wall
      [9, 5], [9, 6], [9, 7], [9, 8], [9, 9], [9, 10], [9, 11], [9, 12], [9, 13], [9, 14], [9, 15],
      [10, 5], [10, 6], [10, 7], [10, 8], [10, 9], [10, 10], [10, 11], [10, 12],
      // Narrow western shortcut at col 4, rows 9..10 vs wide western lane cols 0..2
      [9, 3], [10, 3],
    ],
  },
  {
    id: 'open-terrain',
    code: 'SEC-04',
    name: 'Open Terrain',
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
    name: 'No-Solution Trap',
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
];

export function createGridFromPreset(
  preset: ScenarioPreset,
  size: GridPresetSize = 'standard'
): GridConfig {
  const { rows, cols } = GRID_SIZE_DIMENSIONS[size];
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
