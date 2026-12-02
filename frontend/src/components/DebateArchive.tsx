import { useMemo, useState } from 'react';
import {
  Check,
  Copy,
  Crosshair,
  Download,
  Edit3,
  Filter,
  Trash2,
  X,
} from 'lucide-react';
import type {
  AppSettings,
  Coord,
  DebateEntry,
  MissionRecord,
} from '../types/simulation';
import { formatCoord } from '../engine/pathfinding';
import { AgentGlyph } from './AgentGlyph';

interface DebateArchiveProps {
  records: MissionRecord[];
  selectedRecordId: string | null;
  onSelectRecord: (id: string) => void;
  onCloneToLab: (record: MissionRecord) => void;
  settings: AppSettings;
  authenticated?: boolean;
  hasMoreRecords?: boolean;
  onLoadMoreRecords?: () => Promise<void>;
  onRenameRecord?: (sessionId: string, title: string, metadataVersion: number) => Promise<void>;
  onDeleteRecord?: (sessionId: string) => Promise<void>;
  onExportRecord?: (sessionId: string, format: 'json' | 'csv') => Promise<void>;
}

type WinnerFilter = 'all' | 'efficiency' | 'safety' | 'infeasible';

function speakerColor(speaker: DebateEntry['speaker']): string {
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

function buildPolylinePoints(path: Coord[] | null, cellSize: number): string {
  if (!path || path.length === 0) return '';
  return path
    .map((c) => `${c.col * cellSize + cellSize / 2},${c.row * cellSize + cellSize / 2}`)
    .join(' ');
}

export function DebateArchive({
  records,
  selectedRecordId,
  onSelectRecord,
  onCloneToLab,
  settings,
  authenticated = false,
  hasMoreRecords = false,
  onLoadMoreRecords,
  onRenameRecord,
  onDeleteRecord,
  onExportRecord,
}: DebateArchiveProps) {
  const [winnerFilter, setWinnerFilter] = useState<WinnerFilter>('all');
  const [revisedOnly, setRevisedOnly] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<'transcript' | 'rubric'>('transcript');
  const [showBaselinePreview, setShowBaselinePreview] = useState(true);
  const [highlightedCoord, setHighlightedCoord] = useState<Coord | null>(null);
  const [renameDraft, setRenameDraft] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const filteredRecords = useMemo(() => {
    return records.filter((rec) => {
      if (revisedOnly && !rec.simulation.revisedProposal) return false;
      if (winnerFilter === 'infeasible') return rec.simulation.comparison.outcome === 'infeasible';
      if (winnerFilter === 'efficiency')
        return rec.simulation.verdict.selectedAgent === 'efficiency';
      if (winnerFilter === 'safety')
        return rec.simulation.verdict.selectedAgent === 'safety';
      return true;
    });
  }, [records, winnerFilter, revisedOnly]);

  const activeRecord =
    filteredRecords.find((r) => r.id === selectedRecordId) ??
    records.find((r) => r.id === selectedRecordId) ??
    filteredRecords[0] ??
    records[0] ??
    null;

  const cellSize = 24;
  const grid = activeRecord?.simulation.gridSnapshot;

  return (
    <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-[#090909]">
      {/* Top Filter & Archive Controls Bar */}
      <div className="px-4 lg:px-6 py-3 bg-[#141210] border-b border-[#3A3026] flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div>
          <h1 className="font-display text-[17px] font-semibold text-[#F5EBD8]">
            Debate Archive
          </h1>
          <p className="text-[11px] text-[#C8B99F]">
            Complete historical record of multi-agent cross-examinations, path revisions, and verification audits.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 text-[10px] font-mono text-[#9C8C76] mr-1">
            <Filter className="w-3 h-3" aria-hidden="true" />
            <span>FILTER:</span>
          </div>

          {(
            [
              { id: 'all', label: 'All' },
              { id: 'efficiency', label: 'Efficiency Won' },
              { id: 'safety', label: 'Safety Won' },
              { id: 'infeasible', label: 'Infeasible' },
            ] as { id: WinnerFilter; label: string }[]
          ).map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setWinnerFilter(f.id)}
              className={`h-7 px-2.5 border rounded-[2px] text-[11px] font-mono transition-colors cursor-pointer ${
                winnerFilter === f.id
                  ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                  : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
              }`}
            >
              {f.label}
            </button>
          ))}

          <button
            type="button"
            onClick={() => setRevisedOnly((prev) => !prev)}
            className={`h-7 px-2.5 border rounded-[2px] text-[11px] font-mono transition-colors cursor-pointer ${
              revisedOnly
                ? 'bg-[#29241F] border-[#9BC5AC] text-[#F5EBD8]'
                : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
            }`}
          >
            Revised Only
          </button>
        </div>
      </div>

      {/* Split Workspace: Archive Table (Left) + Historical Mission Inspector (Right) */}
      <div className="flex-1 min-h-0 grid grid-cols-1 xl:grid-cols-[minmax(0,1.15fr)_minmax(420px,0.85fr)] overflow-y-auto xl:overflow-hidden">
        {/* Left: Structured Historical Records Table */}
        <section className="min-h-0 xl:overflow-y-auto border-b xl:border-b-0 xl:border-r border-[#3A3026]">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse min-w-[660px]">
              <thead className="sticky top-0 z-10 bg-[#141210] border-b border-[#3A3026]">
                <tr className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#9C8C76]">
                  <th className="py-2.5 px-4 font-medium">Mission ID</th>
                  <th className="py-2.5 px-3 font-medium">Map Scenario</th>
                  <th className="py-2.5 px-3 font-medium">Winning Agent</th>
                  <th className="py-2.5 px-3 font-medium">Rounds</th>
                  <th className="py-2.5 px-3 font-medium">Revised</th>
                  <th className="py-2.5 px-3 font-medium">Verification</th>
                  <th className="py-2.5 px-4 font-medium text-right">Outcome</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#2B251F] text-[12px]">
                {filteredRecords.length === 0 ? (
                  <tr>
                    <td
                      colSpan={7}
                      className="py-10 px-4 text-center text-[12px] font-mono text-[#9C8C76]"
                    >
                      No mission records match the active filter criteria.
                    </td>
                  </tr>
                ) : (
                  filteredRecords.map((rec) => {
                    const isSelected = activeRecord?.id === rec.id;
                    const { verdict, revisedProposal, comparison } = rec.simulation;
                    return (
                      <tr
                        key={rec.id}
                        onClick={() => {
                          onSelectRecord(rec.id);
                          setHighlightedCoord(null);
                        }}
                        className={`cursor-pointer transition-colors ${
                          isSelected
                            ? 'bg-[#29241F]'
                            : 'bg-[#090909] hover:bg-[#191715]'
                        }`}
                      >
                        <td className="py-3 px-4 font-mono text-[11px] whitespace-nowrap">
                          <div className="text-[#F5EBD8] font-medium flex items-center gap-1.5">
                            {isSelected && (
                              <span
                                aria-hidden="true"
                                className="w-1.5 h-1.5 bg-[#F7B955] inline-block"
                              />
                            )}
                            <span>{rec.missionCode}</span>
                          </div>
                          <div className="text-[10px] text-[#9C8C76]">{rec.timestamp}</div>
                        </td>
                        <td className="py-3 px-3">
                          <div className="text-[#F5EBD8] font-medium leading-snug">
                            {rec.scenarioName}
                          </div>
                          <div className="text-[10px] font-mono text-[#9C8C76]">
                            {rec.sectorCode} · {rec.simulation.gridSnapshot.cols}×
                            {rec.simulation.gridSnapshot.rows}
                          </div>
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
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
                            </div>
                          ) : (
                            <span className="text-[11px] font-mono text-[#FF8B83]">
                              Rejected
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-3 font-mono text-[11px] text-[#C8B99F] tabular-nums">
                          {rec.debateRoundsExecuted}
                        </td>
                        <td className="py-3 px-3 font-mono text-[11px]">
                          {revisedProposal ? (
                            <span className="text-[#F5EBD8]">YES</span>
                          ) : (
                            <span className="text-[#9C8C76]">NO</span>
                          )}
                        </td>
                        <td className="py-3 px-3 font-mono text-[11px] whitespace-nowrap">
                          {verdict.feasible && verdict.deterministicCheckPassed ? (
                            <span className="inline-flex items-center gap-1 text-[#7AD7A6]">
                              <Check className="w-3 h-3" aria-hidden="true" />
                              <span>PASS</span>
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-[#FF8B83]">
                              <X className="w-3 h-3" aria-hidden="true" />
                              <span>HALT</span>
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-right font-mono text-[10px] whitespace-nowrap">
                          <span
                            className={
                              comparison.outcome === 'debate_improved'
                                ? 'text-[#7AD7A6]'
                                : comparison.outcome === 'infeasible'
                                ? 'text-[#FF8B83]'
                                : 'text-[#C8B99F]'
                            }
                          >
                            {comparison.outcome === 'debate_improved'
                              ? 'IMPROVED'
                              : comparison.outcome === 'baseline_parity'
                              ? 'PARITY'
                              : comparison.outcome === 'infeasible'
                              ? 'NO ROUTE'
                              : comparison.outcome === 'unavailable' ? 'UNAVAILABLE' : 'TRADEOFF'}
                          </span>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          {hasMoreRecords && onLoadMoreRecords && (
            <div className="p-3 bg-[#141210] border-t border-[#3A3026] flex justify-center">
              <button
                type="button"
                onClick={() => void onLoadMoreRecords()}
                className="h-8 px-4 bg-[#090909] hover:bg-[#29241F] border border-[#554633] text-[#C8B99F] hover:text-[#F5EBD8] text-[11px] font-mono cursor-pointer"
              >
                Load Older Archived Sessions
              </button>
            </div>
          )}
        </section>

        {/* Right: Complete Historical Debate & Map Inspector */}
        {activeRecord && grid && (
          <aside className="bg-[#191715] flex flex-col min-h-0 xl:overflow-hidden">
            {/* Inspector Header */}
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2 shrink-0 flex-wrap">
              <div className="min-w-0">
                <div className="text-[10px] font-mono text-[#C8B99F] uppercase tracking-[0.1em]">
                  {activeRecord.missionCode} · {activeRecord.sectorCode} ·{' '}
                  {activeRecord.timestamp}
                </div>
                {renameDraft !== null ? (
                  <form
                    className="flex items-center gap-1.5 mt-1"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!activeRecord.serverSessionId || !onRenameRecord) return;
                      setActionError(null);
                      try {
                        await onRenameRecord(
                          activeRecord.serverSessionId,
                          renameDraft,
                          activeRecord.metadataVersion ?? 1
                        );
                        setRenameDraft(null);
                      } catch (err) {
                        setActionError(err instanceof Error ? err.message : 'Rename failed');
                      }
                    }}
                  >
                    <input
                      type="text"
                      required
                      maxLength={120}
                      value={renameDraft}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      className="game-input h-7 text-[12px]"
                    />
                    <button type="submit" className="h-7 px-2 bg-[#F7B955] text-[#080706] text-[10px] font-mono font-semibold cursor-pointer">
                      Save
                    </button>
                    <button type="button" onClick={() => setRenameDraft(null)} className="h-7 px-2 border border-[#3A3026] text-[10px] font-mono text-[#C8B99F] cursor-pointer">
                      Cancel
                    </button>
                  </form>
                ) : (
                  <h2 className="font-display text-[15px] font-semibold text-[#F5EBD8] truncate">
                    {activeRecord.scenarioName}
                  </h2>
                )}
              </div>

              <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                {authenticated && activeRecord.serverSessionId && activeRecord.archiveStatus === 'COMMITTED' && (
                  <>
                    {onRenameRecord && (
                      <button
                        type="button"
                        onClick={() => setRenameDraft(activeRecord.scenarioName)}
                        title="Rename run"
                        className="h-8 px-2 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                      >
                        <Edit3 className="w-3 h-3" aria-hidden="true" />
                      </button>
                    )}
                    {onExportRecord && (
                      <>
                        <button
                          type="button"
                          onClick={() => void onExportRecord(activeRecord.serverSessionId!, 'json')}
                          className="h-8 px-2 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                        >
                          <Download className="w-3 h-3" aria-hidden="true" />
                          <span>JSON</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void onExportRecord(activeRecord.serverSessionId!, 'csv')}
                          className="h-8 px-2 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                        >
                          <Download className="w-3 h-3" aria-hidden="true" />
                          <span>CSV</span>
                        </button>
                      </>
                    )}
                    {onDeleteRecord && (
                      <button
                        type="button"
                        onClick={async () => {
                          setActionError(null);
                          try {
                            await onDeleteRecord(activeRecord.serverSessionId!);
                          } catch (err) {
                            setActionError(err instanceof Error ? err.message : 'Delete failed');
                          }
                        }}
                        title="Delete archived run"
                        className="h-8 px-2 bg-[#090909] hover:bg-[#422526] border border-[#3A3026] text-[#FF8B83] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" aria-hidden="true" />
                      </button>
                    )}
                  </>
                )}
                <button
                  type="button"
                  onClick={() => onCloneToLab(activeRecord)}
                  className="h-8 px-3 bg-[#090909] hover:bg-[#29241F] border border-[#806B50] hover:border-[#F7B955] text-[#F5EBD8] text-[11px] font-mono rounded-[2px] flex items-center gap-1.5 shrink-0 cursor-pointer whitespace-nowrap"
                >
                  <Copy className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
                  <span>Clone to Lab</span>
                </button>
              </div>
            </div>
            {actionError && (
              <div className="px-4 py-1.5 bg-[#FF8B83]/10 border-b border-[#FF8B83]/50 text-[11px] font-mono text-[#FF8B83]">
                {actionError}
              </div>
            )}

            {/* Compact Synchronized Tactical Map Preview */}
            <div className="p-3 bg-[#080706] border-b border-[#3A3026] shrink-0">
              <div className="flex items-center justify-between mb-2 text-[10px] font-mono">
                <span className="text-[#C8B99F] uppercase tracking-[0.08em]">
                  VERIFIED ARENA SNAPSHOT ({grid.cols}×{grid.rows})
                </span>
                <div className="flex items-center gap-2">
                  {highlightedCoord && (
                    <button
                      type="button"
                      onClick={() => setHighlightedCoord(null)}
                      className="text-[#FF8B83] hover:text-[#F5EBD8] cursor-pointer"
                    >
                      LOCK {formatCoord(highlightedCoord)} ×
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowBaselinePreview((v) => !v)}
                    className={`px-2 py-0.5 border rounded-[2px] cursor-pointer ${
                      showBaselinePreview
                        ? 'border-[#B7AA94] text-[#F5EBD8] bg-[#191715]'
                        : 'border-[#3A3026] text-[#9C8C76]'
                    }`}
                  >
                    Baseline
                  </button>
                </div>
              </div>

              <div className="flex justify-center">
                <svg
                  viewBox={`0 0 ${grid.cols * cellSize} ${grid.rows * cellSize}`}
                  className="w-full max-w-[384px] h-auto border border-[#3A3026] bg-[#080706]"
                  role="img"
                  aria-label={`Historical tactical grid for ${activeRecord.missionCode}`}
                >
                  <defs>
                    <pattern
                      id="archive-hatch"
                      width="6"
                      height="6"
                      patternUnits="userSpaceOnUse"
                      patternTransform="rotate(45)"
                    >
                      <line x1="0" y1="0" x2="0" y2="6" stroke="#554633" strokeWidth="1.5" />
                    </pattern>
                  </defs>

                  {/* Grid cells & obstacles */}
                  {grid.obstacles.map((rowArr, r) =>
                    rowArr.map((isObs, c) => (
                      <rect
                        key={`${r}-${c}`}
                        x={c * cellSize}
                        y={r * cellSize}
                        width={cellSize}
                        height={cellSize}
                        fill={
                          isObs
                            ? settings.showObstacleHatch
                              ? 'url(#archive-hatch)'
                              : '#29241F'
                            : 'transparent'
                        }
                        stroke="#2B251F"
                        strokeWidth={0.75}
                      />
                    ))
                  )}

                  {/* Baseline dashed path */}
                  {showBaselinePreview && activeRecord.simulation.baselineProposal.path && (
                    <polyline
                      points={buildPolylinePoints(
                        activeRecord.simulation.baselineProposal.path,
                        cellSize
                      )}
                      fill="none"
                      stroke="#B7AA94"
                      strokeWidth={2}
                      strokeDasharray="4 3"
                    />
                  )}

                  {/* Selected winning route */}
                  {activeRecord.simulation.selectedProposal?.path && (
                    <polyline
                      points={buildPolylinePoints(
                        activeRecord.simulation.selectedProposal.path,
                        cellSize
                      )}
                      fill="none"
                      stroke={
                        activeRecord.simulation.verdict.selectedAgent === 'safety'
                          ? '#9BC5AC'
                          : '#F7B955'
                      }
                      strokeWidth={2.75}
                      strokeLinejoin="miter"
                    />
                  )}

                  {/* Start & Goal markers */}
                  <rect
                    x={grid.start.col * cellSize + 5}
                    y={grid.start.row * cellSize + 5}
                    width={cellSize - 10}
                    height={cellSize - 10}
                    fill="#191715"
                    stroke="#7AD7A6"
                    strokeWidth={1.75}
                  />
                  <rect
                    x={grid.goal.col * cellSize + 5}
                    y={grid.goal.row * cellSize + 5}
                    width={cellSize - 10}
                    height={cellSize - 10}
                    fill="#191715"
                    stroke="#F5EBD8"
                    strokeWidth={1.75}
                  />

                  {/* Highlighted cited coordinate */}
                  {highlightedCoord && (
                    <rect
                      x={highlightedCoord.col * cellSize + 1.5}
                      y={highlightedCoord.row * cellSize + 1.5}
                      width={cellSize - 3}
                      height={cellSize - 3}
                      fill="rgba(212,109,100,0.22)"
                      stroke="#FF8B83"
                      strokeWidth={1.75}
                    />
                  )}
                </svg>
              </div>
            </div>

            {/* Sub-tabs: Transcript vs Rubric */}
            <div className="grid grid-cols-2 border-b border-[#3A3026] bg-[#141210] shrink-0">
              <button
                type="button"
                onClick={() => setInspectorTab('transcript')}
                className={`py-2.5 text-[11px] font-mono uppercase tracking-[0.08em] border-b-2 transition-colors cursor-pointer ${
                  inspectorTab === 'transcript'
                    ? 'border-[#F7B955] text-[#F5EBD8]'
                    : 'border-transparent text-[#C8B99F] hover:text-[#F5EBD8]'
                }`}
              >
                Debate History ({activeRecord.simulation.debateLog.length})
              </button>
              <button
                type="button"
                onClick={() => setInspectorTab('rubric')}
                className={`py-2.5 text-[11px] font-mono uppercase tracking-[0.08em] border-b-2 transition-colors cursor-pointer ${
                  inspectorTab === 'rubric'
                    ? 'border-[#F7B955] text-[#F5EBD8]'
                    : 'border-transparent text-[#C8B99F] hover:text-[#F5EBD8]'
                }`}
              >
                Verdict & Metrics
              </button>
            </div>

            {/* Scrollable Inspector Body */}
            <div className="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-2.5">
              {inspectorTab === 'transcript' ? (
                activeRecord.simulation.debateLog.map((entry) => (
                  <article
                    key={entry.id}
                    className="bg-[#090909] border border-[#3A3026] p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 pb-1 border-b border-[#2B251F]">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <AgentGlyph role={entry.speaker} size={14} className="shrink-0" />
                        <span
                          className="text-[11px] font-semibold truncate"
                          style={{ color: speakerColor(entry.speaker) }}
                        >
                          {entry.speakerLabel}
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#9C8C76] shrink-0">
                        {entry.claimType} · {entry.roundCode}
                      </span>
                    </div>

                    <h3 className="text-[12px] font-medium text-[#F5EBD8] leading-snug">
                      {entry.headline}
                    </h3>
                    <p className="text-[11px] text-[#C8B99F] leading-relaxed">
                      {entry.body}
                    </p>

                    {entry.citedCoords.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1 pt-1">
                        {entry.citedCoords.map((coord) => {
                          const isLocked =
                            highlightedCoord?.row === coord.row &&
                            highlightedCoord?.col === coord.col;
                          return (
                            <button
                              key={`${entry.id}-${coord.row}-${coord.col}`}
                              type="button"
                              onClick={() => setHighlightedCoord(isLocked ? null : coord)}
                              className={`px-1.5 py-0.5 text-[10px] font-mono border rounded-[1px] flex items-center gap-1 cursor-pointer ${
                                isLocked
                                  ? 'bg-[#FF8B83]/20 border-[#FF8B83] text-[#F5EBD8]'
                                  : 'bg-[#080706] border-[#2D363C] text-[#C8B99F] hover:text-[#F5EBD8]'
                              }`}
                            >
                              <Crosshair className="w-2.5 h-2.5" aria-hidden="true" />
                              <span>{formatCoord(coord)}</span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </article>
                ))
              ) : (
                <div className="space-y-3">
                  <div className="p-3 bg-[#090909] border border-[#554633] space-y-1.5">
                    <div className="text-[10px] font-mono uppercase text-[#C8B99F]">
                      Judge Decision · {activeRecord.simulation.verdict.selectedLabel}
                    </div>
                    <div className="text-[13px] font-medium text-[#F5EBD8]">
                      {activeRecord.simulation.verdict.rationaleHeadline}
                    </div>
                    <p className="text-[12px] text-[#C8B99F] leading-relaxed">
                      {activeRecord.simulation.verdict.rationaleBody}
                    </p>
                  </div>

                  {activeRecord.simulation.verdict.scores.length > 0 && (
                    <div className="space-y-2">
                      {activeRecord.simulation.verdict.scores.map((sc) => (
                        <div
                          key={sc.proposalId}
                          className={`p-2.5 border ${
                            sc.proposalId === activeRecord.simulation.verdict.selectedProposalId
                              ? 'bg-[#29241F] border-[#806B50]'
                              : 'bg-[#090909] border-[#3A3026]'
                          }`}
                        >
                          <div className="flex items-center justify-between text-[12px] mb-1">
                            <span className="text-[#F5EBD8] font-medium">{sc.label}</span>
                            <span className="font-mono font-semibold text-[#F5EBD8] tabular-nums">
                              {sc.compositeScore.toFixed(1)}
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[10px] font-mono text-[#C8B99F] tabular-nums">
                            <span>EFF {sc.efficiencyScore.toFixed(1)}</span>
                            <span>SAF {sc.safetyScore.toFixed(1)}</span>
                            <span>PEN -{sc.clearancePenalty.toFixed(1)}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="p-3 bg-[#090909] border border-[#3A3026] grid grid-cols-2 gap-2 text-[11px] font-mono tabular-nums">
                    <div>
                      <span className="text-[9px] text-[#9C8C76] block uppercase">
                        Multi-Agent Latency
                      </span>
                      <span className="text-[#F5EBD8]">
                        {activeRecord.multiAgentLatencyMs} ms
                      </span>
                    </div>
                    <div>
                      <span className="text-[9px] text-[#9C8C76] block uppercase">
                        Baseline Latency
                      </span>
                      <span className="text-[#B7AA94]">
                        {activeRecord.baselineLatencyMs} ms
                      </span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
