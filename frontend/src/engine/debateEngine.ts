import type {
  AgentProposal,
  BaselineComparison,
  Coord,
  DebateEntry,
  GridConfig,
  JudgeVerdict,
  MissionPriorities,
  ScoreBreakdown,
  SimulationResult,
} from '../types/simulation';
import {
  computeClearanceMap,
  coordsEqual,
  formatCoord,
  runAStar,
  runBaselinePlanner,
  runWeightedDijkstra,
  verifyPath,
} from './pathfinding';
import { cloneGrid } from './presets';

function pathsAreIdentical(a: Coord[] | null, b: Coord[] | null): boolean {
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (!coordsEqual(a[i], b[i])) return false;
  }
  return true;
}

function buildProposal(
  id: string,
  agent: 'efficiency' | 'safety' | 'baseline',
  label: string,
  algorithm: string,
  isRevision: boolean,
  grid: GridConfig,
  clearanceMap: number[][],
  minClearanceTarget: number,
  search: {
    path: Coord[] | null;
    expandedOrder: Coord[];
    frontierNodes: Coord[];
    nodesExpanded: number;
    computeMs: number;
  }
): AgentProposal {
  const { verification, metrics, chokepoints } = verifyPath(
    grid,
    search.path,
    clearanceMap,
    minClearanceTarget,
    search.nodesExpanded,
    search.computeMs
  );

  return {
    id,
    agent,
    label,
    algorithm,
    isRevision,
    path: search.path,
    expandedOrder: search.expandedOrder,
    frontierNodes: search.frontierNodes,
    metrics,
    verification,
    chokepoints,
  };
}

function scoreCandidates(
  candidates: AgentProposal[],
  priorities: MissionPriorities
): ScoreBreakdown[] {
  const feasibleOnes = candidates.filter((c) => c.verification.valid && c.metrics !== null);
  if (feasibleOnes.length === 0) {
    return candidates.map((c) => ({
      proposalId: c.id,
      agent: c.agent === 'safety' ? 'safety' : 'efficiency',
      label: c.label,
      efficiencyScore: 0,
      safetyScore: 0,
      clearancePenalty: 0,
      compositeScore: 0,
      feasible: false,
    }));
  }

  const minDist = Math.min(...feasibleOnes.map((c) => c.metrics!.distance));
  const maxDist = Math.max(...feasibleOnes.map((c) => c.metrics!.distance));
  const minCost = Math.min(...feasibleOnes.map((c) => c.metrics!.weightedCost));
  const maxCost = Math.max(...feasibleOnes.map((c) => c.metrics!.weightedCost));

  const effW = priorities.efficiencyWeight / 100;
  const safW = 1 - effW;
  const anyMeetsClearance = feasibleOnes.some((c) => c.verification.meetsClearanceTarget);

  return candidates.map((c) => {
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

    const m = c.metrics;
    // Distance efficiency score: 100 for shortest path, scales down proportionally with detour
    const distRatio = minDist / Math.max(1, m.distance);
    const distSpread = maxDist === minDist ? 100 : 100 * distRatio;
    const turnBonus = Math.max(0, 6 - m.turnsCount * 0.4);
    const efficiencyScore = Math.min(100, Math.max(0, Number((distSpread * 0.94 + turnBonus).toFixed(1))));

    // Safety score: combines obstacle clearance mean, min clearance, tight cell ratio, and weighted cost efficiency
    const costRatio = minCost / Math.max(1, m.weightedCost);
    const costSpread = maxCost === minCost ? 100 : 100 * Math.pow(costRatio, 1.35);
    const tightRatio = m.tightCellsCount / Math.max(1, m.distance);
    const clearanceNorm = Math.min(1, m.meanClearance / 3.6) * 100;
    const minClrBonus = m.minClearance >= 3 ? 100 : m.minClearance === 2 ? 78 : m.minClearance === 1 ? 38 : 0;
    const safetyRaw =
      clearanceNorm * 0.4 +
      minClrBonus * 0.25 +
      costSpread * 0.25 +
      (1 - tightRatio) * 10;
    const safetyScore = Math.min(100, Math.max(0, Number(safetyRaw.toFixed(1))));

    // Constraint penalty when route violates target clearance while another feasible candidate satisfies it
    const clearancePenalty =
      !c.verification.meetsClearanceTarget && anyMeetsClearance
        ? Number((14 + safW * 16).toFixed(1))
        : 0;

    const compositeScore = Number(
      Math.max(0, effW * efficiencyScore + safW * safetyScore - clearancePenalty).toFixed(1)
    );

    return {
      proposalId: c.id,
      agent: c.agent === 'safety' ? 'safety' : 'efficiency',
      label: c.label,
      efficiencyScore,
      safetyScore,
      clearancePenalty,
      compositeScore,
      feasible: true,
    };
  });
}

function generateRunId(grid: GridConfig, priorities: MissionPriorities, participantCount: number): string {
  let hash = 2166136261;
  hash ^= grid.start.row * 31 + grid.start.col;
  hash ^= grid.goal.row * 17 + grid.goal.col;
  hash ^= priorities.efficiencyWeight * 7 + priorities.minClearanceTarget * 13;
  hash ^= participantCount * 97;
  for (let r = 0; r < grid.rows; r++) {
    for (let c = 0; c < grid.cols; c++) {
      if (grid.obstacles[r][c]) {
        hash = Math.imul(hash ^ (r * 19 + c * 37), 16777619);
      }
    }
  }
  const hex = (hash >>> 0).toString(16).toUpperCase().padStart(6, '0').slice(0, 6);
  return `RD-${hex}`;
}

export function runFullSimulation(
  inputGrid: GridConfig,
  priorities: MissionPriorities,
  participantCount = 2
): SimulationResult {
  if (!Number.isInteger(participantCount) || participantCount < 2 || participantCount > 8) {
    throw new RangeError('Planner participants must be between 2 and 8.');
  }
  const grid = cloneGrid(inputGrid);
  const clearanceMap = computeClearanceMap(grid);
  const runId = generateRunId(grid, priorities, participantCount);

  // 1. Independent Pathfinding Proposals
  const effSearch = runAStar(grid, clearanceMap, 0);
  const safSearch = runWeightedDijkstra(grid, clearanceMap, 3.2);
  const baseSearch = runBaselinePlanner(grid, clearanceMap);

  const efficiencyInitial = buildProposal(
    'eff-r1',
    'efficiency',
    'Efficiency Agent (Initial A*)',
    'A* · Manhattan Heuristic',
    false,
    grid,
    clearanceMap,
    priorities.minClearanceTarget,
    effSearch
  );

  const safetyInitial = buildProposal(
    'saf-r1',
    'safety',
    'Safety Agent (Initial W-Dijkstra)',
    'Weighted Dijkstra · Clearance Field',
    false,
    grid,
    clearanceMap,
    priorities.minClearanceTarget,
    safSearch
  );

  const baselineProposal = buildProposal(
    'base-00',
    'baseline',
    'Single-Agent Baseline',
    'Static Single-Pass A* (Fixed Bias)',
    false,
    grid,
    clearanceMap,
    priorities.minClearanceTarget,
    baseSearch
  );

  const extraStrategies = [
    { id: 'balance', label: 'Balance Agent', algorithm: 'Clearance A* · light penalty', penalty: 0.65, role: 'efficiency' as const, planner: 'astar' },
    { id: 'survey', label: 'Survey Agent', algorithm: 'Clearance A* · medium penalty', penalty: 1.3, role: 'safety' as const, planner: 'astar' },
    { id: 'buffer', label: 'Buffer Agent', algorithm: 'Weighted Dijkstra · high clearance', penalty: 4.6, role: 'safety' as const, planner: 'dijkstra' },
    { id: 'tempo', label: 'Tempo Agent', algorithm: 'Clearance A* · low penalty', penalty: 0.3, role: 'efficiency' as const, planner: 'astar' },
    { id: 'reserve', label: 'Reserve Agent', algorithm: 'Weighted Dijkstra · moderate clearance', penalty: 1.9, role: 'safety' as const, planner: 'dijkstra' },
    { id: 'scout', label: 'Scout Agent', algorithm: 'Clearance A* · high penalty', penalty: 2.4, role: 'efficiency' as const, planner: 'astar' },
  ];
  const additionalProposals = extraStrategies.slice(0, participantCount - 2).map((strategy) => buildProposal(
    `${strategy.id}-r1`, strategy.role, `${strategy.label} (Initial)`, strategy.algorithm, false,
    grid, clearanceMap, priorities.minClearanceTarget,
    strategy.planner === 'astar'
      ? runAStar(grid, clearanceMap, strategy.penalty)
      : runWeightedDijkstra(grid, clearanceMap, strategy.penalty)
  ));

  const makeVerificationRecord = (
    prop: AgentProposal,
    label: string
  ): NonNullable<DebateEntry['verificationRecord']> => ({
    label,
    valid: prop.verification.valid,
    distance: prop.metrics?.distance ?? null,
    minClearance: prop.metrics?.minClearance ?? null,
    weightedCost: prop.metrics?.weightedCost ?? null,
    expandedNodes: prop.expandedOrder.length,
    collisions: prop.verification.collisionFree ? 0 : 1,
  });

  const debateLog: DebateEntry[] = [];

  // Handle Infeasible Case Immediately & Honestly
  if (![efficiencyInitial, safetyInitial, ...additionalProposals].some((proposal) => proposal.verification.valid)) {
    debateLog.push({
      id: 'prop-eff-fail',
      phase: 'proposals',
      roundNumber: 1,
      roundLabel: 'ROUND 01 — INITIAL PROPOSALS',
      roundCode: 'R01.E',
      timestampLabel: 'T+00.3s',
      speaker: 'efficiency',
      speakerLabel: 'Efficiency Agent',
      associatedAgent: 'efficiency',
      claimType: 'PROPOSAL FAILED',
      headline: `A* exhausted ${efficiencyInitial.expandedOrder.length} reachable nodes without reaching ${formatCoord(grid.goal)}`,
      body: `Starting from ${formatCoord(grid.start)}, all orthogonal frontiers terminated against solid obstacle partitions. No valid shortest path connects ${formatCoord(grid.start)} to ${formatCoord(grid.goal)}.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [
        { label: 'Reachable Nodes', value: String(efficiencyInitial.expandedOrder.length), tone: 'warning' },
        { label: 'Feasibility', value: 'BLOCKED', tone: 'error' },
      ],
      verificationRecord: makeVerificationRecord(efficiencyInitial, 'A* Initial Proposal'),
    });

    debateLog.push({
      id: 'prop-saf-fail',
      phase: 'proposals',
      roundNumber: 1,
      roundLabel: 'ROUND 01 — INITIAL PROPOSALS',
      roundCode: 'R01.S',
      timestampLabel: 'T+00.6s',
      speaker: 'safety',
      speakerLabel: 'Safety Agent',
      associatedAgent: 'safety',
      claimType: 'PROPOSAL FAILED',
      headline: `Weighted Dijkstra confirmed full sector isolation across ${safetyInitial.expandedOrder.length} nodes`,
      body: `No clearance-safe or minimum-width corridor connects ${formatCoord(grid.start)} to ${formatCoord(grid.goal)}. Obstacle layout forms an unbroken containment boundary.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [
        { label: 'Nodes Scanned', value: String(safetyInitial.expandedOrder.length), tone: 'warning' },
        { label: 'Clearance Corridor', value: 'NONE', tone: 'error' },
      ],
      verificationRecord: makeVerificationRecord(safetyInitial, 'W-Dijkstra Initial Proposal'),
    });

    additionalProposals.forEach((proposal, index) => debateLog.push({
      id: `prop-extra-fail-${index}`, phase: 'proposals', roundNumber: 1,
      roundLabel: 'ROUND 01 — INITIAL PROPOSALS', roundCode: `R01.${index + 3}`,
      timestampLabel: 'Planner pass', speaker: proposal.agent === 'safety' ? 'safety' : 'efficiency',
      speakerLabel: proposal.label.replace(' (Initial)', ''),
      associatedAgent: proposal.agent === 'safety' ? 'safety' : 'efficiency',
      claimType: 'PROPOSAL FAILED', headline: `${proposal.label}: no eligible route`,
      body: `${proposal.algorithm} expanded ${proposal.expandedOrder.length} nodes without a valid route to ${formatCoord(grid.goal)}.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [{ label: 'Expanded', value: String(proposal.expandedOrder.length) }],
      verificationRecord: makeVerificationRecord(proposal, proposal.label),
    }));

    debateLog.push({
      id: 'ver-fail',
      phase: 'verification',
      roundNumber: 1,
      roundLabel: 'ROUND 01 — INITIAL PROPOSALS',
      roundCode: 'V01.0',
      timestampLabel: 'T+00.9s',
      speaker: 'verifier',
      speakerLabel: 'Verification Engine',
      claimType: 'DETERMINISTIC AUDIT',
      headline: 'Zero feasible trajectories passed boundary and collision validation',
      body: `Both candidate proposals returned empty routes between ${formatCoord(grid.start)} and ${formatCoord(grid.goal)}. Debate arbitration is halted to prevent invalid path selection.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [
        { label: 'Valid Candidates', value: `0 / ${participantCount}`, tone: 'error' },
        { label: 'Baseline Valid', value: 'NO', tone: 'error' },
      ],
      verificationRecord: {
        label: 'Sector Connectivity Gate',
        valid: false,
        distance: null,
        minClearance: null,
        weightedCost: null,
        expandedNodes:
          efficiencyInitial.expandedOrder.length + safetyInitial.expandedOrder.length,
        collisions: 0,
      },
    });

    return {
      runId,
      mode: 'algorithm_demo',
      participantCount,
      gridSnapshot: grid,
      priorities: { ...priorities },
      clearanceMap,
      efficiencyInitial,
      safetyInitial,
      additionalProposals,
      revisedProposal: null,
      baselineProposal,
      selectedProposal: null,
      debateLog,
      verdict: {
        feasible: false,
        selectedProposalId: null,
        selectedAgent: null,
        selectedLabel: 'No Feasible Proposal Found',
        rationaleHeadline: 'No feasible proposal satisfies map connectivity constraints',
        rationaleBody: `All ${participantCount} planner passes confirmed ${formatCoord(grid.goal)} is unreachable from ${formatCoord(grid.start)}. The deterministic gate blocked route selection.`,
        deterministicCheckPassed: false,
        scores: [],
      },
      comparison: {
        outcome: 'infeasible',
        summaryHeadline: 'Infeasible Scenario — All Planners & Baseline Confirmed Unreachable',
        summaryDetail:
          'Deterministic path verification prevented invalid route claims across both the multi-agent arena and single-agent baseline.',
        distanceDelta: null,
        weightedCostDelta: null,
        minClearanceDelta: null,
        meanClearanceDelta: null,
        tightCellsDelta: null,
        compositeScoreDelta: null,
        multiAgentComposite: null,
        baselineComposite: null,
      },
    };
  }

  // Both agents found valid paths
  const effM = efficiencyInitial.metrics!;
  const safM = safetyInitial.metrics!;
  const identicalInitial =
    pathsAreIdentical(efficiencyInitial.path, safetyInitial.path) ||
    (effM.distance === safM.distance &&
      effM.tightCellsCount === safM.tightCellsCount &&
      Math.abs(effM.weightedCost - safM.weightedCost) < 0.25);
  const topChokepoints = efficiencyInitial.chokepoints.slice(0, 3);
  const safMidCoord =
    safetyInitial.path && safetyInitial.path.length > 2
      ? safetyInitial.path[Math.floor(safetyInitial.path.length / 2)]
      : grid.goal;
  const effMidCoord =
    efficiencyInitial.path && efficiencyInitial.path.length > 2
      ? efficiencyInitial.path[Math.floor(efficiencyInitial.path.length / 2)]
      : grid.goal;
  const safetyWeight = 100 - priorities.efficiencyWeight;
  const distDiff = safM.distance - effM.distance;
  const distOverheadPct = Math.round((distDiff / Math.max(1, effM.distance)) * 100);
  const chokeLabels = topChokepoints.map(formatCoord).join(', ');

  // ROUND 01 — INITIAL PROPOSALS
  debateLog.push({
    id: 'prop-eff',
    phase: 'proposals',
    roundNumber: 1,
    roundLabel: 'ROUND 01 — INITIAL PROPOSALS',
    roundCode: 'R01.E',
    timestampLabel: 'T+00.4s',
    speaker: 'efficiency',
    speakerLabel: 'Efficiency Agent',
    associatedAgent: 'efficiency',
    claimType: 'INITIAL PROPOSAL',
    headline: `Shortest orthogonal route locked at ${effM.distance} steps via A*`,
    body: `Manhattan-guided A* resolved ${formatCoord(grid.start)} to ${formatCoord(grid.goal)} via ${formatCoord(effMidCoord)}, expanding ${effM.nodesExpanded} nodes with ${effM.turnsCount} directional turns. Total clearance-weighted cost stands at ${effM.weightedCost}.`,
    citedCoords: [grid.start, effMidCoord, grid.goal],
    evidenceMetrics: [
      { label: 'Distance', value: `${effM.distance} steps`, tone: 'positive' },
      {
        label: 'Min Clearance',
        value: `${effM.minClearance} cell${effM.minClearance === 1 ? '' : 's'}`,
        tone: effM.minClearance <= 1 ? 'warning' : 'positive',
      },
      { label: 'Expanded', value: `${effM.nodesExpanded} nodes`, tone: 'neutral' },
    ],
    verificationRecord: makeVerificationRecord(efficiencyInitial, 'A* Initial Proposal'),
  });

  debateLog.push({
    id: 'prop-saf',
    phase: 'proposals',
    roundNumber: 1,
    roundLabel: 'ROUND 01 — INITIAL PROPOSALS',
    roundCode: 'R01.S',
    timestampLabel: 'T+00.9s',
    speaker: 'safety',
    speakerLabel: 'Safety Agent',
    associatedAgent: 'safety',
    claimType: 'INITIAL PROPOSAL',
    headline: `Clearance-buffered route locked at ${safM.distance} steps via Weighted Dijkstra`,
    body: `Clearance-weighted search routed ${formatCoord(grid.start)} to ${formatCoord(grid.goal)} through open corridor ${formatCoord(safMidCoord)}, maintaining ${safM.meanClearance} mean clearance and ${safM.tightCellsCount} tight-space cell${safM.tightCellsCount === 1 ? '' : 's'} at weighted cost ${safM.weightedCost}.`,
    citedCoords: [grid.start, safMidCoord, grid.goal],
    evidenceMetrics: [
      { label: 'Distance', value: `${safM.distance} steps`, tone: 'neutral' },
      { label: 'Mean Clearance', value: `${safM.meanClearance} cells`, tone: 'positive' },
      {
        label: 'Tight Cells',
        value: String(safM.tightCellsCount),
        tone: safM.tightCellsCount === 0 ? 'positive' : 'warning',
      },
    ],
    verificationRecord: makeVerificationRecord(safetyInitial, 'W-Dijkstra Initial Proposal'),
  });

  additionalProposals.forEach((proposal, index) => {
    const m = proposal.metrics;
    debateLog.push({
      id: `prop-extra-${index}`, phase: 'proposals', roundNumber: 1,
      roundLabel: 'ROUND 01 — INITIAL PROPOSALS', roundCode: `R01.${index + 3}`,
      timestampLabel: 'Planner pass', speaker: proposal.agent === 'safety' ? 'safety' : 'efficiency', speakerLabel: proposal.label.replace(' (Initial)', ''),
      associatedAgent: proposal.agent === 'safety' ? 'safety' : 'efficiency', claimType: m ? 'INITIAL PROPOSAL' : 'PROPOSAL FAILED',
      headline: m ? `${proposal.label}: ${m.distance} steps, ${m.minClearance}c minimum clearance` : `${proposal.label}: no eligible route`,
      body: m ? `${proposal.algorithm} independently expanded ${m.nodesExpanded} nodes. Verification recorded ${m.weightedCost} weighted cost and ${m.turnsCount} turns.` : 'The independent planner pass returned no valid route.',
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: m ? [
        { label: 'Distance', value: `${m.distance} steps` },
        { label: 'Min Clearance', value: `${m.minClearance}c` },
        { label: 'Expanded', value: `${m.nodesExpanded}` },
      ] : [{ label: 'Route', value: 'UNAVAILABLE', tone: 'error' }],
      verificationRecord: makeVerificationRecord(proposal, proposal.label),
    });
  });

  let revisedProposal: AgentProposal | null = null;

  if (identicalInitial) {
    // Honest Consensus: do not force artificial debate or unnecessary revision
    debateLog.push({
      id: 'deb-r4-consensus',
      phase: 'debate',
      roundNumber: 4,
      roundLabel: 'ROUND 04 — REVISION',
      roundCode: 'R04.HOLD',
      timestampLabel: 'T+01.5s',
      speaker: 'safety',
      speakerLabel: 'Safety Agent',
      associatedAgent: 'safety',
      claimType: 'PROPOSAL RETAINED · CONSENSUS',
      headline: 'Both proposals converged identically — no revision warranted',
      body: `Verified geometry from ${formatCoord(grid.start)} through ${formatCoord(effMidCoord)} to ${formatCoord(grid.goal)} confirms the shortest ${effM.distance}-step route already sustains minimum clearance of ${effM.minClearance} cell${effM.minClearance === 1 ? '' : 's'} (mean ${effM.meanClearance}). Both agents retain their identical proposal without redundant detouring.`,
      citedCoords: [grid.start, effMidCoord, grid.goal],
      evidenceMetrics: [
        { label: 'Path Divergence', value: '0 cells', tone: 'positive' },
        { label: 'Revision Action', value: 'RETAINED', tone: 'neutral' },
      ],
      verificationRecord: makeVerificationRecord(efficiencyInitial, 'Converged Optimal Route'),
    });
  } else {
    // ROUND 02 — CHALLENGE
    debateLog.push({
      id: 'deb-r2-saf-challenge',
      phase: 'debate',
      roundNumber: 2,
      roundLabel: 'ROUND 02 — CHALLENGE',
      roundCode: 'R02.S',
      timestampLabel: 'T+01.6s',
      speaker: 'safety',
      speakerLabel: 'Safety Agent',
      associatedAgent: 'efficiency',
      claimType: 'CHALLENGE',
      headline: `Challenging Efficiency exposure across ${effM.tightCellsCount} obstacle-adjacent cell${effM.tightCellsCount === 1 ? '' : 's'}`,
      body:
        topChokepoints.length > 0
          ? `A* routes directly through narrow 1-cell clearance cells at ${chokeLabels} (min clearance ${effM.minClearance}c). Actuator drift or sensor latency in that corridor risks collision and inflates weighted hazard cost to ${effM.weightedCost}.`
          : `A* tracks closer to obstacle walls near ${formatCoord(effMidCoord)} (mean clearance ${effM.meanClearance} vs. ${safM.meanClearance}), compressing safety reaction margins across mid-sector transit.`,
      citedCoords: topChokepoints.length > 0 ? topChokepoints : [effMidCoord],
      evidenceMetrics: [
        {
          label: 'Eff. Tight Cells',
          value: String(effM.tightCellsCount),
          tone: effM.tightCellsCount > 0 ? 'warning' : 'positive',
        },
        { label: 'Saf. Tight Cells', value: String(safM.tightCellsCount), tone: 'positive' },
        {
          label: 'Target Clearance',
          value: `>= ${priorities.minClearanceTarget}c`,
          tone: effM.minClearance >= priorities.minClearanceTarget ? 'positive' : 'error',
        },
      ],
      verificationRecord: makeVerificationRecord(efficiencyInitial, 'Challenged A* Metrics'),
    });

    debateLog.push({
      id: 'deb-r2-eff-challenge',
      phase: 'debate',
      roundNumber: 2,
      roundLabel: 'ROUND 02 — CHALLENGE',
      roundCode: 'R02.E',
      timestampLabel: 'T+02.3s',
      speaker: 'efficiency',
      speakerLabel: 'Efficiency Agent',
      associatedAgent: 'safety',
      claimType: 'CHALLENGE',
      headline: `Challenging Safety detour penalty of +${distDiff} steps (+${distOverheadPct}%)`,
      body: `Weighted Dijkstra detours through ${formatCoord(safMidCoord)}, adding ${distDiff} extra travel steps and expanding ${safM.nodesExpanded} nodes versus ${effM.nodesExpanded} for A*. My corridor through ${formatCoord(topChokepoints[0] ?? effMidCoord)} is deterministically collision-free and reaches ${formatCoord(grid.goal)} sooner.`,
      citedCoords: [safMidCoord, topChokepoints[0] ?? effMidCoord],
      evidenceMetrics: [
        {
          label: 'Detour Overhead',
          value: `+${distOverheadPct}%`,
          tone: distOverheadPct > 25 ? 'warning' : 'neutral',
        },
        {
          label: 'Node Overhead',
          value: `+${Math.max(0, safM.nodesExpanded - effM.nodesExpanded)}`,
          tone: 'neutral',
        },
      ],
      verificationRecord: makeVerificationRecord(safetyInitial, 'Challenged W-Dijkstra Metrics'),
    });

    // ROUND 03 — REBUTTAL
    debateLog.push({
      id: 'deb-r3-eff-rebuttal',
      phase: 'debate',
      roundNumber: 3,
      roundLabel: 'ROUND 03 — REBUTTAL',
      roundCode: 'R03.E',
      timestampLabel: 'T+03.1s',
      speaker: 'efficiency',
      speakerLabel: 'Efficiency Agent',
      associatedAgent: 'efficiency',
      claimType: 'REBUTTAL',
      headline: `Defending ${effM.distance}-step trajectory on zero-collision proof and speed budget`,
      body: `Deterministic verification confirmed 0 obstacle collisions along ${formatCoord(topChokepoints[0] ?? effMidCoord)}. Under ${priorities.efficiencyWeight}% Efficiency weighting, sacrificing +${distDiff} steps (${distOverheadPct}% longer transit) imposes unnecessary energy and execution latency unless safety margins strictly mandate detouring.`,
      citedCoords: topChokepoints.length > 0 ? topChokepoints.slice(0, 2) : [effMidCoord],
      evidenceMetrics: [
        { label: 'Collisions', value: '0', tone: 'positive' },
        { label: 'Steps Saved', value: `${distDiff} steps`, tone: 'positive' },
        { label: 'Eff. Weight', value: `${priorities.efficiencyWeight}%`, tone: 'neutral' },
      ],
    });

    debateLog.push({
      id: 'deb-r3-saf-rebuttal',
      phase: 'debate',
      roundNumber: 3,
      roundLabel: 'ROUND 03 — REBUTTAL',
      roundCode: 'R03.S',
      timestampLabel: 'T+03.8s',
      speaker: 'safety',
      speakerLabel: 'Safety Agent',
      associatedAgent: 'safety',
      claimType: 'REBUTTAL',
      headline: `Defending perimeter buffer at ${formatCoord(safMidCoord)} on clearance penalty reduction`,
      body: `Zero nominal collisions ignore physical clearance margins. Routing around ${chokeLabels || formatCoord(effMidCoord)} cuts weighted hazard cost by ${Math.max(0, effM.weightedCost - safM.weightedCost).toFixed(1)} points and lifts mean obstacle clearance from ${effM.meanClearance} to ${safM.meanClearance} cells under ${safetyWeight}% Safety weighting.`,
      citedCoords: [safMidCoord, ...(topChokepoints.slice(0, 1))],
      evidenceMetrics: [
        {
          label: 'Hazard Cut',
          value: `-${Math.max(0, effM.weightedCost - safM.weightedCost).toFixed(1)}`,
          tone: 'positive',
        },
        { label: 'Mean Clearance', value: `${safM.meanClearance}c`, tone: 'positive' },
        { label: 'Saf. Weight', value: `${safetyWeight}%`, tone: 'neutral' },
      ],
    });

    // ROUND 04 — REVISION (Retain or Revise based on genuine distinct Pareto candidate)
    const revSearch =
      effM.tightCellsCount > safM.tightCellsCount && safetyWeight >= 40
        ? runAStar(grid, clearanceMap, 1.35)
        : runWeightedDijkstra(grid, clearanceMap, 1.15);

    const revAgent: 'efficiency' | 'safety' =
      effM.tightCellsCount > safM.tightCellsCount && safetyWeight >= 40 ? 'efficiency' : 'safety';

    const candidateRev = buildProposal(
      revAgent === 'efficiency' ? 'eff-r2' : 'saf-r2',
      revAgent,
      revAgent === 'efficiency'
        ? 'Efficiency Agent (Revised A*)'
        : 'Safety Agent (Revised W-Dijkstra)',
      revAgent === 'efficiency'
        ? 'A* · Clearance-Aware Revision'
        : 'Weighted Dijkstra · Trimmed Penalty',
      true,
      grid,
      clearanceMap,
      priorities.minClearanceTarget,
      revSearch
    );

    const metricsMatch = (a: AgentProposal['metrics'], b: AgentProposal['metrics']) =>
      Boolean(
        a &&
          b &&
          a.distance === b.distance &&
          a.tightCellsCount === b.tightCellsCount &&
          Math.abs(a.weightedCost - b.weightedCost) < 0.25
      );

    const isDistinctRevision =
      priorities.maxDebateRounds >= 2 &&
      candidateRev.verification.valid &&
      !pathsAreIdentical(candidateRev.path, efficiencyInitial.path) &&
      !pathsAreIdentical(candidateRev.path, safetyInitial.path) &&
      !metricsMatch(candidateRev.metrics, efficiencyInitial.metrics) &&
      !metricsMatch(candidateRev.metrics, safetyInitial.metrics);

    if (isDistinctRevision && candidateRev.metrics) {
      revisedProposal = candidateRev;
      const rm = candidateRev.metrics;
      const revMid =
        candidateRev.path && candidateRev.path.length > 2
          ? candidateRev.path[Math.floor(candidateRev.path.length / 2)]
          : grid.goal;
      debateLog.push({
        id: 'deb-r4-rev',
        phase: 'debate',
        roundNumber: 4,
        roundLabel: 'ROUND 04 — REVISION',
        roundCode: 'R04.REV',
        timestampLabel: 'T+04.6s',
        speaker: revAgent,
        speakerLabel: revAgent === 'efficiency' ? 'Efficiency Agent' : 'Safety Agent',
        associatedAgent: revAgent,
        claimType: 'REVISED PROPOSAL',
        headline:
          revAgent === 'efficiency'
            ? `Submitted clearance-aware A* revision (${rm.distance} steps, ${rm.tightCellsCount} tight cells)`
            : `Submitted trimmed-penalty Dijkstra revision (${rm.distance} steps, mean clearance ${rm.meanClearance})`,
        body:
          revAgent === 'efficiency'
            ? `Acknowledging verified chokepoint risk at ${chokeLabels || formatCoord(effMidCoord)}, I re-planned via ${formatCoord(revMid)}. Distance increased by only +${rm.distance - effM.distance} steps while lowering weighted hazard cost from ${effM.weightedCost} to ${rm.weightedCost}.`
            : `Responding to the +${distOverheadPct}% distance challenge, I trimmed proximity penalties through ${formatCoord(revMid)} to recover ${safM.distance - rm.distance} steps while sustaining ${rm.meanClearance} mean clearance.`,
        citedCoords: [revMid, ...(topChokepoints.slice(0, 1))],
        evidenceMetrics: [
          { label: 'Revised Dist', value: `${rm.distance} steps`, tone: 'positive' },
          { label: 'Weighted Cost', value: String(rm.weightedCost), tone: 'positive' },
          {
            label: 'Min Clearance',
            value: `${rm.minClearance}c`,
            tone: rm.minClearance >= priorities.minClearanceTarget ? 'positive' : 'warning',
          },
        ],
        verificationRecord: makeVerificationRecord(
          candidateRev,
          revAgent === 'efficiency' ? 'Revised A* Audit' : 'Revised W-Dijkstra Audit'
        ),
        triggersRevision: revAgent,
      });
    } else {
      const holdSpeaker: 'efficiency' | 'safety' =
        priorities.efficiencyWeight >= 50 ? 'efficiency' : 'safety';
      const holdProp = holdSpeaker === 'efficiency' ? efficiencyInitial : safetyInitial;
      debateLog.push({
        id: 'deb-r4-hold',
        phase: 'debate',
        roundNumber: 4,
        roundLabel: 'ROUND 04 — REVISION',
        roundCode: 'R04.HOLD',
        timestampLabel: 'T+04.5s',
        speaker: holdSpeaker,
        speakerLabel: holdSpeaker === 'efficiency' ? 'Efficiency Agent' : 'Safety Agent',
        associatedAgent: holdSpeaker,
        claimType: 'PROPOSAL RETAINED',
        headline:
          holdSpeaker === 'efficiency'
            ? 'Retaining initial A* proposal — no distinct Pareto compromise exists'
            : 'Retaining initial Weighted Dijkstra proposal — clearance floor cannot be relaxed',
        body:
          holdSpeaker === 'efficiency'
            ? `A secondary clearance-biased pass converged back onto existing topology around ${formatCoord(effMidCoord)}. Given ${priorities.efficiencyWeight}% Efficiency weighting, the verified ${effM.distance}-step proposal is retained unchanged.`
            : `Relaxing proximity weights routes back through tight cells at ${chokeLabels || formatCoord(effMidCoord)}. Given ${safetyWeight}% Safety weighting and clearance floor >= ${priorities.minClearanceTarget}c, the ${safM.distance}-step buffer is retained unchanged.`,
        citedCoords: topChokepoints.length > 0 ? topChokepoints.slice(0, 2) : [safMidCoord],
        evidenceMetrics: [
          { label: 'Revision Action', value: 'RETAINED', tone: 'neutral' },
          {
            label: 'Priority Alignment',
            value: `${holdSpeaker === 'efficiency' ? priorities.efficiencyWeight : safetyWeight}%`,
            tone: 'positive',
          },
        ],
        verificationRecord: makeVerificationRecord(holdProp, 'Final Locked Proposal'),
      });
    }

    // Final deterministic verification audit entry confirming all proposals ready for Judge
    debateLog.push({
      id: 'ver-final-audit',
      phase: 'verification',
      roundNumber: 4,
      roundLabel: 'ROUND 04 — REVISION',
      roundCode: 'V04.OK',
      timestampLabel: 'T+05.0s',
      speaker: 'verifier',
      speakerLabel: 'Verification Engine',
      claimType: 'VERIFICATION RECORD',
      headline: `${2 + additionalProposals.length + (revisedProposal ? 1 : 0)} candidate proposals evaluated against route constraints`,
      body: `Deterministic audit checked candidate trajectories between ${formatCoord(grid.start)} and ${formatCoord(grid.goal)}. Distance spread is ${effM.distance}–${safM.distance} steps for the two lead planners; every candidate retains its own verification record.`,
      citedCoords: topChokepoints.slice(0, 2),
      evidenceMetrics: [
        { label: 'Candidates Verified', value: `${[efficiencyInitial, safetyInitial, ...additionalProposals, ...(revisedProposal ? [revisedProposal] : [])].filter((p) => p.verification.valid).length} / ${2 + additionalProposals.length + (revisedProposal ? 1 : 0)}`, tone: 'positive' },
        { label: 'Collisions', value: '0', tone: 'positive' },
        { label: 'Rubric Split', value: `${priorities.efficiencyWeight}/${safetyWeight}`, tone: 'neutral' },
      ],
    });
  }

  additionalProposals.forEach((proposal, index) => {
    if (!proposal.metrics) return;
    const other = efficiencyInitial.metrics!;
    const own = proposal.metrics;
    const name = proposal.label.replace(' (Initial)', '');
    debateLog.push({
      id: `extra-challenge-${index}`, phase: 'debate', roundNumber: 2,
      roundLabel: 'ROUND 02 — CHALLENGE', roundCode: `R02.${index + 3}`,
      timestampLabel: 'Planner comparison', speaker: proposal.agent === 'safety' ? 'safety' : 'efficiency', speakerLabel: name,
      associatedAgent: 'efficiency', claimType: 'EVIDENCE COMPARISON',
      headline: `${name} compares clearance and distance with the A* route`,
      body: `Verified results: ${own.distance} versus ${other.distance} steps; ${own.meanClearance} versus ${other.meanClearance} mean clearance. This is a deterministic planner comparison in demo mode.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [
        { label: 'Distance Δ', value: `${own.distance - other.distance} steps` },
        { label: 'Clearance Δ', value: `${(own.meanClearance - other.meanClearance).toFixed(2)}c` },
      ],
      verificationRecord: makeVerificationRecord(proposal, name),
    });
    debateLog.push({
      id: `extra-rebuttal-${index}`, phase: 'debate', roundNumber: 3,
      roundLabel: 'ROUND 03 — REBUTTAL', roundCode: `R03.${index + 3}`,
      timestampLabel: 'Planner comparison', speaker: 'efficiency', speakerLabel: 'Efficiency Agent',
      associatedAgent: proposal.agent === 'safety' ? 'safety' : 'efficiency', claimType: 'EVIDENCE RESPONSE',
      headline: `A* route responds to ${name}'s verified trade-off`,
      body: `The A* route keeps ${other.distance} steps and ${other.minClearance}c minimum clearance. ${name} offers ${own.distance} steps and ${own.minClearance}c. The judge score will weigh the recorded metrics against mission priorities.`,
      citedCoords: [grid.start, grid.goal],
      evidenceMetrics: [
        { label: 'A* Steps', value: String(other.distance) },
        { label: `${name} Steps`, value: String(own.distance) },
      ],
    });
  });
  debateLog.sort((a, b) => a.roundNumber - b.roundNumber);

  // Phase 4: Judge Agent Evaluation & Deterministic Final Gate
  const allCandidates: AgentProposal[] = [efficiencyInitial, safetyInitial, ...additionalProposals];
  if (revisedProposal) allCandidates.push(revisedProposal);

  const scores = scoreCandidates(allCandidates, priorities);
  const sortedScores = [...scores]
    .filter((s) => s.feasible)
    .sort((a, b) => {
      if (Math.abs(b.compositeScore - a.compositeScore) > 0.05) {
        return b.compositeScore - a.compositeScore;
      }
      // Tie-break by user's dominant weight
      if (priorities.efficiencyWeight > 50) return b.efficiencyScore - a.efficiencyScore;
      return b.safetyScore - a.safetyScore;
    });

  const winnerScore = sortedScores[0];
  const selectedProposal = allCandidates.find((c) => c.id === winnerScore.proposalId)!;
  const selM = selectedProposal.metrics!;
  const runnerUp = sortedScores[1];

  const deterministicCheckPassed = selectedProposal.verification.valid;

  const rationaleHeadline = `${selectedProposal.label} selected with composite score ${winnerScore.compositeScore}/100`;
  const rationaleBody = identicalInitial
    ? `Both agents converged on the same optimal ${selM.distance}-step path (mean clearance ${selM.meanClearance}, 0 collisions). Deterministic check confirmed full compliance with mission constraints.`
    : `Under the ${priorities.efficiencyWeight}% Efficiency / ${safetyWeight}% Safety weighting (clearance target >= ${priorities.minClearanceTarget}), ${selectedProposal.label} achieved ${winnerScore.compositeScore} vs. ${runnerUp ? `${runnerUp.compositeScore} for ${runnerUp.label}` : 'no runner-up'}. Verified route spans ${selM.distance} steps with ${selM.minClearance}-cell minimum clearance and ${selM.tightCellsCount} tight-space cell${selM.tightCellsCount === 1 ? '' : 's'}.`;

  // Phase 5: Honest Fair Evaluation vs. Single-Agent Baseline
  const baseScores = scoreCandidates([selectedProposal, baselineProposal], priorities);
  const multiScoreInPair = baseScores[0].compositeScore;
  const baseScoreInPair = baseScores[1].compositeScore;
  const baseM = baselineProposal.metrics!;

  const distanceDelta = selM.distance - baseM.distance;
  const weightedCostDelta = Number((selM.weightedCost - baseM.weightedCost).toFixed(1));
  const minClearanceDelta = selM.minClearance - baseM.minClearance;
  const meanClearanceDelta = Number((selM.meanClearance - baseM.meanClearance).toFixed(2));
  const tightCellsDelta = selM.tightCellsCount - baseM.tightCellsCount;
  const compositeScoreDelta = Number((multiScoreInPair - baseScoreInPair).toFixed(1));

  let outcome: BaselineComparison['outcome'];
  let summaryHeadline: string;
  let summaryDetail: string;

  if (pathsAreIdentical(selectedProposal.path, baselineProposal.path) || Math.abs(compositeScoreDelta) < 1.5) {
    outcome = 'baseline_parity';
    summaryHeadline = 'Parity Reached — Single-Agent Planning Achieved Equivalent Utility';
    summaryDetail =
      'On this map and priority configuration, collaborative debate confirmed the same quality frontier as the conventional single-agent baseline. Multi-agent debate still added explicit clearance auditing and explainable justification.';
  } else if (compositeScoreDelta > 0) {
    outcome = 'debate_improved';
    summaryHeadline = `Multi-Agent Debate Outperformed Baseline (+${compositeScoreDelta} Rubric Points)`;
    summaryDetail =
      selectedProposal.agent === 'safety'
        ? `Structured debate caught ${baseM.tightCellsCount} tight-clearance risk cell${baseM.tightCellsCount === 1 ? '' : 's'} overlooked by the single-agent baseline, cutting weighted hazard cost by ${Math.abs(weightedCostDelta).toFixed(1)} points while honoring the ${safetyWeight}% Safety priority.`
        : `Adversarial verification yielded a superior priority-aligned route (${selM.distance} steps vs. baseline ${baseM.distance} steps, mean clearance ${selM.meanClearance} vs. ${baseM.meanClearance}).`;
  } else {
    outcome = 'baseline_faster_tradeoff';
    summaryHeadline = 'Baseline Matched or Exceeded Composite Score — Trade-Off Logged';
    summaryDetail =
      'The static single-agent bias happened to align closely with this specific priority split. RoboDebate reports this honestly rather than forcing a predetermined multi-agent win.';
  }

  return {
    runId,
    mode: 'algorithm_demo',
    participantCount,
    gridSnapshot: grid,
    priorities: { ...priorities },
    clearanceMap,
    efficiencyInitial,
    safetyInitial,
    additionalProposals,
    revisedProposal,
    baselineProposal,
    selectedProposal,
    debateLog,
    verdict: {
      feasible: true,
      selectedProposalId: selectedProposal.id,
      selectedAgent: selectedProposal.agent === 'safety' ? 'safety' : 'efficiency',
      selectedLabel: selectedProposal.label,
      rationaleHeadline,
      rationaleBody,
      deterministicCheckPassed,
      scores,
    },
    comparison: {
      outcome,
      summaryHeadline,
      summaryDetail,
      distanceDelta,
      weightedCostDelta,
      minClearanceDelta,
      meanClearanceDelta,
      tightCellsDelta,
      compositeScoreDelta,
      multiAgentComposite: multiScoreInPair,
      baselineComposite: baseScoreInPair,
    },
  };
}
