import type { Grid, Agent, Schema, WireEvent } from './types';
import type { Projection } from './live';
import {
  computeClearanceMap,
  coordsEqual,
  formatCoord,
  runBaselinePlanner,
  verifyPath,
} from '../engine/pathfinding';
import type {
  AgentId,
  AgentProposal,
  BaselineComparison,
  Coord,
  DebateEntry,
  GridConfig,
  JudgeVerdict,
  LlmFallbackPreference,
  LlmProviderPreference,
  MissionPriorities,
  MissionRecord,
  ScoreBreakdown,
  SimulationResult,
} from '../types/simulation';

export interface ModelSelectionPreference {
  provider?: LlmProviderPreference;
  modelId?: string;
  fallbackProvider?: LlmFallbackPreference;
}

const PROVIDER_DEFAULT_MODELS: Record<'ollama' | 'groq' | 'gemini', string> = {
  ollama: 'gemma4:12b-mlx',
  groq: 'openai/gpt-oss-120b',
  gemini: 'gemini-2.5-flash',
};

export type Capabilities = Schema<'Capabilities'>;
export type DebateDetail = Schema<'DebateDetail'>;
export type DebateResults = Schema<'DebateResults'>;
export type DebateResult = Schema<'DebateResult'>;
export type PathResultAdapter = Schema<'PathResultAdapter'>;
export type RunSummary = Schema<'RunSummary'>;
export type Scenario = Schema<'Scenario'>;
export type PresetView = Schema<'PresetView'>;
export type MapView = Schema<'MapView'>;
export type AuthResponse = Schema<'AuthResponse'>;
export type UsageSummary = Schema<'OwnedUsage'>;
export type SessionSummary = Schema<'SessionSummary'>;
export type BenchmarkDetail = Schema<'BenchmarkDetail'>;
export type BenchmarkRunRecord = Schema<'BenchmarkRunRecord'>;

const EMPTY_VERIFICATION = {
  valid: false,
  startMatches: false,
  goalMatches: false,
  withinBounds: false,
  adjacentStepsOnly: false,
  collisionFree: false,
  meetsClearanceTarget: false,
  failureReasons: ['Awaiting verified path from backend engine.'],
};

const SPECIALIST_ROSTER: Array<{
  agentId: string;
  name: string;
  color: string;
  objective: Agent['objective'];
  defaultPlanner: NonNullable<Agent['defaultPlanner']>;
  allowedPlanners: NonNullable<Agent['allowedPlanners']>;
  roleDescription: string;
}> = [
  {
    agentId: 'agent_efficiency',
    name: 'Efficiency Agent',
    color: '#F7B955',
    objective: 'shortest_path',
    defaultPlanner: 'astar',
    allowedPlanners: ['astar', 'dijkstra', 'weighted_astar'],
    roleDescription: 'Minimizes geometric step distance using admissible heuristic search.',
  },
  {
    agentId: 'agent_safety',
    name: 'Safety Agent',
    color: '#9BC5AC',
    objective: 'safety',
    defaultPlanner: 'risk_astar',
    allowedPlanners: ['risk_astar', 'multiobj_astar', 'dijkstra'],
    roleDescription: 'Maximizes obstacle clearance margin and avoids tight corridors.',
  },
  {
    agentId: 'agent_balance',
    name: 'Balance Agent',
    color: '#C7A5FF',
    objective: 'balanced',
    defaultPlanner: 'multiobj_astar',
    allowedPlanners: ['multiobj_astar', 'dijkstra', 'astar'],
    roleDescription: 'Balances step distance, turns, energy, and obstacle clearance.',
  },
  {
    agentId: 'agent_survey',
    name: 'Survey Agent',
    color: '#FF9BC4',
    objective: 'least_turns',
    defaultPlanner: 'dijkstra',
    allowedPlanners: ['dijkstra', 'astar', 'multiobj_astar'],
    roleDescription: 'Minimizes heading changes and sharp trajectory inflections.',
  },
  {
    agentId: 'agent_buffer',
    name: 'Buffer Agent',
    color: '#B4E584',
    objective: 'safety',
    defaultPlanner: 'multiobj_astar',
    allowedPlanners: ['multiobj_astar', 'risk_astar', 'dijkstra'],
    roleDescription: 'Guards safety margin buffers near structural walls.',
  },
  {
    agentId: 'agent_tempo',
    name: 'Tempo Agent',
    color: '#8DCBFF',
    objective: 'fastest_travel',
    defaultPlanner: 'astar',
    allowedPlanners: ['astar', 'weighted_astar', 'dijkstra'],
    roleDescription: 'Minimizes modeled transit duration and turn delays.',
  },
  {
    agentId: 'agent_reserve',
    name: 'Reserve Agent',
    color: '#FFB38A',
    objective: 'energy_efficiency',
    defaultPlanner: 'dijkstra',
    allowedPlanners: ['dijkstra', 'multiobj_astar', 'astar'],
    roleDescription: 'Minimizes propulsion and turn energy expenditure.',
  },
  {
    agentId: 'agent_scout',
    name: 'Scout Agent',
    color: '#8CE6DF',
    objective: 'computational_efficiency',
    defaultPlanner: 'weighted_astar',
    allowedPlanners: ['weighted_astar', 'astar', 'bfs'],
    roleDescription: 'Explores rapid bounded search corridors.',
  },
];

export function hasReadyProvider(capabilities?: Capabilities | null): boolean {
  return Boolean(capabilities?.models?.some((m) => m.configured));
}

export function pickModelProfile(
  capabilities?: Capabilities | null,
  preference?: ModelSelectionPreference
): NonNullable<Agent['modelProfile']> & {
  provider: 'ollama' | 'groq' | 'gemini';
  modelId: string;
} {
  const models = capabilities?.models ?? [];
  const preferredProv = preference?.provider ?? 'auto';
  const preferredModelId = preference?.modelId?.trim();
  const fallbackPref = preference?.fallbackProvider ?? 'none';

  const pickForProvider = (target: 'ollama' | 'groq' | 'gemini') => {
    const providerEntries = models.filter((m) => m.provider === target);
    const exactMatch = preferredModelId
      ? providerEntries.find((m) => m.modelId === preferredModelId)
      : undefined;
    const readyMatch = providerEntries.find((m) => m.configured);
    const anyMatch = providerEntries[0];
    return {
      provider: target,
      modelId:
        (preferredProv === target && preferredModelId ? preferredModelId : undefined) ??
        exactMatch?.modelId ??
        readyMatch?.modelId ??
        anyMatch?.modelId ??
        PROVIDER_DEFAULT_MODELS[target],
    };
  };

  let primary: { provider: 'ollama' | 'groq' | 'gemini'; modelId: string };
  if (preferredProv !== 'auto') {
    primary = pickForProvider(preferredProv);
  } else {
    const configuredPrimary = models.find((m) => m.configured) ?? models[0];
    const prov = (configuredPrimary?.provider ?? 'ollama') as 'ollama' | 'groq' | 'gemini';
    primary = {
      provider: prov,
      modelId:
        (prov === 'ollama' && preferredModelId ? preferredModelId : undefined) ??
        configuredPrimary?.modelId ??
        PROVIDER_DEFAULT_MODELS[prov] ??
        'gemma4:12b-mlx',
    };
  }

  let fallbackEntry: { provider: 'ollama' | 'groq' | 'gemini'; modelId: string } | undefined;
  if (fallbackPref === 'auto') {
    const alt = models.find((m) => m.configured && m.provider !== primary.provider);
    if (alt && (alt.provider === 'ollama' || alt.provider === 'groq' || alt.provider === 'gemini')) {
      fallbackEntry = { provider: alt.provider, modelId: alt.modelId };
    }
  } else if (fallbackPref !== 'none' && fallbackPref !== primary.provider) {
    fallbackEntry = pickForProvider(fallbackPref);
  }

  return {
    provider: primary.provider,
    modelId: primary.modelId,
    ...(fallbackEntry
      ? {
          fallbackProvider: fallbackEntry.provider,
          fallbackModelId: fallbackEntry.modelId,
        }
      : {}),
    temperature: 0.1,
    maxOutputTokens: 2048,
    timeoutS: primary.provider === 'ollama' ? 90.0 : 30.0,
  };
}

export function wireGridToVisualGrid(grid: Grid): GridConfig {
  const obstacles = Array.from({ length: grid.rows }, () => Array(grid.cols).fill(false));
  for (const cell of grid.cells ?? []) {
    if (
      cell.blocked &&
      cell.point.row >= 0 &&
      cell.point.row < grid.rows &&
      cell.point.col >= 0 &&
      cell.point.col < grid.cols
    ) {
      obstacles[cell.point.row][cell.point.col] = true;
    }
  }
  return {
    rows: grid.rows,
    cols: grid.cols,
    start: { ...grid.start },
    goal: { ...grid.goal },
    obstacles,
  };
}

export function visualGridToWireGrid(
  grid: GridConfig,
  terrainCells?: Grid['cells']
): Grid {
  const preservedTerrain = new Map<string, NonNullable<Grid['cells']>[number]>();
  for (const cell of terrainCells ?? []) {
    if (!cell.blocked) {
      const { row, col } = cell.point;
      if (row >= 0 && row < grid.rows && col >= 0 && col < grid.cols) {
        preservedTerrain.set(`${row},${col}`, cell);
      }
    }
  }

  const clearanceMap = computeClearanceMap(grid);
  const cells: NonNullable<Grid['cells']> = [];
  for (let row = 0; row < grid.rows; row++) {
    for (let col = 0; col < grid.cols; col++) {
      if (grid.obstacles[row]?.[col]) {
        cells.push({
          point: { row, col },
          blocked: true,
          terrainCost: 1.0,
          energyCost: 1.0,
          riskScore: 0.0,
        });
      } else {
        const extra = preservedTerrain.get(`${row},${col}`);
        const clr = clearanceMap[row]?.[col] ?? 4;
        const proximityRisk = clr <= 1 ? 4.0 : clr === 2 ? 1.0 : 0.0;
        if (extra) {
          cells.push({
            ...extra,
            riskScore:
              typeof extra.riskScore === 'number' && extra.riskScore > 0
                ? extra.riskScore
                : proximityRisk,
          });
        } else if (proximityRisk > 0) {
          cells.push({
            point: { row, col },
            blocked: false,
            terrainCost: 1.0,
            energyCost: 1.0,
            riskScore: proximityRisk,
          });
        }
      }
    }
  }

  return {
    rows: grid.rows,
    cols: grid.cols,
    cellSizeM: 1.0,
    movementMode: 'four',
    start: { ...grid.start },
    goal: { ...grid.goal },
    cells,
  };
}

export function buildAgentConfigs(
  participantCount: number,
  capabilities?: Capabilities | null,
  customPresets?: PresetView[],
  llmPreference?: ModelSelectionPreference
): Agent[] {
  const minCount = capabilities?.minAgents ?? 2;
  const maxCount = capabilities?.maxAgents ?? 8;
  const count = Math.max(minCount, Math.min(maxCount, participantCount));
  const supportedPlanners = new Set(capabilities?.planners ?? ['astar', 'dijkstra', 'risk_astar', 'multiobj_astar', 'weighted_astar', 'bfs']);
  const modelProfile = pickModelProfile(capabilities, llmPreference);

  const selected: Agent[] = [];
  const usedIds = new Set<string>();

  for (let i = 0; i < count; i++) {
    const presetCandidate = i >= 2 ? customPresets?.[i - 2]?.agent : undefined;
    if (presetCandidate && !usedIds.has(presetCandidate.agentId)) {
      usedIds.add(presetCandidate.agentId);
      const allowed = (presetCandidate.allowedPlanners ?? ['astar']).filter((p) =>
        supportedPlanners.has(p)
      );
      selected.push({
        ...presetCandidate,
        allowedPlanners: allowed.length > 0 ? allowed : ['astar'],
        defaultPlanner: supportedPlanners.has(presetCandidate.defaultPlanner ?? 'astar')
          ? presetCandidate.defaultPlanner
          : (allowed[0] ?? 'astar'),
        modelProfile,
      });
      continue;
    }

    const spec = SPECIALIST_ROSTER[i] ?? {
      ...SPECIALIST_ROSTER[i % SPECIALIST_ROSTER.length],
      agentId: `agent_unit_${i + 1}`,
      name: `Planner Unit ${String(i + 1).padStart(2, '0')}`,
    };
    const allowed = spec.allowedPlanners.filter((p) => supportedPlanners.has(p));
    usedIds.add(spec.agentId);
    selected.push({
      schemaVersion: 1,
      agentId: spec.agentId,
      name: spec.name,
      color: spec.color,
      objective: spec.objective,
      objectiveParams: {},
      allowedPlanners: allowed.length > 0 ? allowed : ['astar'],
      defaultPlanner: supportedPlanners.has(spec.defaultPlanner)
        ? spec.defaultPlanner
        : (allowed[0] ?? 'astar'),
      plannerParams: {},
      roleDescription: spec.roleDescription,
      modelProfile,
    });
  }

  return selected;
}

export function buildJudgeWeights(efficiencyWeight: number): Schema<'JudgeWeights'> {
  const eff = Math.max(0.1, Math.min(0.9, efficiencyWeight / 100));
  const saf = 1 - eff;
  const r4 = (v: number) => Number(v.toFixed(4));
  const distanceM = r4(0.5 * eff);
  const travelTimeS = r4(0.25 * eff);
  const turns = r4(0.15 * eff);
  const computeMs = r4(0.1 * eff);
  const energy = r4(0.25 * saf);
  const minClearanceM = Number(
    Math.max(0.01, 1 - (distanceM + travelTimeS + turns + computeMs + energy)).toFixed(4)
  );
  return {
    distanceM,
    travelTimeS,
    turns,
    energy,
    minClearanceM,
    computeMs,
  };
}

export function buildDebateInput(params: {
  title: string;
  grid: GridConfig;
  priorities: MissionPriorities;
  participantCount: number;
  capabilities?: Capabilities | null;
  terrainCells?: Grid['cells'];
  savedMapRef?: { mapId: string; mapRevision: number } | null;
  customPresets?: PresetView[];
  llmPreference?: ModelSelectionPreference;
}): Schema<'DebateInput'> {
  const {
    title,
    grid,
    priorities,
    participantCount,
    capabilities,
    terrainCells,
    savedMapRef,
    customPresets,
    llmPreference,
  } = params;
  const envRevision = savedMapRef ? savedMapRef.mapRevision : 1;
  const modelProfile = pickModelProfile(capabilities, llmPreference);
  const maxRounds = Math.max(1, Math.min(capabilities?.maxRounds ?? 5, priorities.maxDebateRounds));
  const configuredProviders = (capabilities?.models ?? []).filter((m) => m.configured).length;
  const agents = buildAgentConfigs(
    participantCount,
    capabilities,
    customPresets,
    llmPreference
  ).map((agent) =>
    agent.objective === 'safety'
      ? {
          ...agent,
          plannerParams: {
            ...agent.plannerParams,
            risk_weight: 2.0 + priorities.minClearanceTarget * 2.0,
          },
        }
      : agent
  );

  return {
    title: title.trim() || 'Tactical Navigation Debate',
    environment: {
      ...(savedMapRef
        ? { mapId: savedMapRef.mapId, mapRevision: savedMapRef.mapRevision }
        : { grid: visualGridToWireGrid(grid, terrainCells) }),
      mission: {
        schemaVersion: 1,
        environmentRevision: envRevision,
        missionProfile: 'standard',
        allowedMovement: 'four',
        robotRadiusM: 0,
        robotSpeedMps: 1.0,
        turnDelayS: 0,
        // Keep physical hard floor at 0m; minClearanceTarget drives soft RiskAwareA* weighting and Judge scoring
        // so corridors with 1-cell pinches remain valid eligible routes instead of failing verification.
        minClearanceM: 0.0,
        requireCheckpoints: false,
        maxSearchExpansions: 50000,
        notes:
          priorities.minClearanceTarget > 0
            ? `Preferred target clearance: ${priorities.minClearanceTarget} cells.`
            : '',
      },
    },
    agents,
    judge: {
      schemaVersion: 1,
      preset: priorities.efficiencyWeight === 50 ? 'balanced' : 'custom',
      weights: buildJudgeWeights(priorities.efficiencyWeight),
      anchors: {},
      neutralZeroRangeUtility: 0.5,
      scoreTolerance: 2.0,
      tieBreakPolicy: 'clearance_then_distance_then_id',
      criteriaVersion: '1.0.0',
      allowReadOnlyVerification: false,
      maxJudgeCalls: 2,
      modelProfile,
    },
    budgets: {
      maxRounds,
      minAgents: capabilities?.minAgents ?? 2,
      maxAgents: capabilities?.maxAgents ?? 8,
      maxTotalModelCalls: 60,
      maxTotalToolCalls: 120,
      maxAgentModelCalls: 15,
      maxAgentToolCalls: 30,
      maxDurationS: modelProfile.provider === 'ollama' ? 360.0 : 180.0,
      maxConcurrentAgents:
        modelProfile.provider === 'ollama' ? 1 : configuredProviders > 1 ? 2 : 1,
      maxJudgeCalls: 2,
      maxRefinementAttempts: 6,
      maxAgentRefinements: 2,
      maxProviderRetries: 2,
      perCallTimeoutS: modelProfile.provider === 'ollama' ? 90.0 : 30.0,
      minImprovementScoreDelta: 0.5,
      requireRebuttalRound: true,
      allowSingleAgentMode: false,
    },
  };
}

export function roleForAgentId(
  agentId: string | undefined | null,
  objective?: string | null
): 'efficiency' | 'safety' {
  const id = (agentId ?? '').toLowerCase();
  if (id.includes('safety') || id.includes('buffer') || objective === 'safety') {
    return 'safety';
  }
  return 'efficiency';
}

export function pendingProposal(
  id: string,
  agent: 'efficiency' | 'safety' | 'baseline',
  label: string,
  algorithm = 'astar'
): AgentProposal {
  return {
    id,
    agent,
    label,
    algorithm,
    isRevision: false,
    path: null,
    expandedOrder: [],
    frontierNodes: [],
    metrics: null,
    verification: { ...EMPTY_VERIFICATION },
    chokepoints: [],
  };
}

export function adapterToProposal(params: {
  candidateId: string;
  agent: 'efficiency' | 'safety' | 'baseline';
  label: string;
  algorithm: string;
  isRevision: boolean;
  path: Coord[] | null | undefined;
  grid: GridConfig;
  clearanceMap: number[][];
  minClearanceTarget: number;
  nodesExpanded?: number;
  computeMs?: number;
  serverValid?: boolean | null;
  violations?: Schema<'ViolationRecord'>[];
  distanceM?: number | null;
  minClearanceM?: number | null;
  turns?: number | null;
}): AgentProposal {
  const {
    candidateId,
    agent,
    label,
    algorithm,
    isRevision,
    path,
    grid,
    clearanceMap,
    minClearanceTarget,
    nodesExpanded = 0,
    computeMs = 0,
    serverValid,
    violations,
    distanceM,
    minClearanceM,
    turns,
  } = params;

  const cleanPath = path && path.length > 0 ? path.map((p) => ({ row: p.row, col: p.col })) : null;
  const derived = verifyPath(
    grid,
    cleanPath,
    clearanceMap,
    minClearanceTarget,
    nodesExpanded,
    computeMs
  );

  const serverRejected = serverValid === false;
  const failureReasons = [
    ...(violations ?? []).map((v) => v.message),
    ...derived.verification.failureReasons,
  ];
  const uniqueReasons = Array.from(new Set(failureReasons));

  const valid = cleanPath !== null && (serverValid ?? derived.verification.valid);
  const metrics =
    valid && derived.metrics
      ? {
          ...derived.metrics,
          distance: typeof distanceM === 'number' ? Math.round(distanceM) : derived.metrics.distance,
          minClearance:
            typeof minClearanceM === 'number'
              ? Number(minClearanceM.toFixed(2))
              : derived.metrics.minClearance,
          turnsCount: typeof turns === 'number' ? turns : derived.metrics.turnsCount,
          nodesExpanded: nodesExpanded || derived.metrics.nodesExpanded,
          computeMs: computeMs || derived.metrics.computeMs,
        }
      : derived.metrics;

  return {
    id: candidateId,
    agent,
    label,
    algorithm,
    isRevision,
    path: cleanPath,
    expandedOrder: cleanPath ?? [],
    frontierNodes: [],
    metrics,
    verification: {
      ...derived.verification,
      valid,
      meetsClearanceTarget: serverRejected
        ? false
        : typeof minClearanceM === 'number'
        ? minClearanceM >= minClearanceTarget
        : derived.verification.meetsClearanceTarget,
      failureReasons: uniqueReasons,
    },
    chokepoints: derived.chokepoints,
  };
}

export function buildBaselineFromGrid(
  grid: GridConfig,
  clearanceMap: number[][],
  minClearanceTarget: number,
  previewAdapter?: PathResultAdapter | null
): AgentProposal {
  if (previewAdapter) {
    const m = previewAdapter.verification?.metrics;
    return adapterToProposal({
      candidateId: previewAdapter.candidateId,
      agent: 'baseline',
      label: 'Baseline Bot (Single-Agent A*)',
      algorithm: previewAdapter.algorithm,
      isRevision: false,
      path: previewAdapter.path,
      grid,
      clearanceMap,
      minClearanceTarget,
      nodesExpanded: m?.nodesExpanded ?? 0,
      computeMs: m?.computeMs ?? 0,
      serverValid: previewAdapter.verification?.valid ?? previewAdapter.status === 'found',
      violations: previewAdapter.verification?.violations,
      distanceM: m?.distanceM,
      minClearanceM: m?.minClearanceM,
      turns: m?.turns,
    });
  }

  const local = runBaselinePlanner(grid, clearanceMap);
  const { verification, metrics, chokepoints } = verifyPath(
    grid,
    local.path,
    clearanceMap,
    minClearanceTarget,
    local.nodesExpanded,
    local.computeMs
  );
  return {
    id: 'baseline-astar',
    agent: 'baseline',
    label: 'Baseline Bot (Single-Agent A*)',
    algorithm: 'Single-Agent A*',
    isRevision: false,
    path: local.path,
    expandedOrder: local.expandedOrder,
    frontierNodes: local.frontierNodes,
    metrics,
    verification,
    chokepoints,
  };
}

function buildComparison(
  selectedProposal: AgentProposal | null,
  baselineProposal: AgentProposal,
  scores: ScoreBreakdown[],
  liveVerdict?: JudgeVerdict
): BaselineComparison {
  if (!selectedProposal?.verification.valid || !selectedProposal.metrics) {
    const unavailable = liveVerdict && (
      liveVerdict.selectedProposalId ||
      !['no_feasible_candidate', 'proven_infeasible', 'invalid_candidates'].includes(liveVerdict.serverOutcome ?? '')
    );
    return {
      outcome: unavailable ? 'unavailable' : 'infeasible',
      summaryHeadline: unavailable ? 'No Selected Route to Compare' : 'No Eligible Verified Route',
      summaryDetail: unavailable ? '' : 'No candidate qualified for selection under the mission constraints.',
      distanceDelta: null,
      weightedCostDelta: null,
      minClearanceDelta: null,
      meanClearanceDelta: null,
      tightCellsDelta: null,
      compositeScoreDelta: null,
      multiAgentComposite: null,
      baselineComposite: null,
    };
  }

  const sel = selectedProposal.metrics;
  const base = baselineProposal.metrics;
  const selScore =
    scores.find((s) => s.proposalId === selectedProposal.id)?.compositeScore ?? 80;

  if (!base) {
    return {
      outcome: 'debate_improved',
      summaryHeadline: 'Multi-Agent Route Verified',
      summaryDetail: `${selectedProposal.label} cleared verification (${sel.distance} steps, ${sel.minClearance}c min clearance).`,
      distanceDelta: null,
      weightedCostDelta: null,
      minClearanceDelta: null,
      meanClearanceDelta: null,
      tightCellsDelta: null,
      compositeScoreDelta: null,
      multiAgentComposite: Number(selScore.toFixed(1)),
      baselineComposite: null,
    };
  }

  const pathsMatch =
    selectedProposal.path !== null &&
    baselineProposal.path !== null &&
    selectedProposal.path.length === baselineProposal.path.length &&
    selectedProposal.path.every((pt, idx) => coordsEqual(pt, baselineProposal.path![idx]));

  const distanceDelta = Number((sel.distance - base.distance).toFixed(1));
  const weightedCostDelta = Number((sel.weightedCost - base.weightedCost).toFixed(1));
  const minClearanceDelta = Number((sel.minClearance - base.minClearance).toFixed(2));
  const meanClearanceDelta = Number((sel.meanClearance - base.meanClearance).toFixed(2));
  const tightCellsDelta = sel.tightCellsCount - base.tightCellsCount;

  const outcome: BaselineComparison['outcome'] = pathsMatch
    ? 'baseline_parity'
    : weightedCostDelta < -0.5 || minClearanceDelta > 0
    ? 'debate_improved'
    : 'baseline_faster_tradeoff';

  const summaryHeadline =
    outcome === 'baseline_parity'
      ? 'Baseline Parity — Converged on Single-Agent Route'
      : outcome === 'debate_improved'
      ? 'Multi-Agent Debate Improved Route Safety & Margin'
      : 'Selected Route Balanced Speed vs Baseline Reference';

  return {
    outcome,
    summaryHeadline,
    summaryDetail: `${selectedProposal.label}: ${sel.distance} steps vs ${base.distance} baseline; ${sel.meanClearance}c mean clearance vs ${base.meanClearance}c.`,
    distanceDelta,
    weightedCostDelta,
    minClearanceDelta,
    meanClearanceDelta,
    tightCellsDelta,
    compositeScoreDelta: Number((-weightedCostDelta * 2.5 + minClearanceDelta * 8).toFixed(1)),
    multiAgentComposite: Number(selScore.toFixed(1)),
    baselineComposite: Number(Math.max(10, selScore + weightedCostDelta * 2.5 - minClearanceDelta * 8).toFixed(1)),
  };
}

function formatEventTime(ts?: string): string {
  if (!ts) return '00:00:00';
  try {
    const d = new Date(ts);
    return d.toISOString().slice(11, 19);
  } catch {
    return '00:00:00';
  }
}

export function eventsToDebateLog(
  events: WireEvent[],
  agentNamesById: Record<string, string>,
  recordedMessages: Schema<'RecordedArgument'>[] = []
): DebateEntry[] {
  const entries: DebateEntry[] = [];
  const publishedMessages = new Set(events.map((event) => (
    (event.payload?.argument as Schema<'Argument'> | undefined)?.messageId
  )));
  const unpublishedMessages: Pick<WireEvent, 'eventId' | 'timestamp' | 'agentId' | 'round' | 'type' | 'payload'>[] = recordedMessages
    .filter((record) => !publishedMessages.has(record.argument.messageId))
    .map((record, index) => ({
      eventId: record.argument.messageId ?? `archived-message-${index}`,
      timestamp: record.createdAt,
      agentId: record.argument.speakerId,
      round: record.argument.roundNumber,
      type: 'argument.completed',
      payload: record,
    }));
  const chronologicalEvents = unpublishedMessages.length
    ? [...events, ...unpublishedMessages].sort((a, b) => Date.parse(a.timestamp ?? '') - Date.parse(b.timestamp ?? ''))
    : events;
  for (const event of chronologicalEvents) {
    const p = (event.payload ?? {}) as Record<string, unknown>;
    const speakerRole = roleForAgentId(event.agentId, typeof p.objective === 'string' ? p.objective : null);
    const agentName = event.agentId ? (agentNamesById[event.agentId] ?? event.agentId) : 'System';
    const roundNum = Math.max(0, event.round ?? 0);
    const roundCode = `R${roundNum}`;
    const roundLabel =
      roundNum === 0 ? 'INITIAL PROPOSALS' : `ROUND ${String(roundNum).padStart(2, '0')}`;

    if (event.type === 'proposal.received' || event.type === 'path.verified') {
      const m = (p.metrics ?? {}) as Record<string, unknown>;
      const valid = typeof p.valid === 'boolean' ? p.valid : true;
      const violations = Array.isArray(p.violations) ? p.violations as Schema<'ViolationRecord'>[] : [];
      entries.push({
        id: event.eventId,
        phase: event.type === 'path.verified' ? 'verification' : 'proposals',
        roundNumber: roundNum,
        roundLabel,
        roundCode,
        timestampLabel: formatEventTime(event.timestamp),
        speaker: event.type === 'path.verified' ? 'verifier' : speakerRole,
        speakerLabel: event.type === 'path.verified' ? 'Python Verifier' : agentName,
        associatedAgent: speakerRole,
        claimType: event.type === 'path.verified' ? 'DETERMINISTIC VERIFICATION' : 'INITIAL PROPOSAL',
        headline:
          typeof p.strategySummary === 'string' && p.strategySummary
            ? p.strategySummary
            : valid
            ? `${agentName} route verified`
            : `${agentName} candidate failed verification`,
        body:
          typeof p.justification === 'string' && p.justification
            ? p.justification
            : event.type === 'proposal.received' || valid
            ? ''
            : violations.map((violation) => violation.message).join(' ') || 'The candidate did not pass verification.',
        citedCoords: [],
        evidenceMetrics: [
          ...(typeof m.distanceM === 'number'
            ? [{ label: 'Distance', value: `${m.distanceM}m`, tone: 'neutral' as const }]
            : []),
          ...(typeof m.minClearanceM === 'number'
            ? [{ label: 'Min Clr', value: `${m.minClearanceM}m`, tone: 'positive' as const }]
            : []),
          ...(typeof m.turns === 'number'
            ? [{ label: 'Turns', value: String(m.turns), tone: 'neutral' as const }]
            : []),
        ],
        ...(event.type === 'path.verified'
          ? {
              verificationRecord: {
                label: agentName,
                valid,
                distance: typeof m.distanceM === 'number' ? m.distanceM : null,
                minClearance: typeof m.minClearanceM === 'number' ? m.minClearanceM : null,
                weightedCost: typeof m.objectiveCost === 'number' ? Number(m.objectiveCost.toFixed(1)) : null,
                expandedNodes: typeof m.nodesExpanded === 'number' ? m.nodesExpanded : 0,
                collisions: violations.filter((violation) => violation.code === 'OBSTACLE_COLLISION').length,
              },
            }
          : {}),
      });
    } else if (
      event.type === 'argument.completed' ||
      event.type === 'challenge.created' ||
      event.type === 'rebuttal.completed'
    ) {
      const argument = p.argument as Schema<'Argument'> | undefined;
      const summary =
        argument?.summary ||
        (typeof p.summary === 'string' && p.summary) ||
        (typeof p.explanation === 'string' && p.explanation) ||
        'No recorded statement.';
      const claimType = argument?.argumentType.toUpperCase() ??
        (event.type === 'challenge.created' ? 'CHALLENGE' :
          event.type === 'rebuttal.completed' ? 'REBUTTAL' : 'ARGUMENT');
      const evidence = new Map<string, string>();
      for (const claim of argument?.claims ?? []) {
        if (claim.verified === true && claim.claimedValue != null) {
          evidence.set(claim.metricName, [claim.claimedValue, claim.unit].filter((v) => v != null).join(' '));
        }
      }
      entries.push({
        id: event.eventId,
        phase: 'debate',
        roundNumber: roundNum,
        roundLabel,
        roundCode,
        timestampLabel: formatEventTime(event.timestamp),
        speaker: speakerRole,
        speakerLabel: argument?.speakerName || agentName,
        associatedAgent: speakerRole,
        claimType: p.status === 'rejected' || p.status === 'quarantined'
          ? `${claimType} · ${p.status.toUpperCase()}`
          : claimType,
        headline: summary.slice(0, 140),
        body: summary,
        citedCoords: [],
        evidenceMetrics: Array.from(evidence, ([label, value]) => ({
          label: label.replace(/_/g, ' '), value, tone: 'positive' as const,
        })),
      });
    } else if (event.type === 'proposal.revised') {
      entries.push({
        id: event.eventId,
        phase: 'debate',
        roundNumber: roundNum,
        roundLabel,
        roundCode,
        timestampLabel: formatEventTime(event.timestamp),
        speaker: speakerRole,
        speakerLabel: `${agentName} (Revision)`,
        associatedAgent: speakerRole,
        claimType: 'STRATEGY REVISION',
        headline: `Revised candidate ${String(p.candidateId ?? '')} submitted`,
        body: typeof p.reason === 'string' ? p.reason : 'Refined route in response to debate challenges.',
        citedCoords: [],
        evidenceMetrics: [],
        triggersRevision: speakerRole,
      });
    } else if (event.type === 'judge.verdict') {
      entries.push({
        id: event.eventId,
        phase: 'verdict',
        roundNumber: roundNum,
        roundLabel: 'FINAL VERDICT',
        roundCode,
        timestampLabel: formatEventTime(event.timestamp),
        speaker: 'judge',
        speakerLabel: 'Judge Agent',
        claimType: 'VERDICT',
        headline: String(p.outcome ?? 'selected').toUpperCase(),
        body: typeof p.rationale === 'string' ? p.rationale : 'Final rubric verdict emitted.',
        citedCoords: [],
        evidenceMetrics: [],
      });
    } else if (event.type === 'agent.failed' || event.type === 'execution.failed' || event.type === 'debate.failed') {
      entries.push({
        id: event.eventId,
        phase: 'debate',
        roundNumber: roundNum,
        roundLabel: 'EXECUTION DIAGNOSTIC',
        roundCode,
        timestampLabel: formatEventTime(event.timestamp),
        speaker: 'verifier',
        speakerLabel: event.agentId ? agentName : 'Execution Runtime',
        claimType: 'ERROR',
        headline: typeof p.code === 'string' ? p.code : event.type,
        body: typeof p.message === 'string' ? p.message : 'Server reported an execution error.',
        citedCoords: [],
        evidenceMetrics: [],
      });
    }
  }
  return entries;
}

export function buildServerPreviewSimulation(params: {
  grid: GridConfig;
  priorities: MissionPriorities;
  participantCount: number;
  previews: Array<{
    agentId: string;
    name: string;
    role: 'efficiency' | 'safety' | 'baseline';
    algorithm: string;
    adapter: PathResultAdapter;
  }>;
}): SimulationResult {
  const { grid, priorities, participantCount, previews } = params;
  const clearanceMap = computeClearanceMap(grid);

  const effRaw = previews.find((p) => p.agentId === 'agent_efficiency');
  const safRaw = previews.find((p) => p.agentId === 'agent_safety');
  const baseRaw = previews.find((p) => p.role === 'baseline');
  const extraRaws = previews.filter(
    (p) => p.role !== 'baseline' && p.agentId !== 'agent_efficiency' && p.agentId !== 'agent_safety'
  );

  const toProp = (raw: (typeof previews)[number]) => {
    const m = raw.adapter.verification?.metrics;
    return adapterToProposal({
      candidateId: raw.adapter.candidateId || raw.agentId,
      agent: raw.role,
      label: raw.name,
      algorithm: raw.algorithm,
      isRevision: false,
      path: raw.adapter.path,
      grid,
      clearanceMap,
      minClearanceTarget: priorities.minClearanceTarget,
      nodesExpanded: m?.nodesExpanded ?? 0,
      computeMs: m?.computeMs ?? 0,
      serverValid: raw.adapter.verification?.valid ?? raw.adapter.status === 'found',
      violations: raw.adapter.verification?.violations,
      distanceM: m?.distanceM,
      minClearanceM: m?.minClearanceM,
      turns: m?.turns,
    });
  };

  const efficiencyInitial = effRaw
    ? toProp(effRaw)
    : pendingProposal('eff-preview', 'efficiency', 'Efficiency Agent', 'astar');
  const safetyInitial = safRaw
    ? toProp(safRaw)
    : pendingProposal('saf-preview', 'safety', 'Safety Agent', 'risk_astar');
  const baselineProposal = buildBaselineFromGrid(
    grid,
    clearanceMap,
    priorities.minClearanceTarget,
    baseRaw?.adapter
  );
  const additionalProposals = extraRaws.map(toProp);

  const allCandidates = [efficiencyInitial, safetyInitial, ...additionalProposals];
  const feasibleOnes = allCandidates.filter((c) => c.verification.valid && c.metrics);
  const minDist = Math.max(1, Math.min(...feasibleOnes.map((c) => c.metrics!.distance), 1));
  const minCost = Math.max(1, Math.min(...feasibleOnes.map((c) => c.metrics!.weightedCost), 1));
  const effW = priorities.efficiencyWeight / 100;
  const safW = 1 - effW;

  const scores: ScoreBreakdown[] = allCandidates.map((c) => {
    if (!c.verification.valid || !c.metrics) {
      return {
        proposalId: c.id,
        agent: c.agent === 'safety' ? 'safety' : 'efficiency',
        label: c.label,
        efficiencyScore: 0,
        safetyScore: 0,
        clearancePenalty: 0,
        compositeScore: 0,
        feasible: false,
      };
    }
    const effScore = Math.min(100, Number(((minDist / Math.max(1, c.metrics.distance)) * 100).toFixed(1)));
    const safScore = Math.min(
      100,
      Number(((minCost / Math.max(1, c.metrics.weightedCost)) * 85 + c.metrics.minClearance * 5).toFixed(1))
    );
    const clearancePenalty = c.verification.meetsClearanceTarget ? 0 : 12;
    const compositeScore = Number(Math.max(0, effW * effScore + safW * safScore - clearancePenalty).toFixed(1));
    return {
      proposalId: c.id,
      agent: c.agent === 'safety' ? 'safety' : 'efficiency',
      label: c.label,
      efficiencyScore: effScore,
      safetyScore: safScore,
      clearancePenalty,
      compositeScore,
      feasible: true,
    };
  });

  const sorted = [...scores].filter((s) => s.feasible).sort((a, b) => b.compositeScore - a.compositeScore);
  const winnerScore = sorted[0] ?? null;
  const selectedProposal = winnerScore
    ? allCandidates.find((c) => c.id === winnerScore.proposalId) ?? null
    : null;

  const debateLog: DebateEntry[] = allCandidates.map((prop, idx) => ({
    id: `preview-log-${prop.id}`,
    phase: 'verification',
    roundNumber: 1,
    roundLabel: 'PYTHON BACKEND NAVIGATION PREVIEW',
    roundCode: `P${idx + 1}`,
    timestampLabel: '00:00:00',
    speaker: prop.agent === 'safety' ? 'safety' : 'efficiency',
    speakerLabel: `${prop.label} (${prop.algorithm})`,
    associatedAgent: prop.agent === 'safety' ? 'safety' : 'efficiency',
    claimType: 'SERVER NAVIGATION VERIFICATION',
    headline: prop.verification.valid
      ? `${prop.label}: ${prop.metrics?.distance ?? 0} steps · ${prop.metrics?.minClearance ?? 0}c min clearance`
      : `${prop.label}: no valid corridor found`,
    body: prop.verification.valid
      ? `Verified by Python navigation engine via /api/v1/navigation/preview (${prop.metrics?.nodesExpanded ?? 0} nodes expanded in ${(prop.metrics?.computeMs ?? 0).toFixed(2)}ms). Start ${formatCoord(grid.start)} → Goal ${formatCoord(grid.goal)}.`
      : prop.verification.failureReasons.join(' '),
    citedCoords: prop.chokepoints.slice(0, 3),
    evidenceMetrics: prop.metrics
      ? [
          { label: 'Distance', value: `${prop.metrics.distance} steps`, tone: 'neutral' },
          { label: 'Min Clr', value: `${prop.metrics.minClearance}c`, tone: prop.verification.meetsClearanceTarget ? 'positive' : 'warning' },
          { label: 'Turns', value: String(prop.metrics.turnsCount), tone: 'neutral' },
        ]
      : [],
    verificationRecord: {
      label: prop.label,
      valid: prop.verification.valid,
      distance: prop.metrics?.distance ?? null,
      minClearance: prop.metrics?.minClearance ?? null,
      weightedCost: prop.metrics?.weightedCost ?? null,
      expandedNodes: prop.metrics?.nodesExpanded ?? 0,
      collisions: prop.verification.collisionFree ? 0 : 1,
    },
  }));

  const verdict: JudgeVerdict = {
    feasible: selectedProposal !== null,
    selectedProposalId: selectedProposal?.id ?? null,
    selectedAgent: selectedProposal ? (selectedProposal.agent === 'safety' ? 'safety' : 'efficiency') : null,
    selectedLabel: selectedProposal?.label ?? 'Infeasible',
    rationaleHeadline: selectedProposal
      ? `Selected ${selectedProposal.label} (Python Navigation Preview)`
      : 'No valid path between Start and Goal',
    rationaleBody: selectedProposal
      ? 'Deterministic server path preview ranked verified navigation planners under your current priority weights. Configure GROQ_API_KEY or GEMINI_API_KEY in backend/.env to run full LangGraph multi-agent LLM debate.'
      : 'Every verified planner reported infeasibility on the current grid topology.',
    deterministicCheckPassed: true,
    scores: scores.filter((s) => s.proposalId === efficiencyInitial.id || s.proposalId === safetyInitial.id || s.proposalId === selectedProposal?.id),
  };

  return {
    runId: `preview-${Date.now()}`,
    mode: 'server_preview',
    serverStatus: 'PREVIEW',
    participantCount,
    gridSnapshot: grid,
    priorities,
    clearanceMap,
    efficiencyInitial,
    safetyInitial,
    additionalProposals,
    revisedProposal: null,
    baselineProposal,
    selectedProposal,
    debateLog,
    verdict,
    comparison: buildComparison(selectedProposal, baselineProposal, scores),
  };
}

export function projectLiveDebateToSimulation(params: {
  projection: Projection;
  grid: GridConfig;
  priorities: MissionPriorities;
  participantCount: number;
  agents: Agent[];
  baselineProposal?: AgentProposal;
}): SimulationResult {
  const { projection, grid, priorities, participantCount, agents } = params;
  const clearanceMap = computeClearanceMap(grid);
  const agentMap = Object.fromEntries(agents.map((a) => [a.agentId, a]));
  const agentNamesById = Object.fromEntries(agents.map((a) => [a.agentId, a.name]));

  const mappedProposals: AgentProposal[] = Object.values(projection.candidates).map((c) => {
    const cfg = c.agentId ? agentMap[c.agentId] : undefined;
    const role = roleForAgentId(c.agentId, cfg?.objective);
    const m = c.metrics;
    return adapterToProposal({
      candidateId: c.candidateId,
      agent: role,
      label: cfg?.name ?? c.agentId ?? 'Planner',
      algorithm: c.algorithm ?? cfg?.defaultPlanner ?? 'astar',
      isRevision: (c.revision ?? 1) > 1 || Boolean(c.parentCandidateId),
      path: c.path,
      grid,
      clearanceMap,
      minClearanceTarget: priorities.minClearanceTarget,
      nodesExpanded: m?.nodesExpanded ?? 0,
      computeMs: m?.computeMs ?? 0,
      serverValid: c.valid === true,
      violations: c.violations,
      distanceM: m?.distanceM,
      minClearanceM: m?.minClearanceM,
      turns: m?.turns,
    });
  });

  const efficiencyInitial =
    mappedProposals.find((p) => p.agent === 'efficiency' && !p.isRevision) ??
    pendingProposal('pending-eff', 'efficiency', agents[0]?.name ?? 'Efficiency Agent', agents[0]?.defaultPlanner);
  const safetyInitial =
    mappedProposals.find((p) => p.agent === 'safety' && !p.isRevision) ??
    pendingProposal('pending-saf', 'safety', agents[1]?.name ?? 'Safety Agent', agents[1]?.defaultPlanner);
  const revisedProposal = mappedProposals.find((p) => p.isRevision) ?? null;
  const additionalProposals = mappedProposals.filter(
    (p) => p.id !== efficiencyInitial.id && p.id !== safetyInitial.id && p.id !== revisedProposal?.id
  );
  const baselineProposal =
    params.baselineProposal ?? buildBaselineFromGrid(grid, clearanceMap, priorities.minClearanceTarget);

  const wireVerdict = projection.verdict;
  const scores: ScoreBreakdown[] = (wireVerdict?.rankedCandidates ?? []).map((rc) => {
    const prop = mappedProposals.find((p) => p.id === rc.candidateId);
    const role = roleForAgentId(rc.agentId, agentMap[rc.agentId]?.objective);
    return {
      proposalId: rc.candidateId,
      agent: role,
      label: prop?.label ?? rc.agentId,
      efficiencyScore: Number(((rc.metrics?.distance_m?.utility ?? 0.5) * 100).toFixed(1)),
      safetyScore: Number(((rc.metrics?.min_clearance_m?.utility ?? 0.5) * 100).toFixed(1)),
      clearancePenalty: 0,
      compositeScore: Number(rc.totalScore.toFixed(1)),
      feasible: true,
    };
  });

  const selectedProposal = wireVerdict?.selectedCandidateId
    ? mappedProposals.find((p) => p.id === wireVerdict.selectedCandidateId && p.verification.valid) ?? null
    : null;

  const diagnosticFailure = projection.events.find(
    (e) => e.type === 'execution.failed' || e.type === 'debate.failed' || e.type === 'agent.failed'
  );
  const terminalEvent = [...projection.events]
    .reverse()
    .find((e) => e.type === 'debate.completed' || e.type === 'debate.failed' || e.type === 'debate.cancelled');
  const serverError =
    (diagnosticFailure?.payload?.message as string | undefined) ??
    (terminalEvent?.payload?.error as string | undefined) ??
    null;
  const stopReason =
    (terminalEvent?.payload?.stopReason as string | undefined) ?? null;

  const verdict: JudgeVerdict = wireVerdict
    ? {
        feasible: Boolean(selectedProposal),
        selectedProposalId: wireVerdict.selectedCandidateId ?? null,
        selectedAgent: selectedProposal
          ? (selectedProposal.agent === 'safety' ? 'safety' : 'efficiency')
          : null,
        selectedLabel: selectedProposal?.label ?? wireVerdict.outcome,
        rationaleHeadline: wireVerdict.outcome.replace(/_/g, ' ').toUpperCase(),
        rationaleBody: wireVerdict.rationale,
        serverOutcome: wireVerdict.outcome,
        deterministicCheckPassed: Boolean(selectedProposal),
        scores,
      }
    : {
        feasible: false,
        selectedProposalId: null,
        selectedAgent: null,
        selectedLabel: projection.snapshot.status === 'FAILED' ? 'Execution Failed' : 'Pending Verdict',
        rationaleHeadline:
          projection.snapshot.status === 'FAILED'
            ? serverError || 'Debate execution failed'
            : `Live Status: ${projection.snapshot.status}`,
        rationaleBody:
          serverError ?? 'Waiting for the worker verdict.',
        deterministicCheckPassed: false,
        scores,
      };

  return {
    runId: projection.snapshot.sessionId,
    mode: 'live_debate',
    serverSessionId: projection.snapshot.sessionId,
    serverStatus: projection.snapshot.status,
    serverError,
    stopReason,
    agentFailures: projection.events.flatMap((event) => {
      const code = event.payload?.code;
      return event.type === 'agent.failed' && event.agentId && typeof code === 'string'
        ? [{ agent: agentNamesById[event.agentId] ?? event.agentId, code }]
        : [];
    }),
    participantCount,
    gridSnapshot: grid,
    priorities,
    clearanceMap,
    efficiencyInitial,
    safetyInitial,
    additionalProposals,
    revisedProposal,
    baselineProposal,
    selectedProposal,
    debateLog: eventsToDebateLog(projection.events, agentNamesById),
    verdict,
    comparison: buildComparison(selectedProposal, baselineProposal, scores, verdict),
  };
}

export function hydrateArchivedDebateToRecord(params: {
  summary: RunSummary;
  detail: DebateDetail;
  results: DebateResults | null;
  events: WireEvent[];
  indexNumber: number;
}): MissionRecord {
  const { summary, detail, results, events, indexNumber } = params;
  const grid = wireGridToVisualGrid(detail.grid);
  const clearanceMap = computeClearanceMap(grid);
  const minClearanceTarget = Math.round(detail.config.missionConstraints.minClearanceM ?? 0);
  const w = detail.config.judge?.weights;
  const effTotal = (w?.distanceM ?? 0) + (w?.travelTimeS ?? 0) + (w?.turns ?? 0) + (w?.computeMs ?? 0);
  const safTotal = (w?.minClearanceM ?? 0) + (w?.energy ?? 0);
  const efficiencyWeight =
    effTotal + safTotal > 0 ? Math.round((effTotal / (effTotal + safTotal)) * 100) : 50;

  const priorities: MissionPriorities = {
    efficiencyWeight: Math.max(10, Math.min(90, efficiencyWeight)),
    minClearanceTarget: Math.max(0, Math.min(2, minClearanceTarget)),
    maxDebateRounds: Math.max(1, Math.min(3, detail.config.budgets?.maxRounds ?? 2)),
  };

  const agentMap = Object.fromEntries(detail.config.agents.map((a) => [a.agentId, a]));
  const agentNamesById = Object.fromEntries(detail.config.agents.map((a) => [a.agentId, a.name]));
  const debate = results?.result;
  const candidates = Object.values(debate?.candidates ?? {});

  const mappedProposals: AgentProposal[] = candidates.map((c) => {
    const cfg = agentMap[c.agentId];
    const role = roleForAgentId(c.agentId, cfg?.objective);
    const m = c.verification?.metrics;
    return adapterToProposal({
      candidateId: c.candidateId,
      agent: role,
      label: cfg?.name ?? c.agentId,
      algorithm: c.algorithm,
      isRevision: (c.revision ?? 1) > 1 || Boolean(c.parentCandidateId),
      path: c.path,
      grid,
      clearanceMap,
      minClearanceTarget: priorities.minClearanceTarget,
      nodesExpanded: m?.nodesExpanded ?? 0,
      computeMs: m?.computeMs ?? 0,
      serverValid: c.verification?.valid ?? false,
      violations: c.verification?.violations,
      distanceM: m?.distanceM,
      minClearanceM: m?.minClearanceM,
      turns: m?.turns,
    });
  });

  const efficiencyInitial =
    mappedProposals.find((p) => p.agent === 'efficiency' && !p.isRevision) ??
    pendingProposal('eff-archived', 'efficiency', detail.config.agents[0]?.name ?? 'Efficiency Agent');
  const safetyInitial =
    mappedProposals.find((p) => p.agent === 'safety' && !p.isRevision) ??
    pendingProposal('saf-archived', 'safety', detail.config.agents[1]?.name ?? 'Safety Agent');
  const revisedProposal = mappedProposals.find((p) => p.isRevision) ?? null;
  const additionalProposals = mappedProposals.filter(
    (p) => p.id !== efficiencyInitial.id && p.id !== safetyInitial.id && p.id !== revisedProposal?.id
  );
  const baselineProposal = buildBaselineFromGrid(grid, clearanceMap, priorities.minClearanceTarget);

  const wireVerdict = debate?.verdict;
  const scores: ScoreBreakdown[] = (wireVerdict?.rankedCandidates ?? []).map((rc) => {
    const prop = mappedProposals.find((p) => p.id === rc.candidateId);
    const role = roleForAgentId(rc.agentId, agentMap[rc.agentId]?.objective);
    return {
      proposalId: rc.candidateId,
      agent: role,
      label: prop?.label ?? rc.agentId,
      efficiencyScore: Number(((rc.metrics?.distance_m?.utility ?? 0.5) * 100).toFixed(1)),
      safetyScore: Number(((rc.metrics?.min_clearance_m?.utility ?? 0.5) * 100).toFixed(1)),
      clearancePenalty: 0,
      compositeScore: Number(rc.totalScore.toFixed(1)),
      feasible: true,
    };
  });

  const overrideCid = results?.humanChoice?.candidateId;
  const winningCid = overrideCid ?? wireVerdict?.selectedCandidateId ?? debate?.selectedCandidateId;
  const selectedProposal = winningCid
    ? mappedProposals.find((p) => p.id === winningCid && p.verification.valid) ?? null
    : null;

  const debateLog = eventsToDebateLog(events, agentNamesById, debate?.messages);

  const verdict: JudgeVerdict = wireVerdict
    ? {
        feasible: Boolean(selectedProposal),
        selectedProposalId: winningCid ?? null,
        selectedAgent: selectedProposal
          ? (selectedProposal.agent === 'safety' ? 'safety' : 'efficiency')
          : null,
        selectedLabel: selectedProposal?.label ?? wireVerdict.outcome,
        rationaleHeadline: overrideCid
          ? `Manual Override: ${selectedProposal?.label ?? overrideCid}`
          : wireVerdict.outcome.replace(/_/g, ' ').toUpperCase(),
        rationaleBody: results?.humanChoice
          ? `${wireVerdict.rationale}\n\nHuman override reason: ${results.humanChoice.reason}`
          : wireVerdict.rationale,
        serverOutcome: wireVerdict.outcome,
        deterministicCheckPassed: Boolean(selectedProposal),
        scores,
      }
    : {
        feasible: false,
        selectedProposalId: null,
        selectedAgent: null,
        selectedLabel: summary.status,
        rationaleHeadline: debate?.stopReason === 'rebuttal_failed' ? 'Required rebuttal unavailable' : results?.errorCode || summary.status,
        rationaleBody:
          results?.errorCode === 'PROVIDER_NOT_CONFIGURED'
            ? 'LLM provider credentials are not configured in backend/.env.'
            : debate?.stopReason === 'rebuttal_failed'
              ? 'The required evidence-backed rebuttal did not complete. This run stopped before the judge evaluated its routes.'
              : 'The archived result has no judge verdict.',
        deterministicCheckPassed: false,
        scores,
      };

  const simulation: SimulationResult = {
    runId: summary.sessionId,
    mode: 'live_debate',
    serverSessionId: summary.sessionId,
    serverStatus: summary.status,
    serverError: results?.errorCode ?? null,
    stopReason: debate?.stopReason ?? null,
    agentFailures: debate?.failures?.map((failure) => ({
      agent: agentNamesById[failure.agentId] ?? failure.agentId,
      code: failure.code,
    })),
    participantCount: detail.config.agents.length,
    gridSnapshot: grid,
    priorities,
    clearanceMap,
    efficiencyInitial,
    safetyInitial,
    additionalProposals,
    revisedProposal,
    baselineProposal,
    selectedProposal,
    debateLog,
    verdict,
    comparison: buildComparison(selectedProposal, baselineProposal, scores, verdict),
  };

  return {
    id: summary.sessionId,
    missionCode: `SRV-${String(indexNumber).padStart(3, '0')}`,
    scenarioName: summary.title,
    sectorCode: `${grid.rows}×${grid.cols}`,
    timestamp: new Date(summary.updatedAt).toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    }),
    debateRoundsExecuted: debate?.rounds?.length ?? 0,
    multiAgentLatencyMs: Math.round(debate?.durationMs ?? 0),
    baselineLatencyMs: Number((baselineProposal.metrics?.computeMs ?? 0).toFixed(2)),
    simulation,
    serverSessionId: summary.sessionId,
    serverStatus: summary.status,
    metadataVersion: summary.metadataVersion,
    archiveStatus: summary.archiveStatus,
    parentSessionId: summary.parentSessionId ?? null,
    outcomeTag: summary.outcome ?? null,
  };
}
