import type { AppSettings, MissionRecord, SimulationResult } from '../types/simulation';
import { createGridFromPreset, SCENARIO_PRESETS } from '../engine/presets';
import { runFullSimulation } from '../engine/debateEngine';

export const DEFAULT_SETTINGS: AppSettings = {
  defaultGridSize: 'standard',
  defaultEfficiencyWeight: 45,
  defaultMinClearance: 2,
  defaultMaxDebateRounds: 2,
  playbackSpeed: 1,
  instantTransitions: false,
  reducedMotion: false,
  showCoordinateAxes: true,
  showCrosshairTicks: true,
  defaultShowClearanceField: true,
  showObstacleHatch: true,
  defaultShowBaseline: false,
  autoAdvanceStages: true,
  llmProviderPreference: 'auto',
  llmModelPreference: '',
  llmFallbackPreference: 'none',
};

export const SAVED_MISSIONS_STORAGE_KEY = 'robodebate_saved_missions_v1';

export function estimateDebateRounds(sim: SimulationResult): number {
  if (!sim.verdict.feasible) return 0;
  const distinctRounds = new Set(sim.debateLog.map((e) => e.roundNumber).filter((round) => round > 0));
  return distinctRounds.size;
}

export function loadSavedMissionReports(): MissionRecord[] {
  try {
    if (typeof window === 'undefined') return [];
    const raw = window.localStorage.getItem(SAVED_MISSIONS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as MissionRecord[]) : [];
  } catch {
    return [];
  }
}

export function persistSavedMissionReports(records: MissionRecord[]): void {
  try {
    if (typeof window === 'undefined') return;
    window.localStorage.setItem(SAVED_MISSIONS_STORAGE_KEY, JSON.stringify(records.slice(0, 20)));
  } catch {
    // Ignore storage quota or iframe restrictions
  }
}

export function createMissionRecordFromSimulation(
  simulation: SimulationResult,
  scenarioName: string,
  sectorCode: string,
  missionNumber: number,
  timestampLabel?: string
): MissionRecord {
  const rounds = estimateDebateRounds(simulation);
  const pathfindingSum =
    (simulation.efficiencyInitial.metrics?.computeMs ?? 0) +
    (simulation.safetyInitial.metrics?.computeMs ?? 0) +
    (simulation.revisedProposal?.metrics?.computeMs ?? 0);

  // These are measured local search times, not estimated LLM or debate latency.
  const multiAgentLatencyMs = Number((pathfindingSum +
    (simulation.additionalProposals ?? []).reduce((sum, proposal) => sum + (proposal.metrics?.computeMs ?? 0), 0)).toFixed(2));
  const baselineLatencyMs = Number((simulation.baselineProposal.metrics?.computeMs ?? 0).toFixed(2));

  return {
    id: `record-${missionNumber}-${simulation.runId}`,
    missionCode: `MSN-${String(missionNumber).padStart(3, '0')}`,
    scenarioName,
    sectorCode,
    timestamp: timestampLabel ?? 'Just now',
    debateRoundsExecuted: rounds,
    multiAgentLatencyMs,
    baselineLatencyMs,
    simulation,
  };
}

/**
 * Generates 6 deterministic, algorithmically verified mission records
 * representing realistic RoboDebate archive telemetry across all outcomes:
 * Debate Improvement, Strategy Revision, Speed Priority, Baseline Parity, and Infeasibility.
 */
export function buildInitialMissionArchive(): MissionRecord[] {
  const bottleneck = SCENARIO_PRESETS.find((p) => p.id === 'tight-bottleneck')!;
  const minefield = SCENARIO_PRESETS.find((p) => p.id === 'obstacle-minefield')!;
  const corridor = SCENARIO_PRESETS.find((p) => p.id === 'narrow-corridor')!;
  const openTerrain = SCENARIO_PRESETS.find((p) => p.id === 'open-terrain')!;
  const noSolution = SCENARIO_PRESETS.find((p) => p.id === 'no-solution-trap')!;

  const seeds = [
    {
      num: 106,
      preset: bottleneck,
      name: 'Tight Bottleneck · Safety Protocol',
      priorities: { efficiencyWeight: 40, minClearanceTarget: 2, maxDebateRounds: 2 },
      timestamp: 'Today · 13:24',
    },
    {
      num: 105,
      preset: minefield,
      name: 'Obstacle Minefield · Balanced Transit',
      priorities: { efficiencyWeight: 50, minClearanceTarget: 2, maxDebateRounds: 3 },
      timestamp: 'Today · 11:48',
    },
    {
      num: 104,
      preset: corridor,
      name: 'Narrow Corridor · Express Dispatch',
      priorities: { efficiencyWeight: 85, minClearanceTarget: 1, maxDebateRounds: 2 },
      timestamp: 'Today · 09:15',
    },
    {
      num: 103,
      preset: openTerrain,
      name: 'Open Terrain · Staging Sweep',
      priorities: { efficiencyWeight: 50, minClearanceTarget: 1, maxDebateRounds: 2 },
      timestamp: 'Yesterday · 17:40',
    },
    {
      num: 102,
      preset: noSolution,
      name: 'No-Solution Trap · Isolation Audit',
      priorities: { efficiencyWeight: 50, minClearanceTarget: 1, maxDebateRounds: 2 },
      timestamp: 'Yesterday · 15:12',
    },
    {
      num: 101,
      preset: minefield,
      name: 'Obstacle Minefield · High-Safety Escort',
      priorities: { efficiencyWeight: 25, minClearanceTarget: 2, maxDebateRounds: 2 },
      timestamp: 'Yesterday · 10:05',
    },
  ];

  return seeds.map((s) => {
    const grid = createGridFromPreset(s.preset, 'standard');
    const sim = runFullSimulation(grid, s.priorities);
    return createMissionRecordFromSimulation(
      sim,
      s.name,
      s.preset.code,
      s.num,
      s.timestamp
    );
  });
}

export interface AggregateStats {
  totalMissions: number;
  feasibleMissions: number;
  infeasibleMissions: number;
  successRatePct: number;
  avgRubricDelta: number;
  avgHazardReductionPct: number;
  revisionRatePct: number;
  efficiencyWins: number;
  safetyWins: number;
  debateImprovedCount: number;
  parityCount: number;
  avgMultiAgentLatencyMs: number;
  avgBaselineLatencyMs: number;
  avgMultiAgentClearance: number;
  avgBaselineClearance: number;
  avgMultiAgentDistance: number;
  avgBaselineDistance: number;
}

export function computeAggregateStats(records: MissionRecord[]): AggregateStats {
  const totalMissions = records.length;
  const feasible = records.filter((r) => r.simulation.verdict.feasible);
  const feasibleMissions = feasible.length;
  const infeasibleMissions = totalMissions - feasibleMissions;
  const successRatePct =
    totalMissions > 0 ? Number(((feasibleMissions / totalMissions) * 100).toFixed(1)) : 0;

  let rubricDeltaSum = 0;
  let hazardReductionPctSum = 0;
  let revisionCount = 0;
  let efficiencyWins = 0;
  let safetyWins = 0;
  let debateImprovedCount = 0;
  let parityCount = 0;
  let maLatencySum = 0;
  let baseLatencySum = 0;
  let maClearanceSum = 0;
  let baseClearanceSum = 0;
  let maDistSum = 0;
  let baseDistSum = 0;

  for (const r of records) {
    maLatencySum += r.multiAgentLatencyMs;
    baseLatencySum += r.baselineLatencyMs;
    if (r.simulation.revisedProposal) revisionCount++;
  }

  for (const r of feasible) {
    const { verdict, comparison, selectedProposal, baselineProposal } = r.simulation;
    if (verdict.selectedAgent === 'efficiency') efficiencyWins++;
    if (verdict.selectedAgent === 'safety') safetyWins++;
    if (comparison.outcome === 'debate_improved') debateImprovedCount++;
    if (comparison.outcome === 'baseline_parity') parityCount++;

    rubricDeltaSum += comparison.compositeScoreDelta ?? 0;

    const selM = selectedProposal?.metrics;
    const baseM = baselineProposal.metrics;
    if (selM && baseM) {
      const reductionPct = ((baseM.weightedCost - selM.weightedCost) / Math.max(1, baseM.weightedCost)) * 100;
      hazardReductionPctSum += reductionPct;
      maClearanceSum += selM.meanClearance;
      baseClearanceSum += baseM.meanClearance;
      maDistSum += selM.distance;
      baseDistSum += baseM.distance;
    }
  }

  const fDiv = Math.max(1, feasibleMissions);
  const tDiv = Math.max(1, totalMissions);

  return {
    totalMissions,
    feasibleMissions,
    infeasibleMissions,
    successRatePct,
    avgRubricDelta: Number((rubricDeltaSum / fDiv).toFixed(1)),
    avgHazardReductionPct: Number((hazardReductionPctSum / fDiv).toFixed(1)),
    revisionRatePct: Number(((revisionCount / tDiv) * 100).toFixed(0)),
    efficiencyWins,
    safetyWins,
    debateImprovedCount,
    parityCount,
    avgMultiAgentLatencyMs: Number((maLatencySum / tDiv).toFixed(2)),
    avgBaselineLatencyMs: Number((baseLatencySum / tDiv).toFixed(2)),
    avgMultiAgentClearance: Number((maClearanceSum / fDiv).toFixed(2)),
    avgBaselineClearance: Number((baseClearanceSum / fDiv).toFixed(2)),
    avgMultiAgentDistance: Number((maDistSum / fDiv).toFixed(1)),
    avgBaselineDistance: Number((baseDistSum / fDiv).toFixed(1)),
  };
}
