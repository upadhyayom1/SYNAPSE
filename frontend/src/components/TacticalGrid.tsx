import { useMemo, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Eraser,
  Flag,
  MapPin,
  MousePointer2,
  Pause,
  Play,
  RotateCcw,
  Square,
  Trash2,
} from 'lucide-react';
import type {
  AppSettings,
  Coord,
  EditorTool,
  GridConfig,
  GridPresetSize,
  MissionStage,
  RouteFocus,
  ScenarioPreset,
  SimulationResult,
} from '../types/simulation';
import {
  coordsEqual,
  formatCoord,
  getStepWeightedCost,
  ROW_LABELS,
} from '../engine/pathfinding';
import { GRID_SIZE_DIMENSIONS } from '../engine/presets';
import { MAP_PALETTES, MapBackdrop, MapFloorDetail, MapObstacle, MapRobotShell } from './MapArt';
import {
  BaselineBotGroup,
  EfficiencyBotGroup,
  ExtraBotGroup,
  interpolateRobotPose,
  SafetyBotGroup,
} from './TacticalRobots';

export interface GridLayers {
  efficiency: boolean;
  safety: boolean;
  revised: boolean;
  baseline: boolean;
  clearanceField: boolean;
  exploredNodes: boolean;
  frontier: boolean;
}

const EXTRA_ROUTE_COLORS = ['#C7A5FF', '#FF9BC4', '#B4E584', '#8DCBFF', '#FFB38A', '#8CE6DF'];

interface TacticalGridProps {
  grid: GridConfig;
  gridSize: GridPresetSize;
  onChangeGridSize: (size: Exclude<GridPresetSize, 'custom'>) => void;
  onChangeGridDimensions: (rows: number, cols: number) => void;
  presets: ScenarioPreset[];
  activePreset: ScenarioPreset;
  onSelectPreset: (preset: ScenarioPreset) => void;
  clearanceMap: number[][];
  tool: EditorTool;
  onSelectTool: (tool: EditorTool) => void;
  editable: boolean;
  onCellInteract: (row: number, col: number) => void;
  onClearObstacles: () => void;
  onResetPreset: () => void;
  selectedCell: Coord | null;
  onSelectCell: (coord: Coord | null) => void;
  simulation: SimulationResult | null;
  stage: MissionStage;
  isRunning: boolean;
  layers: GridLayers;
  onToggleLayer: (layer: keyof GridLayers) => void;
  routeFocus: RouteFocus;
  onChangeRouteFocus: (focus: RouteFocus) => void;
  highlightedCoord: Coord | null;
  analysisProgress: number;
  playbackProgress: number;
  isPlayingPlayback: boolean;
  playbackSpeed: 0.5 | 1 | 2;
  onTogglePlayback: () => void;
  onStepPlayback: (delta: number) => void;
  onScrubPlayback: (step: number) => void;
  onToggleSpeed: () => void;
  onLaunchSimulation: () => void;
  onReplaySimulation: () => void;
  displaySettings?: Pick<
    AppSettings,
    'showCoordinateAxes' | 'showCrosshairTicks' | 'showObstacleHatch'
  >;
}

function buildSvgPolyline(path: Coord[], offsetX = 0, offsetY = 0): string {
  return path
    .map((c) => `${c.col + 0.5 + offsetX},${c.row + 0.5 + offsetY}`)
    .join(' ');
}

function buildProgressivePath(path: Coord[] | null, ratio: number): Coord[] | null {
  if (!path || path.length === 0) return null;
  if (ratio >= 0.999) return path;
  const count = Math.max(2, Math.ceil(path.length * ratio));
  return path.slice(0, Math.min(path.length, count));
}

export function TacticalGrid({
  grid,
  gridSize,
  onChangeGridSize,
  presets,
  activePreset,
  onSelectPreset,
  clearanceMap,
  tool,
  onSelectTool,
  editable,
  onCellInteract,
  onClearObstacles,
  onResetPreset,
  selectedCell,
  onSelectCell,
  simulation,
  stage,
  isRunning,
  layers,
  onToggleLayer,
  routeFocus,
  onChangeRouteFocus,
  highlightedCoord,
  analysisProgress,
  playbackProgress,
  isPlayingPlayback,
  playbackSpeed,
  onTogglePlayback,
  onStepPlayback,
  onScrubPlayback,
  onToggleSpeed,
  onLaunchSimulation,
  onReplaySimulation,
  displaySettings = {
    showCoordinateAxes: true,
    showCrosshairTicks: true,
    showObstacleHatch: true,
  },
}: TacticalGridProps) {
  const [hovered, setHovered] = useState<Coord | null>(null);
  const [isPointerDown, setIsPointerDown] = useState(false);
  const palette = MAP_PALETTES[activePreset.theme];

  const showProposals = simulation !== null && stage !== 'setup';
  const showRevised =
    simulation !== null &&
    simulation.revisedProposal !== null &&
    (stage === 'debate' || stage === 'verdict' || stage === 'replay');
  const isFinalStage = stage === 'verdict' || stage === 'replay';

  const selectedPath = simulation?.selectedProposal?.path ?? null;
  const maxPlaybackStep = selectedPath ? Math.max(0, selectedPath.length - 1) : 0;
  const clampedProgress = Math.max(0, Math.min(maxPlaybackStep, playbackProgress));
  const clampedStepInt = Math.round(clampedProgress);

  // Analysis route reveal factor (paths draw progressively in the final 30% of Analysis)
  const routeDrawRatio =
    stage === 'analysis'
      ? Math.max(0, Math.min(1, (analysisProgress - 0.65) / 0.35))
      : 1;

  // Build explored, frontier, and active scanning head cell lookup sets synchronized to analysisProgress
  const {
    effExploredSet,
    safExploredSet,
    effFrontierSet,
    safFrontierSet,
    effActiveHead,
    safActiveHead,
  } = useMemo(() => {
    const eExp = new Set<string>();
    const sExp = new Set<string>();
    const eFront = new Set<string>();
    const sFront = new Set<string>();
    let eHead: Coord | null = null;
    let sHead: Coord | null = null;

    if (showProposals && simulation) {
      const ratio = stage === 'analysis' ? Math.max(0, Math.min(1, analysisProgress)) : 1;
      const effList = simulation.efficiencyInitial.expandedOrder;
      const safList = simulation.safetyInitial.expandedOrder;
      const effCount =
        stage === 'analysis' ? Math.floor(effList.length * ratio) : effList.length;
      const safCount =
        stage === 'analysis' ? Math.floor(safList.length * ratio) : safList.length;

      for (let i = 0; i < effCount; i++) {
        eExp.add(`${effList[i].row},${effList[i].col}`);
      }
      for (let i = 0; i < safCount; i++) {
        sExp.add(`${safList[i].row},${safList[i].col}`);
      }

      if (stage === 'analysis' && ratio < 0.999) {
        if (effCount > 0) eHead = effList[effCount - 1];
        if (safCount > 0) sHead = safList[safCount - 1];
      }

      if (ratio >= 0.6 || stage !== 'analysis') {
        for (const c of simulation.efficiencyInitial.frontierNodes) {
          eFront.add(`${c.row},${c.col}`);
        }
        for (const c of simulation.safetyInitial.frontierNodes) {
          sFront.add(`${c.row},${c.col}`);
        }
      }
    }
    return {
      effExploredSet: eExp,
      safExploredSet: sExp,
      effFrontierSet: eFront,
      safFrontierSet: sFront,
      effActiveHead: eHead,
      safActiveHead: sHead,
    };
  }, [showProposals, simulation, stage, analysisProgress]);

  // Compute route opacity based on user routeFocus selection or final verdict
  const getRouteOpacity = (agent: 'efficiency' | 'safety' | 'baseline'): number => {
    if (routeFocus !== 'all') {
      return routeFocus === agent ? 1 : 0.2;
    }
    if (agent === 'baseline') return 0.72;
    if (isFinalStage && simulation?.verdict.feasible && simulation.verdict.selectedAgent) {
      return simulation.verdict.selectedAgent === agent ? 1 : 0.45;
    }
    return 0.96;
  };

  // Compute smooth interpolated robot coordinates & heading angles for all active visible routes
  const robotStates = useMemo(() => {
    if (!showProposals || !simulation) return null;
    if (stage === 'analysis' && routeDrawRatio < 0.2) return null;

    const effPath =
      showRevised &&
      simulation.revisedProposal?.agent === 'efficiency' &&
      simulation.verdict.selectedProposalId === simulation.revisedProposal.id
        ? simulation.revisedProposal.path
        : simulation.efficiencyInitial.path;

    const safPath =
      showRevised &&
      simulation.revisedProposal?.agent === 'safety' &&
      simulation.verdict.selectedProposalId === simulation.revisedProposal.id
        ? simulation.revisedProposal.path
        : simulation.safetyInitial.path;

    const resolvePose = (path: Coord[] | null, fallbackFraction: number) => {
      if (!path || path.length === 0) return null;
      const progress =
        stage === 'replay'
          ? Math.min(clampedProgress, path.length - 1)
          : stage === 'analysis'
          ? (path.length - 1) * routeDrawRatio
          : (path.length - 1) * fallbackFraction;
      return interpolateRobotPose(path, progress);
    };

    return {
      efficiency: resolvePose(effPath, 0.68),
      safety: resolvePose(safPath, 0.62),
      baseline: resolvePose(simulation.baselineProposal.path, 0.34),
      selected: resolvePose(selectedPath, 1),
      additional: (simulation.additionalProposals ?? []).map((proposal) => resolvePose(proposal.path, 0.56)),
    };
  }, [showProposals, simulation, stage, clampedProgress, showRevised, routeDrawRatio, selectedPath]);

  const inspectedCoord = hovered ?? selectedCell ?? highlightedCoord ?? grid.start;
  const inspectedClearance = clearanceMap[inspectedCoord.row]?.[inspectedCoord.col] ?? 0;
  const inspectedBlocked = grid.obstacles[inspectedCoord.row]?.[inspectedCoord.col] ?? false;
  const inspectedStepCost = inspectedBlocked
    ? Infinity
    : getStepWeightedCost(inspectedClearance, 3.2);

  const handleCellPointerDown = (r: number, c: number) => {
    setIsPointerDown(true);
    if (tool === 'select' || !editable) {
      onSelectCell({ row: r, col: c });
      return;
    }
    onSelectCell({ row: r, col: c });
    onCellInteract(r, c);
  };

  const handleCellPointerEnter = (r: number, c: number) => {
    setHovered({ row: r, col: c });
    if (editable && isPointerDown && (tool === 'obstacle' || tool === 'erase')) {
      onCellInteract(r, c);
    }
  };

  const toggleRouteFocus = (agent: 'efficiency' | 'safety' | 'baseline') => {
    onChangeRouteFocus(routeFocus === agent ? 'all' : agent);
  };

  // SVG coordinate margins for top & left axis labels
  const axisLeft = displaySettings.showCoordinateAxes ? 0.85 : 0.12;
  const axisTop = displaySettings.showCoordinateAxes ? 0.72 : 0.12;
  const padRight = 0.14;
  const padBottom = 0.14;
  const vbWidth = axisLeft + grid.cols + padRight;
  const vbHeight = axisTop + grid.rows + padBottom;

  const editorTools: {
    id: EditorTool;
    label: string;
    icon: typeof Square;
  }[] = [
    { id: 'obstacle', label: 'Obstacle', icon: Square },
    { id: 'erase', label: 'Erase', icon: Eraser },
    { id: 'start', label: 'Start', icon: MapPin },
    { id: 'goal', label: 'Goal', icon: Flag },
    { id: 'select', label: 'Select', icon: MousePointer2 },
  ];

  return (
    <div
      className="flex-1 min-w-0 min-h-0 flex flex-col bg-[#090909]"
      onPointerUp={() => setIsPointerDown(false)}
      onPointerLeave={() => {
        setIsPointerDown(false);
        setHovered(null);
      }}
    >
      {/* Compact Arena Telemetry Header Strip */}
      <div className="h-9 px-4 bg-[#14191D] border-b border-[#3A3026] flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-2.5 text-[11px] font-mono text-[#C8B99F] min-w-0">
          <span className="text-[#F5EBD8] font-medium whitespace-nowrap">
            TACTICAL ARENA
          </span>
          <span aria-hidden="true" className="text-[#806B50]">
            /
          </span>
          <span className="tabular-nums whitespace-nowrap text-[#F5EBD8]">
            {formatCoord(inspectedCoord)}
          </span>
          <span aria-hidden="true" className="text-[#806B50]">
            ·
          </span>
          <span
            className={`whitespace-nowrap ${
              inspectedBlocked
                ? 'text-[#FF8B83]'
                : inspectedClearance <= 1
                ? 'text-[#F7B955]'
                : 'text-[#7AD7A6]'
            }`}
          >
            {inspectedBlocked
              ? 'BLOCKED'
              : `CLR ${inspectedClearance}c · COST ${inspectedStepCost.toFixed(1)}`}
          </span>
        </div>

        <div className="hidden sm:flex items-center gap-3.5 text-[11px] font-mono text-[#9C8C76] shrink-0 tabular-nums">
          <span>
            GRID <strong className="text-[#F5EBD8] font-medium">{grid.cols}×{grid.rows}</strong>
          </span>
          <span>
            START <strong className="text-[#F5EBD8] font-medium">{formatCoord(grid.start)}</strong>
          </span>
          <span>
            GOAL <strong className="text-[#F7B955] font-medium">{formatCoord(grid.goal)}</strong>
          </span>
          {routeFocus !== 'all' && (
            <button
              type="button"
              onClick={() => onChangeRouteFocus('all')}
              className="text-[#F7B955] hover:text-[#F5EBD8] cursor-pointer"
            >
              FOCUS: {routeFocus.toUpperCase()} ×
            </button>
          )}
        </div>
      </div>

      {/* Main Precision SVG Tactical Grid Viewport */}
      <div
        className="flex-1 min-h-0 flex items-center justify-center p-2.5 lg:p-4 overflow-hidden transition-colors duration-200"
        style={{ background: `radial-gradient(circle at 50% 45%, ${palette.alternate} 0%, ${palette.floor} 47%, #090909 100%)` }}
      >
        <div className="w-full h-full flex items-center justify-center">
          <svg
            data-testid="tactical-grid"
            viewBox={`0 0 ${vbWidth} ${vbHeight}`}
            className="max-w-full max-h-full w-auto h-full select-none"
            style={{ aspectRatio: `${vbWidth} / ${vbHeight}`, filter: `drop-shadow(0 0 12px ${palette.floor})` }}
            role="application"
            aria-label={`Interactive ${grid.cols} by ${grid.rows} RoboDebate tactical navigation grid`}
          >
            <defs>
              {/* Crisp Industrial 45-degree Diagonal Hatch Pattern for Physical Obstacles */}
              <pattern
                id="arena-obstacle-hatch"
                width="0.28"
                height="0.28"
                patternUnits="userSpaceOnUse"
                patternTransform="rotate(45)"
              >
                <rect width="0.28" height="0.28" fill="#151C21" />
                <line
                  x1="0"
                  y1="0"
                  x2="0"
                  y2="0.28"
                  stroke="#313E47"
                  strokeWidth="0.065"
                />
              </pattern>

              {/* Subtle Recessed Inner Shadow for the Arena Pit */}
              <filter id="arena-recess" x="-2%" y="-2%" width="104%" height="104%">
                <feDropShadow dx="0" dy="0" stdDeviation="0.08" floodColor="#000000" floodOpacity="0.85" />
              </filter>
            </defs>

            {/* Top Column Coordinate Labels (1..N) */}
            {displaySettings.showCoordinateAxes &&
              Array.from({ length: grid.cols }).map((_, colIdx) => {
                const isHoverCol = hovered?.col === colIdx || selectedCell?.col === colIdx;
                return (
                  <text
                    key={`col-lbl-${colIdx}`}
                    x={axisLeft + colIdx + 0.5}
                    y={axisTop - 0.22}
                    textAnchor="middle"
                    fontSize="0.33"
                    fontFamily="JetBrains Mono, monospace"
                    fill={isHoverCol ? '#F5EBD8' : '#9C8C76'}
                  >
                    {colIdx + 1}
                  </text>
                );
              })}

            {/* Left Row Coordinate Labels (A..T) */}
            {displaySettings.showCoordinateAxes &&
              Array.from({ length: grid.rows }).map((_, rowIdx) => {
                const isHoverRow = hovered?.row === rowIdx || selectedCell?.row === rowIdx;
                return (
                  <text
                    key={`row-lbl-${rowIdx}`}
                    x={axisLeft - 0.25}
                    y={axisTop + rowIdx + 0.61}
                    textAnchor="end"
                    fontSize="0.33"
                    fontFamily="JetBrains Mono, monospace"
                    fill={isHoverRow ? '#F5EBD8' : '#9C8C76'}
                  >
                    {ROW_LABELS[rowIdx] ?? rowIdx + 1}
                  </text>
                );
              })}

            {/* Tactical Grid Origin Group */}
            <g transform={`translate(${axisLeft}, ${axisTop})`}>
              {/* Recessed Arena Floor */}
              <rect
                x="0"
                y="0"
                width={grid.cols}
                height={grid.rows}
                fill={palette.floor}
                stroke={palette.edge}
                strokeWidth="0.055"
              />
              <MapBackdrop theme={activePreset.theme} rows={grid.rows} cols={grid.cols} />

              {/* Hover Row & Column Crosshair Guide Bands */}
              {hovered && (
                <g pointerEvents="none">
                  <rect
                    x="0"
                    y={hovered.row}
                    width={grid.cols}
                    height="1"
                    fill="#F5EBD8"
                    fillOpacity="0.032"
                  />
                  <rect
                    x={hovered.col}
                    y="0"
                    width="1"
                    height={grid.rows}
                    fill="#F5EBD8"
                    fillOpacity="0.032"
                  />
                </g>
              )}

              {/* Layer 1: Safety Cost Field, Explored Nodes, Frontier, and Physical Obstacles */}
              {Array.from({ length: grid.rows }).map((_, r) =>
                Array.from({ length: grid.cols }).map((__, c) => {
                  const isObstacle = grid.obstacles[r]?.[c] ?? false;
                  const clr = clearanceMap[r]?.[c] ?? 4;
                  const cellKey = `${r},${c}`;
                  const showEffNodes = routeFocus === 'all' || routeFocus === 'efficiency';
                  const showSafNodes = routeFocus === 'all' || routeFocus === 'safety';
                  const inEffExp = showEffNodes && effExploredSet.has(cellKey);
                  const inSafExp = showSafNodes && safExploredSet.has(cellKey);
                  const inEffFr = showEffNodes && effFrontierSet.has(cellKey);
                  const inSafFr = showSafNodes && safFrontierSet.has(cellKey);

                  return (
                    <g key={cellKey}>
                      {/* Base Square Cell & Thin Structural Border */}
                      <rect
                        x={c}
                        y={r}
                        width="1"
                        height="1"
                        fill={(r + c) % 2 === 0 ? palette.floor : palette.alternate}
                        fillOpacity=".74"
                        stroke={palette.grid}
                        strokeWidth="0.017"
                        className={
                          editable && tool !== 'select'
                            ? 'cursor-crosshair'
                            : 'cursor-pointer'
                        }
                        onPointerDown={() => handleCellPointerDown(r, c)}
                        onPointerEnter={() => handleCellPointerEnter(r, c)}
                      />

                      {!isObstacle && <MapFloorDetail theme={activePreset.theme} x={c} y={r} />}

                      {/* Subtle Inset Architectural Border on Physical Obstacles */}
                      {isObstacle && (
                        <>
                          <MapObstacle theme={activePreset.theme} x={c} y={r} />
                          {displaySettings.showObstacleHatch && activePreset.theme === 'quarantine' && (
                            <rect x={c + .15} y={r + .15} width=".7" height=".7" fill="url(#arena-obstacle-hatch)" opacity=".35" pointerEvents="none" />
                          )}
                        </>
                      )}

                      {/* Safety Cost Field Layer */}
                      {!isObstacle && layers.clearanceField && clr <= 2 && (
                        <rect
                          x={c + 0.03}
                          y={r + 0.03}
                          width="0.94"
                          height="0.94"
                          fill={clr === 1 ? '#FF8B83' : '#F7B955'}
                          fillOpacity={clr === 1 ? 0.13 : 0.055}
                          style={{ transition: 'fill-opacity 180ms ease' }}
                          pointerEvents="none"
                        />
                      )}

                      {/* Explored Nodes Layer (Closed Set) */}
                      {!isObstacle && layers.exploredNodes && (inEffExp || inSafExp) && (
                        <rect
                          x={c + 0.12}
                          y={r + 0.12}
                          width="0.76"
                          height="0.76"
                          fill={
                            inEffExp && inSafExp
                              ? '#C8B99F'
                              : inEffExp
                              ? '#F7B955'
                              : '#9BC5AC'
                          }
                          fillOpacity="0.16"
                          pointerEvents="none"
                        />
                      )}

                      {/* Search Frontier Layer (Open Set Fringe) */}
                      {!isObstacle && layers.frontier && (inEffFr || inSafFr) && (
                        <rect
                          x={c + 0.15}
                          y={r + 0.15}
                          width="0.70"
                          height="0.70"
                          fill="none"
                          stroke={
                            inEffFr && inSafFr
                              ? '#F5EBD8'
                              : inEffFr
                              ? '#F7B955'
                              : '#9BC5AC'
                          }
                          strokeWidth="0.045"
                          strokeDasharray="0.14 0.10"
                          strokeOpacity="0.85"
                          pointerEvents="none"
                        />
                      )}
                    </g>
                  );
                })
              )}

              {/* Active Expanding Search Heads during Stage 02 Analysis */}
              {stage === 'analysis' && layers.exploredNodes && (
                <g pointerEvents="none">
                  {effActiveHead && (
                    <rect
                      x={effActiveHead.col + 0.08}
                      y={effActiveHead.row + 0.08}
                      width="0.84"
                      height="0.84"
                      fill="#F7B955"
                      fillOpacity="0.34"
                      stroke="#F7B955"
                      strokeWidth="0.07"
                    />
                  )}
                  {safActiveHead && (
                    <rect
                      x={safActiveHead.col + 0.08}
                      y={safActiveHead.row + 0.08}
                      width="0.84"
                      height="0.84"
                      fill="#9BC5AC"
                      fillOpacity="0.34"
                      stroke="#9BC5AC"
                      strokeWidth="0.07"
                    />
                  )}
                </g>
              )}

              {/* Tactical + Intersection Markers (Inspired by Reference Grid) */}
              {displaySettings.showCrosshairTicks &&
                Array.from({ length: Math.floor(grid.rows / 2) - 1 }).map((_, ri) =>
                  Array.from({ length: Math.floor(grid.cols / 2) - 1 }).map((__, ci) => {
                    const x = (ci + 1) * 2;
                    const y = (ri + 1) * 2;
                    return (
                      <g
                        key={`tick-${x}-${y}`}
                        stroke="#4B5B64"
                        strokeWidth="0.032"
                        pointerEvents="none"
                      >
                        <line x1={x - 0.15} y1={y} x2={x + 0.15} y2={y} />
                        <line x1={x} y1={y - 0.15} x2={x} y2={y + 0.15} />
                      </g>
                    );
                  })
                )}

              {/* Start Tactical Pad */}
              <g pointerEvents="none">
                <rect
                  x={grid.start.col + 0.14}
                  y={grid.start.row + 0.14}
                  width="0.72"
                  height="0.72"
                  fill="#191715"
                  stroke="#F5EBD8"
                  strokeWidth="0.06"
                />
                <text
                  x={grid.start.col + 0.5}
                  y={grid.start.row + 0.63}
                  textAnchor="middle"
                  fontSize="0.40"
                  fontWeight="600"
                  fontFamily="JetBrains Mono, monospace"
                  fill="#F5EBD8"
                >
                  S
                </text>
              </g>

              {/* Goal Tactical Pad */}
              <g pointerEvents="none">
                <rect
                  x={grid.goal.col + 0.14}
                  y={grid.goal.row + 0.14}
                  width="0.72"
                  height="0.72"
                  fill="#231D15"
                  stroke="#F7B955"
                  strokeWidth="0.06"
                />
                <text
                  x={grid.goal.col + 0.5}
                  y={grid.goal.row + 0.63}
                  textAnchor="middle"
                  fontSize="0.40"
                  fontWeight="600"
                  fontFamily="JetBrains Mono, monospace"
                  fill="#F7B955"
                >
                  G
                </text>
              </g>

              {/* Agent Routes Layer (Clickable for Route Emphasis!) */}
              {showProposals && simulation && routeDrawRatio > 0 && (
                <g>
                  {(simulation.additionalProposals ?? []).map((proposal, index) => proposal.path && (
                    <g key={proposal.id} opacity={routeFocus === 'all' ? .78 : .22} pointerEvents="none">
                      <polyline points={buildSvgPolyline(buildProgressivePath(proposal.path, routeDrawRatio)!)} fill="none" stroke="#080706" strokeWidth=".23" strokeLinejoin="round" />
                      <polyline points={buildSvgPolyline(buildProgressivePath(proposal.path, routeDrawRatio)!)} fill="none" stroke={EXTRA_ROUTE_COLORS[index]} strokeWidth=".105" strokeDasharray=".32 .16" strokeLinejoin="round" />
                    </g>
                  ))}
                  {/* 1. Single-Agent Baseline Route (Dashed Grey, Low Prominence) */}
                  {layers.baseline && simulation.baselineProposal.path && (
                    <g
                      opacity={getRouteOpacity('baseline')}
                      className="cursor-pointer"
                      onClick={() => toggleRouteFocus('baseline')}
                    >
                      <polyline
                        points={buildSvgPolyline(
                          buildProgressivePath(simulation.baselineProposal.path, routeDrawRatio)!,
                          0,
                          0.12
                        )}
                        fill="none"
                        stroke="transparent"
                        strokeWidth="0.38"
                      />
                      <polyline
                        points={buildSvgPolyline(
                          buildProgressivePath(simulation.baselineProposal.path, routeDrawRatio)!,
                          0,
                          0.12
                        )}
                        fill="none"
                        stroke="#B7AA94"
                        strokeWidth={routeFocus === 'baseline' ? '0.13' : '0.085'}
                        strokeDasharray="0.22 0.16"
                        strokeLinejoin="miter"
                      />
                    </g>
                  )}

                  {/* 2. Safety Agent Route (Muted Teal, Distinct Double-Rail / Segmented Track) */}
                  {layers.safety && simulation.safetyInitial.path && (
                    <g
                      opacity={getRouteOpacity('safety')}
                      className="cursor-pointer"
                      onClick={() => toggleRouteFocus('safety')}
                    >
                      {(() => {
                        const safVisible = buildProgressivePath(
                          simulation.safetyInitial.path,
                          routeDrawRatio
                        )!;
                        return (
                          <>
                            <polyline
                              points={buildSvgPolyline(safVisible, 0.07, 0.07)}
                              fill="none"
                              stroke="transparent"
                              strokeWidth="0.42"
                            />
                            <polyline
                              points={buildSvgPolyline(safVisible, 0.07, 0.07)}
                              fill="none"
                              stroke="#9BC5AC"
                              strokeWidth={routeFocus === 'safety' ? '0.36' : '0.26'}
                              strokeOpacity="0.18"
                              strokeLinejoin="miter"
                            />
                            <polyline
                              points={buildSvgPolyline(safVisible, 0.07, 0.07)}
                              fill="none"
                              stroke="#9BC5AC"
                              strokeWidth={routeFocus === 'safety' ? '0.145' : '0.105'}
                              strokeDasharray="0.46 0.12"
                              strokeLinejoin="miter"
                            />
                            {safVisible
                              .filter(
                                (_, idx) =>
                                  idx > 0 && idx < safVisible.length - 1 && idx % 4 === 0
                              )
                              .map((c, idx) => (
                                <polygon
                                  key={`saf-wp-${idx}`}
                                  points={`${c.col + 0.57},${c.row + 0.42} ${c.col + 0.69},${c.row + 0.50} ${c.col + 0.69},${c.row + 0.64} ${c.col + 0.57},${c.row + 0.72} ${c.col + 0.45},${c.row + 0.64} ${c.col + 0.45},${c.row + 0.50}`}
                                  fill="#080706"
                                  stroke="#9BC5AC"
                                  strokeWidth="0.05"
                                  pointerEvents="none"
                                />
                              ))}
                          </>
                        );
                      })()}
                    </g>
                  )}

                  {/* 3. Efficiency Agent Route (Muted Amber, Crisp Solid Line) */}
                  {layers.efficiency && simulation.efficiencyInitial.path && (
                    <g
                      opacity={getRouteOpacity('efficiency')}
                      className="cursor-pointer"
                      onClick={() => toggleRouteFocus('efficiency')}
                    >
                      {(() => {
                        const effVisible = buildProgressivePath(
                          simulation.efficiencyInitial.path,
                          routeDrawRatio
                        )!;
                        return (
                          <>
                            <polyline
                              points={buildSvgPolyline(effVisible, -0.07, -0.07)}
                              fill="none"
                              stroke="transparent"
                              strokeWidth="0.42"
                            />
                            <polyline
                              points={buildSvgPolyline(effVisible, -0.07, -0.07)}
                              fill="none"
                              stroke="#F7B955"
                              strokeWidth={routeFocus === 'efficiency' ? '0.15' : '0.11'}
                              strokeLinejoin="miter"
                            />
                            {effVisible
                              .filter(
                                (_, idx) =>
                                  idx > 0 && idx < effVisible.length - 1 && idx % 4 === 0
                              )
                              .map((c, idx) => (
                                <polygon
                                  key={`eff-wp-${idx}`}
                                  points={`${c.col + 0.43},${c.row + 0.30} ${c.col + 0.56},${c.row + 0.43} ${c.col + 0.43},${c.row + 0.56} ${c.col + 0.30},${c.row + 0.43}`}
                                  fill="#080706"
                                  stroke="#F7B955"
                                  strokeWidth="0.05"
                                  pointerEvents="none"
                                />
                              ))}
                          </>
                        );
                      })()}
                    </g>
                  )}

                  {/* 4. Conditional Revised Proposal Overlay (White Dashed) */}
                  {layers.revised && showRevised && simulation.revisedProposal?.path && (
                    <polyline
                      points={buildSvgPolyline(simulation.revisedProposal.path, 0, 0)}
                      fill="none"
                      stroke="#F5EBD8"
                      strokeWidth="0.11"
                      strokeDasharray="0.34 0.14"
                      strokeLinejoin="miter"
                      opacity={
                        routeFocus === 'all' ||
                        routeFocus === simulation.revisedProposal.agent
                          ? 0.92
                          : 0.2
                      }
                      pointerEvents="none"
                    />
                  )}

                  {isFinalStage && simulation.selectedProposal?.path &&
                    (simulation.additionalProposals ?? []).some((proposal) => proposal.id === simulation.selectedProposal?.id) && (
                      <polyline points={buildSvgPolyline(simulation.selectedProposal.path)} fill="none" stroke="#F5EBD8" strokeWidth=".17" strokeLinejoin="round" opacity=".9" pointerEvents="none" />
                    )}

                  {/* Smooth Interpolated Replay Traversed Wake for Winning Route */}
                  {stage === 'replay' &&
                    selectedPath &&
                    robotStates?.selected &&
                    clampedProgress > 0.05 && (
                      <polyline
                        points={`${buildSvgPolyline(
                          selectedPath.slice(0, Math.floor(clampedProgress) + 1)
                        )} ${robotStates.selected.x},${robotStates.selected.y}`}
                        fill="none"
                        stroke="#F5EBD8"
                        strokeWidth="0.13"
                        strokeOpacity="0.92"
                        pointerEvents="none"
                      />
                    )}

                  {/* Goal Arrival Lock Confirmation Reticle */}
                  {stage === 'replay' && robotStates?.selected?.arrived && (
                    <g pointerEvents="none">
                      <rect
                        x={grid.goal.col + 0.04}
                        y={grid.goal.row + 0.04}
                        width="0.92"
                        height="0.92"
                        fill="none"
                        stroke="#7AD7A6"
                        strokeWidth="0.07"
                        className="arena-goal-lock"
                      />
                      <rect
                        x={grid.goal.col + 0.08}
                        y={grid.goal.row + 0.08}
                        width="0.84"
                        height="0.84"
                        fill="none"
                        stroke="#7AD7A6"
                        strokeWidth="0.05"
                      />
                    </g>
                  )}

                  {/* Custom Top-Down Smoothly Interpolated & Rotating SVG Robots */}
                  {robotStates && (
                    <g pointerEvents="none">
                      {robotStates.additional.map((pose, index) => pose && (
                        <g key={simulation.additionalProposals?.[index].id ?? index} transform={`translate(${pose.x}, ${pose.y}) rotate(${pose.angle})`} opacity={routeFocus === 'all' ? .94 : .25}>
                          <MapRobotShell theme={activePreset.theme} />
                          <ExtraBotGroup color={EXTRA_ROUTE_COLORS[index]} scale={.8} />
                        </g>
                      ))}
                      {layers.baseline && robotStates.baseline && (
                        <g
                          opacity={getRouteOpacity('baseline')}
                          transform={`translate(${robotStates.baseline.x}, ${robotStates.baseline.y}) rotate(${robotStates.baseline.angle})`}
                        >
                          <MapRobotShell theme={activePreset.theme} />
                          <BaselineBotGroup
                            scale={0.85}
                            emphasized={routeFocus === 'baseline'}
                          />
                        </g>
                      )}

                      {layers.safety && robotStates.safety && (
                        <g
                          opacity={getRouteOpacity('safety')}
                          transform={`translate(${robotStates.safety.x}, ${robotStates.safety.y}) rotate(${robotStates.safety.angle})`}
                        >
                          <MapRobotShell theme={activePreset.theme} />
                          <SafetyBotGroup
                            scale={
                              routeFocus === 'safety' ||
                              (stage === 'replay' && simulation.verdict.selectedAgent === 'safety')
                                ? 1.05
                                : 0.92
                            }
                            emphasized={
                              routeFocus === 'safety' ||
                              simulation.verdict.selectedAgent === 'safety'
                            }
                          />
                        </g>
                      )}

                      {layers.efficiency && robotStates.efficiency && (
                        <g
                          opacity={getRouteOpacity('efficiency')}
                          transform={`translate(${robotStates.efficiency.x}, ${robotStates.efficiency.y}) rotate(${robotStates.efficiency.angle})`}
                        >
                          <MapRobotShell theme={activePreset.theme} />
                          <EfficiencyBotGroup
                            scale={
                              routeFocus === 'efficiency' ||
                              (stage === 'replay' &&
                                simulation.verdict.selectedAgent === 'efficiency')
                                ? 1.05
                                : 0.92
                            }
                            emphasized={
                              routeFocus === 'efficiency' ||
                              simulation.verdict.selectedAgent === 'efficiency'
                            }
                          />
                        </g>
                      )}
                    </g>
                  )}
                </g>
              )}

              {/* Selected Cell Reticle Brackets */}
              {selectedCell && (
                <g pointerEvents="none" stroke="#F5EBD8" strokeWidth="0.065" fill="none">
                  <path
                    d={`M ${selectedCell.col + 0.04} ${selectedCell.row + 0.26} V ${selectedCell.row + 0.04} H ${selectedCell.col + 0.26}`}
                  />
                  <path
                    d={`M ${selectedCell.col + 0.74} ${selectedCell.row + 0.04} H ${selectedCell.col + 0.96} V ${selectedCell.row + 0.26}`}
                  />
                  <path
                    d={`M ${selectedCell.col + 0.96} ${selectedCell.row + 0.74} V ${selectedCell.row + 0.96} H ${selectedCell.col + 0.74}`}
                  />
                  <path
                    d={`M ${selectedCell.col + 0.26} ${selectedCell.row + 0.96} H ${selectedCell.col + 0.04} V ${selectedCell.row + 0.74}`}
                  />
                </g>
              )}

              {/* Highlighted Debate Cited Coordinate Reticle + Proximity Metric Callout */}
              {highlightedCoord && (
                <g pointerEvents="none" className="arena-reticle-lock">
                  <rect
                    x={highlightedCoord.col + 0.03}
                    y={highlightedCoord.row + 0.03}
                    width="0.94"
                    height="0.94"
                    fill="#FF8B83"
                    fillOpacity="0.2"
                    stroke="#FF8B83"
                    strokeWidth="0.08"
                  />
                  {(() => {
                    const clr =
                      clearanceMap[highlightedCoord.row]?.[highlightedCoord.col] ?? 0;
                    const labelX = Math.min(
                      grid.cols - 3.3,
                      Math.max(0.1, highlightedCoord.col - 1.05)
                    );
                    const labelY =
                      highlightedCoord.row > 1.4
                        ? highlightedCoord.row - 0.78
                        : highlightedCoord.row + 1.12;
                    return (
                      <g transform={`translate(${labelX}, ${labelY})`}>
                        <rect
                          x="0"
                          y="0"
                          width="3.2"
                          height="0.66"
                          fill="#090909"
                          fillOpacity="0.95"
                          stroke="#FF8B83"
                          strokeWidth="0.045"
                        />
                        <text
                          x="1.6"
                          y="0.45"
                          textAnchor="middle"
                          fontSize="0.30"
                          fontFamily="JetBrains Mono, monospace"
                          fill="#F5EBD8"
                        >
                          {formatCoord(highlightedCoord)} · CLR {clr}c
                        </text>
                      </g>
                    );
                  })()}
                </g>
              )}

              {/* Hover Cell Crisp Outline */}
              {hovered && (
                <rect
                  x={hovered.col + 0.02}
                  y={hovered.row + 0.02}
                  width="0.96"
                  height="0.96"
                  fill="none"
                  stroke="#F5EBD8"
                  strokeOpacity="0.7"
                  strokeWidth="0.045"
                  pointerEvents="none"
                />
              )}
            </g>
          </svg>
        </div>
      </div>

      {/* Integrated Bottom Arena Dock (2 Crisp Non-Overcrowded Instrument Rows) */}
      <div
        aria-label="Arena tool and layer dock"
        className="bg-[#14191D] border-t border-[#3A3026] px-3 py-1.5 space-y-1.5 shrink-0"
      >
        {/* Row 1: Map Editor Tools, Preset Selector, Grid Dimensions, and Simulation/Playback Controls */}
        <div className="flex flex-wrap xl:flex-nowrap items-center justify-between gap-1.5">
          {/* Map Editor Tool Group */}
          <div className="flex items-center gap-1 shrink-0" role="toolbar" aria-label="Map editor tools">
            {editorTools.map((item) => {
              const Icon = item.icon;
              const isActive = tool === item.id;
              const disabled = !editable && item.id !== 'select';
              return (
                <button
                  key={item.id}
                  type="button"
                  disabled={disabled}
                  aria-pressed={isActive}
                  onClick={() => onSelectTool(item.id)}
                  className={`h-7 px-1.5 border rounded-[2px] text-[10px] font-mono flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                    isActive
                      ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                      : 'bg-[#080706] border-[#3A3026] text-[#C8B99F] hover:border-[#806B50] hover:text-[#F5EBD8]'
                  }`}
                >
                  <Icon className="w-3 h-3 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </button>
              );
            })}

            <button
              type="button"
              disabled={!editable}
              onClick={onClearObstacles}
              title="Clear all obstacles"
              className="h-7 px-1.5 border border-[#3A3026] bg-[#080706] hover:bg-[#29241F] hover:border-[#FF8B83]/60 text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-40 disabled:cursor-not-allowed rounded-[2px] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
            >
              <Trash2 className="w-3 h-3" aria-hidden="true" />
              <span>Clear</span>
            </button>
          </div>

          {/* Preset Selector + Grid Dimensions */}
          <div className="flex items-center gap-1.5 shrink-0">
            <label htmlFor="arena-preset-select" className="sr-only">
              Map preset
            </label>
            <select
              id="arena-preset-select"
              value={activePreset.id}
              disabled={isRunning}
              onChange={(e) => {
                const found = presets.find((p) => p.id === e.target.value);
                if (found) onSelectPreset(found);
              }}
              className="h-7 px-1.5 bg-[#080706] border border-[#3A3026] hover:border-[#806B50] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] cursor-pointer focus:outline-none focus:border-[#F7B955]"
            >
              {presets.map((p) => (
                <option key={p.id} value={p.id} className="bg-[#090909]">
                  {p.name}
                </option>
              ))}
            </select>

            <div className="flex items-center border border-[#3A3026] bg-[#080706] rounded-[2px]">
              {(['compact', 'standard', 'extended'] as Exclude<GridPresetSize, 'custom'>[]).map((sz) => {
                const dim = GRID_SIZE_DIMENSIONS[sz];
                const active = gridSize === sz;
                return (
                  <button
                    key={sz}
                    type="button"
                    disabled={isRunning}
                    onClick={() => onChangeGridSize(sz)}
                    className={`h-7 px-1.5 text-[10px] font-mono transition-colors cursor-pointer disabled:opacity-40 ${
                      active
                        ? 'bg-[#29241F] text-[#F7B955] font-semibold'
                        : 'text-[#9C8C76] hover:text-[#F5EBD8]'
                    }`}
                  >
                    {dim.cols}×{dim.rows}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Simulation / Playback Controls */}
          <div className="flex items-center gap-1 shrink-0">
            {stage === 'replay' && selectedPath && selectedPath.length > 1 ? (
              <>
                <div className="flex items-center border border-[#3A3026] bg-[#080706] rounded-[2px]">
                  <button
                    type="button"
                    aria-label="Step route backward"
                    disabled={clampedProgress <= 0.01}
                    onClick={() => onStepPlayback(-1)}
                    className="h-7 w-6 flex items-center justify-center text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-35 cursor-pointer"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    aria-label={isPlayingPlayback ? 'Pause route playback' : 'Play route playback'}
                    onClick={onTogglePlayback}
                    className="h-7 px-2 border-x border-[#3A3026] flex items-center gap-1 text-[10px] font-mono text-[#F5EBD8] hover:bg-[#29241F] cursor-pointer"
                  >
                    {isPlayingPlayback ? (
                      <Pause className="w-3 h-3" aria-hidden="true" />
                    ) : (
                      <Play className="w-3 h-3 fill-current" aria-hidden="true" />
                    )}
                    <span>{isPlayingPlayback ? 'Pause' : 'Play'}</span>
                  </button>
                  <button
                    type="button"
                    aria-label="Step route forward"
                    disabled={clampedProgress >= maxPlaybackStep - 0.01}
                    onClick={() => onStepPlayback(1)}
                    className="h-7 w-6 flex items-center justify-center text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-35 cursor-pointer"
                  >
                    <ChevronRight className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                </div>

                <input
                  id="route-scrubber"
                  aria-label="Route step scrubber"
                  type="range"
                  min={0}
                  max={maxPlaybackStep}
                  step={0.1}
                  value={clampedProgress}
                  onChange={(e) => onScrubPlayback(Number(e.target.value))}
                  className="w-14 xl:w-16 tactical-slider"
                />

                <span className="text-[10px] font-mono text-[#C8B99F] tabular-nums">
                  {String(clampedStepInt).padStart(2, '0')}/{String(maxPlaybackStep).padStart(2, '0')}
                </span>

                <button
                  type="button"
                  onClick={onToggleSpeed}
                  className="h-7 px-1.5 border border-[#3A3026] bg-[#080706] hover:bg-[#29241F] text-[10px] font-mono text-[#C8B99F] hover:text-[#F5EBD8] rounded-[2px] cursor-pointer"
                >
                  {playbackSpeed}x
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  disabled={!editable}
                  onClick={onResetPreset}
                  className="h-7 px-2 border border-[#3A3026] bg-[#080706] hover:bg-[#29241F] text-[10px] font-mono text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-40 rounded-[2px] flex items-center gap-1 cursor-pointer"
                >
                  <RotateCcw className="w-3 h-3" aria-hidden="true" />
                  <span>Reset</span>
                </button>
                <button
                  type="button"
                  disabled={isRunning}
                  onClick={simulation ? onReplaySimulation : onLaunchSimulation}
                  className="h-7 px-2 border border-[#F7B955]/70 bg-[#29241F] hover:bg-[#252E35] text-[10px] font-mono text-[#F5EBD8] disabled:opacity-40 rounded-[2px] flex items-center gap-1 cursor-pointer"
                >
                  <Play className="w-3 h-3 text-[#F7B955] fill-current" aria-hidden="true" />
                  <span>{simulation ? 'Replay' : 'Run'}</span>
                </button>
              </>
            )}
          </div>
        </div>

        {/* Row 2: Layer Overlays & Interactive Route Focus */}
        <div className="pt-1.5 border-t border-[#1E252A] flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Arena layers">
            {(
              [
                { key: 'clearanceField', label: 'Safety Field', color: '#FF8B83' },
                { key: 'exploredNodes', label: 'Explored', color: '#C8B99F' },
                { key: 'frontier', label: 'Frontier', color: '#F5EBD8' },
                { key: 'efficiency', label: 'Efficiency', color: '#F7B955' },
                { key: 'safety', label: 'Safety', color: '#9BC5AC' },
                ...(showRevised
                  ? [{ key: 'revised' as const, label: 'Revised', color: '#F5EBD8' }]
                  : []),
                { key: 'baseline', label: 'Baseline', color: '#B7AA94' },
              ] as const
            ).map((item) => {
              const active = layers[item.key];
              return (
                <button
                  key={item.key}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onToggleLayer(item.key)}
                  className={`h-6 px-2 border rounded-[2px] text-[10px] font-mono flex items-center gap-1.5 whitespace-nowrap transition-colors cursor-pointer ${
                    active
                      ? 'bg-[#29241F] border-[#4A5860] text-[#F5EBD8]'
                      : 'bg-[#080706] border-[#3A3026] text-[#9C8C76] hover:text-[#C8B99F]'
                  }`}
                >
                  <span
                    className="w-1.5 h-1.5 shrink-0"
                    style={{ backgroundColor: active ? item.color : '#806B50' }}
                    aria-hidden="true"
                  />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>

          {/* Interactive Route Focus Selector */}
          {showProposals && (
            <div
              className="flex items-center gap-1 text-[10px] font-mono"
              role="group"
              aria-label="Route emphasis selection"
            >
              <span className="text-[#9C8C76] mr-0.5">ROUTE:</span>
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'efficiency', label: 'EFF' },
                  { id: 'safety', label: 'SAF' },
                  { id: 'baseline', label: 'BASE' },
                ] as { id: RouteFocus; label: string }[]
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={routeFocus === opt.id}
                  onClick={() => onChangeRouteFocus(opt.id)}
                  className={`h-6 px-2 border rounded-[2px] cursor-pointer transition-colors ${
                    routeFocus === opt.id
                      ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                      : 'bg-[#080706] border-[#3A3026] text-[#9C8C76] hover:text-[#F5EBD8]'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
