import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Crosshair,
  MapPin,
  Plus,
  X,
} from 'lucide-react';
import type {
  AppSection,
  MissionRecord,
  ScenarioPreset,
} from '../types/simulation';
import type { AggregateStats } from '../data/mockArchive';
import { hasReadyProvider, type Capabilities, type MapView, type Scenario } from '../api/mappers';
import { AgentGlyph } from './AgentGlyph';
import { MapThumbnail } from './MapArt';
import { ClockworkScene } from './ClockworkScene';

interface OverviewDashboardProps {
  records: MissionRecord[];
  stats: AggregateStats;
  presets: ScenarioPreset[];
  onCreateNewMission: () => void;
  onLaunchPreset: (preset: ScenarioPreset) => void;
  onInspectRecord: (recordId: string) => void;
  onOpenSection: (section: AppSection) => void;
  authenticated?: boolean;
  capabilities?: Capabilities | null;
  serverMaps?: MapView[];
  serverScenarios?: Scenario[];
  onLaunchServerMap?: (map: MapView) => void;
  onLaunchServerScenario?: (scenario: Scenario) => void;
}

function outcomeLabel(record: MissionRecord): { text: string; tone: string } {
  const { verdict, comparison } = record.simulation;
  if (!verdict.feasible) {
    return { text: comparison.outcome === 'unavailable' ? 'NO VERDICT' : 'INFEASIBLE', tone: 'text-[#FF8B83]' };
  }
  switch (comparison.outcome) {
    case 'debate_improved':
      return { text: 'DEBATE IMPROVED', tone: 'text-[#7AD7A6]' };
    case 'baseline_parity':
      return { text: 'BASELINE PARITY', tone: 'text-[#C8B99F]' };
    case 'baseline_faster_tradeoff':
      return { text: 'TRADEOFF', tone: 'text-[#F7B955]' };
    default:
      return { text: 'VERIFIED', tone: 'text-[#7AD7A6]' };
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
  authenticated = false,
  capabilities,
  serverMaps = [],
  serverScenarios = [],
  onLaunchServerMap,
  onLaunchServerScenario,
}: OverviewDashboardProps) {
  const providerReady = hasReadyProvider(capabilities);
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
        summary: comparison.outcome === 'unavailable' ? verdict.rationaleBody : comparison.summaryHeadline,
        tag: comparison.outcome === 'unavailable' ? 'NO VERDICT' : 'GATE HALT',
        tagTone: 'text-[#FF8B83]',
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
        tagTone: 'text-[#7AD7A6]',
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
        comparison.outcome === 'baseline_parity' ? 'text-[#C8B99F]' : 'text-[#7AD7A6]',
    };
  });

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#090909]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        <section className="clockwork-hero" aria-label="Clockwork navigation workshop">
          <ClockworkScene />
          <div className="clockwork-hero-copy">
            <div className="clockwork-eyebrow">RoboDebate / The Clockwork Laboratory</div>
            <h1 className="clockwork-title">Every route.<br /><span>A different reason.</span></h1>
            <p className="text-[13px] text-[#C8B99F] leading-relaxed max-w-[410px]">
              Assemble your machines. Explore twelve worlds. Watch competing strategies put their paths to the test.
            </p>
            <div className="flex flex-wrap gap-3 mt-6">
              <button type="button" onClick={onCreateNewMission} className="game-button h-10 px-5 text-[12px] flex items-center gap-2">
                <Plus className="w-4 h-4" aria-hidden="true" /> Enter the workshop
              </button>
              <button type="button" onClick={() => onOpenSection('benchmarks')} className="h-10 px-4 border border-[#806B50] bg-[#080706]/70 text-[#F5EBD8] text-[12px] flex items-center gap-2 cursor-pointer">
                Compare experiments <ArrowUpRight className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
            <p className="mt-5 text-[10px] font-mono text-[#C8B99F]">
              {authenticated
                ? providerReady
                  ? `CONNECTED BACKEND · DEBATE WORKER ${capabilities?.workers?.debate ? 'ONLINE' : 'STANDBY'} · 2–8 PLANNERS`
                  : `CONNECTED BACKEND · PYTHON NAVIGATION PREVIEW READY · CONFIGURE LLM KEY FOR AI DEBATE`
                : 'LOCAL ALGORITHM DEMO · 2–8 PLANNERS · EDITABLE WORLDS'}
            </p>
          </div>
        </section>

        {authenticated && capabilities && (
          <section className="bg-[#191715] border border-[#3A3026] px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-[11px] font-mono">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-[#9C8C76] uppercase tracking-[0.08em]">BACKEND TELEMETRY</span>
              <span className={capabilities.workers?.debate ? 'text-[#7AD7A6]' : 'text-[#FF8B83]'}>
                DEBATE WORKER: {capabilities.workers?.debate ? 'READY' : 'OFFLINE'}
              </span>
              <span className={capabilities.workers?.benchmark ? 'text-[#7AD7A6]' : 'text-[#FF8B83]'}>
                BENCHMARK WORKER: {capabilities.workers?.benchmark ? 'READY' : 'OFFLINE'}
              </span>
              <span className={providerReady ? 'text-[#7AD7A6]' : 'text-[#F7B955]'}>
                LLM PROVIDERS:{' '}
                {capabilities.models
                  .map(
                    (m) =>
                      `${m.provider}/${m.modelId}(${
                        m.configured ? 'ready' : m.provider === 'ollama' ? 'offline' : 'no key'
                      })`
                  )
                  .join(', ')}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {serverScenarios.map((sc) =>
                onLaunchServerScenario ? (
                  <button
                    key={sc.id}
                    type="button"
                    onClick={() => onLaunchServerScenario(sc)}
                    className="h-7 px-2.5 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#F7B955] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] cursor-pointer"
                  >
                    Scenario: {sc.name}
                  </button>
                ) : null
              )}
              {serverMaps.slice(0, 3).map((mp) =>
                onLaunchServerMap ? (
                  <button
                    key={mp.id}
                    type="button"
                    onClick={() => onLaunchServerMap(mp)}
                    className="h-7 px-2.5 bg-[#090909] hover:bg-[#29241F] border border-[#554633] text-[#F7B955] text-[10px] flex items-center gap-1 cursor-pointer"
                  >
                    <MapPin className="w-3 h-3" aria-hidden="true" />
                    <span>{mp.name} (r{mp.revision})</span>
                  </button>
                ) : null
              )}
            </div>
          </section>
        )}

        {/* Compact Technical KPI Telemetry Strip */}
        {records.length > 0 && <section
          aria-label="Simulation summary statistics"
          className="grid grid-cols-2 lg:grid-cols-4 gap-3"
        >
          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              <span>Missions Conducted</span>
              <span className="text-[#9C8C76]">ARCHIVE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#F5EBD8] tabular-nums leading-none">
              {stats.totalMissions}
            </div>
            <div className="text-[11px] font-mono text-[#9C8C76] tabular-nums">
              {stats.feasibleMissions} feasible · {stats.infeasibleMissions} rejected
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              <span>Verified Navigation</span>
              <span className="text-[#7AD7A6]">GATE PASS</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#7AD7A6] tabular-nums leading-none">
              {stats.successRatePct.toFixed(1)}%
            </div>
            <div className="text-[11px] font-mono text-[#9C8C76] tabular-nums">
              100% deterministic audit coverage
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              <span>Avg. Cost Improvement</span>
              <span className="text-[#9BC5AC]">VS BASELINE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#F5EBD8] tabular-nums leading-none">
              {stats.avgHazardReductionPct >= 0 ? '+' : ''}
              {stats.avgHazardReductionPct.toFixed(1)}%
            </div>
            <div className="text-[11px] font-mono text-[#9C8C76] tabular-nums">
              Rubric delta {stats.avgRubricDelta >= 0 ? '+' : ''}
              {stats.avgRubricDelta.toFixed(1)} pts · {stats.debateImprovedCount} improved
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              <span>Strategy Revisions</span>
              <span className="text-[#F7B955]">ADAPTIVE</span>
            </div>
            <div className="font-mono text-[26px] font-semibold text-[#F7B955] tabular-nums leading-none">
              {stats.revisionRatePct}%
            </div>
            <div className="text-[11px] font-mono text-[#9C8C76] tabular-nums">
              Avg latency {stats.avgMultiAgentLatencyMs}ms vs {stats.avgBaselineLatencyMs}ms
            </div>
          </div>
        </section>}

        {records.length === 0 && (
          <section className="game-glass-panel p-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-[16px] font-semibold text-[#F5EBD8]">Your arena is ready</h2>
              <p className="text-[12px] text-[#C8B99F]">Choose a world below to run your first local route comparison. Saved runs will appear here.</p>
            </div>
            <button type="button" onClick={onCreateNewMission} className="game-button h-9 px-4 text-[12px]">Start a mission</button>
          </section>
        )}

        {/* Main 2-Column Command Deck */}
        <div className={`grid grid-cols-1 ${records.length > 0 ? 'xl:grid-cols-[minmax(0,1fr)_380px]' : ''} gap-4 items-start`}>
          {/* Left Column: Recent Simulation Sessions + Sector Launchpad */}
          <div className="space-y-4 min-w-0">
            {/* Recent Simulation Sessions Table */}
            {records.length > 0 && <section className="bg-[#191715] border border-[#3A3026]">
              <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2">
                <div>
                  <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                    Recent Simulation Sessions
                  </h2>
                  <p className="text-[11px] text-[#9C8C76]">
                    Click any mission record to inspect its full verified debate transcript.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenSection('archive')}
                  className="h-7 px-2.5 bg-[#090909] hover:bg-[#29241F] border border-[#554633] text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] hover:text-[#F5EBD8] rounded-[2px] flex items-center gap-1 cursor-pointer whitespace-nowrap"
                >
                  <span>Full Archive</span>
                  <ArrowRight className="w-3 h-3" aria-hidden="true" />
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse min-w-[640px]">
                  <thead>
                    <tr className="border-b border-[#3A3026] bg-[#090909] text-[10px] font-mono uppercase tracking-[0.08em] text-[#9C8C76]">
                      <th className="py-2.5 px-4 font-medium">Mission ID</th>
                      <th className="py-2.5 px-3 font-medium">Scenario</th>
                      <th className="py-2.5 px-3 font-medium">Winner</th>
                      <th className="py-2.5 px-3 font-medium">Rounds</th>
                      <th className="py-2.5 px-3 font-medium">Rubric Delta</th>
                      <th className="py-2.5 px-4 font-medium text-right">Outcome</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#2B251F] text-[12px]">
                    {recentSessions.map((record) => {
                      const { verdict, comparison, selectedProposal } = record.simulation;
                      const status = outcomeLabel(record);
                      return (
                        <tr
                          key={record.id}
                          onClick={() => onInspectRecord(record.id)}
                          className="hover:bg-[#29241F] transition-colors cursor-pointer"
                        >
                          <td className="py-2.5 px-4 font-mono text-[11px] text-[#F5EBD8] whitespace-nowrap">
                            <div>{record.missionCode}</div>
                            <div className="text-[10px] text-[#9C8C76]">{record.timestamp}</div>
                          </td>
                          <td className="py-2.5 px-3">
                            <div className="text-[#F5EBD8] font-medium leading-snug">
                              {record.scenarioName}
                            </div>
                            <div className="text-[10px] font-mono text-[#9C8C76]">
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
                                        ? '#F7B955'
                                        : '#9BC5AC',
                                  }}
                                >
                                  {verdict.selectedLabel.replace(/ \(.*\)/, '')}
                                </span>
                                {selectedProposal?.isRevision && (
                                  <span className="text-[9px] font-mono text-[#F5EBD8] bg-[#3A3026] px-1 py-0.5 rounded-[1px]">
                                    REV
                                  </span>
                                )}
                              </div>
                            ) : (
                              <span className="text-[11px] font-mono text-[#FF8B83]">
                                None
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-[#C8B99F] tabular-nums">
                            R{record.debateRoundsExecuted}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] tabular-nums">
                            {comparison.compositeScoreDelta === null ? (
                              <span className="text-[#9C8C76]">—</span>
                            ) : (
                              <span
                                className={
                                  comparison.compositeScoreDelta > 0
                                    ? 'text-[#7AD7A6]'
                                    : comparison.compositeScoreDelta < 0
                                    ? 'text-[#F7B955]'
                                    : 'text-[#C8B99F]'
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
            </section>}

            {/* Quick Sector Launchpad */}
            <section className="bg-[#191715] border border-[#3A3026]">
              <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Choose a world
                </h2>
                <span className="text-[10px] font-mono text-[#9C8C76]">
                  {presets.length} PRECONFIGURED ARENAS
                </span>
              </div>

              <div className="p-3 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {presets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => onLaunchPreset(preset)}
                    className="text-left p-3.5 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] transition-colors cursor-pointer group flex flex-col justify-between gap-2.5"
                  >
                    <div className="w-full overflow-hidden rounded-xl border border-[#806B50] aspect-square [&_svg]:w-full [&_svg]:h-full">
                      <MapThumbnail preset={preset} />
                    </div>
                    <div>
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="text-[10px] font-mono text-[#F7B955] tracking-[0.08em]">
                          {preset.code}
                        </span>
                        <span className="text-[10px] font-mono text-[#9C8C76] tabular-nums">
                          {preset.recommendedEfficiency}% EFF / {100 - preset.recommendedEfficiency}% SAF
                        </span>
                      </div>
                      <h3 className="font-display text-[14px] font-semibold text-[#F5EBD8] group-hover:text-white">
                        {preset.name}
                      </h3>
                      <p className="text-[12px] text-[#C8B99F] mt-1 leading-relaxed">{preset.challenge}</p>
                    </div>
                    <div className="flex items-center justify-between pt-2 border-t border-[#2B251F] text-[10px] font-mono text-[#C8B99F] group-hover:text-[#F5EBD8]">
                      <span>MIN CLEARANCE {preset.recommendedClearance}C</span>
                      <span className="flex items-center gap-1 text-[#F7B955]">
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
          {records.length > 0 && <div className="space-y-4">
            {/* Agent Performance Overview */}
            <section className="bg-[#191715] border border-[#3A3026]">
              <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Agent Performance Overview
                </h2>
                <button
                  type="button"
                  onClick={() => onOpenSection('registry')}
                  className="text-[10px] font-mono uppercase text-[#C8B99F] hover:text-[#F5EBD8] cursor-pointer"
                >
                  Registry →
                </button>
              </div>

              <div className="p-4 space-y-3.5">
                {/* Win Share Segmented Bar */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] font-mono tabular-nums">
                    <span className="text-[#F7B955]">EFFICIENCY {effWinPct}%</span>
                    <span className="text-[#9BC5AC]">SAFETY {safWinPct}%</span>
                  </div>
                  <div className="h-2.5 bg-[#080706] border border-[#3A3026] flex overflow-hidden">
                    <div
                      className="h-full bg-[#F7B955]"
                      style={{ width: `${effWinPct}%` }}
                    />
                    <div
                      className="h-full bg-[#9BC5AC]"
                      style={{ width: `${safWinPct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-[10px] font-mono text-[#9C8C76] tabular-nums">
                    <span>{stats.efficiencyWins} verdicts won</span>
                    <span>{stats.safetyWins} verdicts won</span>
                  </div>
                </div>

                {/* Agent Unit Rows */}
                <div className="space-y-2">
                  <div className="p-3 bg-[#090909] border border-[#3A3026] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="efficiency" size={15} />
                        <span className="text-[12px] font-semibold text-[#F5EBD8]">
                          Efficiency Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#F7B955]">A* SEARCH</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#C8B99F] tabular-nums">
                      <span>Avg Dist: {stats.avgBaselineDistance} steps</span>
                      <span>Wins: {stats.efficiencyWins}/{stats.feasibleMissions}</span>
                    </div>
                  </div>

                  <div className="p-3 bg-[#090909] border border-[#3A3026] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="safety" size={15} />
                        <span className="text-[12px] font-semibold text-[#F5EBD8]">
                          Safety Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#9BC5AC]">W-DIJKSTRA</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#C8B99F] tabular-nums">
                      <span>Mean Clr: {stats.avgMultiAgentClearance}c</span>
                      <span>Wins: {stats.safetyWins}/{stats.feasibleMissions}</span>
                    </div>
                  </div>

                  <div className="p-3 bg-[#090909] border border-[#3A3026] space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AgentGlyph role="judge" size={15} />
                        <span className="text-[12px] font-semibold text-[#F5EBD8]">
                          Judge Agent
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#F2E4C6]">RUBRIC GATE</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-[#C8B99F] tabular-nums">
                      <span>Improved: {stats.debateImprovedCount} runs</span>
                      <span>Parity: {stats.parityCount} runs</span>
                    </div>
                  </div>
                </div>
              </div>
            </section>

            {/* Recent Debate Outcomes & Activity Log */}
            <section className="bg-[#191715] border border-[#3A3026]">
              <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between">
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Recent Mission Activity
                </h2>
                <span className="text-[10px] font-mono text-[#9C8C76]">LOG</span>
              </div>

              <div className="divide-y divide-[#2B251F]">
                {activityEntries.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onInspectRecord(item.id)}
                    className="w-full text-left p-3.5 hover:bg-[#29241F] transition-colors cursor-pointer space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 text-[10px] font-mono">
                      <div className="flex items-center gap-1.5">
                        <AgentGlyph role={item.role} size={13} />
                        <span className="text-[#F5EBD8]">{item.code}</span>
                        <span className="text-[#9C8C76]">· {item.timestamp}</span>
                      </div>
                      <span className={`font-semibold ${item.tagTone}`}>{item.tag}</span>
                    </div>
                    <p className="text-[12px] text-[#C8B99F] leading-snug">
                      {item.summary}
                    </p>
                  </button>
                ))}
              </div>

              {/* Compact Verification Audit Footer */}
              <div className="px-4 py-2.5 bg-[#090909] border-t border-[#3A3026] flex items-center justify-between text-[10px] font-mono text-[#9C8C76]">
                <span className="flex items-center gap-1.5 text-[#7AD7A6]">
                  <Check className="w-3 h-3" aria-hidden="true" />
                  <span>{stats.feasibleMissions} Verified Routes</span>
                </span>
                <span className="flex items-center gap-1 text-[#FF8B83]">
                  <X className="w-3 h-3" aria-hidden="true" />
                  <span>{stats.infeasibleMissions} Blocked</span>
                </span>
              </div>
            </section>
          </div>}
        </div>
      </div>
    </div>
  );
}
