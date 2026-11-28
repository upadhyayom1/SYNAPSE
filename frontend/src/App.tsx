import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MotionConfig } from 'motion/react';
import type {
  AppSection,
  AppSettings,
  Coord,
  EditorTool,
  GridConfig,
  GridPresetSize,
  MissionPriorities,
  MissionRecord,
  MissionStage,
  RouteFocus,
  ScenarioPreset,
  SimulationResult,
} from './types/simulation';
import { createGridFromPreset, SCENARIO_PRESETS } from './engine/presets';

import { computeClearanceMap } from './engine/pathfinding';
import { runFullSimulation } from './engine/debateEngine';
import {
  buildInitialMissionArchive,
  computeAggregateStats,
  createMissionRecordFromSimulation,
  DEFAULT_SETTINGS,
  loadSavedMissionReports,
  persistSavedMissionReports,
} from './data/mockArchive';
import { TopBar } from './components/TopBar';
import { OverviewDashboard } from './components/OverviewDashboard';
import { MissionLab } from './components/MissionLab';
import { DebateArchive } from './components/DebateArchive';
import { BenchmarksView } from './components/BenchmarksView';
import { AgentRegistry } from './components/AgentRegistry';
import { SettingsView } from './components/SettingsView';
import type { GridLayers } from './components/TacticalGrid';

const DEFAULT_MAP = SCENARIO_PRESETS.find((preset) => preset.id === 'open-terrain')!;
const SETTINGS_STORAGE_KEY = 'robodebate_settings_v1';

function loadInitialSettings(): AppSettings {
  try {
    const raw = window.localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<AppSettings>;
    return { ...DEFAULT_SETTINGS, ...parsed };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

function cloneGrid(grid: GridConfig): GridConfig {
  return {
    rows: grid.rows,
    cols: grid.cols,
    start: { ...grid.start },
    goal: { ...grid.goal },
    obstacles: grid.obstacles.map((row) => [...row]),
  };
}

function inferGridSize(rows: number, cols: number): GridPresetSize {
  if (rows === 12 && cols === 12) return 'compact';
  if (rows === 16 && cols === 16) return 'standard';
  if (rows === 20 && cols === 20) return 'extended';
  return 'custom';
}

const STAGE_ORDER: Record<MissionStage, number> = {
  setup: 0,
  analysis: 1,
  debate: 2,
  verdict: 3,
  replay: 4,
};

export default function App() {
  const [settings, setSettings] = useState<AppSettings>(() => loadInitialSettings());
  const [appliedToast, setAppliedToast] = useState(false);

  // Navigation & persistent mission archive state
  const [activeSection, setActiveSection] = useState<AppSection>('overview');
  const [savedUserRecords, setSavedUserRecords] = useState<MissionRecord[]>(() =>
    loadSavedMissionReports()
  );
  const [baseRecords] = useState<MissionRecord[]>(() => buildInitialMissionArchive());
  const missionRecords = useMemo(() => {
    const seen = new Set<string>();
    const merged: MissionRecord[] = [];
    for (const r of [...savedUserRecords, ...baseRecords]) {
      if (!seen.has(r.id)) {
        seen.add(r.id);
        merged.push(r);
      }
    }
    return merged;
  }, [savedUserRecords, baseRecords]);

  const [selectedArchiveId, setSelectedArchiveId] = useState<string | null>(null);
  const nextMissionNumRef = useRef<number>(107 + savedUserRecords.length);

  // Mission Lab tactical state
  const [activePreset, setActivePreset] = useState<ScenarioPreset>(DEFAULT_MAP);
  const [gridSize, setGridSize] = useState<GridPresetSize>(
    () => loadInitialSettings().defaultGridSize
  );
  const [grid, setGrid] = useState<GridConfig>(() =>
    createGridFromPreset(DEFAULT_MAP, loadInitialSettings().defaultGridSize)
  );
  const [tool, setTool] = useState<EditorTool>('obstacle');
  const [participantCount, setParticipantCount] = useState(2);
  const [priorities, setPriorities] = useState<MissionPriorities>(() => {
    const init = loadInitialSettings();
    return {
      efficiencyWeight: init.defaultEfficiencyWeight,
      minClearanceTarget: init.defaultMinClearance,
      maxDebateRounds: init.defaultMaxDebateRounds,
    };
  });

  const [stage, setStage] = useState<MissionStage>('setup');
  const [highestStage, setHighestStage] = useState<MissionStage>('setup');
  const [isRunning, setIsRunning] = useState(false);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [analysisProgress, setAnalysisProgress] = useState(0);
  const [isAnalysisAnimating, setIsAnalysisAnimating] = useState(false);
  const [visibleDebateCount, setVisibleDebateCount] = useState(0);
  const [isDebatePlaying, setIsDebatePlaying] = useState(false);
  const [highlightedCoord, setHighlightedCoord] = useState<Coord | null>(null);
  const [routeFocus, setRouteFocus] = useState<RouteFocus>('all');
  const [savedRunIds, setSavedRunIds] = useState<Record<string, boolean>>({});

  const [layers, setLayers] = useState<GridLayers>(() => {
    const init = loadInitialSettings();
    return {
      efficiency: true,
      safety: true,
      revised: true,
      baseline: init.defaultShowBaseline,
      clearanceField: init.defaultShowClearanceField,
      exploredNodes: false,
      frontier: false,
    };
  });

  // Smooth floating-point Replay playback state
  const [playbackProgress, setPlaybackProgress] = useState(0);
  const [isPlayingPlayback, setIsPlayingPlayback] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState<0.5 | 1 | 2>(
    () => loadInitialSettings().playbackSpeed
  );

  // Persist settings safely
  useEffect(() => {
    try {
      window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
    } catch {
      // Ignore storage quota or iframe restrictions
    }
  }, [settings]);

  // Persist saved user mission reports
  useEffect(() => {
    persistSavedMissionReports(savedUserRecords);
  }, [savedUserRecords]);

  const handleSettingsChange = useCallback((next: AppSettings) => {
    setSettings(next);
    setPlaybackSpeed(next.playbackSpeed);
  }, []);

  const clearanceMap = useMemo(() => computeClearanceMap(grid), [grid]);
  const aggregateStats = useMemo(
    () => computeAggregateStats(missionRecords),
    [missionRecords]
  );

  const resetSimulationState = useCallback(() => {
    setIsRunning(false);
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setStage('setup');
    setHighestStage('setup');
    setSimulation(null);
    setAnalysisProgress(0);
    setVisibleDebateCount(0);
    setHighlightedCoord(null);
    setRouteFocus('all');
    setPlaybackProgress(0);
    setLayers((prev) => ({
      ...prev,
      baseline: settings.defaultShowBaseline,
      exploredNodes: false,
      frontier: false,
    }));
  }, [settings.defaultShowBaseline]);

  const handleSelectPreset = useCallback(
    (preset: ScenarioPreset) => {
      resetSimulationState();
      setActivePreset(preset);
      setGrid(createGridFromPreset(preset, { rows: grid.rows, cols: grid.cols }));
      setPriorities((prev) => ({
        ...prev,
        efficiencyWeight: preset.recommendedEfficiency,
        minClearanceTarget: preset.recommendedClearance,
      }));
    },
    [resetSimulationState, grid.rows, grid.cols]
  );

  const handleChangeGridSize = useCallback(
    (nextSize: Exclude<GridPresetSize, 'custom'>) => {
      resetSimulationState();
      setGridSize(nextSize);
      setGrid(createGridFromPreset(activePreset, nextSize));
    },
    [resetSimulationState, activePreset]
  );

  const handleChangeGridDimensions = useCallback((rows: number, cols: number) => {
    if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 8 || rows > 32 || cols < 8 || cols > 32) return;
    resetSimulationState();
    setGridSize(inferGridSize(rows, cols));
    setGrid(createGridFromPreset(activePreset, { rows, cols }));
  }, [resetSimulationState, activePreset]);

  const handleResetPreset = useCallback(() => {
    resetSimulationState();
    setGrid(createGridFromPreset(activePreset, { rows: grid.rows, cols: grid.cols }));
  }, [activePreset, resetSimulationState, grid.rows, grid.cols]);

  const handleClearObstacles = useCallback(() => {
    resetSimulationState();
    setGrid((prev) => ({
      ...prev,
      obstacles: Array.from({ length: prev.rows }, () => Array(prev.cols).fill(false)),
    }));
  }, [resetSimulationState]);

  const handleCellInteract = useCallback(
    (row: number, col: number) => {
      if (stage !== 'setup' || isRunning || tool === 'select') return;
      setGrid((prev) => {
        const isStart = prev.start.row === row && prev.start.col === col;
        const isGoal = prev.goal.row === row && prev.goal.col === col;
        const nextObstacles = prev.obstacles.map((r) => [...r]);

        if (tool === 'obstacle') {
          if (isStart || isGoal) return prev;
          nextObstacles[row][col] = true;
          return { ...prev, obstacles: nextObstacles };
        }
        if (tool === 'erase') {
          if (isStart || isGoal) return prev;
          nextObstacles[row][col] = false;
          return { ...prev, obstacles: nextObstacles };
        }
        if (tool === 'start') {
          if (isGoal) return prev;
          nextObstacles[row][col] = false;
          return { ...prev, start: { row, col }, obstacles: nextObstacles };
        }
        if (tool === 'goal') {
          if (isStart) return prev;
          nextObstacles[row][col] = false;
          return { ...prev, goal: { row, col }, obstacles: nextObstacles };
        }
        return prev;
      });
    },
    [stage, isRunning, tool]
  );

  const startAnalysisStage = useCallback(
    (result: SimulationResult, instantOverride = false) => {
      setHighlightedCoord(null);
      setRouteFocus('all');
      setPlaybackProgress(0);
      setIsPlayingPlayback(false);
      setIsDebatePlaying(false);

      const useInstant =
        instantOverride || settings.instantTransitions || settings.reducedMotion;

      if (useInstant) {
        setIsRunning(false);
        setIsAnalysisAnimating(false);
        setAnalysisProgress(1);
        setHighestStage('replay');
        setStage('verdict');
        setVisibleDebateCount(result.debateLog.length);
        setLayers((prev) => ({
          ...prev,
          baseline: true,
          exploredNodes: false,
          frontier: false,
        }));
        if (result.selectedProposal?.path) {
          setPlaybackProgress(result.selectedProposal.path.length - 1);
        }
        return;
      }

      // Stage 02: Launch synchronized dual-agent analysis animation
      setStage('analysis');
      setHighestStage('analysis');
      setAnalysisProgress(0);
      setVisibleDebateCount(0);
      setIsRunning(true);
      setIsAnalysisAnimating(true);
      setLayers((prev) => ({
        ...prev,
        exploredNodes: true,
        frontier: true,
        baseline: false,
      }));
    },
    [settings.instantTransitions, settings.reducedMotion]
  );

  const handleLaunchSimulation = useCallback(() => {
    const result = runFullSimulation(grid, priorities, participantCount);
    setSimulation(result);
    startAnalysisStage(result, false);
  }, [grid, priorities, participantCount, startAnalysisStage]);

  const handleReplayAnalysis = useCallback(() => {
    if (!simulation) return;
    setStage('analysis');
    setAnalysisProgress(0);
    setIsRunning(true);
    setIsAnalysisAnimating(true);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setLayers((prev) => ({ ...prev, exploredNodes: true, frontier: true }));
  }, [simulation]);

  const handleProceedToDebate = useCallback(() => {
    if (!simulation) return;
    setIsAnalysisAnimating(false);
    setAnalysisProgress(1);
    setRouteFocus('all');
    setHighlightedCoord(null);
    setStage('debate');
    setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.debate ? 'debate' : prev));
    setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));

    if (settings.instantTransitions || settings.reducedMotion) {
      setVisibleDebateCount(simulation.debateLog.length);
      setIsDebatePlaying(false);
      setIsRunning(false);
      setHighestStage('replay');
    } else {
      setVisibleDebateCount(1);
      setIsDebatePlaying(true);
      setIsRunning(true);
    }
  }, [simulation, settings.instantTransitions, settings.reducedMotion]);

  const handleProceedToVerdict = useCallback(() => {
    if (!simulation) return;
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsRunning(false);
    setAnalysisProgress(1);
    setVisibleDebateCount(simulation.debateLog.length);
    setStage('verdict');
    setHighestStage('replay');
    setRouteFocus('all');
    setHighlightedCoord(null);
    setLayers((prev) => ({
      ...prev,
      exploredNodes: false,
      frontier: false,
      baseline: true,
    }));
  }, [simulation]);

  const handleLaunchSmoothReplay = useCallback(() => {
    if (!simulation) return;
    setIsRunning(false);
    setIsDebatePlaying(false);
    setStage('replay');
    setHighestStage('replay');
    setHighlightedCoord(null);
    setRouteFocus('all');
    setLayers((prev) => ({
      ...prev,
      exploredNodes: false,
      frontier: false,
      baseline: true,
    }));
    if (simulation.selectedProposal?.path && simulation.selectedProposal.path.length > 1) {
      if (settings.reducedMotion) {
        setPlaybackProgress(simulation.selectedProposal.path.length - 1);
        setIsPlayingPlayback(false);
      } else {
        setPlaybackProgress(0);
        setIsPlayingPlayback(true);
      }
    }
  }, [simulation, settings.reducedMotion]);

  const handleReplaySimulation = useCallback(() => {
    if (!simulation) return;
    startAnalysisStage(simulation, false);
  }, [simulation, startAnalysisStage]);

  const handleSelectStage = useCallback(
    (nextStage: MissionStage) => {
      if (STAGE_ORDER[nextStage] > STAGE_ORDER[highestStage]) return;
      setIsAnalysisAnimating(false);
      setIsDebatePlaying(false);
      setIsPlayingPlayback(false);
      setIsRunning(false);
      setStage(nextStage);

      if (simulation) {
        setAnalysisProgress(1);
        if (nextStage !== 'debate' || visibleDebateCount === 0) {
          setVisibleDebateCount(simulation.debateLog.length);
        }
      }

      if (nextStage === 'analysis') {
        setLayers((prev) => ({ ...prev, exploredNodes: true, frontier: true }));
      } else if (nextStage === 'verdict' || nextStage === 'replay') {
        setLayers((prev) => ({
          ...prev,
          exploredNodes: false,
          frontier: false,
          baseline: true,
        }));
        if (nextStage === 'replay' && simulation?.selectedProposal?.path) {
          setPlaybackProgress(0);
          if (!settings.reducedMotion) {
            setIsPlayingPlayback(true);
          } else {
            setPlaybackProgress(simulation.selectedProposal.path.length - 1);
          }
        }
      } else {
        setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));
      }
    },
    [highestStage, simulation, visibleDebateCount, settings.reducedMotion]
  );

  // Stage 02 Analysis smooth requestAnimationFrame progression
  useEffect(() => {
    if (!isAnalysisAnimating || !simulation) return;

    const durationMs = Math.round(1800 / playbackSpeed);
    let rafId = 0;
    const startTs = performance.now();

    const tick = (now: number) => {
      const elapsed = now - startTs;
      const ratio = Math.min(1, elapsed / durationMs);
      setAnalysisProgress(ratio);

      if (ratio < 1) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        setIsAnalysisAnimating(false);
        setIsRunning(false);
        setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.debate ? 'debate' : prev));
      }
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [isAnalysisAnimating, simulation, playbackSpeed]);

  // Stage 03 Debate sequential streaming timer
  useEffect(() => {
    if (!isDebatePlaying || stage !== 'debate' || !simulation) return;
    const total = simulation.debateLog.length;
    if (visibleDebateCount >= total) {
      setIsDebatePlaying(false);
      setIsRunning(false);
      setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.verdict ? 'verdict' : prev));
      return;
    }

    const intervalMs = Math.round(520 / playbackSpeed);
    const id = window.setTimeout(() => {
      setVisibleDebateCount((c) => {
        const next = Math.min(total, c + 1);
        if (next >= total) {
          setIsDebatePlaying(false);
          setIsRunning(false);
          setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.verdict ? 'verdict' : prev));
        }
        return next;
      });
    }, intervalMs);

    return () => window.clearTimeout(id);
  }, [isDebatePlaying, stage, visibleDebateCount, playbackSpeed, simulation]);

  // Stage 05 Smooth Interpolated Replay 60fps requestAnimationFrame driver
  useEffect(() => {
    if (!isPlayingPlayback || !simulation?.selectedProposal?.path) return;
    const maxStep = simulation.selectedProposal.path.length - 1;
    if (maxStep <= 0) {
      setIsPlayingPlayback(false);
      return;
    }

    let rafId = 0;
    let lastTs = performance.now();
    const cellsPerSecond = 4.4 * playbackSpeed;

    const tick = (now: number) => {
      const dtSec = Math.min(0.1, (now - lastTs) / 1000);
      lastTs = now;

      let reachedEnd = false;
      setPlaybackProgress((prev) => {
        const next = prev + dtSec * cellsPerSecond;
        if (next >= maxStep) {
          reachedEnd = true;
          return maxStep;
        }
        return next;
      });

      if (reachedEnd) {
        setIsPlayingPlayback(false);
      } else {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [isPlayingPlayback, playbackSpeed, simulation]);

  // Debate controls handlers
  const handleToggleDebatePlay = useCallback(() => {
    if (!simulation) return;
    const total = simulation.debateLog.length;
    setIsDebatePlaying((prev) => {
      if (!prev && visibleDebateCount >= total) {
        setVisibleDebateCount(1);
      }
      return !prev;
    });
  }, [simulation, visibleDebateCount]);

  const handleStepDebate = useCallback(
    (delta: number) => {
      if (!simulation) return;
      const total = simulation.debateLog.length;
      setIsDebatePlaying(false);
      setIsRunning(false);
      setVisibleDebateCount((c) => {
        const next = Math.max(1, Math.min(total, c + delta));
        if (next >= total) {
          setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.verdict ? 'verdict' : prev));
        }
        return next;
      });
    },
    [simulation]
  );

  const handleReplayDebateRound = useCallback(
    (roundNumber: 1 | 2 | 3 | 4) => {
      if (!simulation) return;
      const firstIdx = simulation.debateLog.findIndex((e) => e.roundNumber === roundNumber);
      const startCount = firstIdx >= 0 ? firstIdx + 1 : 1;
      setVisibleDebateCount(startCount);
      setIsDebatePlaying(true);
    },
    [simulation]
  );

  // Post-mission 5 Final Actions
  const handleSaveMissionReport = useCallback(() => {
    if (!simulation) return;
    if (savedRunIds[simulation.runId]) return;
    const missionNum = nextMissionNumRef.current++;
    const record = createMissionRecordFromSimulation(
      simulation,
      `${activePreset.name} · Saved Report`,
      activePreset.code,
      missionNum,
      'Saved · Just now'
    );
    setSavedUserRecords((prev) => [record, ...prev]);
    setSelectedArchiveId(record.id);
    setSavedRunIds((prev) => ({ ...prev, [simulation.runId]: true }));
  }, [simulation, activePreset, savedRunIds]);

  const handleRunAnotherMission = useCallback(() => {
    resetSimulationState();
    setGrid(createGridFromPreset(activePreset, { rows: grid.rows, cols: grid.cols }));
  }, [resetSimulationState, activePreset, grid.rows, grid.cols]);

  const handleModifyScenario = useCallback(() => {
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setIsRunning(false);
    setStage('setup');
    setHighlightedCoord(null);
    setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));
  }, []);

  const handleViewCompleteDebate = useCallback(() => {
    if (!simulation) return;
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setIsRunning(false);
    setVisibleDebateCount(simulation.debateLog.length);
    setStage('debate');
    setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));
  }, [simulation]);

  const handleCreateNewMission = useCallback(() => {
    setActiveSection('mission-lab');
    resetSimulationState();
  }, [resetSimulationState]);

  const handleLaunchPresetFromOverview = useCallback(
    (preset: ScenarioPreset) => {
      handleSelectPreset(preset);
      setActiveSection('mission-lab');
    },
    [handleSelectPreset]
  );

  const handleInspectRecord = useCallback((recordId: string) => {
    setSelectedArchiveId(recordId);
    setActiveSection('archive');
  }, []);

  const handleCloneRecordToLab = useCallback(
    (record: MissionRecord) => {
      setIsRunning(false);
      setIsAnalysisAnimating(false);
      setIsDebatePlaying(false);
      setIsPlayingPlayback(false);
      const matchingPreset =
        SCENARIO_PRESETS.find((p) => p.code === record.sectorCode) ?? SCENARIO_PRESETS[0];
      setActivePreset(matchingPreset);
      setGridSize(inferGridSize(record.simulation.gridSnapshot.rows, record.simulation.gridSnapshot.cols));
      setGrid(cloneGrid(record.simulation.gridSnapshot));
      setParticipantCount(record.simulation.participantCount ?? 2);
      setPriorities({ ...record.simulation.priorities });
      setSimulation(record.simulation);
      setAnalysisProgress(1);
      setVisibleDebateCount(record.simulation.debateLog.length);
      setHighestStage('replay');
      setStage('verdict');
      setHighlightedCoord(null);
      setRouteFocus('all');
      setLayers((prev) => ({
        ...prev,
        baseline: true,
        exploredNodes: false,
        frontier: false,
      }));
      if (record.simulation.selectedProposal?.path) {
        setPlaybackProgress(record.simulation.selectedProposal.path.length - 1);
      } else {
        setPlaybackProgress(0);
      }
      setActiveSection('mission-lab');
    },
    []
  );

  const handleApplySettingsToActiveMission = useCallback(() => {
    resetSimulationState();
    setGridSize(settings.defaultGridSize);
    setGrid(createGridFromPreset(activePreset, settings.defaultGridSize));
    setPriorities({
      efficiencyWeight: settings.defaultEfficiencyWeight,
      minClearanceTarget: settings.defaultMinClearance,
      maxDebateRounds: settings.defaultMaxDebateRounds,
    });
    setLayers((prev) => ({
      ...prev,
      clearanceField: settings.defaultShowClearanceField,
      baseline: settings.defaultShowBaseline,
    }));
    setPlaybackSpeed(settings.playbackSpeed);
    setAppliedToast(true);
    window.setTimeout(() => setAppliedToast(false), 2000);
  }, [activePreset, resetSimulationState, settings]);

  const handleResetSettings = useCallback(() => {
    setSettings(DEFAULT_SETTINGS);
    setPlaybackSpeed(DEFAULT_SETTINGS.playbackSpeed);
  }, []);

  // Support ?autostart=1 for deterministic Mission Lab verification
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('autostart') === '1') {
      const initGrid = createGridFromPreset(SCENARIO_PRESETS[0], 'standard');
      const initPriorities: MissionPriorities = {
        efficiencyWeight: 45,
        minClearanceTarget: 2,
        maxDebateRounds: 2,
      };
      const result = runFullSimulation(initGrid, initPriorities);
      setActiveSection('mission-lab');
      setGridSize('standard');
      setGrid(initGrid);
      setPriorities(initPriorities);
      setSimulation(result);
      startAnalysisStage(result, true);
    }
  }, [startAnalysisStage]);

  const handleToggleLayer = useCallback((layer: keyof GridLayers) => {
    setLayers((prev) => ({ ...prev, [layer]: !prev[layer] }));
  }, []);

  const handleTogglePlayback = useCallback(() => {
    if (!simulation?.selectedProposal?.path) return;
    const maxStep = simulation.selectedProposal.path.length - 1;
    setIsPlayingPlayback((prev) => {
      if (!prev && playbackProgress >= maxStep - 0.05) {
        setPlaybackProgress(0);
      }
      return !prev;
    });
  }, [simulation, playbackProgress]);

  const handleStepPlayback = useCallback(
    (delta: number) => {
      if (!simulation?.selectedProposal?.path) return;
      const maxStep = simulation.selectedProposal.path.length - 1;
      setIsPlayingPlayback(false);
      setPlaybackProgress((s) => Math.max(0, Math.min(maxStep, Math.round(s) + delta)));
    },
    [simulation]
  );

  const handleScrubPlayback = useCallback((step: number) => {
    setIsPlayingPlayback(false);
    setPlaybackProgress(step);
  }, []);

  const handleToggleSpeed = useCallback(() => {
    setPlaybackSpeed((prev) => (prev === 1 ? 2 : prev === 2 ? 0.5 : 1));
  }, []);

  return (
    <MotionConfig reducedMotion={settings.reducedMotion ? 'always' : 'user'}>
      <div className="game-shell h-screen w-screen overflow-hidden bg-[#0C1427] text-[#F4F6FB] flex flex-col select-none">
        <TopBar
          activeSection={activeSection}
          onSelectSection={setActiveSection}
          missionStage={stage}
          isSimRunning={isRunning}
          onCreateNewMission={handleCreateNewMission}
          onLaunchSimulation={handleLaunchSimulation}
        />

        {activeSection === 'overview' && (
          <OverviewDashboard
            records={missionRecords}
            stats={aggregateStats}
            presets={SCENARIO_PRESETS}
            onCreateNewMission={handleCreateNewMission}
            onLaunchPreset={handleLaunchPresetFromOverview}
            onInspectRecord={handleInspectRecord}
            onOpenSection={setActiveSection}
          />
        )}

        {activeSection === 'mission-lab' && (
          <MissionLab
            presets={SCENARIO_PRESETS}
            activePreset={activePreset}
            onSelectPreset={handleSelectPreset}
            grid={grid}
            gridSize={gridSize}
            onChangeGridSize={handleChangeGridSize}
            onChangeGridDimensions={handleChangeGridDimensions}
            clearanceMap={clearanceMap}
            tool={tool}
            onSelectTool={setTool}
            onCellInteract={handleCellInteract}
            onClearObstacles={handleClearObstacles}
            onResetPreset={handleResetPreset}
            priorities={priorities}
            onChangePriorities={setPriorities}
            participantCount={participantCount}
            onChangeParticipantCount={setParticipantCount}
            stage={stage}
            highestStage={highestStage}
            isRunning={isRunning}
            onSelectStage={handleSelectStage}
            simulation={simulation}
            analysisProgress={analysisProgress}
            onReplayAnalysis={handleReplayAnalysis}
            onProceedToDebate={handleProceedToDebate}
            visibleDebateCount={visibleDebateCount}
            isDebatePlaying={isDebatePlaying}
            onToggleDebatePlay={handleToggleDebatePlay}
            onStepDebate={handleStepDebate}
            onReplayDebateRound={handleReplayDebateRound}
            onProceedToVerdict={handleProceedToVerdict}
            layers={layers}
            onToggleLayer={handleToggleLayer}
            routeFocus={routeFocus}
            onChangeRouteFocus={setRouteFocus}
            highlightedCoord={highlightedCoord}
            onHighlightCoord={setHighlightedCoord}
            playbackProgress={playbackProgress}
            isPlayingPlayback={isPlayingPlayback}
            playbackSpeed={playbackSpeed}
            onTogglePlayback={handleTogglePlayback}
            onStepPlayback={handleStepPlayback}
            onScrubPlayback={handleScrubPlayback}
            onToggleSpeed={handleToggleSpeed}
            onLaunchSimulation={handleLaunchSimulation}
            onSkipToVerdict={handleProceedToVerdict}
            onReplaySimulation={handleReplaySimulation}
            onLaunchSmoothReplay={handleLaunchSmoothReplay}
            onRunAnotherMission={handleRunAnotherMission}
            onModifyScenario={handleModifyScenario}
            onViewCompleteDebate={handleViewCompleteDebate}
            onReturnToOverview={() => setActiveSection('overview')}
            onSaveMissionReport={handleSaveMissionReport}
            isReportSaved={Boolean(simulation && savedRunIds[simulation.runId])}
            settings={settings}
          />
        )}

        {activeSection === 'archive' && (
          <DebateArchive
            records={missionRecords}
            selectedRecordId={selectedArchiveId}
            onSelectRecord={setSelectedArchiveId}
            onCloneToLab={handleCloneRecordToLab}
            settings={settings}
          />
        )}

        {activeSection === 'benchmarks' && (
          <BenchmarksView
            records={missionRecords}
            stats={aggregateStats}
            onInspectRecord={handleInspectRecord}
          />
        )}

        {activeSection === 'registry' && (
          <AgentRegistry
            records={missionRecords}
            onLaunchMissionLab={handleCreateNewMission}
          />
        )}

        {activeSection === 'settings' && (
          <SettingsView
            settings={settings}
            onChangeSettings={handleSettingsChange}
            onResetSettings={handleResetSettings}
            onApplyToActiveMission={handleApplySettingsToActiveMission}
            appliedToast={appliedToast}
          />
        )}
      </div>
    </MotionConfig>
  );
}
