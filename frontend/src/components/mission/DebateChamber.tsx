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
  onReplayRound: (roundNumber: 1 | 2 | 3 | 4) => void;
  onSkipToVerdict: () => void;
  onProceedToVerdict: () => void;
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
      return '#D69A43';
    case 'safety':
      return '#53A99A';
    case 'judge':
      return '#D9DDE0';
    case 'baseline':
      return '#8B98A5';
    case 'verifier':
      return '#65A982';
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
  onSkipToVerdict,
  onProceedToVerdict,
}: DebateChamberProps) {
  const [roundFilter, setRoundFilter] = useState<'all' | 1 | 2 | 3 | 4>('all');

  const totalEntries = simulation.debateLog.length;
  const clampedCount = Math.max(0, Math.min(totalEntries, visibleDebateCount));
  const revealedEntries = useMemo(
    () => simulation.debateLog.slice(0, clampedCount),
    [simulation.debateLog, clampedCount]
  );

  const activeEntry = revealedEntries[revealedEntries.length - 1] ?? simulation.debateLog[0];
  const activeRoundNumber: 1 | 2 | 3 | 4 = activeEntry?.roundNumber ?? 1;
  const activeRoundLabel = activeEntry?.roundLabel ?? 'ROUND 01 — INITIAL PROPOSALS';
  const debateConcluded = clampedCount >= totalEntries && totalEntries > 0;

  const availableRounds = useMemo(() => {
    const set = new Set<1 | 2 | 3 | 4>();
    for (const e of simulation.debateLog) {
      set.add(e.roundNumber);
    }
    return Array.from(set).sort((a, b) => a - b);
  }, [simulation.debateLog]);

  const displayedEntries = useMemo(() => {
    if (roundFilter === 'all') return revealedEntries;
    return revealedEntries.filter((e) => e.roundNumber === roundFilter);
  }, [revealedEntries, roundFilter]);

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
              ? 'bg-[#D46D64]/20 border-[#D46D64] text-[#E5E8E8]'
              : 'bg-[#0B0E10] border-[#343D42] text-[#E5E8E8] hover:border-[#D69A43]'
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
      <div className="bg-[#101316] border border-[#252D32] p-3 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#D69A43] truncate">
              {debateConcluded ? 'ROUND 04 — REVIEW COMPLETE' : activeRoundLabel}
            </div>
            <div className="text-[11px] font-mono text-[#929DA1] flex items-center gap-1.5 mt-0.5">
              <span className="text-[#657176]">SPEAKER:</span>
              <span
                className="font-semibold"
                style={{
                  color: debateConcluded
                    ? '#65A982'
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
            <div className="text-[#E5E8E8]">
              RECORD {String(clampedCount).padStart(2, '0')} / {String(totalEntries).padStart(2, '0')}
            </div>
            <div className="text-[#657176]">
              {isDebatePlaying ? 'STREAMING' : debateConcluded ? 'CONCLUDED' : 'PAUSED'}
            </div>
          </div>
        </div>

        {/* Debate Playback Controls */}
        <div className="flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t border-[#1E252A]">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onToggleDebatePlay}
              className="h-7 px-2 bg-[#171C20] hover:bg-[#1D2429] border border-[#343D42] hover:border-[#D69A43] text-[10px] font-mono text-[#E5E8E8] rounded-[2px] flex items-center gap-1 cursor-pointer"
            >
              {isDebatePlaying ? (
                <Pause className="w-3 h-3 text-[#D69A43]" aria-hidden="true" />
              ) : (
                <Play className="w-3 h-3 text-[#D69A43] fill-current" aria-hidden="true" />
              )}
              <span>{isDebatePlaying ? 'Pause' : 'Play'}</span>
            </button>

            <button
              type="button"
              aria-label="Previous debate entry"
              disabled={clampedCount <= 1}
              onClick={() => onStepDebate(-1)}
              className="h-7 px-1.5 bg-[#0B0E10] hover:bg-[#1D2429] border border-[#252D32] text-[10px] font-mono text-[#929DA1] hover:text-[#E5E8E8] disabled:opacity-35 rounded-[2px] flex items-center gap-0.5 cursor-pointer disabled:cursor-not-allowed"
            >
              <ChevronLeft className="w-3 h-3" aria-hidden="true" />
              <span>Prev</span>
            </button>

            <button
              type="button"
              aria-label="Next debate entry"
              disabled={clampedCount >= totalEntries}
              onClick={() => onStepDebate(1)}
              className="h-7 px-1.5 bg-[#0B0E10] hover:bg-[#1D2429] border border-[#252D32] text-[10px] font-mono text-[#929DA1] hover:text-[#E5E8E8] disabled:opacity-35 rounded-[2px] flex items-center gap-0.5 cursor-pointer disabled:cursor-not-allowed"
            >
              <span>Next</span>
              <ChevronRight className="w-3 h-3" aria-hidden="true" />
            </button>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => onReplayRound(roundFilter === 'all' ? activeRoundNumber : roundFilter)}
              className="h-7 px-2 bg-[#0B0E10] hover:bg-[#1D2429] border border-[#252D32] text-[10px] font-mono text-[#929DA1] hover:text-[#E5E8E8] rounded-[2px] flex items-center gap-1 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" aria-hidden="true" />
              <span>Replay Round</span>
            </button>

            <button
              type="button"
              onClick={onSkipToVerdict}
              className="h-7 px-2 bg-[#0B0E10] hover:bg-[#1D2429] border border-[#343D42] hover:border-[#D69A43] text-[10px] font-mono text-[#E5E8E8] rounded-[2px] flex items-center gap-1 cursor-pointer"
            >
              <FastForward className="w-3 h-3 text-[#D69A43]" aria-hidden="true" />
              <span>Skip to Verdict</span>
            </button>
          </div>
        </div>

        {/* Round Inspection Filter Tabs */}
        <div
          className="grid grid-cols-5 gap-1 pt-1.5 border-t border-[#1E252A]"
          role="tablist"
          aria-label="Debate round filter"
        >
          <button
            type="button"
            role="tab"
            aria-selected={roundFilter === 'all'}
            onClick={() => setRoundFilter('all')}
            className={`h-6 px-1 border rounded-[2px] text-[10px] font-mono cursor-pointer text-center truncate ${
              roundFilter === 'all'
                ? 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
                : 'bg-[#0B0E10] border-[#252D32] text-[#929DA1] hover:text-[#E5E8E8]'
            }`}
          >
            ALL ({clampedCount})
          </button>
          {availableRounds.map((rn) => {
            const countInRound = revealedEntries.filter((e) => e.roundNumber === rn).length;
            const fullTitle =
              rn === 1
                ? 'Round 01 — Initial Proposals'
                : rn === 2
                ? 'Round 02 — Challenge'
                : rn === 3
                ? 'Round 03 — Rebuttal'
                : 'Round 04 — Revision';
            const shortTitle =
              rn === 1 ? 'R01' : rn === 2 ? 'R02' : rn === 3 ? 'R03' : 'R04';
            return (
              <button
                key={rn}
                type="button"
                role="tab"
                title={fullTitle}
                aria-selected={roundFilter === rn}
                disabled={countInRound === 0}
                onClick={() => setRoundFilter(rn)}
                className={`h-6 px-1 border rounded-[2px] text-[10px] font-mono cursor-pointer text-center truncate disabled:opacity-35 ${
                  roundFilter === rn
                    ? 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
                    : 'bg-[#0B0E10] border-[#252D32] text-[#929DA1] hover:text-[#E5E8E8]'
                }`}
              >
                {shortTitle} ({countInRound})
              </button>
            );
          })}
        </div>
      </div>

      {/* Structured Tactical Record Cards (No Chat Bubbles) */}
      <div className="space-y-2.5">
        {displayedEntries.map((entry, idx) => {
          const accent = speakerAccent(entry.speaker);
          const prevEntry = idx > 0 ? displayedEntries[idx - 1] : null;
          const showRoundDivider = !prevEntry || prevEntry.roundNumber !== entry.roundNumber;
          const isRouteFocused =
            entry.associatedAgent !== undefined && routeFocus === entry.associatedAgent;

          return (
            <div key={entry.id} className="space-y-2">
              {showRoundDivider && (
                <div className="flex items-center gap-2 pt-1">
                  <span className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#929DA1] whitespace-nowrap">
                    {entry.roundLabel}
                  </span>
                  <div className="h-px flex-1 bg-[#252D32]" />
                </div>
              )}

              <motion.article
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.18 }}
                className="bg-[#101316] border border-[#252D32] overflow-hidden"
                style={{ borderLeftWidth: '2px', borderLeftColor: accent }}
              >
                {/* Record Header */}
                <div className="px-3 py-2 bg-[#14191D] border-b border-[#1E252A] flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <AgentGlyph role={entry.speaker} size={14} className="shrink-0" />
                    <span
                      className="text-[11px] font-mono font-semibold uppercase tracking-[0.04em] truncate"
                      style={{ color: accent }}
                    >
                      {entry.speakerLabel}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-[10px] font-mono shrink-0">
                    <span className="text-[#E5E8E8]">{entry.claimType}</span>
                    <span aria-hidden="true" className="text-[#39444B]">·</span>
                    <span className="text-[#657176]">{entry.roundCode}</span>
                    <span aria-hidden="true" className="text-[#39444B]">·</span>
                    <span className="text-[#657176] tabular-nums">{entry.timestampLabel}</span>
                  </div>
                </div>

                {/* Argument Body with Inline Interactive Coordinates */}
                <div className="p-3 space-y-2.5">
                  <div>
                    <h4 className="font-sans text-[13px] font-medium text-[#E5E8E8] leading-snug mb-1">
                      {entry.headline}
                    </h4>
                    <p className="text-[12px] text-[#929DA1] leading-relaxed">
                      {renderInlineCoordinateText(entry.body, entry.associatedAgent)}
                    </p>
                  </div>

                  {/* Evidence Metrics Grid */}
                  {entry.evidenceMetrics.length > 0 && (
                    <div className="grid grid-cols-3 gap-1.5">
                      {entry.evidenceMetrics.map((m) => (
                        <div
                          key={m.label}
                          className="bg-[#0B0E10] border border-[#1E252A] px-2 py-1"
                        >
                          <div className="text-[9px] font-mono uppercase text-[#657176] truncate">
                            {m.label}
                          </div>
                          <div
                            className={`text-[11px] font-mono font-medium tabular-nums truncate ${
                              m.tone === 'positive'
                                ? 'text-[#65A982]'
                                : m.tone === 'warning'
                                ? 'text-[#D69A43]'
                                : m.tone === 'error'
                                ? 'text-[#D46D64]'
                                : 'text-[#E5E8E8]'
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
                        <span className="text-[9px] font-mono uppercase text-[#657176] mr-0.5">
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
                                  ? 'bg-[#D46D64]/20 border-[#D46D64] text-[#E5E8E8]'
                                  : 'bg-[#0B0E10] border-[#2D363C] text-[#929DA1] hover:border-[#D69A43] hover:text-[#E5E8E8]'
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
                            ? 'bg-[#1D2429] border-[#E5E8E8] text-[#E5E8E8]'
                            : 'bg-[#0B0E10] border-[#252D32] text-[#929DA1] hover:text-[#E5E8E8]'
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
                      <span className="uppercase tracking-[0.08em] text-[#929DA1]">
                        VERIFICATION RECORD · {entry.verificationRecord.label}
                      </span>
                      <span
                        className={`inline-flex items-center gap-1 font-semibold ${
                          entry.verificationRecord.valid
                            ? 'text-[#65A982]'
                            : 'text-[#D46D64]'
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
                    <div className="grid grid-cols-5 gap-1 text-[9px] tabular-nums">
                      <div>
                        <span className="text-[#657176] block">DIST</span>
                        <span className="text-[#E5E8E8]">
                          {entry.verificationRecord.distance !== null
                            ? `${entry.verificationRecord.distance}`
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#657176] block">MIN CLR</span>
                        <span className="text-[#E5E8E8]">
                          {entry.verificationRecord.minClearance !== null
                            ? `${entry.verificationRecord.minClearance}c`
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#657176] block">W-COST</span>
                        <span className="text-[#E5E8E8]">
                          {entry.verificationRecord.weightedCost !== null
                            ? entry.verificationRecord.weightedCost.toFixed(1)
                            : '—'}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#657176] block">NODES</span>
                        <span className="text-[#E5E8E8]">
                          {entry.verificationRecord.expandedNodes}
                        </span>
                      </div>
                      <div>
                        <span className="text-[#657176] block">COLLIS</span>
                        <span
                          className={
                            entry.verificationRecord.collisions === 0
                              ? 'text-[#65A982]'
                              : 'text-[#D46D64]'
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

      {/* Debate Concluded Transition Dossier */}
      {debateConcluded && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="bg-[#14191D] border border-[#343D42] p-3.5 space-y-3"
          data-testid="debate-concluded-panel"
        >
          <div className="space-y-1 font-mono">
            <div className="text-[11px] font-semibold tracking-[0.12em] text-[#E5E8E8] uppercase">
              DEBATE CONCLUDED
            </div>
            <div className="grid grid-cols-1 gap-0.5 text-[10px] text-[#929DA1]">
              <div className="flex items-center gap-1.5">
                <Check className="w-3 h-3 text-[#65A982] shrink-0" aria-hidden="true" />
                <span>ALL PROPOSALS REVIEWED</span>
              </div>
              <div className="flex items-center gap-1.5">
                <Check className="w-3 h-3 text-[#65A982] shrink-0" aria-hidden="true" />
                <span>VERIFICATION RECORDS AVAILABLE</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-3 text-center text-[#D69A43] shrink-0">›</span>
                <span className="text-[#E5E8E8]">AWAITING JUDGE DECISION</span>
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onProceedToVerdict}
            className="w-full h-9 bg-[#D69A43] hover:bg-[#E0A753] text-[#0B0E10] text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <span>Proceed to Judge Verdict</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </motion.div>
      )}
    </div>
  );
}
