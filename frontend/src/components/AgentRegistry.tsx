import { useMemo, useState } from 'react';
import { ArrowRight, Check, Plus, ShieldAlert, Trash2 } from 'lucide-react';
import type { MissionRecord } from '../types/simulation';
import type { Agent } from '../api/types';
import {
  pickModelProfile,
  type Capabilities,
  type ModelSelectionPreference,
  type PresetView,
} from '../api/mappers';
import { AgentGlyph } from './AgentGlyph';

interface AgentRegistryProps {
  records: MissionRecord[];
  onLaunchMissionLab: () => void;
  authenticated?: boolean;
  presets?: PresetView[];
  capabilities?: Capabilities | null;
  llmPreference?: ModelSelectionPreference;
  onCreatePreset?: (name: string, agent: Agent) => Promise<void>;
  onDeletePreset?: (id: string) => Promise<void>;
}

export function AgentRegistry({
  records,
  onLaunchMissionLab,
  authenticated = false,
  presets = [],
  capabilities,
  llmPreference,
  onCreatePreset,
  onDeletePreset,
}: AgentRegistryProps) {
  const [presetName, setPresetName] = useState('');
  const [presetObjective, setPresetObjective] = useState<Agent['objective']>('balanced');
  const [presetPlanner, setPresetPlanner] = useState<NonNullable<Agent['defaultPlanner']>>('astar');
  const [presetColor, setPresetColor] = useState('#F7B955');
  const [presetRoleDesc, setPresetRoleDesc] = useState('');
  const [busy, setBusy] = useState(false);
  const [presetError, setPresetError] = useState<string | null>(null);
  const unitTelemetry = useMemo(() => {
    const feasible = records.filter((r) => r.simulation.verdict.feasible);
    const fDiv = Math.max(1, feasible.length);

    let effNodesSum = 0;
    let effDistSum = 0;
    let effWins = 0;
    let safNodesSum = 0;
    let safCostSum = 0;
    let safClrSum = 0;
    let safWins = 0;
    let revisions = 0;

    for (const r of feasible) {
      const { efficiencyInitial, safetyInitial, verdict, revisedProposal } = r.simulation;
      effNodesSum += efficiencyInitial.expandedOrder.length;
      effDistSum += efficiencyInitial.metrics?.distance ?? 0;
      if (verdict.selectedAgent === 'efficiency') effWins++;

      safNodesSum += safetyInitial.expandedOrder.length;
      safCostSum += safetyInitial.metrics?.weightedCost ?? 0;
      safClrSum += safetyInitial.metrics?.meanClearance ?? 0;
      if (verdict.selectedAgent === 'safety') safWins++;

      if (revisedProposal) revisions++;
    }

    return {
      totalRuns: records.length,
      feasibleRuns: feasible.length,
      rejectedRuns: records.length - feasible.length,
      effAvgNodes: Math.round(effNodesSum / fDiv),
      effAvgDist: (effDistSum / fDiv).toFixed(1),
      effWins,
      safAvgNodes: Math.round(safNodesSum / fDiv),
      safAvgCost: (safCostSum / fDiv).toFixed(1),
      safAvgClr: (safClrSum / fDiv).toFixed(2),
      safWins,
      revisions,
    };
  }, [records]);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#090909]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Header */}
        <section className="flex flex-col md:flex-row md:items-end justify-between gap-3 border-b border-[#3A3026] pb-4">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#C8B99F]">
              AUTONOMOUS UNIT SPECIFICATIONS · ROBODEBATE ROSTER
            </div>
            <h1 className="font-display text-[22px] font-semibold text-[#F5EBD8]">
              Agent Registry & Tactical Profiles
            </h1>
            <p className="text-[13px] text-[#C8B99F] mt-1 max-w-3xl">
              Each planning agent operates with a strictly isolated objective function and deterministic pathfinder. All claims during cross-examination are audited against verified grid telemetry.
            </p>
          </div>
          <button
            type="button"
            onClick={onLaunchMissionLab}
            className="h-9 px-3.5 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[12px] font-semibold rounded-[2px] flex items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
          >
            <span>Deploy Units in Mission Lab</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </section>

        {/* Three Primary Tactical Unit Dossiers */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {/* UNIT E-01: EFFICIENCY AGENT */}
          <article className="bg-[#191715] border border-[#3A3026] flex flex-col">
            <div className="p-4 bg-[#141210] border-b border-[#3A3026] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="efficiency" size={88} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#F7B955]">
                      UNIT E-01 · SPEED OPTIMIZER
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F5EBD8]">
                      Efficiency Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#C8B99F] bg-[#090909] border border-[#3A3026] px-2 py-0.5">
                  A* SEARCH
                </span>
              </div>
              <p className="text-[12px] text-[#C8B99F] leading-relaxed">
                Minimizes total orthogonal step distance from origin to destination using an admissible Manhattan heuristic.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#9C8C76]">
                    ALGORITHM & COST FUNCTION
                  </div>
                  <div className="text-[#F5EBD8]">f(n) = g(n) + |x_n - x_g| + |y_n - y_g|</div>
                  <div className="text-[10px] text-[#C8B99F]">
                    4-directional unit step cost; optional clearance-constrained A* during Round 2 revision.
                  </div>
                </div>

                {/* Live Archive Exploration Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Avg Dist</div>
                    <div className="text-[14px] font-semibold text-[#F7B955]">
                      {unitTelemetry.effAvgDist}
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Avg Nodes</div>
                    <div className="text-[14px] font-semibold text-[#F5EBD8]">
                      {unitTelemetry.effAvgNodes}
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Verdicts</div>
                    <div className="text-[14px] font-semibold text-[#F5EBD8]">
                      {unitTelemetry.effWins}/{unitTelemetry.feasibleRuns}
                    </div>
                  </div>
                </div>

                {/* Strengths & Trade-offs */}
                <div className="space-y-2.5 text-[12px]">
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#7AD7A6] mb-1">
                      STRENGTHS
                    </div>
                    <ul className="space-y-1 text-[#C8B99F]">
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Guaranteed shortest orthogonal path with minimal node expansion.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Ideal under high-urgency dispatches where travel time dominates.</span>
                      </li>
                    </ul>
                  </div>
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F7B955] mb-1">
                      TRADE-OFFS
                    </div>
                    <ul className="space-y-1 text-[#C8B99F]">
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#F7B955] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Hugs obstacle corners and traverses 1-cell chokepoints without penalty.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#F7B955] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Susceptible to clearance violations under strict safety mandates.</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          </article>

          {/* UNIT S-02: SAFETY AGENT */}
          <article className="bg-[#191715] border border-[#3A3026] flex flex-col">
            <div className="p-4 bg-[#141210] border-b border-[#3A3026] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="safety" size={88} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#9BC5AC]">
                      UNIT S-02 · CLEARANCE GUARDIAN
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F5EBD8]">
                      Safety Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#C8B99F] bg-[#090909] border border-[#3A3026] px-2 py-0.5">
                  W-DIJKSTRA
                </span>
              </div>
              <p className="text-[12px] text-[#C8B99F] leading-relaxed">
                Computes minimum-hazard trajectories over a Chebyshev obstacle-distance field to preserve generous navigation clearance.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#9C8C76]">
                    ALGORITHM & PROXIMITY FIELD
                  </div>
                  <div className="text-[#F5EBD8]">cost(c) = 1 + α · proximityPenalty(clr(c))</div>
                  <div className="text-[10px] text-[#C8B99F]">
                    Penalizes 1-cell walls (+4.5) and 2-cell buffers (+1.4); supports compact revision if detour is excessive.
                  </div>
                </div>

                {/* Live Archive Safety-Cost Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Mean Clr</div>
                    <div className="text-[14px] font-semibold text-[#9BC5AC]">
                      {unitTelemetry.safAvgClr}c
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Avg Nodes</div>
                    <div className="text-[14px] font-semibold text-[#F5EBD8]">
                      {unitTelemetry.safAvgNodes}
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Verdicts</div>
                    <div className="text-[14px] font-semibold text-[#F5EBD8]">
                      {unitTelemetry.safWins}/{unitTelemetry.feasibleRuns}
                    </div>
                  </div>
                </div>

                {/* Strengths & Trade-offs */}
                <div className="space-y-2.5 text-[12px]">
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#7AD7A6] mb-1">
                      STRENGTHS
                    </div>
                    <ul className="space-y-1 text-[#C8B99F]">
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Eliminates tight-wall exposure and maximizes sensor margin in corridors.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Dramatically lowers weighted hazard cost across cluttered sectors.</span>
                      </li>
                    </ul>
                  </div>
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F7B955] mb-1">
                      TRADE-OFFS
                    </div>
                    <ul className="space-y-1 text-[#C8B99F]">
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#F7B955] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Expands more search nodes and accepts longer detour distances.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#F7B955] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Can over-detour on wide-open maps unless moderated during rebuttal.</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          </article>

          {/* UNIT J-00: JUDGE AGENT */}
          <article className="bg-[#191715] border border-[#3A3026] flex flex-col">
            <div className="p-4 bg-[#141210] border-b border-[#3A3026] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="judge" size={88} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#F2E4C6]">
                      UNIT J-00 · EVIDENCE ARBITER
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F5EBD8]">
                      Judge Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#7AD7A6] bg-[#090909] border border-[#3A3026] px-2 py-0.5">
                  VERIFIED GATE
                </span>
              </div>
              <p className="text-[12px] text-[#C8B99F] leading-relaxed">
                Evaluates all verified initial and revised proposals against user mission weights without bias toward persuasion or verbosity.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#9C8C76]">
                    PRIORITY-AWARE SCORING RUBRIC
                  </div>
                  <div className="text-[#F5EBD8]">S = w_E · Eff + w_S · Saf - ClearancePen</div>
                  <div className="text-[10px] text-[#C8B99F]">
                    Enforces deterministic bounds, adjacency, and zero-collision audit before issuing final verdict.
                  </div>
                </div>

                {/* Live Arbitration Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Audited</div>
                    <div className="text-[14px] font-semibold text-[#F5EBD8]">
                      {unitTelemetry.totalRuns}
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Revisions</div>
                    <div className="text-[14px] font-semibold text-[#F7B955]">
                      {unitTelemetry.revisions}
                    </div>
                  </div>
                  <div className="bg-[#080706] border border-[#2B251F] p-2.5">
                    <div className="text-[9px] text-[#9C8C76] uppercase">Halted</div>
                    <div className="text-[14px] font-semibold text-[#FF8B83]">
                      {unitTelemetry.rejectedRuns}
                    </div>
                  </div>
                </div>

                {/* Selection Protocols */}
                <div className="space-y-2.5 text-[12px]">
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F2E4C6] mb-1">
                      ARBITRATION PROTOCOLS
                    </div>
                    <ul className="space-y-1.5 text-[#C8B99F]">
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Evidence-based evaluation grounded exclusively in deterministic path metrics.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Priority-aware scoring dynamically shifts selection between speed and clearance.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <Check className="w-3.5 h-3.5 text-[#7AD7A6] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Rejects all proposals cleanly when obstacles isolate the destination.</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          </article>
        </section>

        {/* Reference Unit: Single-Agent Baseline */}
        <section className="bg-[#191715] border border-[#3A3026] p-4 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AgentGlyph role="baseline" size={22} className="shrink-0 mt-0.5" />
            <div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#B7AA94]">
                  UNIT B-99 · REFERENCE BENCHMARK
                </span>
              </div>
              <h3 className="font-display text-[15px] font-semibold text-[#F5EBD8]">
                Single-Agent Baseline Planner
              </h3>
              <p className="text-[12px] text-[#C8B99F] mt-0.5 max-w-3xl">
                Executes a single non-debating unweighted A* pass to quantify whether multi-agent adversarial review meaningfully reduces hazard exposure or merely matches conventional routing at higher latency.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3 text-[11px] font-mono text-[#B7AA94] shrink-0">
            <span>NO DEBATE</span>
            <span aria-hidden="true" className="text-[#554633]">·</span>
            <span>LOW LATENCY</span>
            <span aria-hidden="true" className="text-[#554633]">·</span>
            <span>ZERO CLEARANCE AWARENESS</span>
          </div>
        </section>

        {authenticated && (
          <section className="bg-[#191715] border border-[#3A3026]">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Saved Server Agent Presets
                </h2>
                <p className="text-[11px] text-[#C8B99F]">
                  Create persistent specialized agent configurations stored in MongoDB for multi-agent Mission Lab runs.
                </p>
              </div>
              <span className="text-[10px] font-mono text-[#9C8C76] tabular-nums">
                {presets.length} PRESETS
              </span>
            </div>

            <div className="p-4 grid grid-cols-1 lg:grid-cols-[1.2fr_1fr] gap-4">
              <div className="space-y-2">
                {presets.length === 0 ? (
                  <div className="p-4 bg-[#090909] border border-[#3A3026] text-[12px] font-mono text-[#9C8C76]">
                    No custom presets stored on server yet. Default Efficiency & Safety roster remains active.
                  </div>
                ) : (
                  presets.map((preset) => (
                    <div
                      key={preset.id}
                      className="p-3 bg-[#090909] border border-[#3A3026] flex items-center justify-between gap-3"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-2">
                          <span
                            className="w-2.5 h-2.5 inline-block shrink-0"
                            style={{ backgroundColor: preset.agent.color ?? '#F7B955' }}
                          />
                          <span className="text-[13px] font-semibold text-[#F5EBD8] truncate">
                            {preset.name}
                          </span>
                          <span className="text-[10px] font-mono text-[#9C8C76]">
                            rev {preset.revision}
                          </span>
                        </div>
                        <div className="text-[11px] font-mono text-[#C8B99F]">
                          {preset.agent.objective} · {preset.agent.defaultPlanner ?? 'astar'} ·{' '}
                          {preset.agent.modelProfile?.modelId ?? 'default'}
                        </div>
                      </div>
                      {onDeletePreset && (
                        <button
                          type="button"
                          onClick={async () => {
                            setPresetError(null);
                            try {
                              await onDeletePreset(preset.id);
                            } catch (err) {
                              setPresetError(err instanceof Error ? err.message : 'Delete failed');
                            }
                          }}
                          className="h-7 px-2 bg-[#141210] hover:bg-[#422526] border border-[#3A3026] text-[#FF8B83] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                        >
                          <Trash2 className="w-3 h-3" aria-hidden="true" />
                          <span>Delete</span>
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>

              {onCreatePreset && (
                <form
                  className="bg-[#090909] border border-[#3A3026] p-3.5 space-y-3"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (!presetName.trim() || busy) return;
                    setBusy(true);
                    setPresetError(null);
                    try {
                      const slug = presetName
                        .trim()
                        .toLowerCase()
                        .replace(/[^a-z0-9]+/g, '_')
                        .replace(/^_|_$/g, '');
                      const agent: Agent = {
                        schemaVersion: 1,
                        agentId: `agent_${slug || 'custom'}_${Date.now().toString(36)}`,
                        name: presetName.trim(),
                        color: presetColor,
                        objective: presetObjective,
                        objectiveParams: {},
                        defaultPlanner: presetPlanner,
                        allowedPlanners: capabilities?.planners?.length
                          ? capabilities.planners
                          : [presetPlanner],
                        plannerParams: {},
                        roleDescription: presetRoleDesc.trim(),
                        modelProfile: pickModelProfile(capabilities, llmPreference),
                      };
                      await onCreatePreset(presetName.trim(), agent);
                      setPresetName('');
                      setPresetRoleDesc('');
                    } catch (err) {
                      setPresetError(err instanceof Error ? err.message : 'Failed to save preset');
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F7B955]">
                    Create New Server Preset
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                      <span>NAME</span>
                      <input
                        type="text"
                        required
                        maxLength={80}
                        placeholder="Corner Guard"
                        value={presetName}
                        onChange={(e) => setPresetName(e.target.value)}
                        className="game-input w-full text-[12px]"
                      />
                    </label>
                    <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                      <span>HEX COLOR</span>
                      <input
                        type="color"
                        value={presetColor}
                        onChange={(e) => setPresetColor(e.target.value)}
                        className="game-input w-full py-1"
                      />
                    </label>
                    <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                      <span>OBJECTIVE</span>
                      <select
                        value={presetObjective}
                        onChange={(e) => setPresetObjective(e.target.value as Agent['objective'])}
                        className="game-input w-full text-[12px]"
                      >
                        {(capabilities?.objectives ?? ['shortest_path', 'safety', 'balanced', 'least_turns', 'fastest_travel', 'energy_efficiency']).map((obj) => (
                          <option key={obj} value={obj}>{obj}</option>
                        ))}
                      </select>
                    </label>
                    <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                      <span>PLANNER</span>
                      <select
                        value={presetPlanner}
                        onChange={(e) => setPresetPlanner(e.target.value as NonNullable<Agent['defaultPlanner']>)}
                        className="game-input w-full text-[12px]"
                      >
                        {(capabilities?.planners ?? ['astar', 'dijkstra', 'risk_astar', 'multiobj_astar', 'weighted_astar']).map((pl) => (
                          <option key={pl} value={pl}>{pl}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label className="block text-[10px] font-mono text-[#C8B99F] space-y-1">
                    <span>ROLE NOTE</span>
                    <input
                      type="text"
                      maxLength={240}
                      placeholder="Prefers wide low-risk clearances..."
                      value={presetRoleDesc}
                      onChange={(e) => setPresetRoleDesc(e.target.value)}
                      className="game-input w-full text-[12px]"
                    />
                  </label>
                  {presetError && (
                    <div className="text-[11px] font-mono text-[#FF8B83]">{presetError}</div>
                  )}
                  <button
                    type="submit"
                    disabled={busy}
                    className="h-8 px-3 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[11px] font-semibold rounded-[2px] flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                  >
                    <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>{busy ? 'Saving...' : 'Save Agent Preset'}</span>
                  </button>
                </form>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
