import { useMemo } from 'react';
import { motion } from 'motion/react';
import {
  ArrowRight,
  Check,
  Crosshair,
  RotateCcw,
  Shield,
  X,
  Zap,
} from 'lucide-react';
import type {
  AgentProposal,
  RouteFocus,
  SimulationResult,
} from '../../types/simulation';
import { formatCoord } from '../../engine/pathfinding';
import { RobotPreviewIcon } from '../TacticalRobots';

const EFFICIENCY_STEPS = [
  'Initialising A* search.',
  'Scanning navigation grid.',
  'Calculating Manhattan heuristic.',
  'Expanding candidate nodes.',
  'Evaluating shortest path.',
  'Constructing proposed route.',
  'Proposal locked.',
] as const;

const SAFETY_STEPS = [
  'Initialising weighted Dijkstra.',
  'Analysing obstacle distribution.',
  'Calculating clearance penalties.',
  'Evaluating alternative routes.',
  'Comparing safety costs.',
  'Constructing proposed route.',
  'Proposal locked.',
] as const;

interface AgentCommandCentreProps {
  simulation: SimulationResult;
  analysisProgress: number;
  routeFocus: RouteFocus;
  onChangeRouteFocus: (focus: RouteFocus) => void;
  onReplayAnalysis: () => void;
  onProceedToDebate: () => void;
}

function getAgentAnalysisDetails(
  role: 'efficiency' | 'safety',
  proposal: AgentProposal,
  otherProposal: AgentProposal,
  minClearanceTarget: number
) {
  const m = proposal.metrics;
  const om = otherProposal.metrics;

  if (!proposal.verification.valid || !m) {
    return {
      objective:
        role === 'efficiency'
          ? 'Minimize orthogonal travel steps using Manhattan heuristic'
          : 'Maximize obstacle clearance and minimize proximity hazard cost',
      routeSummary: 'No valid trajectory reached Goal',
      characteristics: `Exhausted ${proposal.expandedOrder.length} reachable nodes against obstacle containment.`,
      strengths: 'Deterministic termination prevented hallucinated or colliding paths.',
      weaknesses: 'Target sector is completely isolated by solid obstacles.',
    };
  }

  if (role === 'efficiency') {
    const stepLead = om ? om.distance - m.distance : 0;
    return {
      objective: 'Minimize orthogonal travel steps via Manhattan-guided A*',
      routeSummary: `${m.distance} steps · ${m.turnsCount} turns · ${m.minClearance}c min clr`,
      characteristics:
        stepLead > 0
          ? `Direct corridor saving ${stepLead} step${stepLead === 1 ? '' : 's'} vs Safety proposal.`
          : 'Shortest feasible corridor on open geometry.',
      strengths: `Lowest travel distance (${m.distance} steps) with lean ${m.nodesExpanded}-node search footprint.`,
      weaknesses:
        m.tightCellsCount > 0
          ? `Traverses ${m.tightCellsCount} tight 1-cell obstacle margin${m.tightCellsCount === 1 ? '' : 's'} (cost ${m.weightedCost.toFixed(1)}).`
          : m.minClearance < minClearanceTarget
          ? `Falls below ${minClearanceTarget}c target clearance buffer.`
          : 'No tight-space clearance compromises detected on this map.',
    };
  }

  const hazardSaved = om ? Math.max(0, om.weightedCost - m.weightedCost) : 0;
  const extraSteps = om ? Math.max(0, m.distance - om.distance) : 0;
  return {
    objective: 'Maximize obstacle clearance via Weighted Dijkstra cost field',
    routeSummary: `${m.distance} steps · ${m.meanClearance}c mean clr · ${m.tightCellsCount} tight`,
    characteristics:
      hazardSaved > 0.1
        ? `Buffered perimeter reducing weighted hazard cost by ${hazardSaved.toFixed(1)} pts.`
        : 'Matches shortest path while maintaining full clearance margins.',
    strengths: `Mean clearance ${m.meanClearance}c with ${m.tightCellsCount} tight-space cell${m.tightCellsCount === 1 ? '' : 's'} (cost ${m.weightedCost.toFixed(1)}).`,
    weaknesses:
      extraSteps > 0
        ? `Adds +${extraSteps} step${extraSteps === 1 ? '' : 's'} detour and expands ${m.nodesExpanded} nodes.`
        : 'Higher node expansion overhead to verify full clearance field.',
  };
}

export function AgentCommandCentre({
  simulation,
  analysisProgress,
  routeFocus,
  onChangeRouteFocus,
  onReplayAnalysis,
  onProceedToDebate,
}: AgentCommandCentreProps) {
  const clamped = Math.max(0, Math.min(1, analysisProgress));
  const isComplete = clamped >= 0.999;

  const effProp = simulation.efficiencyInitial;
  const safProp = simulation.safetyInitial;
  const baseProp = simulation.baselineProposal;

  const effStepIdx = Math.min(EFFICIENCY_STEPS.length - 1, Math.floor(clamped * EFFICIENCY_STEPS.length));
  const safStepIdx = Math.min(SAFETY_STEPS.length - 1, Math.floor(clamped * SAFETY_STEPS.length));

  const liveEffNodes = isComplete
    ? effProp.expandedOrder.length
    : Math.max(1, Math.round(effProp.expandedOrder.length * clamped));
  const liveSafNodes = isComplete
    ? safProp.expandedOrder.length
    : Math.max(1, Math.round(safProp.expandedOrder.length * clamped));

  const liveEffPathLen = effProp.metrics
    ? isComplete
      ? effProp.metrics.distance
      : Math.max(1, Math.round(effProp.metrics.distance * Math.min(1, clamped * 1.15)))
    : null;
  const liveSafPathLen = safProp.metrics
    ? isComplete
      ? safProp.metrics.distance
      : Math.max(1, Math.round(safProp.metrics.distance * Math.min(1, clamped * 1.15)))
    : null;

  const effDetails = useMemo(
    () =>
      getAgentAnalysisDetails(
        'efficiency',
        effProp,
        safProp,
        simulation.priorities.minClearanceTarget
      ),
    [effProp, safProp, simulation.priorities.minClearanceTarget]
  );

  const safDetails = useMemo(
    () =>
      getAgentAnalysisDetails(
        'safety',
        safProp,
        effProp,
        simulation.priorities.minClearanceTarget
      ),
    [safProp, effProp, simulation.priorities.minClearanceTarget]
  );

  const agentCards = [
    {
      role: 'efficiency' as const,
      title: 'EFFICIENCY AGENT',
      algo: 'A* SEARCH',
      accent: '#F7B955',
      prop: effProp,
      steps: EFFICIENCY_STEPS,
      stepIdx: effStepIdx,
      liveNodes: liveEffNodes,
      livePathLen: liveEffPathLen,
      details: effDetails,
      Icon: Zap,
    },
    {
      role: 'safety' as const,
      title: 'SAFETY AGENT',
      algo: 'WEIGHTED DIJKSTRA',
      accent: '#9BC5AC',
      prop: safProp,
      steps: SAFETY_STEPS,
      stepIdx: safStepIdx,
      liveNodes: liveSafNodes,
      livePathLen: liveSafPathLen,
      details: safDetails,
      Icon: Shield,
    },
  ];

  return (
    <div className="space-y-3" data-testid="stage-analysis-panel">
      {/* Command Centre Header Strip */}
      <div className="p-2.5 bg-[#090909] border border-[#3A3026] flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#C8B99F]">
            PLANNER RUN · {simulation.participantCount ?? 2} ROUTE STRATEGIES ·{' '}
            {simulation.mode === 'live_debate'
              ? 'LIVE AI DEBATE'
              : simulation.mode === 'server_preview'
              ? 'SERVER PREVIEW'
              : 'LOCAL DEMO'}
          </div>
          <div className="text-[11px] font-mono text-[#9C8C76] tabular-nums">
            {isComplete
              ? 'PROPOSALS VERIFIED · READY TO COMPARE'
              : `REPLAYING SEARCH VISUALIZATION · ${Math.round(clamped * 100)}%`}
          </div>
        </div>
        {simulation.mode !== 'live_debate' && (
          <button
            type="button"
            onClick={onReplayAnalysis}
            className="h-7 px-2 bg-[#191715] hover:bg-[#29241F] border border-[#554633] hover:border-[#F7B955] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center gap-1 shrink-0 cursor-pointer"
          >
            <RotateCcw className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
            <span>Replay Analysis</span>
          </button>
        )}
      </div>

      {/* Side-by-Side Dual Independent Agent Identity Panels */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        {agentCards.map((agent) => {
          const isFocused = routeFocus === agent.role;
          const m = agent.prop.metrics;
          const statusLabel = !isComplete
            ? 'ANALYSING'
            : agent.prop.verification.valid
            ? 'PROPOSAL LOCKED'
            : 'NO PATH';
          const statusColor = !isComplete
            ? agent.accent
            : agent.prop.verification.valid
            ? '#7AD7A6'
            : '#FF8B83';

          return (
            <section
              key={agent.role}
              aria-label={`${agent.title} — ${agent.algo}`}
              className={`bg-[#090909] border rounded-[2px] flex flex-col overflow-hidden transition-colors ${
                isFocused ? 'border-[#F5EBD8]' : 'border-[#3A3026]'
              }`}
              style={{ borderTopWidth: '2px', borderTopColor: agent.accent }}
            >
              {/* Identity Header */}
              <div className="p-2.5 bg-[#141210] border-b border-[#2B251F] space-y-1.5">
                <div className="flex items-center justify-between gap-1.5">
                  <span className="text-[9px] font-mono uppercase tracking-[0.08em] text-[#9C8C76]">
                    {agent.role === 'efficiency' ? 'UNIT 01' : 'UNIT 02'}
                  </span>
                  <span
                    className="text-[9px] font-mono font-semibold uppercase tracking-[0.06em] shrink-0"
                    style={{ color: statusColor }}
                  >
                    {statusLabel}
                  </span>
                </div>
                <div className="flex items-center gap-2 min-w-0">
                  <RobotPreviewIcon role={agent.role} size={48} />
                  <div className="min-w-0">
                    <div
                      className="text-[11px] font-mono font-semibold tracking-[0.04em] leading-tight"
                      style={{ color: agent.accent }}
                    >
                      {agent.title}
                    </div>
                    <div className="text-[9.5px] font-mono text-[#C8B99F] leading-tight mt-0.5">
                      {agent.algo}
                    </div>
                  </div>
                </div>
              </div>

              {/* Objective & Staged Operational Thinking Progression */}
              <div className="p-2.5 space-y-2 flex-1">
                <div className="text-[10px] text-[#C8B99F] leading-snug">
                  <span className="text-[#9C8C76] font-mono uppercase mr-1">OBJ:</span>
                  {agent.details.objective}
                </div>

                {/* Progress Bar */}
                <div className="space-y-1">
                  <div className="h-1 bg-[#080706] border border-[#2B251F] overflow-hidden">
                    <div
                      className="h-full transition-all duration-100"
                      style={{
                        width: `${Math.round(clamped * 100)}%`,
                        backgroundColor: agent.accent,
                      }}
                    />
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1.5 space-y-0.5">
                    {agent.steps.map((stepText, idx) => {
                      const done = idx < agent.stepIdx || isComplete;
                      const current = idx === agent.stepIdx && !isComplete;
                      const isLockedStep = idx === agent.steps.length - 1;
                      const displayLabel =
                        isLockedStep && isComplete && !agent.prop.verification.valid
                          ? 'No feasible corridor found.'
                          : stepText;
                      // Show compact rolling window during run, or key milestones once locked
                      if (!isComplete && Math.abs(idx - agent.stepIdx) > 2 && idx !== 0) {
                        return null;
                      }
                      if (isComplete && idx > 0 && idx < agent.steps.length - 2) {
                        return null;
                      }
                      return (
                        <div
                          key={stepText}
                          className={`flex items-center gap-1.5 text-[10px] font-mono leading-tight ${
                            current
                              ? 'text-[#F5EBD8]'
                              : done
                              ? 'text-[#C8B99F]'
                              : 'text-[#4B5860]'
                          }`}
                        >
                          <span
                            className="w-3 text-center shrink-0"
                            style={{
                              color: current
                                ? agent.accent
                                : done
                                ? '#7AD7A6'
                                : '#806B50',
                            }}
                          >
                            {done ? '✓' : current ? '›' : '·'}
                          </span>
                          <span className="truncate">{displayLabel}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Compact Technical Telemetry Grid */}
                <div className="grid grid-cols-2 gap-1.5 pt-0.5 text-[10px] font-mono tabular-nums">
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">NODES EXPLORED</span>
                    <span style={{ color: agent.accent }} className="font-semibold">
                      {agent.liveNodes}
                    </span>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">CANDIDATE LEN</span>
                    <span className="text-[#F5EBD8]">
                      {agent.livePathLen !== null ? `${agent.livePathLen} stp` : 'NONE'}
                    </span>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">CLEARANCE EST</span>
                    <span className="text-[#F5EBD8]">
                      {isComplete && m ? `${m.minClearance}c / ${m.meanClearance}c` : 'SCAN...'}
                    </span>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">WEIGHTED COST</span>
                    <span className="text-[#F5EBD8]">
                      {isComplete && m ? m.weightedCost.toFixed(1) : 'CALC...'}
                    </span>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">COMPUTE TIME</span>
                    <span className="text-[#C8B99F]">
                      {isComplete && m ? `${m.computeMs.toFixed(2)} ms` : '...'}
                    </span>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] px-2 py-1">
                    <span className="text-[9px] text-[#9C8C76] block">PROPOSAL</span>
                    <span
                      className={
                        !isComplete
                          ? 'text-[#C8B99F]'
                          : agent.prop.verification.valid
                          ? 'text-[#7AD7A6]'
                          : 'text-[#FF8B83]'
                      }
                    >
                      {!isComplete
                        ? 'PENDING'
                        : agent.prop.verification.valid
                        ? 'LOCKED'
                        : 'FAILED'}
                    </span>
                  </div>
                </div>
              </div>
            </section>
          );
        })}
      </div>

      {(simulation.additionalProposals?.length ?? 0) > 0 && (
        <section className="game-glass-panel p-3 space-y-2" aria-label="Additional robot proposals">
          <h3 className="text-[11px] font-semibold text-[#F5EBD8]">Additional robot routes</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {simulation.additionalProposals?.map((proposal, index) => (
              <div key={proposal.id} className="rounded-lg bg-[#080706] border border-[#806B50] p-2" style={{ borderLeft: `3px solid ${['#C7A5FF','#FF9BC4','#B4E584','#8DCBFF','#FFB38A','#8CE6DF'][index]}` }}>
                <div className="text-[11px] font-semibold text-[#F5EBD8]">{proposal.label.replace(' (Initial)', '')}</div>
                <div className="text-[10px] text-[#C8B99F]">{proposal.algorithm}</div>
                <div className="text-[10px] font-mono text-[#F5EBD8] mt-1">{proposal.metrics ? `${proposal.metrics.distance} steps · ${proposal.metrics.minClearance}c clearance` : 'No route found'}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Once Both Agents Finish: Proposal Comparison Table + Agent Decision Cards (No Winner Declared Yet) */}
      {isComplete && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="space-y-3"
        >
          {/* Side-by-Side Proposal Comparison Table */}
          <div className="bg-[#090909] border border-[#3A3026] overflow-hidden">
            <div className="px-3 py-2 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2">
              <span className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F5EBD8]">
                Proposal Comparison Table
              </span>
              <span className="text-[9px] font-mono uppercase text-[#9C8C76]">
                PRE-DEBATE · NO WINNER YET
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-[#3A3026] text-[10px] font-mono uppercase text-[#9C8C76]">
                    <th className="py-1.5 px-3 font-medium">Metric</th>
                    <th className="py-1.5 px-2 font-medium text-[#F7B955]">Eff (A*)</th>
                    <th className="py-1.5 px-2 font-medium text-[#9BC5AC]">Saf (WD)</th>
                    <th className="py-1.5 px-2 font-medium text-[#B7AA94]">Base</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#2B251F] text-[11px] font-mono tabular-nums">
                  {[
                    {
                      label: 'Distance',
                      eff: effProp.metrics ? `${effProp.metrics.distance} stp` : '—',
                      saf: safProp.metrics ? `${safProp.metrics.distance} stp` : '—',
                      base: baseProp.metrics ? `${baseProp.metrics.distance} stp` : '—',
                    },
                    {
                      label: 'Min Clearance',
                      eff: effProp.metrics ? `${effProp.metrics.minClearance}c` : '—',
                      saf: safProp.metrics ? `${safProp.metrics.minClearance}c` : '—',
                      base: baseProp.metrics ? `${baseProp.metrics.minClearance}c` : '—',
                    },
                    {
                      label: 'Weighted Cost',
                      eff: effProp.metrics ? effProp.metrics.weightedCost.toFixed(1) : '—',
                      saf: safProp.metrics ? safProp.metrics.weightedCost.toFixed(1) : '—',
                      base: baseProp.metrics ? baseProp.metrics.weightedCost.toFixed(1) : '—',
                    },
                    {
                      label: 'Expanded Nodes',
                      eff: String(effProp.expandedOrder.length),
                      saf: String(safProp.expandedOrder.length),
                      base: String(baseProp.expandedOrder.length),
                    },
                    {
                      label: 'Validity',
                      eff: effProp.verification.valid ? 'VALID' : 'INVALID',
                      saf: safProp.verification.valid ? 'VALID' : 'INVALID',
                      base: baseProp.verification.valid ? 'VALID' : 'INVALID',
                      isValidity: true,
                    },
                    {
                      label: 'Exec Time',
                      eff: effProp.metrics ? `${effProp.metrics.computeMs.toFixed(2)}ms` : '—',
                      saf: safProp.metrics ? `${safProp.metrics.computeMs.toFixed(2)}ms` : '—',
                      base: baseProp.metrics ? `${baseProp.metrics.computeMs.toFixed(2)}ms` : '—',
                    },
                  ].map((row) => (
                    <tr key={row.label}>
                      <td className="py-1.5 px-3 font-sans text-[11px] text-[#C8B99F]">
                        {row.label}
                      </td>
                      <td
                        className={`py-1.5 px-2 ${
                          row.isValidity
                            ? row.eff === 'VALID'
                              ? 'text-[#7AD7A6]'
                              : 'text-[#FF8B83]'
                            : 'text-[#F5EBD8]'
                        }`}
                      >
                        {row.eff}
                      </td>
                      <td
                        className={`py-1.5 px-2 ${
                          row.isValidity
                            ? row.saf === 'VALID'
                              ? 'text-[#7AD7A6]'
                              : 'text-[#FF8B83]'
                            : 'text-[#F5EBD8]'
                        }`}
                      >
                        {row.saf}
                      </td>
                      <td
                        className={`py-1.5 px-2 ${
                          row.isValidity
                            ? row.base === 'VALID'
                              ? 'text-[#7AD7A6]'
                              : 'text-[#FF8B83]'
                            : 'text-[#B7AA94]'
                        }`}
                      >
                        {row.base}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Agent Decision Cards */}
          <div className="space-y-2">
            {agentCards.map((agent) => {
              const isFocused = routeFocus === agent.role;
              const v = agent.prop.verification;
              return (
                <article
                  key={`decision-${agent.role}`}
                  className={`bg-[#090909] border p-3 space-y-2 transition-colors ${
                    isFocused ? 'border-[#F5EBD8]' : 'border-[#3A3026]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 pb-1.5 border-b border-[#2B251F]">
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className="w-2 h-2 shrink-0"
                        style={{ backgroundColor: agent.accent }}
                        aria-hidden="true"
                      />
                      <span className="text-[12px] font-semibold text-[#F5EBD8] truncate">
                        {agent.title} Decision Card
                      </span>
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 text-[10px] font-mono shrink-0 ${
                        v.valid
                          ? v.meetsClearanceTarget
                            ? 'text-[#7AD7A6]'
                            : 'text-[#F7B955]'
                          : 'text-[#FF8B83]'
                      }`}
                    >
                      {v.valid ? (
                        <Check className="w-3 h-3" aria-hidden="true" />
                      ) : (
                        <X className="w-3 h-3" aria-hidden="true" />
                      )}
                      <span>
                        {!v.valid
                          ? 'REJECTED'
                          : v.meetsClearanceTarget
                          ? 'VERIFIED · TARGET MET'
                          : 'VERIFIED · TIGHT'}
                      </span>
                    </span>
                  </div>

                  <div className="grid grid-cols-1 gap-1.5 text-[11px] leading-snug">
                    <div className="flex items-baseline justify-between gap-2 font-mono text-[10px] bg-[#080706] border border-[#2B251F] px-2 py-1">
                      <span className="text-[#9C8C76] uppercase">Proposed Route</span>
                      <span className="text-[#F5EBD8] truncate">
                        {formatCoord(simulation.gridSnapshot.start)} →{' '}
                        {formatCoord(simulation.gridSnapshot.goal)} ({agent.details.routeSummary})
                      </span>
                    </div>
                    <p className="text-[#C8B99F]">
                      <strong className="text-[#F5EBD8] font-medium">Characteristics: </strong>
                      {agent.details.characteristics}
                    </p>
                    <p className="text-[#C8B99F]">
                      <strong className="text-[#7AD7A6] font-medium">Strengths: </strong>
                      {agent.details.strengths}
                    </p>
                    <p className="text-[#C8B99F]">
                      <strong className="text-[#F7B955] font-medium">Trade-offs: </strong>
                      {agent.details.weaknesses}
                    </p>
                  </div>

                  <div className="pt-1 flex items-center justify-between gap-2">
                    <span className="text-[10px] font-mono text-[#9C8C76]">
                      {agent.prop.chokepoints.length > 0
                        ? `CHOKEPOINTS: ${agent.prop.chokepoints.slice(0, 2).map(formatCoord).join(', ')}`
                        : 'ZERO 1-CELL CHOKEPOINTS'}
                    </span>
                    <button
                      type="button"
                      onClick={() => onChangeRouteFocus(isFocused ? 'all' : agent.role)}
                      className={`h-7 px-2.5 border rounded-[2px] text-[10px] font-mono uppercase tracking-[0.05em] flex items-center gap-1.5 cursor-pointer transition-colors ${
                        isFocused
                          ? 'bg-[#29241F] border-[#F5EBD8] text-[#F5EBD8]'
                          : 'bg-[#080706] border-[#554633] text-[#C8B99F] hover:text-[#F5EBD8] hover:border-[#806B50]'
                      }`}
                    >
                      <Crosshair className="w-3 h-3" style={{ color: agent.accent }} aria-hidden="true" />
                      <span>{isFocused ? 'Showing Focused Route' : 'Inspect Route'}</span>
                    </button>
                  </div>
                </article>
              );
            })}
          </div>

          {/* Primary Stage Transition Action */}
          <button
            type="button"
            onClick={onProceedToDebate}
            className="w-full h-9 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <span>Proceed to Debate Chamber</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </motion.div>
      )}
    </div>
  );
}
