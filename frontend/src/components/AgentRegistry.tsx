import { useMemo } from 'react';
import { ArrowRight, Check, ShieldAlert } from 'lucide-react';
import type { MissionRecord } from '../types/simulation';
import { AgentGlyph } from './AgentGlyph';

interface AgentRegistryProps {
  records: MissionRecord[];
  onLaunchMissionLab: () => void;
}

export function AgentRegistry({
  records,
  onLaunchMissionLab,
}: AgentRegistryProps) {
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
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#0C1427]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Header */}
        <section className="flex flex-col md:flex-row md:items-end justify-between gap-3 border-b border-[#344766] pb-4">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#B7C6DD]">
              AUTONOMOUS UNIT SPECIFICATIONS · ROBODEBATE ROSTER
            </div>
            <h1 className="font-display text-[22px] font-semibold text-[#F4F6FB]">
              Agent Registry & Tactical Profiles
            </h1>
            <p className="text-[13px] text-[#B7C6DD] mt-1 max-w-3xl">
              Each planning agent operates with a strictly isolated objective function and deterministic pathfinder. All claims during cross-examination are audited against verified grid telemetry.
            </p>
          </div>
          <button
            type="button"
            onClick={onLaunchMissionLab}
            className="h-9 px-3.5 bg-[#FFC86A] hover:bg-[#FFDA91] text-[#081121] text-[12px] font-semibold rounded-[2px] flex items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
          >
            <span>Deploy Units in Mission Lab</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </section>

        {/* Three Primary Tactical Unit Dossiers */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {/* UNIT E-01: EFFICIENCY AGENT */}
          <article className="bg-[#17233C] border border-[#344766] flex flex-col">
            <div className="p-4 bg-[#14191D] border-b border-[#344766] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="efficiency" size={24} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#FFC86A]">
                      UNIT E-01 · SPEED OPTIMIZER
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F4F6FB]">
                      Efficiency Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#B7C6DD] bg-[#0C1427] border border-[#344766] px-2 py-0.5">
                  A* SEARCH
                </span>
              </div>
              <p className="text-[12px] text-[#B7C6DD] leading-relaxed">
                Minimizes total orthogonal step distance from origin to destination using an admissible Manhattan heuristic.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#0C1427] border border-[#344766] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#8EA4C2]">
                    ALGORITHM & COST FUNCTION
                  </div>
                  <div className="text-[#F4F6FB]">f(n) = g(n) + |x_n - x_g| + |y_n - y_g|</div>
                  <div className="text-[10px] text-[#B7C6DD]">
                    4-directional unit step cost; optional clearance-constrained A* during Round 2 revision.
                  </div>
                </div>

                {/* Live Archive Exploration Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Avg Dist</div>
                    <div className="text-[14px] font-semibold text-[#FFC86A]">
                      {unitTelemetry.effAvgDist}
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Avg Nodes</div>
                    <div className="text-[14px] font-semibold text-[#F4F6FB]">
                      {unitTelemetry.effAvgNodes}
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Verdicts</div>
                    <div className="text-[14px] font-semibold text-[#F4F6FB]">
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
                    <ul className="space-y-1 text-[#B7C6DD]">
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
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#FFC86A] mb-1">
                      TRADE-OFFS
                    </div>
                    <ul className="space-y-1 text-[#B7C6DD]">
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#FFC86A] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Hugs obstacle corners and traverses 1-cell chokepoints without penalty.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#FFC86A] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Susceptible to clearance violations under strict safety mandates.</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          </article>

          {/* UNIT S-02: SAFETY AGENT */}
          <article className="bg-[#17233C] border border-[#344766] flex flex-col">
            <div className="p-4 bg-[#14191D] border-b border-[#344766] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="safety" size={24} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#72E1CF]">
                      UNIT S-02 · CLEARANCE GUARDIAN
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F4F6FB]">
                      Safety Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#B7C6DD] bg-[#0C1427] border border-[#344766] px-2 py-0.5">
                  W-DIJKSTRA
                </span>
              </div>
              <p className="text-[12px] text-[#B7C6DD] leading-relaxed">
                Computes minimum-hazard trajectories over a Chebyshev obstacle-distance field to preserve generous navigation clearance.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#0C1427] border border-[#344766] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#8EA4C2]">
                    ALGORITHM & PROXIMITY FIELD
                  </div>
                  <div className="text-[#F4F6FB]">cost(c) = 1 + α · proximityPenalty(clr(c))</div>
                  <div className="text-[10px] text-[#B7C6DD]">
                    Penalizes 1-cell walls (+4.5) and 2-cell buffers (+1.4); supports compact revision if detour is excessive.
                  </div>
                </div>

                {/* Live Archive Safety-Cost Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Mean Clr</div>
                    <div className="text-[14px] font-semibold text-[#72E1CF]">
                      {unitTelemetry.safAvgClr}c
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Avg Nodes</div>
                    <div className="text-[14px] font-semibold text-[#F4F6FB]">
                      {unitTelemetry.safAvgNodes}
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Verdicts</div>
                    <div className="text-[14px] font-semibold text-[#F4F6FB]">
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
                    <ul className="space-y-1 text-[#B7C6DD]">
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
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#FFC86A] mb-1">
                      TRADE-OFFS
                    </div>
                    <ul className="space-y-1 text-[#B7C6DD]">
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#FFC86A] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Expands more search nodes and accepts longer detour distances.</span>
                      </li>
                      <li className="flex items-start gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-[#FFC86A] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>Can over-detour on wide-open maps unless moderated during rebuttal.</span>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>
            </div>
          </article>

          {/* UNIT J-00: JUDGE AGENT */}
          <article className="bg-[#17233C] border border-[#344766] flex flex-col">
            <div className="p-4 bg-[#14191D] border-b border-[#344766] space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <AgentGlyph role="judge" size={24} />
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#E6EFFF]">
                      UNIT J-00 · EVIDENCE ARBITER
                    </div>
                    <h2 className="font-display text-[17px] font-semibold text-[#F4F6FB]">
                      Judge Agent
                    </h2>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-[#7AD7A6] bg-[#0C1427] border border-[#344766] px-2 py-0.5">
                  VERIFIED GATE
                </span>
              </div>
              <p className="text-[12px] text-[#B7C6DD] leading-relaxed">
                Evaluates all verified initial and revised proposals against user mission weights without bias toward persuasion or verbosity.
              </p>
            </div>

            <div className="p-4 space-y-4 flex-1 flex flex-col justify-between">
              <div className="space-y-4">
                {/* Algorithmic Spec */}
                <div className="bg-[#0C1427] border border-[#344766] p-3 space-y-1.5 font-mono text-[11px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] text-[#8EA4C2]">
                    PRIORITY-AWARE SCORING RUBRIC
                  </div>
                  <div className="text-[#F4F6FB]">S = w_E · Eff + w_S · Saf - ClearancePen</div>
                  <div className="text-[10px] text-[#B7C6DD]">
                    Enforces deterministic bounds, adjacency, and zero-collision audit before issuing final verdict.
                  </div>
                </div>

                {/* Live Arbitration Metrics */}
                <div className="grid grid-cols-3 gap-1.5 font-mono tabular-nums">
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Audited</div>
                    <div className="text-[14px] font-semibold text-[#F4F6FB]">
                      {unitTelemetry.totalRuns}
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Revisions</div>
                    <div className="text-[14px] font-semibold text-[#FFC86A]">
                      {unitTelemetry.revisions}
                    </div>
                  </div>
                  <div className="bg-[#081121] border border-[#1E252A] p-2.5">
                    <div className="text-[9px] text-[#8EA4C2] uppercase">Halted</div>
                    <div className="text-[14px] font-semibold text-[#FF8B83]">
                      {unitTelemetry.rejectedRuns}
                    </div>
                  </div>
                </div>

                {/* Selection Protocols */}
                <div className="space-y-2.5 text-[12px]">
                  <div>
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#E6EFFF] mb-1">
                      ARBITRATION PROTOCOLS
                    </div>
                    <ul className="space-y-1.5 text-[#B7C6DD]">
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
        <section className="bg-[#17233C] border border-[#344766] p-4 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AgentGlyph role="baseline" size={22} className="shrink-0 mt-0.5" />
            <div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#A9BCD8]">
                  UNIT B-99 · REFERENCE BENCHMARK
                </span>
              </div>
              <h3 className="font-display text-[15px] font-semibold text-[#F4F6FB]">
                Single-Agent Baseline Planner
              </h3>
              <p className="text-[12px] text-[#B7C6DD] mt-0.5 max-w-3xl">
                Executes a single non-debating unweighted A* pass to quantify whether multi-agent adversarial review meaningfully reduces hazard exposure or merely matches conventional routing at higher latency.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3 text-[11px] font-mono text-[#A9BCD8] shrink-0">
            <span>NO DEBATE</span>
            <span aria-hidden="true" className="text-[#415574]">·</span>
            <span>LOW LATENCY</span>
            <span aria-hidden="true" className="text-[#415574]">·</span>
            <span>ZERO CLEARANCE AWARENESS</span>
          </div>
        </section>
      </div>
    </div>
  );
}
