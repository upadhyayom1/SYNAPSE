import type {
  Coord,
  GridConfig,
  PathMetrics,
  VerificationChecks,
} from '../types/simulation';

export const ROW_LABELS = [
  'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H',
  'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P',
  'Q', 'R', 'S', 'T',
];

export const DIRECTIONS: readonly Coord[] = [
  { row: -1, col: 0 },
  { row: 0, col: 1 },
  { row: 1, col: 0 },
  { row: 0, col: -1 },
];

export function coordKey(c: Coord): string {
  return `${c.row},${c.col}`;
}

export function coordsEqual(a: Coord, b: Coord): boolean {
  return a.row === b.row && a.col === b.col;
}

export function formatCoord(c: Coord): string {
  const rowChar = ROW_LABELS[c.row] ?? `R${c.row + 1}`;
  const colStr = String(c.col + 1).padStart(2, '0');
  return `${rowChar}-${colStr}`;
}

export function manhattan(a: Coord, b: Coord): number {
  return Math.abs(a.row - b.row) + Math.abs(a.col - b.col);
}

/**
 * Computes Chebyshev clearance (8-directional distance to nearest obstacle cell)
 * for every cell in the grid. Blocked cells have clearance 0.
 * Cells directly touching an obstacle (orthogonally or diagonally) have clearance 1.
 * Capped at 4 for open interior space.
 */
export function computeClearanceMap(grid: GridConfig): number[][] {
  const { rows, cols, obstacles } = grid;
  const dist: number[][] = Array.from({ length: rows }, () =>
    Array.from({ length: cols }, () => 4)
  );

  const queue: Coord[] = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (obstacles[r][c]) {
        dist[r][c] = 0;
        queue.push({ row: r, col: c });
      }
    }
  }

  if (queue.length === 0) {
    return dist;
  }

  let head = 0;
  while (head < queue.length) {
    const curr = queue[head++];
    const nextDist = dist[curr.row][curr.col] + 1;
    if (nextDist > 4) continue;

    for (let dr = -1; dr <= 1; dr++) {
      for (let dc = -1; dc <= 1; dc++) {
        if (dr === 0 && dc === 0) continue;
        const nr = curr.row + dr;
        const nc = curr.col + dc;
        if (nr >= 0 && nr < rows && nc >= 0 && nc < cols) {
          if (dist[nr][nc] > nextDist) {
            dist[nr][nc] = nextDist;
            queue.push({ row: nr, col: nc });
          }
        }
      }
    }
  }

  return dist;
}

/**
 * Standard clearance-weighted traversal cost for a cell.
 * Open cells (clearance >= 3) cost 1.0.
 * Clearance 2 adds a moderate buffer penalty.
 * Clearance 1 (tightly adjacent to obstacle) adds a high safety penalty.
 */
export function getStepWeightedCost(clearance: number, penaltyScale = 3.2): number {
  if (clearance <= 0) return Infinity;
  if (clearance === 1) return 1 + penaltyScale * 1.65;
  if (clearance === 2) return 1 + penaltyScale * 0.42;
  if (clearance === 3) return 1 + penaltyScale * 0.08;
  return 1.0;
}

export interface SearchOutput {
  path: Coord[] | null;
  expandedOrder: Coord[];
  frontierNodes: Coord[];
  nodesExpanded: number;
  computeMs: number;
}

interface HeapNode {
  coord: Coord;
  f: number;
  g: number;
  tieBreaker: number;
}

class MinHeap {
  private items: HeapNode[] = [];

  get size(): number {
    return this.items.length;
  }

  push(node: HeapNode): void {
    this.items.push(node);
    this.bubbleUp(this.items.length - 1);
  }

  pop(): HeapNode | undefined {
    if (this.items.length === 0) return undefined;
    const top = this.items[0];
    const last = this.items.pop()!;
    if (this.items.length > 0) {
      this.items[0] = last;
      this.sinkDown(0);
    }
    return top;
  }

  private compare(a: HeapNode, b: HeapNode): number {
    if (Math.abs(a.f - b.f) > 1e-6) return a.f - b.f;
    return a.tieBreaker - b.tieBreaker;
  }

  private bubbleUp(index: number): void {
    while (index > 0) {
      const parent = Math.floor((index - 1) / 2);
      if (this.compare(this.items[index], this.items[parent]) < 0) {
        [this.items[index], this.items[parent]] = [this.items[parent], this.items[index]];
        index = parent;
      } else {
        break;
      }
    }
  }

  private sinkDown(index: number): void {
    const len = this.items.length;
    while (true) {
      let smallest = index;
      const left = 2 * index + 1;
      const right = 2 * index + 2;

      if (left < len && this.compare(this.items[left], this.items[smallest]) < 0) {
        smallest = left;
      }
      if (right < len && this.compare(this.items[right], this.items[smallest]) < 0) {
        smallest = right;
      }
      if (smallest !== index) {
        [this.items[index], this.items[smallest]] = [this.items[smallest], this.items[index]];
        index = smallest;
      } else {
        break;
      }
    }
  }
}

function reconstructPath(cameFrom: Map<string, Coord>, goal: Coord): Coord[] {
  const path: Coord[] = [goal];
  let currKey = coordKey(goal);
  while (cameFrom.has(currKey)) {
    const prev = cameFrom.get(currKey)!;
    path.push(prev);
    currKey = coordKey(prev);
  }
  path.reverse();
  return path;
}

/**
 * Efficiency Agent: 4-directional A* with Manhattan heuristic.
 * Optional clearanceBias > 0 is used strictly during evidence-based Strategy Revision.
 */
export function runAStar(
  grid: GridConfig,
  clearanceMap: number[][],
  clearanceBias = 0
): SearchOutput {
  const t0 = performance.now();
  const { rows, cols, start, goal, obstacles } = grid;

  if (obstacles[start.row]?.[start.col] || obstacles[goal.row]?.[goal.col]) {
    return { path: null, expandedOrder: [], frontierNodes: [], nodesExpanded: 0, computeMs: 0.1 };
  }

  const heap = new MinHeap();
  const gScore = new Map<string, number>();
  const discoveredCoords = new Map<string, Coord>();
  const cameFrom = new Map<string, Coord>();
  const closed = new Set<string>();
  const expandedOrder: Coord[] = [];

  const startKey = coordKey(start);
  gScore.set(startKey, 0);
  discoveredCoords.set(startKey, start);
  heap.push({
    coord: start,
    g: 0,
    f: manhattan(start, goal),
    tieBreaker: manhattan(start, goal),
  });

  const collectFrontier = (): Coord[] => {
    const frontier: Coord[] = [];
    for (const [k, coord] of discoveredCoords.entries()) {
      if (!closed.has(k)) frontier.push(coord);
    }
    return frontier;
  };

  while (heap.size > 0) {
    const current = heap.pop()!;
    const cKey = coordKey(current.coord);
    if (closed.has(cKey)) continue;
    closed.add(cKey);
    expandedOrder.push(current.coord);

    if (coordsEqual(current.coord, goal)) {
      const elapsed = Math.max(0.18, Number((performance.now() - t0).toFixed(2)));
      return {
        path: reconstructPath(cameFrom, goal),
        expandedOrder,
        frontierNodes: collectFrontier(),
        nodesExpanded: expandedOrder.length,
        computeMs: elapsed,
      };
    }

    for (const dir of DIRECTIONS) {
      const nr = current.coord.row + dir.row;
      const nc = current.coord.col + dir.col;
      if (nr < 0 || nr >= rows || nc < 0 || nc >= cols) continue;
      if (obstacles[nr][nc]) continue;

      const nCoord: Coord = { row: nr, col: nc };
      const nKey = coordKey(nCoord);
      if (closed.has(nKey)) continue;

      const cellClearance = clearanceMap[nr][nc];
      const stepCost =
        clearanceBias > 0
          ? getStepWeightedCost(cellClearance, clearanceBias)
          : 1.0;

      const tentativeG = current.g + stepCost;
      const prevG = gScore.get(nKey);
      if (prevG === undefined || tentativeG < prevG - 1e-6) {
        cameFrom.set(nKey, current.coord);
        gScore.set(nKey, tentativeG);
        discoveredCoords.set(nKey, nCoord);
        const h = manhattan(nCoord, goal);
        heap.push({
          coord: nCoord,
          g: tentativeG,
          f: tentativeG + h,
          tieBreaker: h,
        });
      }
    }
  }

  const elapsed = Math.max(0.2, Number((performance.now() - t0).toFixed(2)));
  return {
    path: null,
    expandedOrder,
    frontierNodes: collectFrontier(),
    nodesExpanded: expandedOrder.length,
    computeMs: elapsed,
  };
}

/**
 * Safety Agent: 4-directional Weighted Dijkstra prioritizing obstacle clearance.
 */
export function runWeightedDijkstra(
  grid: GridConfig,
  clearanceMap: number[][],
  penaltyScale = 3.2
): SearchOutput {
  const t0 = performance.now();
  const { rows, cols, start, goal, obstacles } = grid;

  if (obstacles[start.row]?.[start.col] || obstacles[goal.row]?.[goal.col]) {
    return { path: null, expandedOrder: [], frontierNodes: [], nodesExpanded: 0, computeMs: 0.1 };
  }

  const heap = new MinHeap();
  const distScore = new Map<string, number>();
  const discoveredCoords = new Map<string, Coord>();
  const cameFrom = new Map<string, Coord>();
  const visited = new Set<string>();
  const expandedOrder: Coord[] = [];

  const startKey = coordKey(start);
  distScore.set(startKey, 0);
  discoveredCoords.set(startKey, start);
  heap.push({
    coord: start,
    g: 0,
    f: 0,
    tieBreaker: 0,
  });

  const collectFrontier = (): Coord[] => {
    const frontier: Coord[] = [];
    for (const [k, coord] of discoveredCoords.entries()) {
      if (!visited.has(k)) frontier.push(coord);
    }
    return frontier;
  };

  while (heap.size > 0) {
    const current = heap.pop()!;
    const cKey = coordKey(current.coord);
    if (visited.has(cKey)) continue;
    visited.add(cKey);
    expandedOrder.push(current.coord);

    if (coordsEqual(current.coord, goal)) {
      const elapsed = Math.max(0.32, Number((performance.now() - t0).toFixed(2)));
      return {
        path: reconstructPath(cameFrom, goal),
        expandedOrder,
        frontierNodes: collectFrontier(),
        nodesExpanded: expandedOrder.length,
        computeMs: elapsed,
      };
    }

    for (const dir of DIRECTIONS) {
      const nr = current.coord.row + dir.row;
      const nc = current.coord.col + dir.col;
      if (nr < 0 || nr >= rows || nc < 0 || nc >= cols) continue;
      if (obstacles[nr][nc]) continue;

      const nCoord: Coord = { row: nr, col: nc };
      const nKey = coordKey(nCoord);
      if (visited.has(nKey)) continue;

      const stepCost = getStepWeightedCost(clearanceMap[nr][nc], penaltyScale);
      const nextDist = current.g + stepCost;
      const prevDist = distScore.get(nKey);
      if (prevDist === undefined || nextDist < prevDist - 1e-6) {
        cameFrom.set(nKey, current.coord);
        distScore.set(nKey, nextDist);
        discoveredCoords.set(nKey, nCoord);
        heap.push({
          coord: nCoord,
          g: nextDist,
          f: nextDist,
          tieBreaker: manhattan(nCoord, goal),
        });
      }
    }
  }

  const elapsed = Math.max(0.35, Number((performance.now() - t0).toFixed(2)));
  return {
    path: null,
    expandedOrder,
    frontierNodes: collectFrontier(),
    nodesExpanded: expandedOrder.length,
    computeMs: elapsed,
  };
}

/**
 * Single-Agent Baseline: Conventional single-pass greedy-heuristic planner
 * using a fixed static bias (no adversarial verification, no adaptive revision,
 * unaware of nuanced safety-vs-efficiency trade-off negotiation).
 */
export function runBaselinePlanner(
  grid: GridConfig,
  clearanceMap: number[][]
): SearchOutput {
  // Conventional single-agent planner uses a slight static clearance tie-breaker (0.28)
  // that does not adapt to user mission priority shifts or perform rebuttal revisions.
  return runAStar(grid, clearanceMap, 0.28);
}

/**
 * Deterministic Verification Engine:
 * Independently validates boundaries, start/goal endpoints, 4-directional adjacency,
 * collision freedom, and computes exact verified metrics and chokepoint coordinates.
 */
export function verifyPath(
  grid: GridConfig,
  path: Coord[] | null,
  clearanceMap: number[][],
  minClearanceTarget: number,
  nodesExpanded: number,
  computeMs: number
): { verification: VerificationChecks; metrics: PathMetrics | null; chokepoints: Coord[] } {
  const failureReasons: string[] = [];

  if (!path || path.length === 0) {
    return {
      verification: {
        valid: false,
        startMatches: false,
        goalMatches: false,
        withinBounds: false,
        adjacentStepsOnly: false,
        collisionFree: false,
        meetsClearanceTarget: false,
        failureReasons: ['No continuous path exists between Start and Goal coordinates.'],
      },
      metrics: null,
      chokepoints: [],
    };
  }

  const startMatches = coordsEqual(path[0], grid.start);
  const goalMatches = coordsEqual(path[path.length - 1], grid.goal);
  if (!startMatches) failureReasons.push('Route origin does not match assigned Start cell.');
  if (!goalMatches) failureReasons.push('Route terminus does not match assigned Goal cell.');

  let withinBounds = true;
  let collisionFree = true;
  let adjacentStepsOnly = true;

  for (let i = 0; i < path.length; i++) {
    const { row, col } = path[i];
    if (row < 0 || row >= grid.rows || col < 0 || col >= grid.cols) {
      withinBounds = false;
    } else if (grid.obstacles[row][col]) {
      collisionFree = false;
    }

    if (i > 0) {
      const dist = manhattan(path[i - 1], path[i]);
      if (dist !== 1) {
        adjacentStepsOnly = false;
      }
    }
  }

  if (!withinBounds) failureReasons.push('Path exits tactical grid boundary.');
  if (!collisionFree) failureReasons.push('Path intersects one or more blocked obstacle cells.');
  if (!adjacentStepsOnly) failureReasons.push('Non-orthogonal or discontinuous step detected.');

  const valid = startMatches && goalMatches && withinBounds && collisionFree && adjacentStepsOnly;

  // Evaluate interior + endpoint clearances (excluding start/goal if user placed them directly beside a wall
  // for minClearance calculation when path has interior cells, so placing start near a wall doesn't unfairly zero out every route)
  const sampleCells = path.length > 2 ? path.slice(1, -1) : path;
  let minClearance = Infinity;
  let clearanceSum = 0;
  let tightCellsCount = 0;
  let weightedCost = 0;
  const chokepoints: Coord[] = [];

  for (let i = 0; i < path.length; i++) {
    const c = path[i];
    const clr = withinBounds ? clearanceMap[c.row][c.col] : 0;
    if (i > 0) {
      weightedCost += getStepWeightedCost(clr, 3.2);
    }
  }

  for (const c of sampleCells) {
    const clr = withinBounds ? clearanceMap[c.row][c.col] : 0;
    if (clr < minClearance) minClearance = clr;
    clearanceSum += clr;
    if (clr <= 1) {
      tightCellsCount++;
      chokepoints.push(c);
    }
  }

  if (!Number.isFinite(minClearance)) minClearance = 0;
  const meanClearance = Number((clearanceSum / Math.max(1, sampleCells.length)).toFixed(2));

  let turnsCount = 0;
  for (let i = 2; i < path.length; i++) {
    const dr1 = path[i - 1].row - path[i - 2].row;
    const dc1 = path[i - 1].col - path[i - 2].col;
    const dr2 = path[i].row - path[i - 1].row;
    const dc2 = path[i].col - path[i - 1].col;
    if (dr1 !== dr2 || dc1 !== dc2) turnsCount++;
  }

  const meetsClearanceTarget = minClearance >= minClearanceTarget;

  return {
    verification: {
      valid,
      startMatches,
      goalMatches,
      withinBounds,
      adjacentStepsOnly,
      collisionFree,
      meetsClearanceTarget,
      failureReasons,
    },
    metrics: valid
      ? {
          distance: path.length - 1,
          weightedCost: Number(weightedCost.toFixed(1)),
          minClearance,
          meanClearance,
          tightCellsCount,
          nodesExpanded,
          computeMs,
          turnsCount,
        }
      : null,
    chokepoints,
  };
}
