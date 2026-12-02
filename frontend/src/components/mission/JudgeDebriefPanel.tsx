import { useMemo, useState } from 'react';
import { motion } from 'motion/react';
import {
  AlertTriangle,
  ArrowRight,
  BookmarkCheck,
  Check,
  Compass,
  Edit3,
  FileText,
  Home,
  MessageSquare,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Save,
  X,
} from 'lucide-react';
import type {
  MissionStage,
  RouteFocus,
  ScenarioPreset,
  SimulationResult,
} from '../../types/simulation';
import { formatCoord } from '../../engine/pathfinding';
import { estimateDebateRounds } from '../../data/mockArchive';
import { AgentGlyph } from '../AgentGlyph';
import {
  formatHeadingCardinal,
  interpolateRobotPose,
  RobotPreviewIcon,
} from '../TacticalRobots';

interface JudgeDebriefPanelProps {
  stage: Extract<MissionStage, 'verdict' | 'replay'>;
  activePreset: ScenarioPreset;
  simulation: SimulationResult;
  clearanceMap: number[][];
  routeFocus: RouteFocus;
  onChangeRouteFocus: (focus: RouteFocus) => void;
  playbackProgress: number;
  isPlayingPlayback: boolean;
  onTogglePlayback: () => void;
  onReplaySimulation: () => void;
  onLaunchSmoothReplay: () => void;
  onRunAnotherMission: () => void;
  onModifyScenario: () => void;
  onViewCompleteDebate: () => void;
  onReturnToOverview: () => void;
  onSaveMissionReport: () => void;
  isReportSaved: boolean;
  onExportDebate?: (sid: string, format: 'json' | 'csv') => Promise<void>;
  onRerunDebate?: (sid: string) => Promise<void>;
  onReplanDebate?: (sid: string) => Promise<void>;
  onOverrideCandidate?: (sid: string, candidateId: string, reason: string) => Promise<void>;
}

function formatSigned(val: number | null, suffix = ''): string {
  if (val === null) return '—';
  if (val === 0) return `0${suffix}`;
  return `${val > 0 ? '+' : ''}${val}${suffix}`;
}

export function JudgeDebriefPanel({
  stage,
  activePreset,
  simulation,
  clearanceMap,
  routeFocus,
  onChangeRouteFocus,
  playbackProgress,
  isPlayingPlayback,
  onTogglePlayback,
  onReplaySimulation,
  onLaunchSmoothReplay,
  onRunAnotherMission,
  onModifyScenario,
  onViewCompleteDebate,
  onReturnToOverview,
  onSaveMissionReport,
  isReportSaved,
  onExportDebate,
  onRerunDebate,
  onReplanDebate,
  onOverrideCandidate,
}: JudgeDebriefPanelProps) {
  const [debriefExpanded, setDebriefExpanded] = useState(stage === 'replay');
  const [overrideCandidateId, setOverrideCandidateId] = useState('');
  const [overrideReason, setOverrideReason] = useState('');
  const [serverActionMsg, setServerActionMsg] = useState<string | null>(null);
  const [serverActionBusy, setServerActionBusy] = useState(false);

  const { verdict, comparison, selectedProposal, baselineProposal, priorities } = simulation;
  const liveDebate = simulation.mode === 'live_debate';
  const noSelection = comparison.outcome === 'unavailable';
  const verdictStatus = verdict.serverOutcome
    ? verdict.serverOutcome.replace(/_/g, ' ').toUpperCase()
    : simulation.serverStatus === 'FAILED' || simulation.serverStatus === 'CANCELLED'
      ? simulation.serverStatus
      : simulation.stopReason === 'rebuttal_failed' ? 'DEBATE INCOMPLETE' : 'VERDICT UNAVAILABLE';
  const safetyWeight = 100 - priorities.efficiencyWeight;
  const roundsExecuted = estimateDebateRounds(simulation);

  const sortedScores = useMemo(
    () => [...verdict.scores].sort((a, b) => b.compositeScore - a.compositeScore),
    [verdict.scores]
  );

  const decisionMargin = useMemo(() => {
    if (!verdict.feasible || sortedScores.length === 0) return null;
    if (sortedScores.length === 1) return 100;
    return Number((sortedScores[0].compositeScore - sortedScores[1].compositeScore).toFixed(1));
  }, [verdict.feasible, sortedScores]);

  const confidenceLabel = useMemo(() => {
    if (liveDebate) return null;
    if (!verdict.feasible) return 'HALTED · INFEASIBLE';
    if (decisionMargin === null) return 'VERIFIED';
    if (decisionMargin >= 10) return `HIGH CONFIDENCE (+${decisionMargin} PTS)`;
    if (decisionMargin >= 3) return `MODERATE MARGIN (+${decisionMargin} PTS)`;
    return `CONVERGED / CLOSE (+${decisionMargin} PTS)`;
  }, [verdict.feasible, decisionMargin, liveDebate]);

  // Compute deterministic decision latencies matching archive telemetry
  const multiAgentLatencyMs = useMemo(() => {
    const pathfindingSum =
      (simulation.efficiencyInitial.metrics?.computeMs ?? 0.4) +
      (simulation.safetyInitial.metrics?.computeMs ?? 0.6) +
      (simulation.revisedProposal?.metrics?.computeMs ?? 0);
    return Math.round(
      320 + roundsExecuted * 410 + (simulation.revisedProposal ? 185 : 0) + pathfindingSum * 12
    );
  }, [simulation, roundsExecuted]);

  const baselineLatencyMs = useMemo(
    () => Math.round(115 + (baselineProposal.metrics?.computeMs ?? 0.35) * 14),
    [baselineProposal]
  );

  const replayPose = useMemo(() => {
    const path = selectedProposal?.path ?? null;
    if (!path || path.length === 0) return null;
    const pose = interpolateRobotPose(path, playbackProgress);
    if (!pose) return null;
    const clr = clearanceMap[pose.currentCoord.row]?.[pose.currentCoord.col] ?? 0;
    return {
      ...pose,
      total: path.length - 1,
      heading: formatHeadingCardinal(pose.angle),
      clr,
    };
  }, [selectedProposal, playbackProgress, clearanceMap]);

  const rejectedProposal = useMemo(() => {
    if (!verdict.feasible || !selectedProposal) return null;
    const candidates = [simulation.efficiencyInitial, simulation.safetyInitial, ...(simulation.additionalProposals ?? []), ...(simulation.revisedProposal ? [simulation.revisedProposal] : [])];
    const runnerUp = [...verdict.scores].filter((score) => score.feasible && score.proposalId !== selectedProposal.id).sort((a, b) => b.compositeScore - a.compositeScore)[0];
    return candidates.find((candidate) => candidate.id === runnerUp?.proposalId) ?? null;
  }, [verdict.feasible, selectedProposal, simulation]);

  const verdictBannerTitle = !verdict.feasible
    ? liveDebate
      ? verdict.selectedProposalId ? 'SELECTED ROUTE UNAVAILABLE' : verdictStatus
      : 'NO FEASIBLE PROPOSAL FOUND'
    : `${verdict.selectedLabel.replace(/ \(.*\)/, '').toUpperCase()} SELECTED`;

  const verdictAccent = !verdict.feasible
    ? '#FF8B83'
    : verdict.selectedAgent === 'efficiency'
    ? '#F7B955'
    : '#9BC5AC';

  const criteriaChecklist = [
    { label: 'Path Validity', status: verdict.deterministicCheckPassed ? 'PASS' : 'FAIL', ok: verdict.deterministicCheckPassed },
    { label: 'Distance', status: selectedProposal?.metrics ? `${selectedProposal.metrics.distance} ${liveDebate ? 'm' : 'steps'}` : 'N/A', ok: verdict.feasible },
    { label: 'Min Clearance', status: selectedProposal?.metrics ? `${selectedProposal.metrics.minClearance} ${liveDebate ? 'm' : 'cells'}` : 'N/A', ok: verdict.feasible },
    { label: 'Weighted Cost', status: selectedProposal?.metrics ? selectedProposal.metrics.weightedCost.toFixed(1) : 'N/A', ok: verdict.feasible },
    { label: 'Expanded Nodes', status: selectedProposal?.metrics ? String(selectedProposal.metrics.nodesExpanded) : 'N/A', ok: true },
    { label: 'Compute Eff.', status: selectedProposal?.metrics ? `${selectedProposal.metrics.computeMs.toFixed(2)}ms` : 'N/A', ok: true },
    { label: 'User Priorities', status: `${priorities.efficiencyWeight}/${safetyWeight}`, ok: true },
    { label: 'Verification Log', status: verdict.deterministicCheckPassed ? 'LOCKED' : 'BLOCKED', ok: verdict.deterministicCheckPassed },
  ];

  // Horizontal benchmark bar metrics
  const selM = selectedProposal?.metrics;
  const baseM = baselineProposal.metrics;
  const benchmarkBars =
    selM && baseM
      ? [
          {
            label: 'Path Distance (lower faster)',
            maVal: selM.distance,
            baseVal: baseM.distance,
            maLabel: `${selM.distance} stp`,
            baseLabel: `${baseM.distance} stp`,
            maxVal: Math.max(selM.distance, baseM.distance, 1),
          },
          {
            label: 'Weighted Hazard Cost (lower safer)',
            maVal: selM.weightedCost,
            baseVal: baseM.weightedCost,
            maLabel: selM.weightedCost.toFixed(1),
            baseLabel: baseM.weightedCost.toFixed(1),
            maxVal: Math.max(selM.weightedCost, baseM.weightedCost, 1),
          },
          {
            label: 'Mean Clearance (higher safer)',
            maVal: selM.meanClearance,
            baseVal: baseM.meanClearance,
            maLabel: `${selM.meanClearance.toFixed(2)}c`,
            baseLabel: `${baseM.meanClearance.toFixed(2)}c`,
            maxVal: Math.max(selM.meanClearance, baseM.meanClearance, 4),
          },
        ]
      : [];

  return (
    <div
      className="space-y-3"
      data-testid={stage === 'verdict' ? 'stage-verdict-panel' : 'stage-replay-panel'}
    >
      {/* Smooth Interpolated Replay Live Telemetry (Stage 05 top priority) */}
      {stage === 'replay' && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.18 }}
          className="bg-[#090909] border border-[#554633] p-3 space-y-2.5"
        >
          <div className="flex items-center justify-between gap-2 pb-2 border-b border-[#2B251F]">
            <div className="flex items-center gap-2 min-w-0">
              {verdict.selectedAgent && (
                <RobotPreviewIcon role={verdict.selectedAgent} size={20} />
              )}
              <div className="min-w-0">
                <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
                  SMOOTH INTERPOLATED REPLAY
                </div>
                <div className="text-[12px] font-semibold text-[#F5EBD8] truncate">
                  {verdict.selectedLabel}
                </div>
              </div>
            </div>

            {replayPose?.arrived ? (
              <span className="px-2 py-0.5 bg-[#7AD7A6]/15 border border-[#7AD7A6]/60 text-[10px] font-mono text-[#7AD7A6] shrink-0">
                GOAL ARRIVED
              </span>
            ) : (
              <span className="text-[10px] font-mono text-[#F7B955] shrink-0">
                {isPlayingPlayback ? 'IN TRANSIT' : 'STANDBY'}
              </span>
            )}
          </div>

          {replayPose ? (
            <>
              <div className="grid grid-cols-3 gap-1.5 font-mono text-[11px] tabular-nums">
                <div className="bg-[#080706] border border-[#2B251F] p-2">
                  <span className="text-[9px] text-[#9C8C76] block uppercase">CELL POS</span>
                  <span className="text-[#F5EBD8] font-semibold">
                    {formatCoord(replayPose.currentCoord)}
                  </span>
                </div>
                <div className="bg-[#080706] border border-[#2B251F] p-2">
                  <span className="text-[9px] text-[#9C8C76] block uppercase">HEADING</span>
                  <span className="text-[#F5EBD8] text-[10px] flex items-center gap-1">
                    <Compass className="w-3 h-3 text-[#F7B955] shrink-0" aria-hidden="true" />
                    <span className="truncate">{replayPose.heading.split(' ')[0]}</span>
                  </span>
                </div>
                <div className="bg-[#080706] border border-[#2B251F] p-2">
                  <span className="text-[9px] text-[#9C8C76] block uppercase">CLEARANCE</span>
                  <span
                    className={
                      replayPose.clr <= 1 ? 'text-[#F7B955]' : 'text-[#7AD7A6]'
                    }
                  >
                    {replayPose.clr} cell{replayPose.clr === 1 ? '' : 's'}
                  </span>
                </div>
              </div>

              <div className="space-y-1">
                <div className="flex items-center justify-between text-[9px] font-mono text-[#9C8C76] tabular-nums">
                  <span>
                    STEP {String(replayPose.stepIndex).padStart(2, '0')} /{' '}
                    {String(replayPose.total).padStart(2, '0')}
                  </span>
                  <span>
                    {Math.round(
                      (Math.min(playbackProgress, replayPose.total) /
                        Math.max(1, replayPose.total)) *
                        100
                    )}
                    % COMPLETE
                  </span>
                </div>
                <div className="h-1 bg-[#080706] border border-[#2B251F] overflow-hidden">
                  <div
                    className="h-full"
                    style={{
                      width: `${Math.min(
                        100,
                        (playbackProgress / Math.max(1, replayPose.total)) * 100
                      )}%`,
                      backgroundColor: replayPose.arrived ? '#7AD7A6' : verdictAccent,
                    }}
                  />
                </div>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={onTogglePlayback}
                  className="flex-1 h-8 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[11px] font-semibold font-mono uppercase rounded-[2px] flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  {isPlayingPlayback ? (
                    <Pause className="w-3.5 h-3.5" aria-hidden="true" />
                  ) : (
                    <Play className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
                  )}
                  <span>
                    {isPlayingPlayback
                      ? 'Pause Traversal'
                      : replayPose.arrived
                      ? 'Replay Traversal'
                      : 'Play Traversal'}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={onReplaySimulation}
                  className="h-8 px-2.5 bg-[#191715] hover:bg-[#29241F] border border-[#554633] text-[11px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center gap-1 cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Full Sequence</span>
                </button>
              </div>
            </>
          ) : (
            <div className="p-2.5 bg-[#080706] border border-[#FF8B83]/40 text-[11px] text-[#C8B99F]">
              Traversal disabled — deterministic verification confirmed no continuous path connects Start to Goal.
            </div>
          )}
        </motion.div>
      )}

      {/* Neutral Judge Agent Authority Banner (Distinct #F2E4C6 Judge Identity) */}
      <section
        aria-label="Judge Agent verdict"
        className="bg-[#090909] border border-[#806B50] overflow-hidden"
      >
        <div className="px-3 py-2 bg-[#1B2227] border-b border-[#554633] flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <AgentGlyph role="judge" size={16} className="shrink-0" />
            <div className="min-w-0">
              <div className="text-[11px] font-mono font-semibold tracking-[0.08em] text-[#F2E4C6]">
                JUDGE AGENT · RUBRIC ARBITER
              </div>
            </div>
          </div>
          <span className="text-[9px] font-mono uppercase tracking-[0.06em] text-[#C8B99F] shrink-0">
            {liveDebate
              ? simulation.stopReason === 'rebuttal_failed' ? 'DEBATE INCOMPLETE'
                : verdict.feasible ? verdictStatus : 'RUN OUTCOME'
              : verdict.feasible ? 'EVALUATION COMPLETE' : 'DETERMINISTIC HALT'}
          </span>
        </div>

        {/* Restrained Prominent Verdict Banner */}
        <div
          className="px-3.5 py-3 bg-[#141210] border-b border-[#3A3026] space-y-1.5"
          style={{ borderLeftWidth: '3px', borderLeftColor: verdictAccent }}
        >
          <div className="flex items-center justify-between gap-2">
            <span
              className="font-display text-[14px] font-bold tracking-[0.04em]"
              style={{ color: verdictAccent }}
            >
              {verdictBannerTitle}
            </span>
            {confidenceLabel && (
              <span className="text-[9px] font-mono text-[#F2E4C6] bg-[#080706] border border-[#554633] px-1.5 py-0.5 tabular-nums shrink-0">
                {confidenceLabel}
              </span>
            )}
          </div>
          {verdict.rationaleHeadline !== verdictBannerTitle && (
            <p className="text-[12px] text-[#F5EBD8] font-medium leading-snug">
              {verdict.rationaleHeadline}
            </p>
          )}
          <p className="text-[11px] text-[#C8B99F] leading-relaxed">
            {verdict.rationaleBody}
          </p>
          {(noSelection || simulation.stopReason === 'rebuttal_failed') && Boolean(simulation.agentFailures?.length) && (
            <ul className="space-y-1 text-[11px] text-[#FFAA9F]">
              {simulation.agentFailures?.map(({ agent, code }, index) => (
                <li key={index}>{agent} · {code.replace(/_/g, ' ').toLowerCase()}</li>
              ))}
            </ul>
          )}
        </div>

        {/* Criteria Evaluated Checklist */}
        <div className="p-3 space-y-2">
          {!noSelection && (
            <>
              <div className="text-[9px] font-mono uppercase tracking-[0.12em] text-[#9C8C76]">
                CRITERIA EVALUATED BY JUDGE
              </div>
              <div className="grid grid-cols-2 gap-1.5 text-[10px] font-mono">
                {criteriaChecklist.map((c) => (
                  <div
                    key={c.label}
                    className="px-2 py-1 bg-[#080706] border border-[#2B251F] flex items-center justify-between gap-1"
                  >
                    <span className="text-[#C8B99F] truncate">{c.label}</span>
                    <span
                      className={`font-semibold shrink-0 tabular-nums ${
                        c.ok ? 'text-[#F5EBD8]' : 'text-[#FF8B83]'
                      }`}
                    >
                      {c.status}
                    </span>
                  </div>
                ))}
              </div>
            </>
          )}

          {/* Priority-Weighted Rubric Scores */}
          {sortedScores.length > 0 && (
            <div className="pt-1 space-y-1.5">
              <div className="flex items-center justify-between text-[9px] font-mono uppercase text-[#9C8C76]">
                <span>{noSelection ? 'VERIFIED CANDIDATE SCORES' : 'WEIGHTED RUBRIC SCORES'}</span>
                <span>CLICK TO FOCUS ROUTE</span>
              </div>
              {sortedScores.map((sc) => {
                const isWinner = sc.proposalId === verdict.selectedProposalId;
                const focused = routeFocus === sc.agent;
                return (
                  <button
                    key={sc.proposalId}
                    type="button"
                    onClick={() => onChangeRouteFocus(focused ? 'all' : sc.agent)}
                    className={`w-full text-left p-2 border transition-colors cursor-pointer ${
                      isWinner
                        ? 'bg-[#29241F] border-[#806B50]'
                        : 'bg-[#080706] border-[#2B251F] hover:border-[#554633]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px] mb-1">
                      <span className="font-medium text-[#F5EBD8] flex items-center gap-1.5 truncate">
                        <AgentGlyph role={sc.agent} size={12} />
                        <span className="truncate">{sc.label}</span>
                        {isWinner && (
                          <span className="text-[9px] font-mono text-[#7AD7A6] uppercase">
                            [SELECTED]
                          </span>
                        )}
                      </span>
                      <span className="font-mono font-semibold text-[#F5EBD8] tabular-nums shrink-0">
                        {sc.compositeScore.toFixed(1)}
                      </span>
                    </div>
                    <div className="h-1 bg-[#090909] overflow-hidden mb-1">
                      <div
                        className="h-full"
                        style={{
                          width: `${Math.min(100, sc.compositeScore)}%`,
                          backgroundColor:
                            sc.agent === 'efficiency' ? '#F7B955' : '#9BC5AC',
                        }}
                      />
                    </div>
                    <div className="flex items-center justify-between text-[9px] font-mono text-[#C8B99F] tabular-nums">
                      <span>EFF {sc.efficiencyScore.toFixed(1)}</span>
                      <span>SAF {sc.safetyScore.toFixed(1)}</span>
                      <span>CLR PEN -{sc.clearancePenalty.toFixed(1)}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Multi-Agent vs Single-Agent Baseline Benchmark Comparison */}
      {noSelection ? (
        <p className="border border-[#3A3026] p-3 text-[11px] text-[#C8B99F]">
          {comparison.summaryHeadline}
        </p>
      ) : (
      <section
        aria-label="Baseline benchmark comparison"
        className="bg-[#090909] border border-[#3A3026] overflow-hidden"
      >
        <div className="px-3 py-2 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2">
          <span className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F5EBD8]">
            Multi-Agent vs Single-Agent Baseline
          </span>
          <span
            className={`text-[9px] font-mono uppercase font-semibold ${
              comparison.outcome === 'debate_improved'
                ? 'text-[#7AD7A6]'
                : comparison.outcome === 'infeasible'
                ? 'text-[#FF8B83]'
                : 'text-[#C8B99F]'
            }`}
          >
            {comparison.outcome === 'debate_improved'
              ? 'IMPROVED'
              : comparison.outcome === 'baseline_parity'
              ? 'PARITY'
              : comparison.outcome === 'infeasible'
              ? 'INFEASIBLE'
              : 'TRADEOFF'}
          </span>
        </div>

        <div className="p-3 space-y-3">
          <div>
            <div className="text-[12px] font-medium text-[#F5EBD8]">
              {comparison.summaryHeadline}
            </div>
            <p className="text-[11px] text-[#C8B99F] leading-relaxed mt-0.5">
              {comparison.summaryDetail}
            </p>
          </div>

          {/* Horizontal Comparison Bars */}
          {benchmarkBars.length > 0 && (
            <div className="space-y-2">
              {benchmarkBars.map((bar) => (
                <div key={bar.label} className="space-y-1">
                  <div className="flex items-center justify-between text-[10px] font-mono">
                    <span className="text-[#C8B99F]">{bar.label}</span>
                    <span className="text-[#9C8C76] tabular-nums">
                      MA {bar.maLabel} · BASE {bar.baseLabel}
                    </span>
                  </div>
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="w-8 text-[9px] font-mono text-[#F5EBD8]">MA</span>
                      <div className="flex-1 h-1.5 bg-[#080706] border border-[#2B251F]">
                        <div
                          className="h-full"
                          style={{
                            width: `${Math.max(4, (bar.maVal / bar.maxVal) * 100)}%`,
                            backgroundColor: verdictAccent,
                          }}
                        />
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="w-8 text-[9px] font-mono text-[#B7AA94]">BASE</span>
                      <div className="flex-1 h-1.5 bg-[#080706] border border-[#2B251F]">
                        <div
                          className="h-full bg-[#B7AA94]"
                          style={{
                            width: `${Math.max(4, (bar.baseVal / bar.maxVal) * 100)}%`,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Structured Benchmark Table */}
          <div className="overflow-x-auto border border-[#2B251F] bg-[#080706]">
            <table className="w-full text-left border-collapse text-[10px] font-mono tabular-nums">
              <thead>
                <tr className="border-b border-[#2B251F] text-[#9C8C76] uppercase">
                  <th className="py-1.5 px-2 font-medium">Metric</th>
                  <th className="py-1.5 px-2 font-medium text-[#F5EBD8]">Multi-Agent</th>
                  <th className="py-1.5 px-2 font-medium text-[#B7AA94]">Baseline</th>
                  <th className="py-1.5 px-2 font-medium text-right">Delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#191715]">
                {[
                  {
                    label: 'Distance',
                    ma: selM ? `${selM.distance} stp` : '—',
                    base: baseM ? `${baseM.distance} stp` : '—',
                    delta: formatSigned(comparison.distanceDelta, ' stp'),
                    tone:
                      comparison.distanceDelta !== null && comparison.distanceDelta < 0
                        ? 'text-[#7AD7A6]'
                        : comparison.distanceDelta !== null && comparison.distanceDelta > 0
                        ? 'text-[#F7B955]'
                        : 'text-[#C8B99F]',
                  },
                  {
                    label: 'Min Clearance',
                    ma: selM ? `${selM.minClearance}c` : '—',
                    base: baseM ? `${baseM.minClearance}c` : '—',
                    delta: formatSigned(comparison.minClearanceDelta, 'c'),
                    tone:
                      comparison.minClearanceDelta !== null && comparison.minClearanceDelta > 0
                        ? 'text-[#7AD7A6]'
                        : comparison.minClearanceDelta !== null && comparison.minClearanceDelta < 0
                        ? 'text-[#FF8B83]'
                        : 'text-[#C8B99F]',
                  },
                  {
                    label: 'Weighted Cost',
                    ma: selM ? selM.weightedCost.toFixed(1) : '—',
                    base: baseM ? baseM.weightedCost.toFixed(1) : '—',
                    delta: formatSigned(comparison.weightedCostDelta),
                    tone:
                      comparison.weightedCostDelta !== null && comparison.weightedCostDelta < 0
                        ? 'text-[#7AD7A6]'
                        : comparison.weightedCostDelta !== null && comparison.weightedCostDelta > 0
                        ? 'text-[#F7B955]'
                        : 'text-[#C8B99F]',
                  },
                  {
                    label: 'Validity',
                    ma: verdict.feasible ? 'VALID' : 'NO PATH',
                    base: baselineProposal.verification.valid ? 'VALID' : 'NO PATH',
                    delta: verdict.feasible === baselineProposal.verification.valid ? 'MATCH' : 'DIFF',
                    tone: verdict.feasible ? 'text-[#7AD7A6]' : 'text-[#FF8B83]',
                  },
                  {
                    label: 'Expanded Nodes',
                    ma: String(
                      (simulation.efficiencyInitial.metrics?.nodesExpanded ?? 0) +
                        (simulation.safetyInitial.metrics?.nodesExpanded ?? 0)
                    ),
                    base: String((baselineProposal.metrics?.nodesExpanded ?? 0)),
                    delta: `+${
                      (simulation.efficiencyInitial.metrics?.nodesExpanded ?? 0) +
                      (simulation.safetyInitial.metrics?.nodesExpanded ?? 0) -
                      (baselineProposal.metrics?.nodesExpanded ?? 0)
                    }`,
                    tone: 'text-[#C8B99F]',
                  },
                  ...(!liveDebate ? [{
                    label: 'Decision Latency',
                    ma: `${multiAgentLatencyMs} ms`,
                    base: `${baselineLatencyMs} ms`,
                    delta: `+${multiAgentLatencyMs - baselineLatencyMs} ms`,
                    tone: 'text-[#F7B955]',
                  }] : []),
                ].map((r) => (
                  <tr key={r.label}>
                    <td className="py-1.5 px-2 font-sans text-[#C8B99F]">{r.label}</td>
                    <td className="py-1.5 px-2 text-[#F5EBD8]">{r.ma}</td>
                    <td className="py-1.5 px-2 text-[#B7AA94]">{r.base}</td>
                    <td className={`py-1.5 px-2 text-right ${r.tone}`}>{r.delta}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
      )}

      {/* Primary Stage 04 -> Stage 05 Transition CTA */}
      {stage === 'verdict' && verdict.feasible && (
        <button
          type="button"
          onClick={onLaunchSmoothReplay}
          className="w-full h-9 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-2 transition-colors cursor-pointer"
        >
          <span>Launch Smooth Route Replay</span>
          <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
        </button>
      )}

      {/* Complete Mission Debrief Dossier */}
      <section
        aria-label="Mission debrief report"
        className="bg-[#090909] border border-[#3A3026] overflow-hidden"
      >
        <button
          type="button"
          aria-expanded={debriefExpanded}
          onClick={() => setDebriefExpanded((v) => !v)}
          className="w-full px-3 py-2.5 bg-[#141210] hover:bg-[#1A2126] flex items-center justify-between gap-2 text-left cursor-pointer"
        >
          <span className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.1em] text-[#F5EBD8]">
            <FileText className="w-3.5 h-3.5 text-[#F2E4C6]" aria-hidden="true" />
            <span>Mission debrief</span>
          </span>
          <span className="text-[10px] font-mono text-[#C8B99F]">
            {debriefExpanded ? 'HIDE' : 'EXPAND'}
          </span>
        </button>

        {debriefExpanded && (
          <div className="p-3 border-t border-[#3A3026] space-y-2.5 text-[11px]">
            <div className="grid grid-cols-2 gap-2 font-mono text-[10px] bg-[#080706] border border-[#2B251F] p-2 tabular-nums">
              <div>
                <span className="text-[#9C8C76] block text-[9px]">SCENARIO</span>
                <span className="text-[#F5EBD8]">{activePreset.name}</span>
              </div>
              <div>
                <span className="text-[#9C8C76] block text-[9px]">STATUS</span>
                <span className={verdict.feasible ? 'text-[#7AD7A6]' : 'text-[#FF8B83]'}>
                  {liveDebate ? verdictStatus : verdict.feasible ? 'COMPLETED · VERIFIED' : 'ABORTED · INFEASIBLE'}
                </span>
              </div>
              <div>
                <span className="text-[#9C8C76] block text-[9px]">CORRIDOR</span>
                <span className="text-[#F5EBD8]">
                  {formatCoord(simulation.gridSnapshot.start)} →{' '}
                  {formatCoord(simulation.gridSnapshot.goal)}
                </span>
              </div>
              <div>
                <span className="text-[#9C8C76] block text-[9px]">WEIGHTS / CLR</span>
                <span className="text-[#F5EBD8]">
                  {priorities.efficiencyWeight}/{safetyWeight}% · ≥{priorities.minClearanceTarget}c
                </span>
              </div>
            </div>

            <div className="space-y-1.5 text-[#C8B99F] leading-snug">
              <div>
                <strong className="text-[#F5EBD8] font-medium">Selected Route: </strong>
                {selectedProposal && selectedProposal.metrics
                  ? `${selectedProposal.label} (${selectedProposal.metrics.distance} steps, min clr ${selectedProposal.metrics.minClearance}c, cost ${selectedProposal.metrics.weightedCost.toFixed(1)}).`
                  : 'None — sector blocked.'}
              </div>
              <div>
                <strong className="text-[#F5EBD8] font-medium">Rejected Route: </strong>
                {rejectedProposal && rejectedProposal.metrics
                  ? `${rejectedProposal.label} (${rejectedProposal.metrics.distance} steps, min clr ${rejectedProposal.metrics.minClearance}c, cost ${rejectedProposal.metrics.weightedCost.toFixed(1)}).`
                  : 'All proposals rejected by deterministic connectivity gate.'}
              </div>
              <div>
                <strong className="text-[#F5EBD8] font-medium">Debate Summary: </strong>
                {roundsExecuted} round{roundsExecuted === 1 ? '' : 's'} executed across{' '}
                {simulation.debateLog.length} tactical records;{' '}
                {simulation.revisedProposal
                  ? `revision issued by ${simulation.revisedProposal.agent} agent.`
                  : 'proposals retained without redundant revision.'}
              </div>
              <div>
                <strong className="text-[#F5EBD8] font-medium">Verification Audit: </strong>
                {verdict.deterministicCheckPassed ? (
                  <span className="text-[#7AD7A6]">
                    Passed orthogonal adjacency, grid bounds, start/goal anchor, and zero-collision checks.
                  </span>
                ) : (
                  <span className="text-[#FF8B83] inline-flex items-center gap-1">
                    <AlertTriangle className="w-3 h-3 inline" aria-hidden="true" />
                    Blocked by deterministic connectivity gate.
                  </span>
                )}
              </div>
            </div>
          </div>
        )}
      </section>

      {/* All 5 Final Tactical Actions */}
      <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-2">
        <div className="text-[9px] font-mono uppercase tracking-[0.12em] text-[#9C8C76]">
          POST-MISSION COMMAND ACTIONS
        </div>

        <button
          type="button"
          onClick={onSaveMissionReport}
          className={`w-full h-8 border rounded-[2px] text-[11px] font-mono uppercase tracking-[0.06em] flex items-center justify-center gap-1.5 transition-colors cursor-pointer ${
            isReportSaved
              ? 'bg-[#0E1614] border-[#7AD7A6] text-[#7AD7A6]'
              : 'bg-[#191715] hover:bg-[#29241F] border-[#806B50] hover:border-[#F7B955] text-[#F5EBD8]'
          }`}
        >
          {isReportSaved ? (
            <>
              <BookmarkCheck className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Mission Report Saved to Archive</span>
            </>
          ) : (
            <>
              <Save className="w-3.5 h-3.5 text-[#F7B955]" aria-hidden="true" />
              <span>Save Mission Report</span>
            </>
          )}
        </button>

        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={onRunAnotherMission}
            className="h-8 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center justify-center gap-1 cursor-pointer"
          >
            <Plus className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
            <span>Run Another Mission</span>
          </button>

          <button
            type="button"
            onClick={onModifyScenario}
            className="h-8 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center justify-center gap-1 cursor-pointer"
          >
            <Edit3 className="w-3 h-3 text-[#9BC5AC]" aria-hidden="true" />
            <span>Modify Scenario</span>
          </button>

          <button
            type="button"
            onClick={onViewCompleteDebate}
            className="h-8 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center justify-center gap-1 cursor-pointer"
          >
            <MessageSquare className="w-3 h-3 text-[#C8B99F]" aria-hidden="true" />
            <span>View Complete Debate</span>
          </button>

          <button
            type="button"
            onClick={onReturnToOverview}
            className="h-8 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center justify-center gap-1 cursor-pointer"
          >
            <Home className="w-3 h-3 text-[#C8B99F]" aria-hidden="true" />
            <span>Return to Overview</span>
          </button>
        </div>
      </div>

      {simulation.serverSessionId && (
        <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-2.5">
          <div className="flex items-center justify-between text-[9px] font-mono uppercase tracking-[0.12em] text-[#9BC5AC]">
            <span>SERVER SESSION ARTIFACTS ({simulation.serverStatus ?? 'ARCHIVED'})</span>
            <span>{simulation.serverSessionId.slice(0, 12)}</span>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            {onExportDebate && simulation.serverStatus === 'COMPLETED' && (
              <>
                <button
                  type="button"
                  onClick={() => void onExportDebate(simulation.serverSessionId!, 'json')}
                  className="h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] text-[10px] font-mono text-[#F5EBD8] cursor-pointer"
                >
                  Export JSON
                </button>
                <button
                  type="button"
                  onClick={() => void onExportDebate(simulation.serverSessionId!, 'csv')}
                  className="h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#3A3026] text-[10px] font-mono text-[#F5EBD8] cursor-pointer"
                >
                  Export CSV
                </button>
              </>
            )}
            {onRerunDebate && (
              <button
                type="button"
                disabled={serverActionBusy}
                onClick={async () => {
                  setServerActionBusy(true);
                  setServerActionMsg(null);
                  try {
                    await onRerunDebate(simulation.serverSessionId!);
                  } catch (err) {
                    setServerActionMsg(err instanceof Error ? err.message : 'Rerun failed');
                  } finally {
                    setServerActionBusy(false);
                  }
                }}
                className="h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#554633] text-[10px] font-mono text-[#F7B955] cursor-pointer disabled:opacity-50"
              >
                Server Rerun
              </button>
            )}
            {onReplanDebate && (
              <button
                type="button"
                disabled={serverActionBusy}
                onClick={async () => {
                  setServerActionBusy(true);
                  setServerActionMsg(null);
                  try {
                    await onReplanDebate(simulation.serverSessionId!);
                  } catch (err) {
                    setServerActionMsg(err instanceof Error ? err.message : 'Replan failed');
                  } finally {
                    setServerActionBusy(false);
                  }
                }}
                className="h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#554633] text-[10px] font-mono text-[#9BC5AC] cursor-pointer disabled:opacity-50"
              >
                Replan Current Grid
              </button>
            )}
          </div>

          {onOverrideCandidate && simulation.serverStatus === 'COMPLETED' && sortedScores.length > 0 && (
            <form
              className="pt-2 border-t border-[#2B251F] space-y-1.5"
              onSubmit={async (e) => {
                e.preventDefault();
                const targetId = overrideCandidateId || sortedScores[0]?.proposalId;
                if (!targetId || !overrideReason.trim()) return;
                setServerActionBusy(true);
                setServerActionMsg(null);
                try {
                  await onOverrideCandidate(simulation.serverSessionId!, targetId, overrideReason.trim());
                  setOverrideReason('');
                  setServerActionMsg('Audited human selection recorded.');
                } catch (err) {
                  setServerActionMsg(err instanceof Error ? err.message : 'Override failed');
                } finally {
                  setServerActionBusy(false);
                }
              }}
            >
              <div className="text-[9px] font-mono uppercase text-[#9C8C76]">
                Audited Human Override (Eligible Candidates Only)
              </div>
              <select
                value={overrideCandidateId || sortedScores[0]?.proposalId || ''}
                onChange={(e) => setOverrideCandidateId(e.target.value)}
                className="game-input w-full h-8 text-[11px]"
              >
                {sortedScores.map((s) => (
                  <option key={s.proposalId} value={s.proposalId}>
                    {s.label} ({s.compositeScore.toFixed(1)} pts)
                  </option>
                ))}
              </select>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  required
                  maxLength={400}
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="Justification for manual route override..."
                  className="game-input flex-1 h-8 text-[11px]"
                />
                <button
                  type="submit"
                  disabled={serverActionBusy || !overrideReason.trim()}
                  className="h-8 px-2.5 bg-[#29241F] hover:bg-[#3A3026] border border-[#F7B955]/60 text-[#F7B955] text-[10px] font-mono cursor-pointer disabled:opacity-45"
                >
                  Select
                </button>
              </div>
            </form>
          )}

          {serverActionMsg && (
            <div className="text-[10px] font-mono text-[#9BC5AC]">{serverActionMsg}</div>
          )}
        </div>
      )}

      {/* Deterministic Gate Badge */}
      {!noSelection && <div className="flex items-center justify-between px-2.5 py-1.5 bg-[#080706] border border-[#2B251F] text-[10px] font-mono">
        <span className="text-[#9C8C76]">DETERMINISTIC VERIFICATION GATE</span>
        <span
          className={`inline-flex items-center gap-1 ${
            verdict.deterministicCheckPassed ? 'text-[#7AD7A6]' : 'text-[#FF8B83]'
          }`}
        >
          {verdict.deterministicCheckPassed ? (
            <Check className="w-3 h-3" aria-hidden="true" />
          ) : (
            <X className="w-3 h-3" aria-hidden="true" />
          )}
          <span>{verdict.deterministicCheckPassed ? 'PASS · 0 COLLISIONS' : 'BLOCKED'}</span>
        </span>
      </div>}
    </div>
  );
}
