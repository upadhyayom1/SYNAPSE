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
  computeAggregateStats,
  createMissionRecordFromSimulation,
  DEFAULT_SETTINGS,
  loadSavedMissionReports,
  persistSavedMissionReports,
} from './data/mockArchive';
import { ApiError, setCsrf, setUnauthorizedHandler } from './api/client';
import { canOpenMissionResult, LiveConnection, terminal, type Projection } from './api/live';
import { backendApi, hydrateDebateRecord, loadCompleteDebate, runServerNavigationPreview } from './api/backend';
import {
  buildAgentConfigs,
  buildBaselineFromGrid,
  buildDebateInput,
  buildJudgeWeights,
  hasReadyProvider,
  pickModelProfile,
  projectLiveDebateToSimulation,
  visualGridToWireGrid,
  wireGridToVisualGrid,
  type AuthResponse,
  type BenchmarkDetail,
  type BenchmarkRunRecord,
  type Capabilities,
  type MapView,
  type ModelSelectionPreference,
  type PresetView,
  type RunSummary,
  type Scenario,
  type SessionSummary,
  type UsageSummary,
} from './api/mappers';
import type { Agent, Grid } from './api/types';
import { TopBar } from './components/TopBar';
import { OverviewDashboard } from './components/OverviewDashboard';
import { MissionLab } from './components/MissionLab';
import { DebateArchive } from './components/DebateArchive';
import { BenchmarksView } from './components/BenchmarksView';
import { AgentRegistry } from './components/AgentRegistry';
import { SettingsView } from './components/SettingsView';
import { ClockworkAuthScreen } from './components/ClockworkAuthScreen';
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

  const llmPreference = useMemo<ModelSelectionPreference>(
    () => ({
      provider: settings.llmProviderPreference,
      modelId: settings.llmModelPreference,
      fallbackProvider: settings.llmFallbackPreference,
    }),
    [
      settings.llmProviderPreference,
      settings.llmModelPreference,
      settings.llmFallbackPreference,
    ]
  );

  // Auth & connected workspace state
  const [authChecking, setAuthChecking] = useState(true);
  const [auth, setAuth] = useState<AuthResponse | null>(null);
  const [authError, setAuthError] = useState<unknown>();
  const [offlineDemoChosen, setOfflineDemoChosen] = useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get('autostart') === '1';
  });
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [serverScenarios, setServerScenarios] = useState<Scenario[]>([]);
  const [serverMaps, setServerMaps] = useState<MapView[]>([]);
  const [serverPresets, setServerPresets] = useState<PresetView[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [authSessions, setAuthSessions] = useState<SessionSummary[]>([]);

  // Archived debates & benchmarks
  const [serverRecords, setServerRecords] = useState<MissionRecord[]>([]);
  const [debatesCursor, setDebatesCursor] = useState<string | null>(null);
  const [hasMoreDebates, setHasMoreDebates] = useState(false);
  const [savedUserRecords, setSavedUserRecords] = useState<MissionRecord[]>(() =>
    loadSavedMissionReports()
  );

  const [benchmarkRuns, setBenchmarkRuns] = useState<RunSummary[]>([]);
  const [activeBenchmark, setActiveBenchmark] = useState<BenchmarkDetail | null>(null);
  const [activeBenchmarkTrials, setActiveBenchmarkTrials] = useState<BenchmarkRunRecord[]>([]);
  const [benchmarkLiveStatus, setBenchmarkLiveStatus] = useState<string | null>(null);

  // Navigation & active archive selection
  const [activeSection, setActiveSection] = useState<AppSection>('overview');
  const missionRecords = auth ? serverRecords : savedUserRecords;
  const [selectedArchiveId, setSelectedArchiveId] = useState<string | null>(null);
  const nextMissionNumRef = useRef<number>(1 + savedUserRecords.length);

  // Mission Lab tactical state
  const [activePreset, setActivePreset] = useState<ScenarioPreset>(DEFAULT_MAP);
  const [gridSize, setGridSize] = useState<GridPresetSize>(
    () => loadInitialSettings().defaultGridSize
  );
  const [grid, setGrid] = useState<GridConfig>(() =>
    createGridFromPreset(DEFAULT_MAP, loadInitialSettings().defaultGridSize)
  );
  const [terrainCells, setTerrainCells] = useState<Grid['cells']>(undefined);
  const [activeMapRef, setActiveMapRef] = useState<{ id: string; name: string; revision: number } | null>(null);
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
  const [executionMode, setExecutionMode] = useState<
    'live_debate' | 'server_preview' | 'algorithm_demo'
  >('server_preview');

  const [stage, setStage] = useState<MissionStage>('setup');
  const [highestStage, setHighestStage] = useState<MissionStage>('setup');
  const [isRunning, setIsRunning] = useState(false);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [analysisProgress, setAnalysisProgress] = useState(0);
  const [isAnalysisAnimating, setIsAnalysisAnimating] = useState(false);
  const [visibleDebateCount, setVisibleDebateCount] = useState(0);
  const [debatePlaybackEnd, setDebatePlaybackEnd] = useState<number | null>(null);
  const [isDebatePlaying, setIsDebatePlaying] = useState(false);
  const [highlightedCoord, setHighlightedCoord] = useState<Coord | null>(null);
  const [routeFocus, setRouteFocus] = useState<RouteFocus>('all');
  const [savedRunIds, setSavedRunIds] = useState<Record<string, boolean>>({});

  // Live SSE connections & run controls
  const debateLiveRef = useRef<LiveConnection | null>(null);
  const debateHistoryRequest = useRef(0);
  const benchmarkLiveRef = useRef<LiveConnection | null>(null);
  const [liveProjection, setLiveProjection] = useState<Projection | null>(null);
  const [liveRunStatus, setLiveRunStatus] = useState<string | null>(null);
  const [liveRunError, setLiveRunError] = useState<string | null>(null);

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

  const [playbackProgress, setPlaybackProgress] = useState(0);
  const [isPlayingPlayback, setIsPlayingPlayback] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState<0.5 | 1 | 2>(
    () => loadInitialSettings().playbackSpeed
  );

  // Stop background SSE streams cleanly on unmount
  useEffect(() => {
    return () => {
      debateLiveRef.current?.stop();
      benchmarkLiveRef.current?.stop();
    };
  }, []);

  // Load workspace server resources once authenticated
  const refreshWorkspaceData = useCallback(async () => {
    try {
      const [caps, scens, mapsPage, presetsPage, debatesPage, benchesPage, usageData, sessList] =
        await Promise.all([
          backendApi.capabilities(),
          backendApi.scenarios(),
          backendApi.listMaps(20),
          backendApi.listPresets(20),
          backendApi.listDebates(12),
          backendApi.listBenchmarks(12),
          backendApi.getUsage().catch(() => null),
          backendApi.listAuthSessions().catch(() => []),
        ]);

      setCapabilities(caps);
      setServerScenarios(scens);
      setServerMaps(mapsPage.items);
      setServerPresets(presetsPage.items);
      setBenchmarkRuns(benchesPage.items);
      if (usageData) setUsage(usageData);
      setAuthSessions(sessList);
      setExecutionMode((prev) =>
        prev === 'algorithm_demo'
          ? hasReadyProvider(caps) && caps.workers?.debate
            ? 'live_debate'
            : 'server_preview'
          : prev
      );
      if (hasReadyProvider(caps) && caps.workers?.debate) {
        setExecutionMode('live_debate');
      }

      setDebatesCursor(debatesPage.nextCursor ?? null);
      setHasMoreDebates(debatesPage.hasMore);

      const hydrated = await Promise.all(
        debatesPage.items.map((item, idx) =>
          hydrateDebateRecord(item, debatesPage.items.length - idx).catch(() => null)
        )
      );
      setServerRecords(hydrated.filter((r): r is MissionRecord => r !== null));
    } catch {
      // Individual errors surfaced during actions; keep workspace responsive
    }
  }, []);

  // Check authentication session on load
  useEffect(() => {
    setUnauthorizedHandler(() => {
      debateLiveRef.current?.stop();
      benchmarkLiveRef.current?.stop();
      setCsrf(undefined);
      setAuth(null);
    });

    const controller = new AbortController();
    backendApi
      .me(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setCsrf(res.csrfToken);
        setAuth(res);
        setOfflineDemoChosen(false);
        void refreshWorkspaceData();
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        if (!(err instanceof ApiError && err.status === 401)) {
          setAuthError(err);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setAuthChecking(false);
      });

    return () => {
      controller.abort();
      setUnauthorizedHandler(() => {});
    };
  }, [refreshWorkspaceData]);

  // Persist local settings
  useEffect(() => {
    try {
      window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
    } catch {
      // Ignore storage restrictions
    }
  }, [settings]);

  // Persist local saved missions (for offline demo mode)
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

  const stopLiveDebateStream = useCallback(() => {
    debateHistoryRequest.current += 1;
    debateLiveRef.current?.stop();
    debateLiveRef.current = null;
  }, []);

  const resetSimulationState = useCallback(() => {
    stopLiveDebateStream();
    setLiveProjection(null);
    setLiveRunStatus(null);
    setLiveRunError(null);
    setIsRunning(false);
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setStage('setup');
    setHighestStage('setup');
    setSimulation(null);
    setAnalysisProgress(0);
    setVisibleDebateCount(0);
    setDebatePlaybackEnd(null);
    setHighlightedCoord(null);
    setRouteFocus('all');
    setPlaybackProgress(0);
    setLayers((prev) => ({
      ...prev,
      baseline: settings.defaultShowBaseline,
      exploredNodes: false,
      frontier: false,
    }));
  }, [settings.defaultShowBaseline, stopLiveDebateStream]);

  const handleSelectPreset = useCallback(
    (preset: ScenarioPreset) => {
      resetSimulationState();
      setActivePreset(preset);
      setActiveMapRef(null);
      setTerrainCells(undefined);
      setGrid(createGridFromPreset(preset, { rows: grid.rows, cols: grid.cols }));
      setPriorities((prev) => ({
        ...prev,
        efficiencyWeight: preset.recommendedEfficiency,
        minClearanceTarget: preset.recommendedClearance,
      }));
    },
    [resetSimulationState, grid.rows, grid.cols]
  );

  const handleSelectServerMap = useCallback(
    (map: MapView) => {
      resetSimulationState();
      setActiveMapRef({ id: map.id, name: map.name, revision: map.revision });
      setTerrainCells(map.grid.cells);
      const visual = wireGridToVisualGrid(map.grid);
      setGrid(visual);
      setGridSize(inferGridSize(visual.rows, visual.cols));
      setActivePreset({
        id: map.id,
        code: `MAP-R${map.revision}`,
        name: map.name,
        summary: `Saved MongoDB map (${visual.rows}×${visual.cols}), revision ${map.revision}.`,
        theme: 'forge',
        challenge: 'Custom saved arena geometry',
        recommendedEfficiency: priorities.efficiencyWeight,
        recommendedClearance: priorities.minClearanceTarget,
        start: visual.start,
        goal: visual.goal,
        obstacles: [],
      });
    },
    [resetSimulationState, priorities.efficiencyWeight, priorities.minClearanceTarget]
  );

  const handleSelectServerScenario = useCallback(
    (scenario: Scenario) => {
      resetSimulationState();
      setActiveMapRef(null);
      setTerrainCells(scenario.environment.grid?.cells);
      const visual = scenario.environment.grid
        ? wireGridToVisualGrid(scenario.environment.grid)
        : createGridFromPreset(DEFAULT_MAP, 'compact');
      setGrid(visual);
      setGridSize(inferGridSize(visual.rows, visual.cols));
      setActivePreset({
        id: scenario.id,
        code: scenario.id.toUpperCase(),
        name: scenario.name,
        summary: scenario.description,
        theme: scenario.id === 'blocked' ? 'quarantine' : scenario.id === 'terrain' ? 'dunes' : 'forge',
        challenge: scenario.description,
        recommendedEfficiency: 50,
        recommendedClearance: Math.round(scenario.environment.mission.minClearanceM ?? 0),
        start: visual.start,
        goal: visual.goal,
        obstacles: [],
      });
    },
    [resetSimulationState]
  );

  const handleChangeGridSize = useCallback(
    (nextSize: Exclude<GridPresetSize, 'custom'>) => {
      resetSimulationState();
      setActiveMapRef(null);
      setTerrainCells(undefined);
      setGridSize(nextSize);
      setGrid(createGridFromPreset(activePreset, nextSize));
    },
    [resetSimulationState, activePreset]
  );

  const handleChangeGridDimensions = useCallback(
    (rows: number, cols: number) => {
      if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 8 || rows > 32 || cols < 8 || cols > 32) {
        return;
      }
      resetSimulationState();
      setActiveMapRef(null);
      setTerrainCells(undefined);
      setGridSize(inferGridSize(rows, cols));
      setGrid(createGridFromPreset(activePreset, { rows, cols }));
    },
    [resetSimulationState, activePreset]
  );

  const handleResetPreset = useCallback(() => {
    resetSimulationState();
    setActiveMapRef(null);
    setTerrainCells(undefined);
    setGrid(createGridFromPreset(activePreset, { rows: grid.rows, cols: grid.cols }));
  }, [activePreset, resetSimulationState, grid.rows, grid.cols]);

  const handleClearObstacles = useCallback(() => {
    resetSimulationState();
    setActiveMapRef(null);
    setGrid((prev) => ({
      ...prev,
      obstacles: Array.from({ length: prev.rows }, () => Array(prev.cols).fill(false)),
    }));
  }, [resetSimulationState]);

  const handleCellInteract = useCallback(
    (row: number, col: number) => {
      if (stage !== 'setup' || isRunning || tool === 'select') return;
      setActiveMapRef(null); // inline edits diverge from immutable saved revision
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

  // Attach SSE LiveConnection to a server debate session
  const attachLiveDebate = useCallback(
    async (
      sessionId: string,
      gridSnapshot: GridConfig,
      prioritiesSnapshot: MissionPriorities,
      countSnapshot: number,
      agentsSnapshot: Agent[],
      startCommandPending: boolean
    ) => {
      stopLiveDebateStream();
      setLiveRunError(null);
      setIsRunning(true);
      setStage('analysis');
      setHighestStage('analysis');
      setAnalysisProgress(0.2);

      const clrMap = computeClearanceMap(gridSnapshot);
      let baselineProposal = buildBaselineFromGrid(
        gridSnapshot,
        clrMap,
        prioritiesSnapshot.minClearanceTarget
      );
      // Optionally upgrade baseline with real Python preview
      backendApi
        .previewNavigation({
          environment: {
            grid: visualGridToWireGrid(gridSnapshot, terrainCells),
            mission: {
              schemaVersion: 1,
              environmentRevision: 1,
              allowedMovement: 'four',
              minClearanceM: 0.0,
            },
          },
          planner: 'astar',
          objective: 'shortest_path',
        })
        .then((adapter) => {
          baselineProposal = buildBaselineFromGrid(
            gridSnapshot,
            clrMap,
            prioritiesSnapshot.minClearanceTarget,
            adapter
          );
        })
        .catch(() => {});

      let startDispatched = !startCommandPending;

      const conn = new LiveConnection(
        'debates',
        sessionId,
        (projection) => {
          setLiveProjection(projection);
          setLiveRunStatus(projection.snapshot.status);

          if (!startDispatched && projection.snapshot.status === 'CREATED') {
            startDispatched = true;
            void backendApi
              .commandDebate(sessionId, 'start', projection.snapshot.stateVersion)
              .catch((err) => {
                setLiveRunError(err instanceof Error ? err.message : 'Failed to start worker job');
                setIsRunning(false);
              });
          }

          const projected = projectLiveDebateToSimulation({
            projection,
            grid: gridSnapshot,
            priorities: prioritiesSnapshot,
            participantCount: countSnapshot,
            agents: agentsSnapshot,
            baselineProposal,
          });
          setSimulation(projected);
          setAnalysisProgress(Object.keys(projection.candidates).length > 0 ? 1 : 0.45);
          setVisibleDebateCount(projected.debateLog.length);

          if (projected.debateLog.length > 0 && !terminal(projection.snapshot.status)) {
            setStage('debate');
            setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.debate ? 'debate' : prev));
          }

          if (terminal(projection.snapshot.status)) {
            setIsRunning(false);
            setIsAnalysisAnimating(false);
            setIsDebatePlaying(false);
            setAnalysisProgress(1);
            setHighestStage(canOpenMissionResult(projected, 'replay') ? 'replay' : 'verdict');
            setStage('verdict');
            setLiveRunError(projected.serverError ?? null);
            const historyRequestAtTerminal = debateHistoryRequest.current;
            void (async () => {
              const summary: RunSummary = {
                sessionId,
                title: activePreset.name,
                status: projection.snapshot.status,
                createdAt: new Date().toISOString(),
                updatedAt: new Date().toISOString(),
                metadataVersion: 1,
                archiveStatus: 'COMMITTED',
              };
              const hydrated = await hydrateDebateRecord(summary, serverRecords.length + 1).catch(
                () => null
              );
              if (debateLiveRef.current !== conn) return;
              if (hydrated) {
                const historyRequested = debateHistoryRequest.current !== historyRequestAtTerminal;
                setSimulation((current) => historyRequested && current ? {
                  ...hydrated.simulation,
                  debateLog: current.debateLog,
                  debateHistoryStatus: current.debateHistoryStatus,
                } : hydrated.simulation);
                setHighestStage(canOpenMissionResult(hydrated.simulation, 'replay') ? 'replay' : 'verdict');
                if (!historyRequested) setVisibleDebateCount(hydrated.simulation.debateLog.length);
                if (hydrated.simulation.selectedProposal?.path) {
                  setPlaybackProgress(hydrated.simulation.selectedProposal.path.length - 1);
                }
              }
              await refreshWorkspaceData();
            })();
          }
        },
        (statusText, err) => {
          setLiveRunStatus((prev) => prev ?? statusText);
          if (err && (statusText === 'Unavailable' || statusText === 'Retry required')) {
            setLiveRunError(err instanceof Error ? err.message : 'Live stream unavailable');
            setIsRunning(false);
          }
        }
      );

      debateLiveRef.current = conn;
      await conn.start();
    },
    [
      activePreset.name,
      refreshWorkspaceData,
      serverRecords.length,
      stopLiveDebateStream,
      terrainCells,
    ]
  );

  const handleLaunchSimulation = useCallback(async () => {
    setLiveRunError(null);

    if (auth && executionMode === 'live_debate') {
      setIsRunning(true);
      setLiveRunStatus('CREATING');
      try {
        const input = buildDebateInput({
          title: activeMapRef?.name ?? `${activePreset.name} · Mission`,
          grid,
          priorities,
          participantCount,
          capabilities,
          terrainCells,
          savedMapRef: activeMapRef
            ? { mapId: activeMapRef.id, mapRevision: activeMapRef.revision }
            : null,
          customPresets: serverPresets,
          llmPreference,
        });
        const created = await backendApi.createDebate(input);
        await attachLiveDebate(
          created.sessionId,
          cloneGrid(grid),
          { ...priorities },
          participantCount,
          input.agents,
          true
        );
      } catch (err) {
        setIsRunning(false);
        setLiveRunStatus(null);
        setLiveRunError(err instanceof Error ? err.message : 'Failed to create debate session.');
      }
      return;
    }

    if (auth && executionMode === 'server_preview') {
      setIsRunning(true);
      setLiveRunStatus('VALIDATING');
      try {
        const result = await runServerNavigationPreview({
          grid,
          priorities,
          participantCount,
          capabilities,
          terrainCells,
          customPresets: serverPresets,
        });
        setLiveRunStatus(null);
        setSimulation(result);
        startAnalysisStage(result, false);
      } catch (err) {
        setIsRunning(false);
        setLiveRunStatus(null);
        setLiveRunError(
          err instanceof Error ? err.message : 'Backend navigation preview failed.'
        );
      }
      return;
    }

    // Local algorithm demonstration mode (offline)
    const result = runFullSimulation(grid, priorities, participantCount);
    setSimulation(result);
    startAnalysisStage(result, false);
  }, [
    activeMapRef,
    activePreset.name,
    attachLiveDebate,
    auth,
    capabilities,
    executionMode,
    grid,
    participantCount,
    priorities,
    serverPresets,
    startAnalysisStage,
    terrainCells,
    llmPreference,
  ]);

  const handleReplayAnalysis = useCallback(() => {
    if (!simulation || simulation.mode === 'live_debate') return;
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

    if (simulation.mode === 'live_debate') {
      setVisibleDebateCount(simulation.debateLog.length);
      return;
    }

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
    if (!simulation || !canOpenMissionResult(simulation, 'verdict')) return;
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsRunning(false);
    setAnalysisProgress(1);
    setVisibleDebateCount(simulation.debateLog.length);
    setStage('verdict');
    setHighestStage(canOpenMissionResult(simulation, 'replay') ? 'replay' : 'verdict');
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
    if (!simulation || !canOpenMissionResult(simulation, 'replay')) return;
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
    if (simulation.mode === 'live_debate') {
      handleLaunchSmoothReplay();
      return;
    }
    startAnalysisStage(simulation, false);
  }, [simulation, handleLaunchSmoothReplay, startAnalysisStage]);

  const handleSelectStage = useCallback(
    (nextStage: MissionStage) => {
      if (STAGE_ORDER[nextStage] > STAGE_ORDER[highestStage]) return;
      if ((nextStage === 'verdict' || nextStage === 'replay') && !canOpenMissionResult(simulation, nextStage)) return;
      setIsAnalysisAnimating(false);
      setIsDebatePlaying(false);
      setIsPlayingPlayback(false);
      if (simulation?.mode !== 'live_debate' || terminal(liveRunStatus ?? undefined)) {
        setIsRunning(false);
      }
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
    [highestStage, liveRunStatus, settings.reducedMotion, simulation, visibleDebateCount]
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

  // Replay locally recorded entries after a live run reaches a terminal state.
  useEffect(() => {
    if (!isDebatePlaying || stage !== 'debate' || !simulation || !canOpenMissionResult(simulation, 'verdict')) return;
    const end = debatePlaybackEnd ?? simulation.debateLog.length;
    if (visibleDebateCount >= end) {
      setIsDebatePlaying(false);
      if (simulation.mode !== 'live_debate' && visibleDebateCount >= simulation.debateLog.length) {
        setIsRunning(false);
        setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.verdict ? 'verdict' : prev));
      }
      return;
    }

    const id = window.setTimeout(() => {
      setVisibleDebateCount((count) => Math.min(end, count + 1));
    }, Math.round(520 / playbackSpeed));
    return () => window.clearTimeout(id);
  }, [isDebatePlaying, stage, visibleDebateCount, debatePlaybackEnd, playbackSpeed, simulation]);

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

  const handleToggleDebatePlay = useCallback(() => {
    if (!simulation?.debateLog.length || !canOpenMissionResult(simulation, 'verdict')) return;
    setDebatePlaybackEnd(null);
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
      if (simulation.mode !== 'live_debate') setIsRunning(false);
      setVisibleDebateCount((c) => {
        const next = Math.max(1, Math.min(total, c + delta));
        if (next >= total && simulation.mode !== 'live_debate') {
          setHighestStage((prev) => (STAGE_ORDER[prev] < STAGE_ORDER.verdict ? 'verdict' : prev));
        }
        return next;
      });
    },
    [simulation]
  );

  const handleReplayDebateRound = useCallback(
    (roundNumber: number) => {
      if (!simulation || !canOpenMissionResult(simulation, 'verdict')) return;
      const first = simulation.debateLog.findIndex((entry) => entry.roundNumber === roundNumber);
      if (first < 0) return;
      const last = simulation.debateLog.reduce(
        (lastIndex, entry, index) => entry.roundNumber === roundNumber ? index : lastIndex,
        first
      );
      setVisibleDebateCount(first + 1);
      setDebatePlaybackEnd(last + 1);
      setIsDebatePlaying(first < last);
    },
    [simulation]
  );

  const handleSaveMissionReport = useCallback(() => {
    if (!simulation) return;
    if (auth && simulation.serverSessionId) {
      setSavedRunIds((prev) => ({ ...prev, [simulation.runId]: true }));
      void refreshWorkspaceData();
      return;
    }
    if (savedRunIds[simulation.runId]) return;
    const missionNum = nextMissionNumRef.current++;
    const record = createMissionRecordFromSimulation(
      simulation,
      `${activePreset.name} · ${simulation.mode === 'server_preview' ? 'Server Preview' : 'Saved Report'}`,
      activePreset.code,
      missionNum,
      'Saved · Just now'
    );
    if (auth) {
      setServerRecords((prev) => [record, ...prev]);
    } else {
      setSavedUserRecords((prev) => [record, ...prev]);
    }
    setSelectedArchiveId(record.id);
    setSavedRunIds((prev) => ({ ...prev, [simulation.runId]: true }));
  }, [simulation, auth, savedRunIds, activePreset, refreshWorkspaceData]);

  const handleRunAnotherMission = useCallback(() => {
    resetSimulationState();
    setGrid(createGridFromPreset(activePreset, { rows: grid.rows, cols: grid.cols }));
  }, [resetSimulationState, activePreset, grid.rows, grid.cols]);

  const handleModifyScenario = useCallback(() => {
    stopLiveDebateStream();
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setIsRunning(false);
    setLiveRunStatus(null);
    setStage('setup');
    setHighlightedCoord(null);
    setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));
  }, [stopLiveDebateStream]);

  const handleViewCompleteDebate = useCallback(async () => {
    if (!simulation) return;
    setIsAnalysisAnimating(false);
    setIsDebatePlaying(false);
    setIsPlayingPlayback(false);
    setIsRunning(false);
    setDebatePlaybackEnd(null);
    setVisibleDebateCount(simulation.debateLog.length);
    setStage('debate');
    setLayers((prev) => ({ ...prev, exploredNodes: false, frontier: false }));

    const sessionId = simulation.serverSessionId;
    if (simulation.mode !== 'live_debate' || !sessionId || !terminal(simulation.serverStatus)) return;

    const requestId = ++debateHistoryRequest.current;
    setSimulation({ ...simulation, debateHistoryStatus: 'loading' });
    try {
      const history = await loadCompleteDebate(sessionId);
      if (debateHistoryRequest.current !== requestId) return;
      setSimulation((current) => current?.runId === simulation.runId ? {
        ...current,
        debateLog: history.entries,
        debateHistoryStatus: history.traceComplete ? undefined : 'partial',
      } : current);
      setVisibleDebateCount(history.entries.length);
    } catch {
      if (debateHistoryRequest.current !== requestId) return;
      setSimulation((current) => current?.runId === simulation.runId ? {
        ...current,
        debateHistoryStatus: 'unavailable',
      } : current);
    }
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

  const handleLaunchServerMapFromOverview = useCallback(
    (map: MapView) => {
      handleSelectServerMap(map);
      setActiveSection('mission-lab');
    },
    [handleSelectServerMap]
  );

  const handleLaunchServerScenarioFromOverview = useCallback(
    (sc: Scenario) => {
      handleSelectServerScenario(sc);
      setActiveSection('mission-lab');
    },
    [handleSelectServerScenario]
  );

  const handleInspectRecord = useCallback((recordId: string) => {
    setSelectedArchiveId(recordId);
    setActiveSection('archive');
  }, []);

  const handleCloneRecordToLab = useCallback(
    (record: MissionRecord) => {
      stopLiveDebateStream();
      setIsRunning(false);
      setIsAnalysisAnimating(false);
      setIsDebatePlaying(false);
      setIsPlayingPlayback(false);
      const matchingPreset =
        SCENARIO_PRESETS.find((p) => p.code === record.sectorCode) ?? SCENARIO_PRESETS[0];
      setActivePreset({
        ...matchingPreset,
        name: record.scenarioName,
      });
      setGridSize(
        inferGridSize(
          record.simulation.gridSnapshot.rows,
          record.simulation.gridSnapshot.cols
        )
      );
      setGrid(cloneGrid(record.simulation.gridSnapshot));
      setParticipantCount(record.simulation.participantCount ?? 2);
      setPriorities({ ...record.simulation.priorities });
      setSimulation(record.simulation);
      setAnalysisProgress(1);
      setVisibleDebateCount(record.simulation.debateLog.length);
      const canViewVerdict = canOpenMissionResult(record.simulation, 'verdict');
      setHighestStage(canOpenMissionResult(record.simulation, 'replay') ? 'replay' : canViewVerdict ? 'verdict' : 'debate');
      setStage(canViewVerdict ? 'verdict' : 'debate');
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
    [stopLiveDebateStream]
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

  // Backend action callbacks
  const handleSaveServerMap = useCallback(
    async (name: string) => {
      const wire = visualGridToWireGrid(grid, terrainCells);
      const saved =
        activeMapRef !== null
          ? await backendApi.updateMap(activeMapRef.id, name, wire, activeMapRef.revision)
          : await backendApi.createMap(name, wire);
      setActiveMapRef({ id: saved.id, name: saved.name, revision: saved.revision });
      const mapsPage = await backendApi.listMaps(20);
      setServerMaps(mapsPage.items);
    },
    [activeMapRef, grid, terrainCells]
  );

  const handleValidateGrid = useCallback(async () => {
    const res = await backendApi.validateNavigation({
      grid: visualGridToWireGrid(grid, terrainCells),
      mission: {
        schemaVersion: 1,
        environmentRevision: 1,
        allowedMovement: 'four',
        minClearanceM: 0.0,
      },
    });
    return `Valid ${res.environment.rows}×${res.environment.cols} grid · ${res.environment.obstacleCount} obstacles (${(res.environment.obstacleDensity * 100).toFixed(1)}%)`;
  }, [grid, priorities.minClearanceTarget, terrainCells]);

  const handlePauseLiveRun = useCallback(async () => {
    if (!liveProjection) return;
    await backendApi.commandDebate(
      liveProjection.snapshot.sessionId,
      'pause',
      liveProjection.snapshot.stateVersion
    );
  }, [liveProjection]);

  const handleResumeLiveRun = useCallback(async () => {
    if (!liveProjection) return;
    await backendApi.commandDebate(
      liveProjection.snapshot.sessionId,
      'resume',
      liveProjection.snapshot.stateVersion
    );
  }, [liveProjection]);

  const handleCancelLiveRun = useCallback(async () => {
    if (!liveProjection) return;
    await backendApi.commandDebate(
      liveProjection.snapshot.sessionId,
      'cancel',
      liveProjection.snapshot.stateVersion
    );
  }, [liveProjection]);

  const handleSubmitChallenge = useCallback(
    async (reason: string) => {
      if (!liveProjection) return;
      await backendApi.submitChallenge(
        liveProjection.snapshot.sessionId,
        liveProjection.snapshot.stateVersion,
        reason
      );
    },
    [liveProjection]
  );

  const handleRequestRound = useCallback(
    async (reason: string) => {
      if (!liveProjection) return;
      await backendApi.requestExtraRound(
        liveProjection.snapshot.sessionId,
        liveProjection.snapshot.stateVersion,
        reason
      );
    },
    [liveProjection]
  );

  const handleRerunDebate = useCallback(
    async (sid: string) => {
      const created = await backendApi.rerunDebate(sid);
      const agents = buildAgentConfigs(participantCount, capabilities, serverPresets, llmPreference);
      await attachLiveDebate(
        created.sessionId,
        cloneGrid(grid),
        { ...priorities },
        participantCount,
        agents,
        true
      );
    },
    [attachLiveDebate, capabilities, grid, llmPreference, participantCount, priorities, serverPresets]
  );

  const handleReplanDebate = useCallback(
    async (sid: string) => {
      const detail = await backendApi.getDebate(sid);
      const nextRevision = detail.config.environmentSummary.environmentRevision + 1;
      const created = await backendApi.replanDebate(sid, {
        grid: visualGridToWireGrid(grid, terrainCells),
        mission: {
          schemaVersion: 1,
          environmentRevision: nextRevision,
          allowedMovement: 'four',
          minClearanceM: 0.0,
        },
      });
      await attachLiveDebate(
        created.sessionId,
        cloneGrid(grid),
        { ...priorities },
        detail.config.agents.length,
        detail.config.agents,
        true
      );
    },
    [attachLiveDebate, grid, priorities, terrainCells]
  );

  const handleOverrideCandidate = useCallback(
    async (sid: string, candidateId: string, reason: string) => {
      await backendApi.overrideVerdict(sid, candidateId, reason);
      const detail = await backendApi.getDebate(sid);
      const results = await backendApi.getDebateResults(sid);
      const eventsPage = await backendApi.getDebateEvents(sid, 100);
      const summary: RunSummary = {
        sessionId: sid,
        title: detail.summary.title,
        status: detail.summary.status,
        createdAt: detail.summary.createdAt,
        updatedAt: detail.summary.updatedAt,
        metadataVersion: detail.summary.metadataVersion,
        archiveStatus: detail.summary.archiveStatus,
      };
      const hydrated = await hydrateDebateRecord(summary, 1);
      setSimulation(hydrated.simulation);
      if (results.humanChoice && eventsPage) {
        await refreshWorkspaceData();
      }
    },
    [refreshWorkspaceData]
  );

  const handleLaunchBenchmark = useCallback(
    async (scenarioId: string, title: string, seedsCsv: string) => {
      const chosenScenario =
        serverScenarios.find((s) => s.id === scenarioId) ?? serverScenarios[0];
      if (!chosenScenario) throw new Error('No scenario available on server.');
      const parsedSeeds = seedsCsv
        .split(',')
        .map((s) => parseInt(s.trim(), 10))
        .filter((n) => Number.isInteger(n) && n >= 0)
        .slice(0, 3);
      const agents = buildAgentConfigs(participantCount, capabilities, serverPresets, llmPreference);
      const modelProfile = pickModelProfile(capabilities, llmPreference);
      const isLocalOllama = modelProfile.provider === 'ollama';
      const body = {
        title,
        budgetPolicy: 'unrestricted' as const,
        reuseFrozenInitialProposals: true,
        scenarios: [
          {
            scenarioId: chosenScenario.id,
            title: chosenScenario.name,
            environment: chosenScenario.environment,
            agents,
            judge: {
              schemaVersion: 1,
              preset: priorities.efficiencyWeight === 50 ? ('balanced' as const) : ('custom' as const),
              weights: buildJudgeWeights(priorities.efficiencyWeight),
              anchors: {},
              neutralZeroRangeUtility: 0.5,
              scoreTolerance: 2.0,
              tieBreakPolicy: 'clearance_then_distance_then_id' as const,
              criteriaVersion: '1.0.0',
              allowReadOnlyVerification: false,
              maxJudgeCalls: 2,
              modelProfile,
            },
            budgets: {
              maxRounds: Math.max(1, priorities.maxDebateRounds),
              minAgents: capabilities?.minAgents ?? 2,
              maxAgents: capabilities?.maxAgents ?? 8,
              maxTotalModelCalls: 60,
              maxTotalToolCalls: 120,
              maxAgentModelCalls: 15,
              maxAgentToolCalls: 30,
              maxDurationS: isLocalOllama ? 360.0 : 180.0,
              maxConcurrentAgents: isLocalOllama ? 1 : 4,
              maxJudgeCalls: 2,
              maxRefinementAttempts: 6,
              maxAgentRefinements: 2,
              maxProviderRetries: 2,
              perCallTimeoutS: isLocalOllama ? 90.0 : 30.0,
              minImprovementScoreDelta: 0.5,
              requireRebuttalRound: true,
              allowSingleAgentMode: false,
            },
            seeds: parsedSeeds.length > 0 ? parsedSeeds : [42],
          },
        ],
      };

      const receipt = await backendApi.createBenchmark(body);
      const listPage = await backendApi.listBenchmarks(12);
      setBenchmarkRuns(listPage.items);
      const detail = await backendApi.getBenchmark(receipt.sessionId);
      setActiveBenchmark(detail);

      benchmarkLiveRef.current?.stop();
      const conn = new LiveConnection(
        'benchmarks',
        receipt.sessionId,
        (proj) => {
          setBenchmarkLiveStatus(proj.snapshot.status);
          if (terminal(proj.snapshot.status)) {
            void backendApi.getBenchmark(receipt.sessionId).then(setActiveBenchmark);
            void backendApi
              .getBenchmarkTrials(receipt.sessionId, 50)
              .then((page) => setActiveBenchmarkTrials(page.items))
              .catch(() => {});
            void refreshWorkspaceData();
          }
        },
        (statusText) => setBenchmarkLiveStatus(statusText)
      );
      benchmarkLiveRef.current = conn;
      void conn.start();
    },
    [capabilities, participantCount, priorities, refreshWorkspaceData, serverPresets, serverScenarios]
  );

  const handleSelectBenchmark = useCallback(async (sid: string) => {
    const detail = await backendApi.getBenchmark(sid);
    setActiveBenchmark(detail);
    setBenchmarkLiveStatus(detail.summary.status);
    if (detail.summary.archiveStatus === 'COMMITTED') {
      const trials = await backendApi.getBenchmarkTrials(sid, 50).catch(() => null);
      setActiveBenchmarkTrials(trials?.items ?? []);
    } else {
      setActiveBenchmarkTrials([]);
      benchmarkLiveRef.current?.stop();
      const conn = new LiveConnection(
        'benchmarks',
        sid,
        (proj) => {
          setBenchmarkLiveStatus(proj.snapshot.status);
          if (terminal(proj.snapshot.status)) {
            void backendApi.getBenchmark(sid).then(setActiveBenchmark);
            void backendApi
              .getBenchmarkTrials(sid, 50)
              .then((t) => setActiveBenchmarkTrials(t.items))
              .catch(() => {});
          }
        },
        (s) => setBenchmarkLiveStatus(s)
      );
      benchmarkLiveRef.current = conn;
      void conn.start();
    }
  }, []);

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

  // Show loading shell briefly during initial /auth/me check
  if (authChecking) {
    return (
      <div className="game-shell h-screen w-screen bg-[#090909] text-[#C8B99F] flex items-center justify-center font-mono text-[12px]">
        Connecting to RoboDebate Observatory…
      </div>
    );
  }

  // Show Clockwork Obsidian & Brass Sign-In screen when unauthenticated and offline demo not selected
  if (!auth && !offlineDemoChosen) {
    return (
      <ClockworkAuthScreen
        initialError={authError}
        onAuthenticated={(nextAuth) => {
          setCsrf(nextAuth.csrfToken);
          setAuth(nextAuth);
          setAuthError(undefined);
          setOfflineDemoChosen(false);
          void refreshWorkspaceData();
        }}
        onContinueLocalDemo={() => setOfflineDemoChosen(true)}
      />
    );
  }

  const modeBadge: { label: string; tone: 'live' | 'preview' | 'local' } = auth
    ? hasReadyProvider(capabilities)
      ? { label: 'AI DEBATE LIVE', tone: 'live' }
      : { label: 'SERVER PREVIEW', tone: 'preview' }
    : { label: 'LOCAL DEMO', tone: 'local' };

  return (
    <MotionConfig reducedMotion={settings.reducedMotion ? 'always' : 'user'}>
      <div
        data-reduced-motion={settings.reducedMotion}
        className="game-shell h-screen w-screen overflow-hidden bg-[#090909] text-[#F5EBD8] flex flex-col select-none"
      >
        <TopBar
          activeSection={activeSection}
          onSelectSection={setActiveSection}
          missionStage={stage}
          isSimRunning={isRunning}
          onCreateNewMission={handleCreateNewMission}
          onLaunchSimulation={() => void handleLaunchSimulation()}
          modeBadge={modeBadge}
          accountLabel={auth ? auth.user.displayName : null}
          onAccountClick={() => {
            if (auth) {
              setActiveSection('settings');
            } else {
              setOfflineDemoChosen(false);
            }
          }}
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
            authenticated={Boolean(auth)}
            capabilities={capabilities}
            serverMaps={serverMaps}
            serverScenarios={serverScenarios}
            onLaunchServerMap={handleLaunchServerMapFromOverview}
            onLaunchServerScenario={handleLaunchServerScenarioFromOverview}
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
            onLaunchSimulation={() => void handleLaunchSimulation()}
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
            authenticated={Boolean(auth)}
            capabilities={capabilities}
            executionMode={executionMode}
            onChangeExecutionMode={setExecutionMode}
            serverMaps={serverMaps}
            activeMapRef={activeMapRef}
            onSelectServerMap={handleSelectServerMap}
            onSaveServerMap={handleSaveServerMap}
            onValidateGrid={handleValidateGrid}
            liveRunStatus={liveRunStatus}
            liveRunError={liveRunError}
            onPauseLiveRun={handlePauseLiveRun}
            onResumeLiveRun={handleResumeLiveRun}
            onCancelLiveRun={handleCancelLiveRun}
            onSubmitChallenge={handleSubmitChallenge}
            onRequestRound={handleRequestRound}
            onExportDebate={(sid, format) => backendApi.exportDebate(sid, format)}
            onRerunDebate={handleRerunDebate}
            onReplanDebate={handleReplanDebate}
            onOverrideCandidate={handleOverrideCandidate}
          />
        )}

        {activeSection === 'archive' && (
          <DebateArchive
            records={missionRecords}
            selectedRecordId={selectedArchiveId}
            onSelectRecord={setSelectedArchiveId}
            onCloneToLab={handleCloneRecordToLab}
            settings={settings}
            authenticated={Boolean(auth)}
            hasMoreRecords={Boolean(auth && hasMoreDebates && debatesCursor)}
            onLoadMoreRecords={async () => {
              if (!debatesCursor) return;
              const page = await backendApi.listDebates(12, debatesCursor);
              const more = await Promise.all(
                page.items.map((item, idx) =>
                  hydrateDebateRecord(item, serverRecords.length + idx + 1).catch(() => null)
                )
              );
              setServerRecords((prev) => [
                ...prev,
                ...more.filter((r): r is MissionRecord => r !== null),
              ]);
              setDebatesCursor(page.nextCursor ?? null);
              setHasMoreDebates(page.hasMore);
            }}
            onRenameRecord={async (sid, title, version) => {
              await backendApi.renameDebate(sid, title, version);
              await refreshWorkspaceData();
            }}
            onDeleteRecord={async (sid) => {
              await backendApi.deleteDebate(sid);
              await refreshWorkspaceData();
            }}
            onExportRecord={(sid, format) => backendApi.exportDebate(sid, format)}
          />
        )}

        {activeSection === 'benchmarks' && (
          <BenchmarksView
            records={missionRecords}
            stats={aggregateStats}
            onInspectRecord={handleInspectRecord}
            authenticated={Boolean(auth)}
            capabilities={capabilities}
            scenarios={serverScenarios}
            benchmarkRuns={benchmarkRuns}
            activeBenchmark={activeBenchmark}
            activeBenchmarkTrials={activeBenchmarkTrials}
            benchmarkLiveStatus={benchmarkLiveStatus}
            onLaunchBenchmark={handleLaunchBenchmark}
            onSelectBenchmark={handleSelectBenchmark}
            onCancelBenchmark={async (sid, ver) => {
              await backendApi.cancelBenchmark(sid, ver);
              await handleSelectBenchmark(sid);
            }}
            onExportBenchmark={(sid, format) => backendApi.exportBenchmark(sid, format)}
          />
        )}

        {activeSection === 'registry' && (
          <AgentRegistry
            records={missionRecords}
            onLaunchMissionLab={handleCreateNewMission}
            authenticated={Boolean(auth)}
            presets={serverPresets}
            capabilities={capabilities}
            llmPreference={llmPreference}
            onCreatePreset={async (name, agent) => {
              await backendApi.createPreset(name, agent);
              const page = await backendApi.listPresets(20);
              setServerPresets(page.items);
            }}
            onDeletePreset={async (id) => {
              await backendApi.deletePreset(id);
              const page = await backendApi.listPresets(20);
              setServerPresets(page.items);
            }}
          />
        )}

        {activeSection === 'settings' && (
          <SettingsView
            settings={settings}
            capabilities={capabilities}
            onChangeSettings={handleSettingsChange}
            onResetSettings={handleResetSettings}
            onApplyToActiveMission={handleApplySettingsToActiveMission}
            appliedToast={appliedToast}
            auth={auth}
            usage={usage}
            authSessions={authSessions}
            onUpdateProfile={async (displayName) => {
              const user = await backendApi.updateProfile({ displayName });
              setAuth((prev) => (prev ? { ...prev, user } : prev));
            }}
            onChangePassword={async (currentPassword, newPassword) => {
              const nextAuth = await backendApi.changePassword({
                currentPassword,
                newPassword,
              });
              setCsrf(nextAuth.csrfToken);
              setAuth(nextAuth);
            }}
            onRevokeSession={async (id) => {
              await backendApi.revokeAuthSession(id);
              const sess = await backendApi.listAuthSessions();
              setAuthSessions(sess);
            }}
            onSignOut={async () => {
              await backendApi.logout();
              stopLiveDebateStream();
              benchmarkLiveRef.current?.stop();
              setCsrf(undefined);
              setAuth(null);
            }}
            onSignOutAll={async () => {
              await backendApi.logoutAll();
              stopLiveDebateStream();
              benchmarkLiveRef.current?.stop();
              setCsrf(undefined);
              setAuth(null);
            }}
            onOpenSignIn={() => setOfflineDemoChosen(false)}
          />
        )}
      </div>
    </MotionConfig>
  );
}
