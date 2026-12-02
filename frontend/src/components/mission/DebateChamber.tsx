import { Fragment, useMemo, useState } from 'react';
import { motion } from 'motion/react';
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  FastForward,
  Pause,
  Play,
  RotateCcw,
  X,
} from 'lucide-react';
import type {
  Coord,
  DebateEntry,
  RouteFocus,
  SimulationResult,
} from '../../types/simulation';
import { formatCoord, ROW_LABELS } from '../../engine/pathfinding';
import { AgentGlyph } from '../AgentGlyph';

interface DebateChamberProps {
  simulation: SimulationResult;
  visibleDebateCount: number;
  isDebatePlaying: boolean;
  highlightedCoord: Coord | null;
  routeFocus: RouteFocus;
  onHighlightCoord: (coord: Coord | null) => void;
  onSelectCell: (coord: Coord | null) => void;
  onChangeRouteFocus: (focus: RouteFocus) => void;
  onToggleDebatePlay: () => void;
  onStepDebate: (delta: number) => void;
  onReplayRound: (roundNumber: number) => void;
  onReloadHistory: () => void;
  canViewVerdict: boolean;
  onSkipToVerdict: () => void;
  onProceedToVerdict: () => void;
  canIntervene?: boolean;
  onSubmitChallenge?: (reason: string) => Promise<void>;
  onRequestRound?: (reason: string) => Promise<void>;
}

const COORD_TOKEN_REGEX = /\b([A-T])-(\d{2})\b/g;

function parseCoordToken(token: string, rows: number, cols: number): Coord | null {
  const match = /^([A-T])-(\d{2})$/.exec(token);
  if (!match) return null;
  const row = ROW_LABELS.indexOf(match[1]);
  const col = parseInt(match[2], 10) - 1;
  if (row < 0 || row >= rows || col < 0 || col >= cols) return null;
  return { row, col };
}

function speakerAccent(speaker: DebateEntry['speaker']): string {
  switch (speaker) {
    case 'efficiency':
      return '#F7B955';
    case 'safety':
      return '#9BC5AC';
    case 'judge':
      return '#F2E4C6';
    case 'baseline':
      return '#B7AA94';
    case 'verifier':
      return '#7AD7A6';
  }
}

export function DebateChamber({
  simulation,
  visibleDebateCount,
  isDebatePlaying,
  highlightedCoord,
  routeFocus,
  onHighlightCoord,
  onSelectCell,
  onChangeRouteFocus,
  onToggleDebatePlay,
  onStepDebate,
  onReplayRound,
  onReloadHistory,
  canViewVerdict,
  onSkipToVerdict,
  onProceedToVerdict,
  canIntervene = false,
  onSubmitChallenge,
  onRequestRound,
}: DebateChamberProps) {
  const [roundFilter, setRoundFilter] = useState<'all' | number>('all');
  const [interventionReason, setInterventionReason] = useState('');
  const [interventionBusy, setInterventionBusy] = useState(false);
  const [interventionNotice, setInterventionNotice] = useState<string | null>(null);

  const totalEntries = simulation.debateLog.length;
  const clampedCount = Math.max(0, Math.min(totalEntries, visibleDebateCount));
  const revealedEntries = useMemo(
    () => simulation.debateLog.slice(0, clampedCount),
    [simulation.debateLog, clampedCount]
  );

  const activeEntry = revealedEntries[revealedEntries.length - 1] ?? simulation.debateLog[0];
  const activeRoundNumber = activeEntry?.roundNumber ?? 1;
  const activeRoundLabel = activeEntry?.roundLabel ?? 'ROUND 01 — INITIAL PROPOSALS';
  const caughtUp = clampedCount >= totalEntries && totalEntries > 0;
  const awaitingLiveVerdict = simulation.mode === 'live_debate' && !canViewVerdict;
  const historyStatus = simulation.debateHistoryStatus;
  const incompleteDebate = simulation.mode === 'live_debate' &&
    (simulation.stopReason === 'rebuttal_failed' || simulation.stopReason === 'insufficient_proposals' ||
      simulation.stopReason === 'deadline_exceeded' || simulation.stopReason === 'budget_exhausted');
  const hasVerdict = Boolean(simulation.verdict.serverOutcome) || simulation.mode !== 'live_debate';
  const playbackDisabled = awaitingLiveVerdict || historyStatus === 'loading' || totalEntries === 0;
  const debateConcluded = caughtUp && !awaitingLiveVerdict && !historyStatus;

  const availableRounds = useMemo(() => {
    const set = new Set<number>();
    for (const e of simulation.debateLog) {
      set.add(e.roundNumber);
    }
    return Array.from(set).sort((a, b) => a - b);
  }, [simulation.debateLog]);

  const displayedEntries = useMemo(() => {
    if (roundFilter === 'all') return revealedEntries;
    return revealedEntries.filter((e) => e.roundNumber === roundFilter);
  }, [revealedEntries, roundFilter]);

  const selectRound = (round: 'all' | number) => {
    setRoundFilter(round);
    if (awaitingLiveVerdict || !totalEntries) return;
    const last = round === 'all'
      ? totalEntries - 1
      : simulation.debateLog.reduce((lastIndex, entry, index) =>
          entry.roundNumber === round ? index : lastIndex, -1);
    if (last >= 0) onStepDebate(last + 1 - clampedCount);
  };

  const previousMatchingEntry = roundFilter === 'all'
    ? clampedCount - 2
    : displayedEntries.length > 1
      ? simulation.debateLog.indexOf(displayedEntries[displayedEntries.length - 2])
      : -1;
  const nextMatchingEntry = roundFilter === 'all'
    ? clampedCount < totalEntries ? clampedCount : -1
    : simulation.debateLog.findIndex((entry, index) =>
        index >= clampedCount && entry.roundNumber === roundFilter);

  const handleCoordHover = (coord: Coord | null, associatedAgent?: 'efficiency' | 'safety') => {
    onHighlightCoord(coord);
    if (coord) {
      onSelectCell(coord);
      if (associatedAgent) {
        onChangeRouteFocus(associatedAgent);
      }
    }
  };

  const handleCoordClick = (coord: Coord, associatedAgent?: 'efficiency' | 'safety') => {
    const isSame =
      highlightedCoord?.row === coord.row && highlightedCoord?.col === coord.col;
    if (isSame) {
      onHighlightCoord(null);
      onChangeRouteFocus('all');
    } else {
      onHighlightCoord(coord);
      onSelectCell(coord);
      if (associatedAgent) {
        onChangeRouteFocus(associatedAgent);
      }
    }
  };

  const renderInlineCoordinateText = (
    text: string,
    associatedAgent?: 'efficiency' | 'safety'
  ) => {
    const parts: (string | { token: string; coord: Coord })[] = [];
    let lastIndex = 0;
    const rows = simulation.gridSnapshot.rows;
    const cols = simulation.gridSnapshot.cols;

    for (const match of text.matchAll(COORD_TOKEN_REGEX)) {
      const idx = match.index ?? 0;
      if (idx > lastIndex) {
        parts.push(text.slice(lastIndex, idx));
      }
      const token = match[0];
      const parsed = parseCoordToken(token, rows, cols);
      if (parsed) {
        parts.push({ token, coord: parsed });
      } else {
        parts.push(token);
      }
      lastIndex = idx + token.length;
    }

    if (lastIndex < text.length) {
      parts.push(text.slice(lastIndex));
    }

    return parts.map((part, i) => {
      if (typeof part === 'string') {
        return <Fragment key={i}>{part}</Fragment>;
      }
      const isActive =
        highlightedCoord?.row === part.coord.row &&
        highlightedCoord?.col === part.coord.col;
      return (
        <button
          key={`${part.token}-${i}`}
          type="button"
          onMouseEnter={() => handleCoordHover(part.coord, associatedAgent)}
          onFocus={() => handleCoordHover(part.coord, associatedAgent)}
          onClick={() => handleCoordClick(part.coord, associatedAgent)}
          className={`inline-flex items-center gap-0.5 px-1 mx-0.5 border rounded-[1px] font-mono text-[10px] align-baseline transition-colors cursor-pointer ${
            isActive
              ? 'bg-[#FF8B83]/20 border-[#FF8B83] text-[#F5EBD8]'
              : 'bg-[#080706] border-[#554633] text-[#F5EBD8] hover:border-[#F7B955]'
          }`}
        >
          {part.token}
        </button>
      );
    });
  };

  return (
    <div className="space-y-3" data-testid="stage-debate-panel">
      {/* Official Tactical Debate Header + Active Speaker & Round Status */}
      <div className="sticky -top-4 z-10 bg-[#090909] border border-[#3A3026] p-3 space-y-2.5 shadow-md">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#F7B955] truncate">
              {debateConcluded ? 'REVIEW COMPLETE' : activeRoundLabel}
            </div>
            <div className="text-[11px] font-mono text-[#C8B99F] flex items-center gap-1.5 mt-0.5">
              <span className="text-[#9C8C76]">SPEAKER:</span>
              <span
                className="font-semibold"
                style={{
                  color: debateConcluded
                    ? '#7AD7A6'
                    : speakerAccent(activeEntry?.speaker ?? 'efficiency'),
                }}
              >
                {debateConcluded
                  ? 'ALL RECORDS FILED'
                  : (activeEntry?.speakerLabel ?? 'Efficiency Agent').toUpperCase()}
              </span>
            </div>
          </div>

          <div className="text-right font-mono text-[10px] tabular-nums shrink-0">
            <div className="text-[#F5EBD8]">
              RECORD {String(clampedCount).padStart(2, '0')} / {String(totalEntries).padStart(2, '0')}
            </div>
            <div className="text-[#9C8C76]">
              {awaitingLiveVerdict ? simulation.serverStatus : isDebatePlaying ? 'STREAMING' : debateConcluded ? 'CONCLUDED' : 'PAUSED'}
            </div>
          </div>
        </div>

        {/* Debate Playback Controls */}
        <div className="flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t border-[#2B251F]">
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={playbackDisabled}
              onClick={onToggleDebatePlay}
              className="h-7 px-2 bg-[#191715] hover:bg-[#29241F] border border-[#554633] hover:border-[#F7B955] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center gap-1 cursor-pointer"
            >
              {isDebatePlaying ? (
                <Pause className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
              ) : (
                <Play className="w-3 h-3 text-[#F7B955] fill-current" aria-hidden="true" />
              )}
              <span>{isDebatePlaying ? 'Pause' : 'Play'}</span>
            </button>

            <button
              type="button"
              aria-label="Previous debate entry"
              disabled={previousMatchingEntry < 0}
              onClick={() => onStepDebate(previousMatchingEntry + 1 - clampedCount)}
              className="h-7 px-1.5 bg-[#080706] hover:bg-[#29241F] border border-[#3A3026] text-[10px] font-mono text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-35 rounded-[2px] flex items-center gap-0.5 cursor-pointer disabled:cursor-not-allowed"
            >
              <ChevronLeft className="w-3 h-3" aria-hidden="true" />
              <span>Prev</span>
            </button>

            <button
              type="button"
              aria-label="Next debate entry"
              disabled={nextMatchingEntry < 0}
              onClick={() => onStepDebate(nextMatchingEntry + 1 - clampedCount)}
              className="h-7 px-1.5 bg-[#080706] hover:bg-[#29241F] border border-[#3A3026] text-[10px] font-mono text-[#C8B99F] hover:text-[#F5EBD8] disabled:opacity-35 rounded-[2px] flex items-center gap-0.5 cursor-pointer disabled:cursor-not-allowed"
            >
              <span>Next</span>
              <ChevronRight className="w-3 h-3" aria-hidden="true" />
            </button>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={playbackDisabled}
              onClick={() => onReplayRound(roundFilter === 'all' ? activeRoundNumber : roundFilter)}
              className="h-7 px-2 bg-[#080706] hover:bg-[#29241F] border border-[#3A3026] text-[10px] font-mono text-[#C8B99F] hover:text-[#F5EBD8] rounded-[2px] flex items-center gap-1 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" aria-hidden="true" />
              <span>Replay Round</span>
            </button>

            {canViewVerdict && (
              <button
                type="button"
                onClick={onSkipToVerdict}
                className="h-7 px-2 bg-[#080706] hover:bg-[#29241F] border border-[#554633] hover:border-[#F7B955] text-[10px] font-mono text-[#F5EBD8] rounded-[2px] flex items-center gap-1 cursor-pointer"
              >
                <FastForward className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
                <span>Skip to Verdict</span>
              </button>
            )}
          </div>
        </div>

        {/* Round Inspection Filter Tabs */}
        <div
          className="flex flex-wrap gap-1 pt-1.5 border-t border-[#2B251F]"
          role="tablist"
          aria-label="Debate round filter"
        >
          <button
            type="button"
            role="tab"
            aria-selected={roundFilter === 'all'}
            onClick={() => selectRound('all')}
            className={`h-6 px-1 border rounded-[2px] text-[10px] font-mono cursor-pointer text-center truncate ${
              roundFilter === 'all'
                ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                : 'bg-[#080706] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
            }`}
          >
            ALL ({clampedCount})
          </button>
          {availableRounds.map((rn) => {
            const countInRound = (awaitingLiveVerdict ? revealedEntries : simulation.debateLog)
              .filter((entry) => entry.roundNumber === rn).length;
            const fullTitle = simulation.debateLog.find((entry) => entry.roundNumber === rn)?.roundLabel;
            const shortTitle = rn === 0 ? 'PROPOSALS' : `R${String(rn).padStart(2, '0')}`;
            return (
              <button
                key={rn}
                type="button"
                role="tab"
                title={fullTitle}
                aria-selected={roundFilter === rn}
                disabled={countInRound === 0}
                onClick={() => selectRound(rn)}
                className={`h-6 px-1 border rounded-[2px] text-[10px] font-mono cursor-pointer text-center truncate disabled:opacity-35 ${
                  roundFilter === rn
                    ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                    : 'bg-[#080706] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
                }`}
              >
                {shortTitle} ({countInRound})
              </button>
            );
          })}
        </div>
      </div>

      {historyStatus && (
        <div role="status" className="border border-[#554633] p-3 text-[11px] text-[#C8B99F]">
          {historyStatus === 'loading' && 'Loading archived debate history…'}
          {historyStatus === 'partial' && 'The backend archived an incomplete trace. Showing the available records.'}
          {historyStatus === 'unavailable' && (
            <>
              Could not load the full transcript.{' '}
              <button type="button" onClick={onReloadHistory} className="text-[#F7B955] underline">
                Retry loading transcript
              </button>
            </>
          )}
        </div>
      )}
      {totalEntries === 0 && !historyStatus && !awaitingLiveVerdict && (
        <p role="status" className="p-3 text-[11px] text-[#C8B99F]">No debate records were captured.</p>
      )}

      {/* Structured Tactical Record Cards (No Chat Bubbles) */}
      <div className="space-y-2.5">
        {displayedEntries.map((entry, idx) => {
          if (entry.claimType === 'ERROR') {
            return (
              <details key={entry.id} className="border border-[#634039] bg-[#1B1211] px-3 py-2">
                <summary className="cursor-pointer text-xs leading-5 text-[#FFBAAE]">
                  {entry.speakerLabel} · {entry.headline.replace(/_/g, ' ').toLowerCase()}
                  <span className="ml-2 text-[#C8B99F]">{entry.timestampLabel}</span>
                </summary>
                <p className="mt-1 break-words text-xs leading-relaxed text-[#E0C6BA]">{entry.body}</p>
              </details>
            );
          }
          const accent = speakerAccent(entry.speaker);
          const prevEntry = idx > 0 ? displayedEntries[idx - 1] : null;
          const showRoundDivider = !prevEntry || prevEntry.roundNumber !== entry.roundNumber;
          const isRouteFocused =
            entry.associatedAgent !== undefined && routeFocus === entry.associatedAgent;

          return (
            <div key={entry.id} className="space-y-2">
              {showRoundDivider && (
                <div className="flex items-center gap-2 pt-1">
                  <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#C8B99F] whitespace-nowrap">
                    {entry.roundLabel}
                  </span>
                  <div className="h-px flex-1 bg-[#3A3026]" />
                </div>
              )}

              <motion.article
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.18 }}
                className="bg-[#090909] border border-[#3A3026] overflow-hidden"
                style={{ borderLeftWidth: '2px', borderLeftColor: accent }}
              >
                {/* Record Header */}
                <div className="px-3 py-2 bg-[#141210] border-b border-[#2B251F] flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                  <div className="flex items-center gap-2 min-w-0">
                    <AgentGlyph role={entry.speaker} size={18} className="shrink-0" />
                    <span
                      className="text-xs font-semibold tracking-wide break-words"
                      style={{ color: accent }}
                    >
                      {entry.speakerLabel}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
                    <span className="text-[#F5EBD8]">{entry.claimType}</span>
                    <span aria-hidden="true" className="text-[#806B50]">·</span>
                    <span className="text-[#9C8C76]">{entry.roundCode}</span>
                    <span aria-hidden="true" className="text-[#806B50]">·</span>
                    <span className="text-[#9C8C76] tabular-nums">{entry.timestampLabel}</span>
                  </div>
                </div>

                {/* Argument Body with Inline Interactive Coordinates */}
                <div className="p-3 space-y-2.5">
                  {(!entry.body || !entry.body.startsWith(entry.headline)) && (
                    <h4 className="text-sm font-medium text-[#F5EBD8] leading-6 break-words">
                      {renderInlineCoordinateText(entry.headline, entry.associatedAgent)}
                    </h4>
                  )}
                  {entry.body && (
                    <p className="text-sm text-[#E4D8C2] leading-6 break-words">
                      {renderInlineCoordinateText(entry.body, entry.associatedAgent)}
                    </p>
                  )}

                  {/* Evidence Metrics Grid */}
                  {entry.evidenceMetrics.length > 0 && !entry.verificationRecord && (
                    <div className="grid grid-cols-3 gap-1.5">
                      {entry.evidenceMetrics.map((m) => (
                        <div
                          key={m.label}
                          className="bg-[#080706] border border-[#2B251F] px-2 py-1"
                        >
                          <div className="text-[9px] font-mono uppercase text-[#9C8C76] truncate">
                            {m.label}
                          </div>
                          <div
                            className={`text-[11px] font-mono font-medium tabular-nums truncate ${
                              m.tone === 'positive'
                                ? 'text-[#7AD7A6]'
                                : m.tone === 'warning'
                                ? 'text-[#F7B955]'
                                : m.tone === 'error'
                                ? 'text-[#FF8B83]'
                                : 'text-[#F5EBD8]'
                            }`}
                          >
                            {m.value}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Interactive Coordinate Target Bar & Associated Route Focus */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                    {entry.citedCoords.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-1">
                        <span className="text-[9px] font-mono uppercase text-[#9C8C76] mr-0.5">
                          CELLS:
                        </span>
                        {entry.citedCoords.map((coord) => {
                          const isLocked =
                            highlightedCoord?.row === coord.row &&
                            highlightedCoord?.col === coord.col;
                          return (
                            <button
                              key={`${entry.id}-${coord.row}-${coord.col}`}
                              type="button"
                              onMouseEnter={() =>
                                handleCoordHover(coord, entry.associatedAgent)
                              }
                              onClick={() => handleCoordClick(coord, entry.associatedAgent)}
                              className={`px-1.5 py-0.5 text-[10px] font-mono border rounded-[1px] flex items-center gap-1 transition-colors cursor-pointer ${
                                isLocked
                                  ? 'bg-[#FF8B83]/20 border-[#FF8B83] text-[#F5EBD8]'
                                  : 'bg-[#080706] border-[#2D363C] text-[#C8B99F] hover:border-[#F7B955] hover:text-[#F5EBD8]'
                              }`}
                            >
                              <Crosshair className="w-2.5 h-2.5" aria-hidden="true" />
                              <span>{formatCoord(coord)}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <span />
                    )}

                    {entry.associatedAgent && (
                      <button
                        type="button"
                        onClick={() =>
                          onChangeRouteFocus(
                            isRouteFocused ? 'all' : entry.associatedAgent!
                          )
                        }
                        className={`px-1.5 py-0.5 text-[10px] font-mono border rounded-[1px] cursor-pointer transition-colors ${
                          isRouteFocused
                            ? 'bg-[#29241F] border-[#F5EBD8] text-[#F5EBD8]'
                            : 'bg-[#080706] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
                        }`}
                      >
                        {isRouteFocused
                          ? 'Route Focused'
                          : `Focus ${entry.associatedAgent === 'efficiency' ? 'A*' : 'Safety'} Route`}
                      </button>
                    )}
                  </div>
                </div>

                {/* Separate Deterministic Verification Record Strip */}
                {entry.verificationRecord && (
                  <div
                    className={`px-3 py-2 border-t font-mono text-[10px] space-y-1.5 ${
                      entry.verificationRecord.valid
                        ? 'bg-[#0E1614] border-[#243B33]'
                        : 'bg-[#1A1213] border-[#422526]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="uppercase tracking-[0.08em] text-[#C8B99F]">
                        Route verification
                      </span>
                      <span
                        className={`inline-flex items-center gap-1 font-semibold ${
                          entry.verificationRecord.valid
                            ? 'text-[#7AD7A6]'
                            : 'text-[#FF8B83]'
                        }`}
                      >
                        {entry.verificationRecord.valid ? (
                          <Check className="w-3 h-3" aria-hidden="true" />
                        ) : (
                          <X className="w-3 h-3" aria-hidden="true" />
                        )}
                        <span>
                          {entry.verificationRecord.valid ? 'VERIFIED' : 'REJECTED'}
                        </span>
                      </span>
                    </div>
                    <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 text-[11px] tabular-nums">
                      <div>
                        <span className="text-[#9C8C76] block">Distance</span>
                        <span className="text-[#F5EBD8]">
                          {entry.verificationRecord.distance !== null
                            ? `${entry.verificationRecord.distance}${simulation.mode === 'live_debate' ? ' m' : ' steps'}`
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#9C8C76] block">Clearance</span>
                        <span className="text-[#F5EBD8]">
                          {entry.verificationRecord.minClearance !== null
                            ? `${entry.verificationRecord.minClearance}${simulation.mode === 'live_debate' ? ' m' : ' cells'}`
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#9C8C76] block">Cost</span>
                        <span className="text-[#F5EBD8]">
                          {entry.verificationRecord.weightedCost !== null
                            ? entry.verificationRecord.weightedCost.toFixed(1)
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#9C8C76] block">Expanded</span>
                        <span className="text-[#F5EBD8]">
                          {entry.verificationRecord.expandedNodes}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#9C8C76] block">Collisions</span>
                        <span
                          className={
                            entry.verificationRecord.collisions === 0
                              ? 'text-[#7AD7A6]'
                              : 'text-[#FF8B83]'
                          }
                        >
                          {entry.verificationRecord.collisions}
                        </span>
                      </div>
                    </div>
                  </div>
                )}
              </motion.article>
            </div>
          );
        })}
      </div>

      {/* Live Operator Intervention Controls (when attached to running backend debate) */}
      {canIntervene && (onSubmitChallenge || onRequestRound) && (
        <div className="bg-[#090909] border border-[#3A3026] p-3 space-y-2">
          <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#F7B955]">
            Operator Intervention (Live Graph)
          </div>
          <input
            type="text"
            maxLength={400}
            value={interventionReason}
            onChange={(e) => setInterventionReason(e.target.value)}
            placeholder="Challenge corridor margin or request another verification round..."
            className="game-input w-full text-[11px]"
          />
          <div className="flex items-center gap-2">
            {onSubmitChallenge && (
              <button
                type="button"
                disabled={interventionBusy || !interventionReason.trim()}
                onClick={async () => {
                  if (!interventionReason.trim()) return;
                  setInterventionBusy(true);
                  setInterventionNotice(null);
                  try {
                    await onSubmitChallenge(interventionReason.trim());
                    setInterventionReason('');
                    setInterventionNotice('Challenge queued for worker resolution.');
                  } catch (err) {
                    setInterventionNotice(err instanceof Error ? err.message : 'Challenge failed');
                  } finally {
                    setInterventionBusy(false);
                  }
                }}
                className="flex-1 h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#554633] text-[#F5EBD8] text-[10px] font-mono cursor-pointer disabled:opacity-45"
              >
                Submit Challenge
              </button>
            )}
            {onRequestRound && (
              <button
                type="button"
                disabled={interventionBusy || !interventionReason.trim()}
                onClick={async () => {
                  if (!interventionReason.trim()) return;
                  setInterventionBusy(true);
                  setInterventionNotice(null);
                  try {
                    await onRequestRound(interventionReason.trim());
                    setInterventionReason('');
                    setInterventionNotice('Extra round request queued.');
                  } catch (err) {
                    setInterventionNotice(err instanceof Error ? err.message : 'Request failed');
                  } finally {
                    setInterventionBusy(false);
                  }
                }}
                className="flex-1 h-7 px-2 bg-[#141210] hover:bg-[#29241F] border border-[#F7B955]/50 text-[#F7B955] text-[10px] font-mono cursor-pointer disabled:opacity-45"
              >
                Request Extra Round
              </button>
            )}
          </div>
          {interventionNotice && (
            <div className="text-[10px] font-mono text-[#9BC5AC]">{interventionNotice}</div>
          )}
        </div>
      )}

      {caughtUp && awaitingLiveVerdict && (
        <p role="status" className="border border-[#554633] bg-[#141210] p-3 text-[11px] text-[#C8B99F]">
          The verdict will open when the live run finishes.
        </p>
      )}

      {/* Debate Concluded Transition Dossier */}
      {debateConcluded && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="bg-[#141210] border border-[#554633] p-3.5 space-y-3"
          data-testid="debate-concluded-panel"
        >
          <div>
            <h3 className="text-sm font-semibold text-[#F5EBD8]">
              {incompleteDebate ? 'Debate ended early' : 'Transcript complete'}
            </h3>
            <p className="mt-1 text-xs text-[#C8B99F]">
              {hasVerdict ? 'The route assessment is available in the verdict panel.' :
                'This run ended before the judge recorded a verdict.'}
            </p>
          </div>

          <button
            type="button"
            onClick={onProceedToVerdict}
            className="w-full h-9 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <span>{hasVerdict ? 'View verdict' : 'View run outcome'}</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </motion.div>
      )}
    </div>
  );
}
