import { useMemo, useState } from 'react';
import { Check, X } from 'lucide-react';
import type { MissionRecord } from '../types/simulation';
import type { AggregateStats } from '../data/mockArchive';
import { AgentGlyph } from './AgentGlyph';

interface BenchmarksViewProps {
  records: MissionRecord[];
  stats: AggregateStats;
  onInspectRecord: (recordId: string) => void;
}

type ChartMetric =
  | 'weightedCost'
  | 'distance'
  | 'meanClearance'
  | 'nodesExpanded'
  | 'latencyMs';

const METRIC_OPTIONS: {
  id: ChartMetric;
  label: string;
  unit: string;
  lowerIsBetter: boolean;
}[] = [
  { id: 'weightedCost', label: 'Weighted Cost', unit: 'cost', lowerIsBetter: true },
  { id: 'distance', label: 'Path Distance', unit: 'steps', lowerIsBetter: true },
  { id: 'meanClearance', label: 'Mean Clearance', unit: 'c', lowerIsBetter: false },
  { id: 'nodesExpanded', label: 'Expanded Nodes', unit: 'nodes', lowerIsBetter: true },
  { id: 'latencyMs', label: 'Decision Latency', unit: 'ms', lowerIsBetter: true },
];

function extractMetric(
  record: MissionRecord,
  metric: ChartMetric
): { multiAgent: number; baseline: number } {
  const ma = record.simulation.selectedProposal?.metrics;
  const ba = record.simulation.baselineProposal.metrics;

  switch (metric) {
    case 'weightedCost':
      return {
        multiAgent: ma?.weightedCost ?? 0,
        baseline: ba?.weightedCost ?? 0,
      };
    case 'distance':
      return {
        multiAgent: ma?.distance ?? 0,
        baseline: ba?.distance ?? 0,
      };
    case 'meanClearance':
      return {
        multiAgent: ma?.meanClearance ?? 0,
        baseline: ba?.meanClearance ?? 0,
      };
    case 'nodesExpanded': {
      const maNodes =
        (record.simulation.efficiencyInitial.expandedOrder.length || 0) +
        (record.simulation.safetyInitial.expandedOrder.length || 0) +
        (record.simulation.revisedProposal?.expandedOrder.length || 0);
      return {
        multiAgent: maNodes,
        baseline: record.simulation.baselineProposal.expandedOrder.length,
      };
    }
    case 'latencyMs':
      return {
        multiAgent: record.multiAgentLatencyMs,
        baseline: record.baselineLatencyMs,
      };
  }
}

export function BenchmarksView({
  records,
  stats,
  onInspectRecord,
}: BenchmarksViewProps) {
  const [selectedMetric, setSelectedMetric] = useState<ChartMetric>('weightedCost');

  const feasibleRecords = useMemo(
    () => records.filter((r) => r.simulation.verdict.feasible),
    [records]
  );

  const activeMetricMeta =
    METRIC_OPTIONS.find((m) => m.id === selectedMetric) ?? METRIC_OPTIONS[0];

  const barRows = useMemo(() => {
    const source = selectedMetric === 'latencyMs' ? records : feasibleRecords;
    const rows = source.map((rec) => ({
      record: rec,
      ...extractMetric(rec, selectedMetric),
    }));
    const maxVal = Math.max(
      1,
      ...rows.flatMap((r) => [r.multiAgent, r.baseline])
    );
    return { rows, maxVal };
  }, [records, feasibleRecords, selectedMetric]);

  // Pareto frontier scatter data (Distance vs Mean Clearance)
  const scatterData = useMemo(() => {
    const pts = feasibleRecords.map((rec) => {
      const ma = rec.simulation.selectedProposal!.metrics!;
      const ba = rec.simulation.baselineProposal.metrics!;
      return {
        id: rec.id,
        code: rec.missionCode,
        maDist: ma.distance,
        maClr: ma.meanClearance,
        baDist: ba.distance,
        baClr: ba.meanClearance,
        winner: rec.simulation.verdict.selectedAgent,
      };
    });
    const maxDist = Math.max(24, ...pts.flatMap((p) => [p.maDist, p.baDist])) + 2;
    const minDist = Math.max(0, Math.min(14, ...pts.flatMap((p) => [p.maDist, p.baDist])) - 2);
    const maxClr = Math.max(3.5, ...pts.flatMap((p) => [p.maClr, p.baClr])) + 0.4;
    return { pts, minDist, maxDist, maxClr };
  }, [feasibleRecords]);

  // Compute aggregate averages for KPI strip
  const avgMaWeightedCost = useMemo(() => {
    if (feasibleRecords.length === 0) return 0;
    const sum = feasibleRecords.reduce(
      (acc, r) => acc + (r.simulation.selectedProposal?.metrics?.weightedCost ?? 0),
      0
    );
    return sum / feasibleRecords.length;
  }, [feasibleRecords]);

  const avgBaseWeightedCost = useMemo(() => {
    if (feasibleRecords.length === 0) return 0;
    const sum = feasibleRecords.reduce(
      (acc, r) => acc + (r.simulation.baselineProposal.metrics?.weightedCost ?? 0),
      0
    );
    return sum / feasibleRecords.length;
  }, [feasibleRecords]);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#101316]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Header */}
        <section className="flex flex-col md:flex-row md:items-end justify-between gap-3 border-b border-[#252D32] pb-4">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#929DA1]">
              PERFORMANCE & EMPIRICAL EVALUATION
            </div>
            <h1 className="font-display text-[22px] font-semibold text-[#E5E8E8]">
              Multi-Agent vs. Single-Agent Baseline Benchmarks
            </h1>
            <p className="text-[13px] text-[#929DA1] mt-1">
              Objective telemetry comparing Judge-selected multi-agent routes against an unweighted single-agent A* baseline, including honest latency and node-expansion overhead.
            </p>
          </div>
          <div className="flex items-center gap-4 text-[11px] font-mono shrink-0">
            <span className="flex items-center gap-1.5 text-[#E5E8E8]">
              <span className="w-2.5 h-2.5 bg-[#53A99A] inline-block" />
              <span>Multi-Agent Debate</span>
            </span>
            <span className="flex items-center gap-1.5 text-[#929DA1]">
              <span className="w-2.5 h-2.5 bg-[#8B98A5] inline-block" />
              <span>Single-Agent Baseline</span>
            </span>
          </div>
        </section>

        {/* 4-Column Comparative KPI Strip */}
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              Avg Weighted Cost
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#53A99A]">
                {avgMaWeightedCost.toFixed(1)}
              </span>
              <span className="text-[12px] text-[#8B98A5]">
                vs {avgBaseWeightedCost.toFixed(1)}
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#65A982] tabular-nums">
              {stats.avgHazardReductionPct >= 0 ? '-' : '+'}
              {Math.abs(stats.avgHazardReductionPct).toFixed(1)}% hazard cost
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              Avg Mean Clearance
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#E5E8E8]">
                {stats.avgMultiAgentClearance.toFixed(2)}c
              </span>
              <span className="text-[12px] text-[#8B98A5]">
                vs {stats.avgBaselineClearance.toFixed(2)}c
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#929DA1] tabular-nums">
              +{(stats.avgMultiAgentClearance - stats.avgBaselineClearance).toFixed(2)}c buffer gain
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              Avg Path Distance
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#E5E8E8]">
                {stats.avgMultiAgentDistance.toFixed(1)}
              </span>
              <span className="text-[12px] text-[#8B98A5]">
                vs {stats.avgBaselineDistance.toFixed(1)} steps
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#D69A43] tabular-nums">
              +{(stats.avgMultiAgentDistance - stats.avgBaselineDistance).toFixed(1)} steps detour cost
            </div>
          </div>

          <div className="bg-[#171C20] border border-[#252D32] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#929DA1]">
              Decision Latency
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#D69A43]">
                {stats.avgMultiAgentLatencyMs}ms
              </span>
              <span className="text-[12px] text-[#8B98A5]">
                vs {stats.avgBaselineLatencyMs}ms
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#929DA1] tabular-nums">
              Debate + verification overhead
            </div>
          </div>
        </section>

        {/* Two-Column Visual Charts */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Chart 1: Interactive Grouped Comparison Bar Chart */}
          <section className="bg-[#171C20] border border-[#252D32] flex flex-col">
            <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                  Metric Comparison by Mission
                </h2>
                <span className="text-[10px] font-mono text-[#657176] uppercase">
                  {activeMetricMeta.lowerIsBetter ? 'LOWER IS BETTER' : 'HIGHER IS BETTER'}
                </span>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {METRIC_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setSelectedMetric(opt.id)}
                    className={`h-7 px-2.5 border rounded-[2px] text-[10px] font-mono transition-colors cursor-pointer ${
                      selectedMetric === opt.id
                        ? 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
                        : 'bg-[#101316] border-[#252D32] text-[#929DA1] hover:text-[#E5E8E8]'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="p-4 space-y-3 flex-1">
              {barRows.rows.map(({ record, multiAgent, baseline }) => {
                const maWidth = Math.max(3, (multiAgent / barRows.maxVal) * 100);
                const baWidth = Math.max(3, (baseline / barRows.maxVal) * 100);
                const maBetter = activeMetricMeta.lowerIsBetter
                  ? multiAgent < baseline
                  : multiAgent > baseline;

                return (
                  <div key={record.id} className="space-y-1">
                    <div className="flex items-center justify-between text-[11px] font-mono">
                      <button
                        type="button"
                        onClick={() => onInspectRecord(record.id)}
                        className="text-[#E5E8E8] hover:text-[#D69A43] cursor-pointer truncate text-left"
                      >
                        {record.missionCode} · {record.sectorCode}
                      </button>
                      <span className="text-[#929DA1] tabular-nums shrink-0 ml-2">
                        MA{' '}
                        <strong className={maBetter ? 'text-[#65A982]' : 'text-[#E5E8E8]'}>
                          {selectedMetric === 'meanClearance'
                            ? multiAgent.toFixed(2)
                            : Math.round(multiAgent * 10) / 10}
                        </strong>{' '}
                        / Base{' '}
                        {selectedMetric === 'meanClearance'
                          ? baseline.toFixed(2)
                          : Math.round(baseline * 10) / 10}{' '}
                        {activeMetricMeta.unit}
                      </span>
                    </div>

                    <div className="space-y-1 bg-[#0B0E10] border border-[#1E252A] p-1.5">
                      <div className="flex items-center gap-2">
                        <span className="w-7 text-[9px] font-mono text-[#53A99A]">MA</span>
                        <div className="flex-1 h-2 bg-[#14191D]">
                          <div
                            className="h-full bg-[#53A99A]"
                            style={{ width: `${maWidth}%` }}
                          />
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="w-7 text-[9px] font-mono text-[#8B98A5]">BASE</span>
                        <div className="flex-1 h-2 bg-[#14191D]">
                          <div
                            className="h-full bg-[#8B98A5]"
                            style={{ width: `${baWidth}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Chart 2: Safety vs Efficiency Shift Vector Plot (SVG) */}
          <section className="bg-[#171C20] border border-[#252D32] flex flex-col">
            <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between">
              <div>
                <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
                  Safety–Efficiency Trade-Off Frontier
                </h2>
                <p className="text-[11px] text-[#657176]">
                  Vector arrows trace each mission&apos;s shift from Single-Agent Baseline (square) to Multi-Agent Selection (diamond).
                </p>
              </div>
            </div>

            <div className="p-4 flex-1 flex flex-col justify-center">
              <svg
                viewBox="0 0 460 270"
                className="w-full h-auto bg-[#0B0E10] border border-[#252D32]"
                role="img"
                aria-label="Safety versus efficiency frontier scatter chart"
              >
                {/* Plot area: x in [52, 434], y in [22, 224] */}
                {[0, 0.25, 0.5, 0.75, 1].map((t) => {
                  const y = 224 - t * 202;
                  const val = (t * scatterData.maxClr).toFixed(1);
                  return (
                    <g key={`y-${t}`}>
                      <line x1={52} y1={y} x2={434} y2={y} stroke="#1E252A" strokeWidth={1} />
                      <text
                        x={44}
                        y={y + 3}
                        textAnchor="end"
                        fill="#657176"
                        fontSize={10}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {val}c
                      </text>
                    </g>
                  );
                })}

                {[0, 0.25, 0.5, 0.75, 1].map((t) => {
                  const x = 52 + t * 382;
                  const val = Math.round(
                    scatterData.minDist + t * (scatterData.maxDist - scatterData.minDist)
                  );
                  return (
                    <g key={`x-${t}`}>
                      <line x1={x} y1={22} x2={x} y2={224} stroke="#1E252A" strokeWidth={1} />
                      <text
                        x={x}
                        y={240}
                        textAnchor="middle"
                        fill="#657176"
                        fontSize={10}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {val}
                      </text>
                    </g>
                  );
                })}

                {/* Axis Titles */}
                <text
                  x={243}
                  y={258}
                  textAnchor="middle"
                  fill="#929DA1"
                  fontSize={10}
                  fontFamily="JetBrains Mono, monospace"
                >
                  PATH DISTANCE (STEPS · LOWER IS FASTER)
                </text>
                <text
                  x={14}
                  y={123}
                  textAnchor="middle"
                  fill="#929DA1"
                  fontSize={10}
                  fontFamily="JetBrains Mono, monospace"
                  transform="rotate(-90 14 123)"
                >
                  MEAN CLEARANCE (CELLS)
                </text>

                {/* Mission shift vectors & markers */}
                {(() => {
                  const placedLabels: { x: number; y: number }[] = [];
                  return scatterData.pts.map((pt) => {
                    const spanX = Math.max(1, scatterData.maxDist - scatterData.minDist);
                    const x1 = 52 + ((pt.baDist - scatterData.minDist) / spanX) * 382;
                    const y1 = 224 - (pt.baClr / scatterData.maxClr) * 202;
                    const x2 = 52 + ((pt.maDist - scatterData.minDist) / spanX) * 382;
                    const y2 = 224 - (pt.maClr / scatterData.maxClr) * 202;
                    const color = pt.winner === 'safety' ? '#53A99A' : '#D69A43';

                    const nearRightEdge = x2 > 380;
                    const labelX = nearRightEdge ? x2 - 8 : x2 + 8;
                    const anchor: 'start' | 'end' = nearRightEdge ? 'end' : 'start';
                    let labelY = y2 - 5;

                    // Stagger vertically if colliding with any previously placed label
                    for (let attempt = 0; attempt < 6; attempt++) {
                      const overlaps = placedLabels.some(
                        (p) => Math.abs(p.x - labelX) < 46 && Math.abs(p.y - labelY) < 11
                      );
                      if (!overlaps) break;
                      labelY += 12;
                    }
                    labelY = Math.max(24, Math.min(218, labelY));
                    placedLabels.push({ x: labelX, y: labelY });

                    return (
                      <g key={pt.id}>
                        <line
                          x1={x1}
                          y1={y1}
                          x2={x2}
                          y2={y2}
                          stroke={color}
                          strokeWidth={1.5}
                          strokeDasharray="3 2"
                          opacity={0.85}
                        />
                        {/* Baseline square */}
                        <rect
                          x={x1 - 4}
                          y={y1 - 4}
                          width={8}
                          height={8}
                          fill="#171C20"
                          stroke="#8B98A5"
                          strokeWidth={1.5}
                        />
                        {/* Multi-Agent diamond */}
                        <polygon
                          points={`${x2},${y2 - 5.5} ${x2 + 5.5},${y2} ${x2},${y2 + 5.5} ${x2 - 5.5},${y2}`}
                          fill={color}
                          stroke="#0B0E10"
                          strokeWidth={1}
                        />
                        <text
                          x={labelX}
                          y={labelY}
                          textAnchor={anchor}
                          fill="#E5E8E8"
                          fontSize={9}
                          fontFamily="JetBrains Mono, monospace"
                        >
                          {pt.code}
                        </text>
                      </g>
                    );
                  });
                })()}
              </svg>
            </div>
          </section>
        </div>

        {/* Full Mission-by-Mission Structured Benchmark Table */}
        <section className="bg-[#171C20] border border-[#252D32]">
          <div className="px-4 py-3 bg-[#14191D] border-b border-[#252D32] flex items-center justify-between">
            <h2 className="font-display text-[14px] font-semibold text-[#E5E8E8]">
              Complete Benchmark Matrix (Multi-Agent vs. Single-Agent Baseline)
            </h2>
            <span className="text-[10px] font-mono text-[#657176] tabular-nums">
              {records.length} MISSIONS LOGGED
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse min-w-[960px]">
              <thead>
                <tr className="bg-[#101316] border-b border-[#252D32] text-[10px] font-mono uppercase tracking-[0.07em] text-[#657176]">
                  <th className="py-2.5 px-4 font-medium">Mission</th>
                  <th className="py-2.5 px-3 font-medium">Selected</th>
                  <th className="py-2.5 px-3 font-medium">Eff / Saf Score</th>
                  <th className="py-2.5 px-3 font-medium">Distance (MA / Base)</th>
                  <th className="py-2.5 px-3 font-medium">Min Clr (MA / Base)</th>
                  <th className="py-2.5 px-3 font-medium">Weighted Cost</th>
                  <th className="py-2.5 px-3 font-medium">Expanded Nodes</th>
                  <th className="py-2.5 px-3 font-medium">Latency (MA / Base)</th>
                  <th className="py-2.5 px-4 font-medium text-right">Validity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1E252A] text-[12px] font-mono tabular-nums">
                {records.map((rec) => {
                  const { verdict, selectedProposal, baselineProposal, efficiencyInitial, safetyInitial, revisedProposal } =
                    rec.simulation;
                  const maM = selectedProposal?.metrics;
                  const baM = baselineProposal.metrics;
                  const winScore = verdict.scores.find(
                    (s) => s.proposalId === verdict.selectedProposalId
                  );
                  const maNodes =
                    efficiencyInitial.expandedOrder.length +
                    safetyInitial.expandedOrder.length +
                    (revisedProposal?.expandedOrder.length ?? 0);
                  const baNodes = baselineProposal.expandedOrder.length;

                  return (
                    <tr
                      key={rec.id}
                      onClick={() => onInspectRecord(rec.id)}
                      className="hover:bg-[#1D2429] transition-colors cursor-pointer"
                    >
                      <td className="py-2.5 px-4">
                        <div className="text-[#E5E8E8] font-medium">{rec.missionCode}</div>
                        <div className="text-[10px] font-sans text-[#929DA1] truncate max-w-[180px]">
                          {rec.scenarioName}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        {verdict.selectedAgent ? (
                          <div className="flex items-center gap-1.5 font-sans">
                            <AgentGlyph role={verdict.selectedAgent} size={13} />
                            <span
                              style={{
                                color:
                                  verdict.selectedAgent === 'efficiency'
                                    ? '#D69A43'
                                    : '#53A99A',
                              }}
                            >
                              {verdict.selectedAgent === 'efficiency' ? 'Efficiency' : 'Safety'}
                            </span>
                          </div>
                        ) : (
                          <span className="text-[#D46D64]">Infeasible</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-[#E5E8E8]">
                        {winScore
                          ? `${winScore.efficiencyScore.toFixed(0)} / ${winScore.safetyScore.toFixed(0)}`
                          : '—'}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span className="text-[#E5E8E8]">{maM.distance}</span>
                            <span className="text-[#657176]"> / {baM.distance}</span>
                          </span>
                        ) : (
                          <span className="text-[#657176]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span
                              className={
                                maM.minClearance > baM.minClearance
                                  ? 'text-[#65A982]'
                                  : 'text-[#E5E8E8]'
                              }
                            >
                              {maM.minClearance}c
                            </span>
                            <span className="text-[#657176]"> / {baM.minClearance}c</span>
                          </span>
                        ) : (
                          <span className="text-[#657176]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span
                              className={
                                maM.weightedCost < baM.weightedCost
                                  ? 'text-[#53A99A]'
                                  : 'text-[#E5E8E8]'
                              }
                            >
                              {maM.weightedCost.toFixed(1)}
                            </span>
                            <span className="text-[#657176]"> / {baM.weightedCost.toFixed(1)}</span>
                          </span>
                        ) : (
                          <span className="text-[#657176]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="text-[#E5E8E8]">{maNodes}</span>
                        <span className="text-[#657176]"> / {baNodes}</span>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="text-[#D69A43]">{rec.multiAgentLatencyMs}ms</span>
                        <span className="text-[#657176]"> / {rec.baselineLatencyMs}ms</span>
                      </td>
                      <td className="py-2.5 px-4 text-right">
                        {verdict.feasible ? (
                          <span className="inline-flex items-center gap-1 text-[#65A982] text-[10px]">
                            <Check className="w-3 h-3" aria-hidden="true" />
                            <span>VALID</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[#D46D64] text-[10px]">
                            <X className="w-3 h-3" aria-hidden="true" />
                            <span>NO PATH</span>
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
