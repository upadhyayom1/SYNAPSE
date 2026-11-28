import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import {
  ArrowRight,
  Check,
  Crosshair,
  FastForward,
  X,
} from 'lucide-react';
import type {
  AppSettings,
  Coord,
  EditorTool,
  GridConfig,
  GridPresetSize,
  MissionPriorities,
  MissionStage,
  RouteFocus,
  ScenarioPreset,
  SimulationResult,
} from '../types/simulation';
import {
  coordsEqual,
  formatCoord,
  getStepWeightedCost,
} from '../engine/pathfinding';
import { TacticalGrid, type GridLayers } from './TacticalGrid';
import { MAP_PALETTES, MapThumbnail } from './MapArt';
import { RobotPreviewIcon } from './TacticalRobots';
import { AgentCommandCentre } from './mission/AgentCommandCentre';
import { DebateChamber } from './mission/DebateChamber';
import { JudgeDebriefPanel } from './mission/JudgeDebriefPanel';

const WORKFLOW_STAGES: { id: MissionStage; code: string; label: string }[] = [
  { id: 'setup', code: '01', label: 'SETUP' },
  { id: 'analysis', code: '02', label: 'ANALYSIS' },
  { id: 'debate', code: '03', label: 'DEBATE' },
  { id: 'verdict', code: '04', label: 'VERDICT' },
  { id: 'replay', code: '05', label: 'REPLAY' },
];

const STAGE_ORDER: Record<MissionStage, number> = {
  setup: 0,
  analysis: 1,
  debate: 2,
  verdict: 3,
  replay: 4,
};

interface MissionLabProps {
  presets: ScenarioPreset[];
  activePreset: ScenarioPreset;
  onSelectPreset: (preset: ScenarioPreset) => void;
  grid: GridConfig;
  gridSize: GridPresetSize;
  onChangeGridSize: (size: GridPresetSize) => void;
  clearanceMap: number[][];
  tool: EditorTool;
  onSelectTool: (tool: EditorTool) => void;
  onCellInteract: (row: number, col: number) => void;
  onClearObstacles: () => void;
  onResetPreset: () => void;
  priorities: MissionPriorities;
  onChangePriorities: (next: MissionPriorities) => void;
  stage: MissionStage;
  highestStage: MissionStage;
  isRunning: boolean;
  onSelectStage: (stage: MissionStage) => void;
  simulation: SimulationResult | null;
  analysisProgress: number;
  onReplayAnalysis: () => void;
  onProceedToDebate: () => void;
  visibleDebateCount: number;
  isDebatePlaying: boolean;
  onToggleDebatePlay: () => void;
  onStepDebate: (delta: number) => void;
  onReplayDebateRound: (roundNumber: 1 | 2 | 3 | 4) => void;
  onProceedToVerdict: () => void;
  layers: GridLayers;
  onToggleLayer: (layer: keyof GridLayers) => void;
  routeFocus: RouteFocus;
  onChangeRouteFocus: (focus: RouteFocus) => void;
  highlightedCoord: Coord | null;
  onHighlightCoord: (coord: Coord | null) => void;
  playbackProgress: number;
  isPlayingPlayback: boolean;
  playbackSpeed: 0.5 | 1 | 2;
  onTogglePlayback: () => void;
  onStepPlayback: (delta: number) => void;
  onScrubPlayback: (step: number) => void;
  onToggleSpeed: () => void;
  onLaunchSimulation: () => void;
  onSkipToVerdict: () => void;
  onReplaySimulation: () => void;
  onLaunchSmoothReplay: () => void;
  onRunAnotherMission: () => void;
  onModifyScenario: () => void;
  onViewCompleteDebate: () => void;
  onReturnToOverview: () => void;
  onSaveMissionReport: () => void;
  isReportSaved: boolean;
  settings: AppSettings;
}

export function MissionLab({
  presets,
  activePreset,
  onSelectPreset,
  grid,
  gridSize,
  onChangeGridSize,
  clearanceMap,
  tool,
  onSelectTool,
  onCellInteract,
  onClearObstacles,
  onResetPreset,
  priorities,
  onChangePriorities,
  stage,
  highestStage,
  isRunning,
  onSelectStage,
  simulation,
  analysisProgress,
  onReplayAnalysis,
  onProceedToDebate,
  visibleDebateCount,
  isDebatePlaying,
  onToggleDebatePlay,
  onStepDebate,
  onReplayDebateRound,
  onProceedToVerdict,
  layers,
  onToggleLayer,
  routeFocus,
  onChangeRouteFocus,
  highlightedCoord,
  onHighlightCoord,
  playbackProgress,
  isPlayingPlayback,
  playbackSpeed,
  onTogglePlayback,
  onStepPlayback,
  onScrubPlayback,
  onToggleSpeed,
  onLaunchSimulation,
  onSkipToVerdict,
  onReplaySimulation,
  onLaunchSmoothReplay,
  onRunAnotherMission,
  onModifyScenario,
  onViewCompleteDebate,
  onReturnToOverview,
  onSaveMissionReport,
  isReportSaved,
  settings,
}: MissionLabProps) {
  const panelScrollRef = useRef<HTMLDivElement | null>(null);
  const [selectedCell, setSelectedCell] = useState<Coord | null>(null);

  const highestRank = STAGE_ORDER[highestStage];
  const currentRank = STAGE_ORDER[stage];

  useEffect(() => {
    if (stage !== 'debate' || !panelScrollRef.current || visibleDebateCount === 0 || !isDebatePlaying) {
      return;
    }
    panelScrollRef.current.scrollTo({
      top: panelScrollRef.current.scrollHeight,
      behavior: settings.reducedMotion ? 'auto' : 'smooth',
    });
  }, [stage, visibleDebateCount, isDebatePlaying, settings.reducedMotion]);

  useEffect(() => {
    if (panelScrollRef.current) {
      panelScrollRef.current.scrollTop = 0;
    }
  }, [stage]);

  const obstacleCount = useMemo(
    () => grid.obstacles.reduce((sum, row) => sum + row.filter(Boolean).length, 0),
    [grid.obstacles]
  );
  const totalCells = grid.rows * grid.cols;
  const openCells = totalCells - obstacleCount;
  const safetyWeight = 100 - priorities.efficiencyWeight;
  const effSegments = Math.round(priorities.efficiencyWeight / 10);

  // Selected or debate-highlighted cell telemetry
  const cellInspection = useMemo(() => {
    const coord = highlightedCoord ?? selectedCell;
    if (!coord || coord.row >= grid.rows || coord.col >= grid.cols) return null;
    const isObs = grid.obstacles[coord.row]?.[coord.col] ?? false;
    const isStart = coordsEqual(grid.start, coord);
    const isGoal = coordsEqual(grid.goal, coord);
    const clr = clearanceMap[coord.row]?.[coord.col] ?? 0;
    const stepCost = isObs ? Infinity : getStepWeightedCost(clr, 3.2);

    const routesThrough: string[] = [];
    if (simulation && stage !== 'setup') {
      if (simulation.efficiencyInitial.path?.some((p) => coordsEqual(p, coord))) {
        routesThrough.push('Efficiency');
      }
      if (simulation.safetyInitial.path?.some((p) => coordsEqual(p, coord))) {
        routesThrough.push('Safety');
      }
      if (simulation.baselineProposal.path?.some((p) => coordsEqual(p, coord))) {
        routesThrough.push('Baseline');
      }
    }

    return {
      coord,
      terrain: isStart
        ? 'ORIGIN PAD'
        : isGoal
        ? 'TARGET PAD'
        : isObs
        ? 'BLOCKED OBSTACLE'
        : 'OPEN FLOOR',
      isObs,
      clr,
      stepCost,
      routesThrough,
    };
  }, [selectedCell, highlightedCoord, grid, clearanceMap, simulation, stage]);

  return (
    <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
      {/* Compact Secondary 5-Stage Mission Workflow Bar */}
      <div
        aria-label="Mission workflow stages"
        className="h-10 shrink-0 bg-[#14191D] border-b border-[#252D32] px-4 flex items-center justify-between gap-4 overflow-x-auto"
      >
        <div className="flex items-center gap-1.5 shrink-0">
          {WORKFLOW_STAGES.map((item, idx) => {
            const rank = STAGE_ORDER[item.id];
            const isCurrent = stage === item.id;
            const isUnlocked = rank <= highestRank;
            const isDone = rank < highestRank || (highestRank === 4 && simulation !== null);
            const isInfeasibleVerdict =
              simulation && !simulation.verdict.feasible && item.id === 'verdict';

            return (
              <div key={item.id} className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={!isUnlocked}
                  aria-current={isCurrent ? 'step' : undefined}
                  onClick={() => onSelectStage(item.id)}
                  className={`h-7 px-2.5 border rounded-[2px] flex items-center gap-1.5 text-[11px] font-mono tracking-[0.06em] whitespace-nowrap transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#D69A43] ${
                    isCurrent
                      ? isInfeasibleVerdict
                        ? 'bg-[#D46D64]/15 border-[#D46D64] text-[#E5E8E8]'
                        : 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
                      : isUnlocked
                      ? 'bg-[#101316] border-[#343D42] text-[#929DA1] hover:text-[#E5E8E8] hover:border-[#4A5860]'
                      : 'bg-[#0B0E10] border-[#252D32] text-[#657176]'
                  }`}
                >
                  <span className="text-[10px] text-[#657176]">{item.code}</span>
                  <span>{item.label}</span>
                  {isDone && !isCurrent && !isInfeasibleVerdict && (
                    <Check className="w-3 h-3 text-[#65A982]" aria-hidden="true" />
                  )}
                  {isInfeasibleVerdict && (
                    <X className="w-3 h-3 text-[#D46D64]" aria-hidden="true" />
                  )}
                </button>
                {idx < WORKFLOW_STAGES.length - 1 && (
                  <span aria-hidden="true" className="text-[#39444B] text-[10px] font-mono">
                    →
                  </span>
                )}
              </div>
            );
          })}
        </div>

        <div className="flex items-center gap-3 shrink-0">
          {isRunning ? (
            <button
              type="button"
              onClick={onSkipToVerdict}
              className="h-7 px-2.5 border border-[#D69A43]/60 bg-[#D69A43]/10 text-[#D69A43] hover:text-[#E5E8E8] text-[11px] font-mono rounded-[2px] flex items-center gap-1.5 whitespace-nowrap cursor-pointer"
            >
              <FastForward className="w-3 h-3" aria-hidden="true" />
              <span>Skip to Verdict</span>
            </button>
          ) : (
            <div className="hidden md:flex items-center gap-2 text-[11px] font-mono text-[#929DA1] whitespace-nowrap tabular-nums">
              <span className="text-[#E5E8E8]">{activePreset.name}</span>
              <span aria-hidden="true" className="text-[#39444B]">
                ·
              </span>
              <span>
                {priorities.efficiencyWeight}% EFF / {safetyWeight}% SAF
              </span>
              {simulation && (
                <>
                  <span aria-hidden="true" className="text-[#39444B]">
                    ·
                  </span>
                  <span
                    className={
                      simulation.verdict.feasible ? 'text-[#65A982]' : 'text-[#D46D64]'
                    }
                  >
                    {simulation.verdict.feasible ? 'VERIFIED' : 'INFEASIBLE'}
                  </span>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Main 65% Arena / 35% Contextual Information Panel Tactical Workspace */}
      <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-y-auto lg:overflow-hidden">
        {/* Left/Main 65% Tactical Arena + Integrated Bottom Dock */}
        <main className="w-full lg:w-[65%] flex-1 min-w-0 min-h-[460px] flex flex-col">
          <TacticalGrid
            grid={grid}
            gridSize={gridSize}
            onChangeGridSize={onChangeGridSize}
            presets={presets}
            activePreset={activePreset}
            onSelectPreset={onSelectPreset}
            clearanceMap={clearanceMap}
            tool={tool}
            onSelectTool={onSelectTool}
            editable={stage === 'setup' && !isRunning}
            onCellInteract={onCellInteract}
            onClearObstacles={onClearObstacles}
            onResetPreset={onResetPreset}
            selectedCell={selectedCell}
            onSelectCell={setSelectedCell}
            simulation={simulation}
            stage={stage}
            isRunning={isRunning}
            layers={layers}
            onToggleLayer={onToggleLayer}
            routeFocus={routeFocus}
            onChangeRouteFocus={onChangeRouteFocus}
            highlightedCoord={highlightedCoord}
            analysisProgress={analysisProgress}
            playbackProgress={playbackProgress}
            isPlayingPlayback={isPlayingPlayback}
            playbackSpeed={playbackSpeed}
            onTogglePlayback={onTogglePlayback}
            onStepPlayback={onStepPlayback}
            onScrubPlayback={onScrubPlayback}
            onToggleSpeed={onToggleSpeed}
            onLaunchSimulation={onLaunchSimulation}
            onReplaySimulation={onReplaySimulation}
            displaySettings={{
              showCoordinateAxes: settings.showCoordinateAxes,
              showCrosshairTicks: settings.showCrosshairTicks,
              showObstacleHatch: settings.showObstacleHatch,
            }}
          />
        </main>

        {/* Right 35% Contextual Tactical Information Panel */}
        <aside
          aria-label="Mission stage information panel"
          className="w-full lg:w-[35%] lg:min-w-[360px] lg:max-w-[520px] shrink-0 bg-[#171C20] border-t lg:border-t-0 lg:border-l border-[#252D32] flex flex-col min-h-0"
        >
          {/* Stage Panel Header */}
          <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between gap-2 shrink-0">
            <div>
              <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#657176]">
                STAGE {WORKFLOW_STAGES[currentRank].code} OF 05
              </div>
              <h2 className="font-display text-[15px] font-semibold text-[#E5E8E8]">
                {stage === 'setup'
                  ? 'Mission Setup & Priorities'
                  : stage === 'analysis'
                  ? 'AI Agent Command Centre'
                  : stage === 'debate'
                  ? 'Tactical Debate Chamber'
                  : stage === 'verdict'
                  ? 'Judge Verdict & Benchmark'
                  : 'Mission Replay & Debrief'}
              </h2>
            </div>

            {stage !== 'setup' && (
              <button
                type="button"
                onClick={onModifyScenario}
                className="h-7 px-2.5 bg-[#101316] hover:bg-[#1D2429] border border-[#252D32] text-[10px] font-mono text-[#929DA1] hover:text-[#E5E8E8] rounded-[2px] cursor-pointer whitespace-nowrap"
              >
                Edit Setup
              </button>
            )}
          </div>

          {/* Persistent Selected / Highlighted Cell Telemetry Inspector */}
          {cellInspection && (
            <div className="px-4 py-2 bg-[#0B0E10] border-b border-[#252D32] flex items-center justify-between gap-2 text-[10px] font-mono shrink-0">
              <div className="flex items-center gap-2 min-w-0">
                <Crosshair className="w-3 h-3 text-[#D69A43] shrink-0" aria-hidden="true" />
                <span className="text-[#E5E8E8] font-semibold">
                  {formatCoord(cellInspection.coord)}
                </span>
                <span className="text-[#657176] truncate">{cellInspection.terrain}</span>
                {!cellInspection.isObs && (
                  <span className="text-[#53A99A] tabular-nums shrink-0">
                    CLR {cellInspection.clr}c · COST {cellInspection.stepCost.toFixed(1)}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {cellInspection.routesThrough.length > 0 && (
                  <span className="text-[#929DA1]">
                    [{cellInspection.routesThrough.join('/')}]
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setSelectedCell(null);
                    onHighlightCoord(null);
                  }}
                  aria-label="Clear cell selection"
                  className="text-[#657176] hover:text-[#E5E8E8] cursor-pointer"
                >
                  ×
                </button>
              </div>
            </div>
          )}

          {/* Contextual Stage Panel Content */}
          <div ref={panelScrollRef} className="flex-1 overflow-y-auto p-4">
            <motion.div
              key={stage}
              initial={{ opacity: 0, y: 5 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
            >
              {/* STAGE 01: SETUP */}
              {stage === 'setup' && (
                <div className="space-y-3.5" data-testid="stage-setup-panel">
                  <section aria-label="Choose a map" className="space-y-2.5">
                    <div className="flex items-end justify-between gap-2">
                      <div>
                        <h3 className="text-[14px] font-semibold text-[#E5E8E8]">Choose a map</h3>
                        <p className="text-[11px] text-[#A8B1B4]">Open arenas for comparing distance, clearance, and search effort.</p>
                      </div>
                      <span className="text-[10px] font-mono text-[#A8B1B4]">{presets.length} SCENARIOS</span>
                    </div>
                    <div className="grid grid-cols-2 xl:grid-cols-3 gap-1.5">
                      {presets.map((preset) => (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => onSelectPreset(preset)}
                          aria-pressed={activePreset.id === preset.id}
                          title={`${preset.name}: ${preset.challenge}`}
                          className={`text-left p-1.5 rounded-[4px] border transition-colors cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#D69A43] ${activePreset.id === preset.id ? 'border-[#D69A43] bg-[#26251f]' : 'border-[#39444B] bg-[#171C20] hover:border-[#929DA1]'}`}
                        >
                          <div className="flex items-center gap-2">
                            <div className="w-10 h-10 shrink-0 overflow-hidden border rounded-[3px]" style={{ borderColor: MAP_PALETTES[preset.theme].edge }}>
                              <MapThumbnail preset={preset} />
                            </div>
                            <div className="min-w-0">
                              <span className="block text-[10px] font-mono text-[#A8B1B4]">{preset.code}</span>
                              <span className="block text-[11px] font-medium leading-tight text-[#E5E8E8]">{preset.name}</span>
                            </div>
                          </div>
                        </button>
                      ))}
                    </div>
                    <p className="text-[11px] text-[#A8B1B4]">Select a setting, then add or erase obstacles on the grid. Map art is decorative; blocked cells determine the route.</p>
                  </section>
                  {/* Map Scenario Briefing & Topology Telemetry */}
                  <div className="p-3.5 bg-[#101316] border border-[#252D32] space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#D69A43]">
                        {activePreset.code} · ACTIVE SCENARIO
                      </span>
                      <span className="text-[10px] font-mono text-[#657176] tabular-nums">
                        {grid.cols}×{grid.rows} GRID
                      </span>
                    </div>
                    <div>
                      <h3 className="font-display text-[16px] font-semibold text-[#E5E8E8]">
                        {activePreset.name}
                      </h3>
                      <p className="text-[12px] text-[#929DA1] leading-relaxed mt-1">
                        {activePreset.summary}
                      </p>
                      <p className="text-[11px] font-mono mt-2" style={{ color: MAP_PALETTES[activePreset.theme].accent }}>
                        {activePreset.challenge}
                      </p>
                    </div>

                    <div className="grid grid-cols-2 gap-2 pt-2 border-t border-[#1E252A] text-[11px] font-mono tabular-nums">
                      <div>
                        <span className="text-[9px] text-[#657176] block uppercase">
                          Start → Goal
                        </span>
                        <span className="text-[#E5E8E8]">
                          {formatCoord(grid.start)} → {formatCoord(grid.goal)}
                        </span>
                      </div>
                      <div>
                        <span className="text-[9px] text-[#657176] block uppercase">
                          Obstacles / Open
                        </span>
                        <span className="text-[#E5E8E8]">
                          {obstacleCount} blk / {openCells} open
                        </span>
                      </div>
                      <div>
                        <span className="text-[9px] text-[#657176] block uppercase">
                          Movement Rules
                        </span>
                        <span className="text-[#929DA1]">4-Dir Orthogonal</span>
                      </div>
                      <div>
                        <span className="text-[9px] text-[#657176] block uppercase">
                          Grid Geometry
                        </span>
                        <span className="text-[#929DA1]">
                          {grid.cols} cols × {grid.rows} rows
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Priority Configuration Module */}
                  <div className="p-3.5 bg-[#101316] border border-[#252D32] space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#929DA1]">
                        Priority Configuration
                      </span>
                      <div className="flex items-center gap-1">
                        {[
                          { label: 'Safe', eff: 25, clr: 2 },
                          { label: '50/50', eff: 50, clr: 2 },
                          { label: 'Speed', eff: 85, clr: 1 },
                        ].map((q) => (
                          <button
                            key={q.label}
                            type="button"
                            onClick={() =>
                              onChangePriorities({
                                ...priorities,
                                efficiencyWeight: q.eff,
                                minClearanceTarget: q.clr,
                              })
                            }
                            className="px-1.5 py-0.5 text-[10px] font-mono bg-[#171C20] hover:bg-[#1D2429] border border-[#252D32] text-[#929DA1] hover:text-[#E5E8E8] rounded-[2px] cursor-pointer"
                          >
                            {q.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Segmented Priority Balance Bar + Slider */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between text-[11px] font-mono tabular-nums">
                        <span className="text-[#D69A43]">
                          EFFICIENCY {priorities.efficiencyWeight}%
                        </span>
                        <span className="text-[#53A99A]">SAFETY {safetyWeight}%</span>
                      </div>

                      <div className="grid grid-cols-10 gap-1" aria-hidden="true">
                        {Array.from({ length: 10 }).map((_, idx) => (
                          <div
                            key={idx}
                            className={`h-2 ${
                              idx < effSegments ? 'bg-[#D69A43]' : 'bg-[#53A99A]'
                            }`}
                          />
                        ))}
                      </div>

                      <label htmlFor="priority-balance-slider" className="sr-only">
                        Efficiency versus safety weighting
                      </label>
                      <input
                        id="priority-balance-slider"
                        type="range"
                        min={10}
                        max={90}
                        step={5}
                        value={priorities.efficiencyWeight}
                        onChange={(e) =>
                          onChangePriorities({
                            ...priorities,
                            efficiencyWeight: Number(e.target.value),
                          })
                        }
                        className="tactical-slider w-full"
                      />
                    </div>

                    {/* Min Clearance Target & Debate Round Cap */}
                    <div className="grid grid-cols-2 gap-2.5 pt-1">
                      <div className="space-y-1">
                        <span className="text-[9px] font-mono uppercase text-[#657176] block">
                          Min Clearance Target
                        </span>
                        <div className="grid grid-cols-3 gap-1">
                          {[0, 1, 2].map((clr) => (
                            <button
                              key={clr}
                              type="button"
                              onClick={() =>
                                onChangePriorities({ ...priorities, minClearanceTarget: clr })
                              }
                              className={`h-7 border rounded-[2px] text-[11px] font-mono cursor-pointer ${
                                priorities.minClearanceTarget === clr
                                  ? 'bg-[#1D2429] border-[#53A99A] text-[#E5E8E8]'
                                  : 'bg-[#0B0E10] border-[#252D32] text-[#657176] hover:text-[#929DA1]'
                              }`}
                            >
                              {clr}c
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="space-y-1">
                        <span className="text-[9px] font-mono uppercase text-[#657176] block">
                          Revision Policy
                        </span>
                        <div className="grid grid-cols-3 gap-1">
                          {[1, 2, 3].map((r) => (
                            <button
                              key={r}
                              type="button"
                              onClick={() =>
                                onChangePriorities({ ...priorities, maxDebateRounds: r })
                              }
                              className={`h-7 border rounded-[2px] text-[11px] font-mono cursor-pointer ${
                                priorities.maxDebateRounds === r
                                  ? 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
                                  : 'bg-[#0B0E10] border-[#252D32] text-[#657176] hover:text-[#929DA1]'
                              }`}
                            >
                              R{r}
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Competing Tactical Units Preview */}
                  <div className="bg-[#101316] border border-[#252D32] divide-y divide-[#1E252A]">
                    <div className="p-2.5 flex items-center gap-2.5">
                      <RobotPreviewIcon role="efficiency" size={24} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between">
                          <span className="text-[12px] font-medium text-[#E5E8E8]">
                            Efficiency Bot
                          </span>
                          <span className="text-[10px] font-mono text-[#D69A43]">A* · SOLID</span>
                        </div>
                        <p className="text-[11px] text-[#929DA1] truncate">
                          Shortest orthogonal route · angular directional rover
                        </p>
                      </div>
                    </div>
                    <div className="p-2.5 flex items-center gap-2.5">
                      <RobotPreviewIcon role="safety" size={24} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between">
                          <span className="text-[12px] font-medium text-[#E5E8E8]">
                            Safety Bot
                          </span>
                          <span className="text-[10px] font-mono text-[#53A99A]">
                            W-DIJKSTRA · RAIL
                          </span>
                        </div>
                        <p className="text-[11px] text-[#929DA1] truncate">
                          Obstacle clearance maximization · armoured hex rover
                        </p>
                      </div>
                    </div>
                    <div className="p-2.5 flex items-center gap-2.5">
                      <RobotPreviewIcon role="baseline" size={24} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between">
                          <span className="text-[12px] font-medium text-[#E5E8E8]">
                            Baseline Bot
                          </span>
                          <span className="text-[10px] font-mono text-[#8B98A5]">
                            STATIC · DASHED
                          </span>
                        </div>
                        <p className="text-[11px] text-[#929DA1] truncate">
                          Conventional single-agent comparison reference
                        </p>
                      </div>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={onLaunchSimulation}
                    className="w-full h-9 bg-[#D69A43] hover:bg-[#E0A753] text-[#0B0E10] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-2 transition-colors cursor-pointer"
                  >
                    <span>Launch Multi-Agent Analysis</span>
                    <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                </div>
              )}

              {/* STAGE 02: AI AGENT COMMAND CENTRE (PROMPT 3) */}
              {stage === 'analysis' && simulation && (
                <AgentCommandCentre
                  simulation={simulation}
                  analysisProgress={analysisProgress}
                  routeFocus={routeFocus}
                  onChangeRouteFocus={onChangeRouteFocus}
                  onReplayAnalysis={onReplayAnalysis}
                  onProceedToDebate={onProceedToDebate}
                />
              )}

              {/* STAGE 03: TACTICAL DEBATE CHAMBER (PROMPT 4) */}
              {stage === 'debate' && simulation && (
                <DebateChamber
                  simulation={simulation}
                  visibleDebateCount={visibleDebateCount}
                  isDebatePlaying={isDebatePlaying}
                  highlightedCoord={highlightedCoord}
                  routeFocus={routeFocus}
                  onHighlightCoord={onHighlightCoord}
                  onSelectCell={setSelectedCell}
                  onChangeRouteFocus={onChangeRouteFocus}
                  onToggleDebatePlay={onToggleDebatePlay}
                  onStepDebate={onStepDebate}
                  onReplayRound={onReplayDebateRound}
                  onSkipToVerdict={onSkipToVerdict}
                  onProceedToVerdict={onProceedToVerdict}
                />
              )}

              {/* STAGES 04 & 05: JUDGE VERDICT, BENCHMARK, DEBRIEF & SMOOTH REPLAY (PROMPT 5) */}
              {(stage === 'verdict' || stage === 'replay') && simulation && (
                <JudgeDebriefPanel
                  stage={stage}
                  activePreset={activePreset}
                  simulation={simulation}
                  clearanceMap={clearanceMap}
                  routeFocus={routeFocus}
                  onChangeRouteFocus={onChangeRouteFocus}
                  playbackProgress={playbackProgress}
                  isPlayingPlayback={isPlayingPlayback}
                  onTogglePlayback={onTogglePlayback}
                  onReplaySimulation={onReplaySimulation}
                  onLaunchSmoothReplay={onLaunchSmoothReplay}
                  onRunAnotherMission={onRunAnotherMission}
                  onModifyScenario={onModifyScenario}
                  onViewCompleteDebate={onViewCompleteDebate}
                  onReturnToOverview={onReturnToOverview}
                  onSaveMissionReport={onSaveMissionReport}
                  isReportSaved={isReportSaved}
                />
              )}
            </motion.div>
          </div>
        </aside>
      </div>
    </div>
  );
}
