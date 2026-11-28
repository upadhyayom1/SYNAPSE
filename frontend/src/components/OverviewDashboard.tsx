import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Crosshair,
  Plus,
  X,
} from 'lucide-react';
import type {
  AppSection,
  MissionRecord,
  ScenarioPreset,
} from '../types/simulation';
import type { AggregateStats } from '../data/mockArchive';
import { AgentGlyph } from './AgentGlyph';

interface OverviewDashboardProps {
  records: MissionRecord[];
  stats: AggregateStats;
  presets: ScenarioPreset[];
  onCreateNewMission: () => void;
  onLaunchPreset: (preset: ScenarioPreset) => void;
  onInspectRecord: (recordId: string) => void;
  onOpenSection: (section: AppSection) => void;
}

function outcomeLabel(record: MissionRecord): { text: string; tone: string } {
  const { verdict, comparison } = record.simulation;
  if (!verdict.feasible) {
    return { text: 'INFEASIBLE', tone: 'text-[#D46D64]' };
  }
  switch (comparison.outcome) {
    case 'debate_improved':
      return { text: 'DEBATE IMPROVED', tone: 'text-[#65A982]' };
    case 'baseline_parity':
      return { text: 'BASELINE PARITY', tone: 'text-[#929DA1]' };
    case 'baseline_faster_tradeoff':
      return { text: 'TRADEOFF', tone: 'text-[#D69A43]' };
    default:
      return { text: 'VERIFIED', tone: 'text-[#65A982]' };
  }
}

export function OverviewDashboard({
  records,
  stats,
  presets,
  onCreateNewMission,
  onLaunchPreset,
  onInspectRecord,
  onOpenSection,
}: OverviewDashboardProps) {
  const totalAgentWins = Math.max(1, stats.efficiencyWins + stats.safetyWins);
  const effWinPct = Math.round((stats.efficiencyWins / totalAgentWins) * 100);
  const safWinPct = Math.round((stats.safetyWins / totalAgentWins) * 100);

  const recentSessions = records.slice(0, 6);

  // Build concise operational activity log derived directly from verified simulation records
  const activityEntries = records.slice(0, 5).map((r) => {
    const { verdict, revisedProposal, comparison } = r.simulation;
    if (!verdict.feasible) {
      return {
        id: r.id,
        code: r.missionCode,
        timestamp: r.timestamp,
        role: 'judge' as const,
        summary: `Rejected ${r.sectorCode} — sealed obstacle barrier blocked all orthogonal routes.`,
        tag: 'GATE HALT',
        tagTone: 'text-[#D46D64]',
      };
    }
    if (
      revisedProposal &&
      verdict.selectedProposalId === revisedProposal.id &&
      (comparison.compositeScoreDelta ?? 0) > 0
    ) {
      return {
        id: r.id,
        code: r.missionCode,
        timestamp: r.timestamp,
        role: revisedProposal.agent,
        summary: `Revised route won ${r.sectorCode} after cross-examination (+${comparison.compositeScoreDelta?.toFixed(1)} pts vs baseline).`,
        tag: 'REVISION WON',
        tagTone: 'text-[#65A982]',
      };
    }
    return {
      id: r.id,
      code: r.missionCode,
      timestamp: r.timestamp,
      role: verdict.selectedAgent ?? ('judge' as const),
      summary: `${verdict.selectedLabel} selected in ${r.sectorCode} across ${r.debateRoundsExecuted} debate round${
        r.debateRoundsExecuted === 1 ? '' : 's'
      }.`,
      tag: comparison.outcome === 'baseline_parity' ? 'PARITY' : 'VERIFIED',
      tagTone:
        comparison.outcome === 'baseline_parity' ? 'text-[#929DA1]' : 'text-[#65A982]',
    };
  });

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#101316]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Command Center Header */}
        <section className="bg-[#171C20] border border-[#252D32] p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1 max-w-2xl">
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#929DA1]">
              TACTICAL ROBOTICS SIMULATION ENVIRONMENT · COMMAND OVERVIEW
            </div>
            <h1 className="font-display text-[22px] lg:text-[26px] font-semibold tracking-tight text-[#E5E8E8]">
              Multi-Agent Path-Planning Command Deck
            </h1>
            <p className="text-[13px] text-[#929DA1] leading-relaxed">
              Deploy independent A* Efficiency and Weighted Dijkstra Safety planners, audit their evidence-backed debate, and benchmark Judge-verified routes against a conventional single-agent baseline.
            </p>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => onOpenSection('benchmarks')}
              className="h-9 px-3.5 bg-[#101316] hover:bg-[#1D2429] border border-[#343D42] text-[#E5E8E8] text-[12px] font-mono uppercase tracking-[0.06em] rounded-[2px] flex items-center gap-1.5 cursor-pointer whitespace-nowrap"
            >
              <span>Benchmarks</span>
              <ArrowUpRight className="w-3.5 h-3.5 text-[#929DA1]" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={onCreateNewMission}
              className="h-9 px-4 bg-[#D69A43] hover:bg-[#E0A753] text-[#0B0E10] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center gap-1.5 cursor-pointer whitespace-nowrap"
            >
              <Plus className="w-4 h-4" aria-hidden="true" />
              <span>Create New Mission</span>
            </button>
          </div>
        </section>

        {/* Compact Technical KPI Telemetry Strip */}
        <section
          aria-label="Simulation summary statistics"
          className="grid grid-cols-2 lg:grid-cols-4 gap-3"
        >
          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              <span>Missions Conducted</span>
              <span className="text-[#657176]">ARCHIVE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#E5E8E8] tabular-nums leading-none">
              {stats.totalMissions}
            </div>
            <div className="text-[11px] font-mono text-[#657176] tabular-nums">
              {stats.feasibleMissions} feasible · {stats.infeasibleMissions} rejected
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              <span>Verified Navigation</span>
              <span className="text-[#65A982]">GATE PASS</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#65A982] tabular-nums leading-none">
              {stats.successRatePct.toFixed(1)}%
            </div>
            <div className="text-[11px] font-mono text-[#657176] tabular-nums">
              100% deterministic audit coverage
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              <span>Avg. Cost Improvement</span>
              <span className="text-[#53A99A]">VS BASELINE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#E5E8E8] tabular-nums leading-none">
              {stats.avgHazardReductionPct >= 0 ? '+' : ''}
              {stats.avgHazardReductionPct.toFixed(1)}%
            </div>
            <div className="text-[11px] font-mono text-[#657176] tabular-nums">
              Rubric delta {stats.avgRubricDelta >= 0 ? '+' : ''}
              {stats.avgRubricDelta.toFixed(1)} pts · {stats.debateImprovedCount} improved
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              <span>Strategy Revisions</span>
              <span className="text-[#D69A43]">ADAPTIVE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#D69A43] tabular-nums leading-none">
              {stats.revisionRatePct}%
            </div>
            <div className="text-[11px] font-mono text-[#657176] tabular-nums">
              Avg latency {stats.avgMultiAgentLatencyMs}ms vs {stats.avgBaselineLatencyMs}ms
            </div>
          </div>
        </section>

        {/* Main 2-Column Command Deck */}
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_380px] gap-4 items-start">
          {/* Left Column: Recent Simulation Sessions + Sector Launchpad */}
          <div className="space-y-4 min-w-0">
            {/* Recent Simulation Sessions Table */}
            <section className="bg-[#171C20] border border-[#252D32]">
              <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between gap-2">
                <div>
                  <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                    Recent Simulation Sessions
                  </h2>
                  <p className="text-[11px] text-[#657176]">
                    Click any mission record to inspect its full verified debate transcript.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenSection('archive')}
                  className="h-7 px-2.5 bg-[#101316] hover:bg-[#1D2429] border border-[#343D42] text-[10px] font-mono uppercase tracking-[0.08em] text-[#929DA1] hover:text-[#E5E8E8] rounded-[2px] flex items-center gap-1 cursor-pointer whitespace-nowrap"
                >
                  <span>Full Archive</span>
                  <ArrowRight className="w-3 h-3" aria-hidden="true" />
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse min-w-[640px]">
                  <thead>
                    <tr className="border-b border-[#252D32] bg-[#101316] text-[10px] font-mono uppercase tracking-[0.08em] text-[#657176]">
                      <th className="py-2.5 px-4 font-medium">Mission ID</th>
                      <th className="py-2.5 px-3 font-medium">Scenario</th>
                      <th className="py-2.5 px-3 font-medium">Winner</th>
                      <th className="py-2.5 px-3 font-medium">Rounds</th>
                      <th className="py-2.5 px-3 font-medium">Rubric Delta</th>
                      <th className="py-2.5 px-4 font-medium text-right">Outcome</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1E252A] text-[12px]">
                    {recentSessions.map((record) => {
                      const { verdict, comparison, selectedProposal } = record.simulation;
                      const status = outcomeLabel(record);
                      return (
                        <tr
                          key={record.id}
                          onClick={() => onInspectRecord(record.id)}
                          className="hover:bg-[#1D2429] transition-colors cursor-pointer"
                        >
                          <td className="py-2.5 px-4 font-mono text-[11px] text-[#E5E8E8] whitespace-nowrap">
                            <div>{record.missionCode}</div>
                            <div className="text-[10px] text-[#657176]">{record.timestamp}</div>
                          </td>
                          <td className="py-2.5 px-3">
                            <div className="text-[#E5E8E8] font-medium leading-snug">
                              {record.scenarioName}
                            </div>
                            <div className="text-[10px] font-mono text-[#657176]">
                              {record.sectorCode} · {record.simulation.priorities.efficiencyWeight}% EFF /{' '}
                              {100 - record.simulation.priorities.efficiencyWeight}% SAF
                            </div>
                          </td>
                          <td className="py-2.5 px-3 whitespace-nowrap">
                            {verdict.selectedAgent ? (
                              <div className="flex items-center gap-1.5">
                                <AgentGlyph role={verdict.selectedAgent} size={14} />
                                <span
                                  className="text-[12px] font-medium"
                                  style={{
                                    color:
                                      verdict.selectedAgent === 'efficiency'
                                        ? '#D69A43'
                                        : '#53A99A',
                                  }}
                                >
                                  {verdict.selectedAgent === 'efficiency'
                                    ? 'Efficiency'
                                    : 'Safety'}
                                </span>
                                {selectedProposal?.isRevision && (
                                  <span className="text-[9px] font-mono text-[#E5E8E8] bg-[#252D32] px-1 py-0.5 rounded-[1px]">
                                    REV
                                  </span>
                                )}
                              </div>
                            ) : (
                              <span className="text-[11px] font-mono text-[#D46D64]">
                                None
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-[#929DA1] tabular-nums">
                            R{record.debateRoundsExecuted}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] tabular-nums">
                            {comparison.compositeScoreDelta === null ? (
                              <span className="text-[#657176]">—</span>
                            ) : (
                              <span
                                className={
                                  comparison.compositeScoreDelta > 0
                                    ? 'text-[#65A982]'
                                    : comparison.compositeScoreDelta < 0
                                    ? 'text-[#D69A43]'
                                    : 'text-[#929DA1]'
                                }
                              >
                                {comparison.compositeScoreDelta > 0 ? '+' : ''}
                                {comparison.compositeScoreDelta.toFixed(1)} pts
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-4 text-right whitespace-nowrap">
                            <span className={`text-[10px] font-mono font-semibold ${status.tone}`}>
                              {status.text}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Quick Sector Launchpad */}
            <section className="bg-[#171C20] border border-[#252D32]">
              <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                  Tactical Sector Launchpad
                </h2>
                <span className="text-[10px] font-mono text-[#657176]">
                  {presets.length} PRECONFIGURED ARENAS
                </span>
              </div>

              <div className="p-3 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {presets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => onLaunchPreset(preset)}
                    className="text-left p-3.5 bg-[#101316] hover:bg-[#1D2429] border border-[#252D32] hover:border-[#39444B] transition-colors cursor-pointer group flex flex-col justify-between gap-2.5"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="text-[10px] font-mono text-[#D69A43] tracking-[0.08em]">
                          {preset.code}
                        </span>
                        <span className="text-[10px] font-mono text-[#657176] tabular-nums">
                          {preset.recommendedEfficiency}% EFF / {100 - preset.recommendedEfficiency}% SAF
                        </span>
                      </div>
                      <h3 className="font-display text-[14px] font-semibold text-[#E5E8E8] group-hover:text-white">
                        {preset.name}
                      </h3>
                      <p className="text-[12px] text-[#929DA1] mt-1 leading-relaxed">
                        {preset.summary}
                      </p>
                    </div>
                    <div className="flex items-center justify-between pt-2 border-t border-[#1E252A] text-[10px] font-mono text-[#929DA1] group-hover:text-[#E5E8E8]">
                      <span>MIN CLEARANCE {preset.recommendedClearance}C</span>
                      <span className="flex items-center gap-1 text-[#D69A43]">
                        <Crosshair className="w-3 h-3" aria-hidden="true" />
                        <span>LOAD IN LAB</span>
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </section>
          </div>

          {/* Right Column: Agent Performance Overview + Recent Mission Activity */}
          <div className="space-y-4">
            {/* Agent Performance Overview */}
            <section className="bg-[#171C20] border border-[#252D32]">
              <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                  Agent Performance Overview
                </h2>
                <button
                  type="button"
                  onClick={() => onOpenSection('registry')}
                  className="text-[10px] font-mono uppercase text-[#929DA1] hover:text-[#E5E8E8] cursor-pointer"
                >
                  Registry →
                </button>
              </div>

              <div className="p-4 space-y-3.5">
                {/* Win Share Segmented Bar */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] font-mono tabular-nums">
                    <span className="text-[#D69A43]">EFFICIENCY {effWinPct}%</span>
                    <span className="text-[#53A99A]">SAFETY {safWinPct}%</span>
                  </div>
                  <div className="h-2.5 bg-[#0B0E10] border border-[#252D32] flex overflow-hidden">
                    <div
                      className="h-full bg-[#D69A43]"
                      style={{ width: `${effWinPct}%` }}
                    />
                    <div
                      className="h-full bg-[#53A99A]"
                      style={{ width: `${safWinPct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-[10px] font-mono text-[#657176] tabular-nums">
                    <span>{stats.efficiencyWins} verdicts won</span>
                    <span>{stats.safetyWins} verdicts won</span>
                  </div>
                </div>

                {/* Agent Unit Rows */}
                <div className="space-y-2">
                  <div className="p-3 bg-[#101316] border border-[#252D32] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="efficiency" size={15} />
                        <span className="text-[12px] font-semibold text-[#E5E8E8]">
                          Efficiency Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#D69A43]">A* SEARCH</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#929DA1] tabular-nums">
                      <span>Avg Dist: {stats.avgBaselineDistance} steps</span>
                      <span>Wins: {stats.efficiencyWins}/{stats.feasibleMissions}</span>
                    </div>
                  </div>

                  <div className="p-3 bg-[#101316] border border-[#252D32] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="safety" size={15} />
                        <span className="text-[12px] font-semibold text-[#E5E8E8]">
                          Safety Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#53A99A]">W-DIJKSTRA</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#929DA1] tabular-nums">
                      <span>Mean Clr: {stats.avgMultiAgentClearance}c</span>
                      <span>Wins: {stats.safetyWins}/{stats.feasibleMissions}</span>
                    </div>
                  </div>

                  <div className="p-3 bg-[#101316] border border-[#252D32] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="judge" size={15} />
                        <span className="text-[12px] font-semibold text-[#E5E8E8]">
                          Judge Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#D9DDE0]">RUBRIC GATE</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#929DA1] tabular-nums">
                      <span>Improved: {stats.debateImprovedCount} runs</span>
                      <span>Parity: {stats.parityCount} runs</span>
                    </div>
                  </div>
                </div>
              </div>
            </section>

            {/* Recent Debate Outcomes & Activity Log */}
            <section className="bg-[#171C20] border border-[#252D32]">
              <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                  Recent Mission Activity
                </h2>
                <span className="text-[10px] font-mono text-[#657176]">LOG</span>
              </div>

              <div className="divide-y divide-[#1E252A]">
                {activityEntries.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onInspectRecord(item.id)}
                    className="w-full text-left p-3.5 hover:bg-[#1D2429] transition-colors cursor-pointer space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 text-[10px] font-mono">
                      <div className="flex items-center gap-1.5">
                        <AgentGlyph role={item.role} size={13} />
                        <span className="text-[#E5E8E8]">{item.code}</span>
                        <span className="text-[#657176]">· {item.timestamp}</span>
                      </div>
                      <span className={`font-semibold ${item.tagTone}`}>{item.tag}</span>
                    </div>
                    <p className="text-[12px] text-[#929DA1] leading-snug">
                      {item.summary}
                    </p>
                  </button>
                ))}
              </div>

              {/* Compact Verification Audit Footer */}
              <div className="px-4 py-2.5 bg-[#101316] border-t border-[#252D32] flex items-center justify-between text-[10px] font-mono text-[#657176]">
                <span className="flex items-center gap-1.5 text-[#65A982]">
                  <Check className="w-3 h-3" aria-hidden="true" />
                  <span>{stats.feasibleMissions} Verified Routes</span>
                </span>
                <span className="flex items-center gap-1 text-[#D46D64]">
                  <X className="w-3 h-3" aria-hidden="true" />
                  <span>{stats.infeasibleMissions} Blocked</span>
                </span>
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}
