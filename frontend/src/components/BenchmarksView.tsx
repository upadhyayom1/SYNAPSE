import { useMemo, useState } from 'react';
import { Check, Download, Play, Square, X } from 'lucide-react';
import type { MissionRecord } from '../types/simulation';
import type { AggregateStats } from '../data/mockArchive';
import type {
  BenchmarkDetail,
  BenchmarkRunRecord,
  Capabilities,
  RunSummary,
  Scenario,
} from '../api/mappers';
import { hasReadyProvider } from '../api/mappers';
import { AgentGlyph } from './AgentGlyph';

interface BenchmarksViewProps {
  records: MissionRecord[];
  stats: AggregateStats;
  onInspectRecord: (recordId: string) => void;
  authenticated?: boolean;
  capabilities?: Capabilities | null;
  scenarios?: Scenario[];
  benchmarkRuns?: RunSummary[];
  activeBenchmark?: BenchmarkDetail | null;
  activeBenchmarkTrials?: BenchmarkRunRecord[];
  benchmarkLiveStatus?: string | null;
  onLaunchBenchmark?: (scenarioId: string, title: string, seedsCsv: string) => Promise<void>;
  onSelectBenchmark?: (sid: string) => Promise<void>;
  onCancelBenchmark?: (sid: string, expectedVersion: number) => Promise<void>;
  onExportBenchmark?: (sid: string, format: 'json' | 'csv') => Promise<void>;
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
  authenticated = false,
  capabilities,
  scenarios = [],
  benchmarkRuns = [],
  activeBenchmark,
  activeBenchmarkTrials = [],
  benchmarkLiveStatus,
  onLaunchBenchmark,
  onSelectBenchmark,
  onCancelBenchmark,
  onExportBenchmark,
}: BenchmarksViewProps) {
  const [selectedMetric, setSelectedMetric] = useState<ChartMetric>('weightedCost');
  const [scenarioId, setScenarioId] = useState<string>(scenarios[0]?.id ?? 'warehouse');
  const [benchTitle, setBenchTitle] = useState('Warehouse 3-Arm Benchmark');
  const [seedsCsv, setSeedsCsv] = useState('42');
  const [benchBusy, setBenchBusy] = useState(false);
  const [benchError, setBenchError] = useState<string | null>(null);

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
    const pts = feasibleRecords
      .filter((rec) => rec.simulation.selectedProposal?.metrics && rec.simulation.baselineProposal.metrics)
      .map((rec) => {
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
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#090909]">
      <div className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Header */}
        <section className="flex flex-col md:flex-row md:items-end justify-between gap-3 border-b border-[#3A3026] pb-4">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#C8B99F]">
              PERFORMANCE & EMPIRICAL EVALUATION
            </div>
            <h1 className="font-display text-[22px] font-semibold text-[#F5EBD8]">
              Multi-Agent vs. Single-Agent Baseline Benchmarks
            </h1>
            <p className="text-[13px] text-[#C8B99F] mt-1">
              Objective telemetry comparing Judge-selected multi-agent routes against an unweighted single-agent A* baseline, including honest latency and node-expansion overhead.
            </p>
          </div>
          <div className="flex items-center gap-4 text-[11px] font-mono shrink-0">
            <span className="flex items-center gap-1.5 text-[#F5EBD8]">
              <span className="w-2.5 h-2.5 bg-[#9BC5AC] inline-block" />
              <span>Multi-Agent Debate</span>
            </span>
            <span className="flex items-center gap-1.5 text-[#C8B99F]">
              <span className="w-2.5 h-2.5 bg-[#B7AA94] inline-block" />
              <span>Single-Agent Baseline</span>
            </span>
          </div>
        </section>

        {/* 4-Column Comparative KPI Strip */}
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              Avg Weighted Cost
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#9BC5AC]">
                {avgMaWeightedCost.toFixed(1)}
              </span>
              <span className="text-[12px] text-[#B7AA94]">
                vs {avgBaseWeightedCost.toFixed(1)}
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#7AD7A6] tabular-nums">
              {stats.avgHazardReductionPct >= 0 ? '-' : '+'}
              {Math.abs(stats.avgHazardReductionPct).toFixed(1)}% hazard cost
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              Avg Mean Clearance
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#F5EBD8]">
                {stats.avgMultiAgentClearance.toFixed(2)}c
              </span>
              <span className="text-[12px] text-[#B7AA94]">
                vs {stats.avgBaselineClearance.toFixed(2)}c
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#C8B99F] tabular-nums">
              +{(stats.avgMultiAgentClearance - stats.avgBaselineClearance).toFixed(2)}c buffer gain
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              Avg Path Distance
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#F5EBD8]">
                {stats.avgMultiAgentDistance.toFixed(1)}
              </span>
              <span className="text-[12px] text-[#B7AA94]">
                vs {stats.avgBaselineDistance.toFixed(1)} steps
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#F7B955] tabular-nums">
              +{(stats.avgMultiAgentDistance - stats.avgBaselineDistance).toFixed(1)} steps detour cost
            </div>
          </div>

          <div className="bg-[#191715] border border-[#3A3026] p-4 space-y-1">
            <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
              Decision Latency
            </div>
            <div className="flex items-baseline gap-2 font-mono tabular-nums">
              <span className="text-[22px] font-semibold text-[#F7B955]">
                {stats.avgMultiAgentLatencyMs}ms
              </span>
              <span className="text-[12px] text-[#B7AA94]">
                vs {stats.avgBaselineLatencyMs}ms
              </span>
            </div>
            <div className="text-[11px] font-mono text-[#C8B99F] tabular-nums">
              Debate + verification overhead
            </div>
          </div>
        </section>

        {/* Two-Column Visual Charts */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Chart 1: Interactive Grouped Comparison Bar Chart */}
          <section className="bg-[#191715] border border-[#3A3026] flex flex-col">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Metric Comparison by Mission
                </h2>
                <span className="text-[10px] font-mono text-[#9C8C76] uppercase">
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
                        ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                        : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8]'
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
                        className="text-[#F5EBD8] hover:text-[#F7B955] cursor-pointer truncate text-left"
                      >
                        {record.missionCode} · {record.sectorCode}
                      </button>
                      <span className="text-[#C8B99F] tabular-nums shrink-0 ml-2">
                        MA{' '}
                        <strong className={maBetter ? 'text-[#7AD7A6]' : 'text-[#F5EBD8]'}>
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

                    <div className="space-y-1 bg-[#080706] border border-[#2B251F] p-1.5">
                      <div className="flex items-center gap-2">
                        <span className="w-7 text-[9px] font-mono text-[#9BC5AC]">MA</span>
                        <div className="flex-1 h-2 bg-[#141210]">
                          <div
                            className="h-full bg-[#9BC5AC]"
                            style={{ width: `${maWidth}%` }}
                          />
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="w-7 text-[9px] font-mono text-[#B7AA94]">BASE</span>
                        <div className="flex-1 h-2 bg-[#141210]">
                          <div
                            className="h-full bg-[#B7AA94]"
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
          <section className="bg-[#191715] border border-[#3A3026] flex flex-col">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between">
              <div>
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Safety–Efficiency Trade-Off Frontier
                </h2>
                <p className="text-[11px] text-[#9C8C76]">
                  Vector arrows trace each mission&apos;s shift from Single-Agent Baseline (square) to Multi-Agent Selection (diamond).
                </p>
              </div>
            </div>

            <div className="p-4 flex-1 flex flex-col justify-center">
              <svg
                viewBox="0 0 460 270"
                className="w-full h-auto bg-[#080706] border border-[#3A3026]"
                role="img"
                aria-label="Safety versus efficiency frontier scatter chart"
              >
                {/* Plot area: x in [52, 434], y in [22, 224] */}
                {[0, 0.25, 0.5, 0.75, 1].map((t) => {
                  const y = 224 - t * 202;
                  const val = (t * scatterData.maxClr).toFixed(1);
                  return (
                    <g key={`y-${t}`}>
                      <line x1={52} y1={y} x2={434} y2={y} stroke="#2B251F" strokeWidth={1} />
                      <text
                        x={44}
                        y={y + 3}
                        textAnchor="end"
                        fill="#9C8C76"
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
                      <line x1={x} y1={22} x2={x} y2={224} stroke="#2B251F" strokeWidth={1} />
                      <text
                        x={x}
                        y={240}
                        textAnchor="middle"
                        fill="#9C8C76"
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
                  fill="#C8B99F"
                  fontSize={10}
                  fontFamily="JetBrains Mono, monospace"
                >
                  PATH DISTANCE (STEPS · LOWER IS FASTER)
                </text>
                <text
                  x={14}
                  y={123}
                  textAnchor="middle"
                  fill="#C8B99F"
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
                    const color = pt.winner === 'safety' ? '#9BC5AC' : '#F7B955';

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
                          fill="#191715"
                          stroke="#B7AA94"
                          strokeWidth={1.5}
                        />
                        {/* Multi-Agent diamond */}
                        <polygon
                          points={`${x2},${y2 - 5.5} ${x2 + 5.5},${y2} ${x2},${y2 + 5.5} ${x2 - 5.5},${y2}`}
                          fill={color}
                          stroke="#080706"
                          strokeWidth={1}
                        />
                        <text
                          x={labelX}
                          y={labelY}
                          textAnchor={anchor}
                          fill="#F5EBD8"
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
        <section className="bg-[#191715] border border-[#3A3026]">
          <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between">
            <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
              Complete Benchmark Matrix (Multi-Agent vs. Single-Agent Baseline)
            </h2>
            <span className="text-[10px] font-mono text-[#9C8C76] tabular-nums">
              {records.length} MISSIONS LOGGED
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse min-w-[960px]">
              <thead>
                <tr className="bg-[#090909] border-b border-[#3A3026] text-[10px] font-mono uppercase tracking-[0.07em] text-[#9C8C76]">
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
              <tbody className="divide-y divide-[#2B251F] text-[12px] font-mono tabular-nums">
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
                      className="hover:bg-[#29241F] transition-colors cursor-pointer"
                    >
                      <td className="py-2.5 px-4">
                        <div className="text-[#F5EBD8] font-medium">{rec.missionCode}</div>
                        <div className="text-[10px] font-sans text-[#C8B99F] truncate max-w-[180px]">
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
                                    ? '#F7B955'
                                    : '#9BC5AC',
                              }}
                            >
                              {verdict.selectedLabel.replace(/ \(.*\)/, '')}
                            </span>
                          </div>
                        ) : (
                          <span className="text-[#FF8B83]">Infeasible</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-[#F5EBD8]">
                        {winScore
                          ? `${winScore.efficiencyScore.toFixed(0)} / ${winScore.safetyScore.toFixed(0)}`
                          : '—'}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span className="text-[#F5EBD8]">{maM.distance}</span>
                            <span className="text-[#9C8C76]"> / {baM.distance}</span>
                          </span>
                        ) : (
                          <span className="text-[#9C8C76]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span
                              className={
                                maM.minClearance > baM.minClearance
                                  ? 'text-[#7AD7A6]'
                                  : 'text-[#F5EBD8]'
                              }
                            >
                              {maM.minClearance}c
                            </span>
                            <span className="text-[#9C8C76]"> / {baM.minClearance}c</span>
                          </span>
                        ) : (
                          <span className="text-[#9C8C76]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        {maM && baM ? (
                          <span>
                            <span
                              className={
                                maM.weightedCost < baM.weightedCost
                                  ? 'text-[#9BC5AC]'
                                  : 'text-[#F5EBD8]'
                              }
                            >
                              {maM.weightedCost.toFixed(1)}
                            </span>
                            <span className="text-[#9C8C76]"> / {baM.weightedCost.toFixed(1)}</span>
                          </span>
                        ) : (
                          <span className="text-[#9C8C76]">—</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="text-[#F5EBD8]">{maNodes}</span>
                        <span className="text-[#9C8C76]"> / {baNodes}</span>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="text-[#F7B955]">{rec.multiAgentLatencyMs}ms</span>
                        <span className="text-[#9C8C76]"> / {rec.baselineLatencyMs}ms</span>
                      </td>
                      <td className="py-2.5 px-4 text-right">
                        {verdict.feasible ? (
                          <span className="inline-flex items-center gap-1 text-[#7AD7A6] text-[10px]">
                            <Check className="w-3 h-3" aria-hidden="true" />
                            <span>VALID</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[#FF8B83] text-[10px]">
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

        {authenticated && (
          <section className="bg-[#191715] border border-[#3A3026]">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Server Multi-Arm Benchmark Experiments (Modes A / B / C)
                </h2>
                <p className="text-[11px] text-[#C8B99F]">
                  Queue background ARQ benchmark trials comparing Single-Agent Baseline (A), Multi-Agent No-Debate (B), and Full Debate (C).
                </p>
              </div>
              {benchmarkLiveStatus && (
                <span className="text-[10px] font-mono px-2 py-0.5 bg-[#090909] border border-[#F7B955]/50 text-[#F7B955]">
                  STREAM: {benchmarkLiveStatus.toUpperCase()}
                </span>
              )}
            </div>

            <div className="p-4 space-y-4">
              {onLaunchBenchmark && (
                <form
                  className="bg-[#090909] border border-[#3A3026] p-3.5 grid grid-cols-1 md:grid-cols-4 gap-3 items-end"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (benchBusy) return;
                    setBenchBusy(true);
                    setBenchError(null);
                    try {
                      await onLaunchBenchmark(
                        scenarioId || scenarios[0]?.id || 'warehouse',
                        benchTitle.trim() || 'Server Benchmark',
                        seedsCsv
                      );
                    } catch (err) {
                      setBenchError(err instanceof Error ? err.message : 'Failed to start benchmark');
                    } finally {
                      setBenchBusy(false);
                    }
                  }}
                >
                  <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                    <span>SCENARIO</span>
                    <select
                      value={scenarioId}
                      onChange={(e) => setScenarioId(e.target.value)}
                      className="game-input w-full text-[12px]"
                    >
                      {(scenarios.length > 0 ? scenarios : [{ id: 'warehouse', name: 'Warehouse aisle' }]).map((sc) => (
                        <option key={sc.id} value={sc.id}>{sc.name}</option>
                      ))}
                    </select>
                  </label>
                  <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                    <span>BENCHMARK TITLE</span>
                    <input
                      type="text"
                      required
                      maxLength={120}
                      value={benchTitle}
                      onChange={(e) => setBenchTitle(e.target.value)}
                      className="game-input w-full text-[12px]"
                    />
                  </label>
                  <label className="text-[10px] font-mono text-[#C8B99F] space-y-1">
                    <span>SEEDS (CSV)</span>
                    <input
                      type="text"
                      value={seedsCsv}
                      onChange={(e) => setSeedsCsv(e.target.value)}
                      placeholder="42, 43"
                      className="game-input w-full text-[12px]"
                    />
                  </label>
                  <button
                    type="submit"
                    disabled={benchBusy || !hasReadyProvider(capabilities) || !capabilities?.workers?.benchmark}
                    className="h-9 px-3 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[11px] font-semibold rounded-[2px] flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    <Play className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>{benchBusy ? 'Queuing...' : 'Run Server Benchmark'}</span>
                  </button>
                </form>
              )}

              {!hasReadyProvider(capabilities) && (
                <div className="text-[11px] font-mono text-[#F7B955]">
                  Server multi-arm benchmarks require a running local Ollama instance or configured cloud API key (GROQ_API_KEY / GEMINI_API_KEY) and an active benchmark worker.
                </div>
              )}
              {benchError && <div className="text-[11px] font-mono text-[#FF8B83]">{benchError}</div>}

              {benchmarkRuns.length > 0 && (
                <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-4">
                  <div className="space-y-1.5 max-h-[260px] overflow-y-auto">
                    {benchmarkRuns.map((run) => {
                      const selected = activeBenchmark?.summary.sessionId === run.sessionId;
                      return (
                        <button
                          key={run.sessionId}
                          type="button"
                          onClick={() => onSelectBenchmark && void onSelectBenchmark(run.sessionId)}
                          className={`w-full text-left p-2.5 border transition-colors cursor-pointer ${
                            selected
                              ? 'bg-[#29241F] border-[#F7B955]'
                              : 'bg-[#090909] border-[#3A3026] hover:border-[#806B50]'
                          }`}
                        >
                          <div className="flex items-center justify-between text-[10px] font-mono">
                            <span className="text-[#F5EBD8]">{run.sessionId.slice(0, 12)}</span>
                            <span className={run.status === 'COMPLETED' ? 'text-[#7AD7A6]' : run.status === 'FAILED' ? 'text-[#FF8B83]' : 'text-[#F7B955]'}>
                              {run.status}
                            </span>
                          </div>
                          <div className="text-[12px] text-[#F5EBD8] truncate mt-0.5">{run.title}</div>
                        </button>
                      );
                    })}
                  </div>

                  {activeBenchmark ? (
                    <div className="bg-[#090909] border border-[#3A3026] p-3.5 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#2B251F] pb-2">
                        <div>
                          <div className="text-[12px] font-semibold text-[#F5EBD8]">
                            {activeBenchmark.summary.title}
                          </div>
                          <div className="text-[10px] font-mono text-[#9C8C76]">
                            {activeBenchmark.summary.status} · {activeBenchmark.summary.archiveStatus}
                            {activeBenchmark.errorCode ? ` · ${activeBenchmark.errorCode}` : ''}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {onCancelBenchmark && !['COMPLETED', 'FAILED', 'CANCELLED'].includes(activeBenchmark.summary.status) && (
                            <button
                              type="button"
                              onClick={() => void onCancelBenchmark(activeBenchmark.summary.sessionId, 1)}
                              className="h-7 px-2.5 bg-[#141210] border border-[#FF8B83]/60 text-[#FF8B83] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                            >
                              <Square className="w-3 h-3" aria-hidden="true" />
                              <span>Cancel</span>
                            </button>
                          )}
                          {onExportBenchmark && activeBenchmark.summary.archiveStatus === 'COMMITTED' && (
                            <>
                              <button
                                type="button"
                                onClick={() => void onExportBenchmark(activeBenchmark.summary.sessionId, 'json')}
                                className="h-7 px-2.5 bg-[#141210] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                              >
                                <Download className="w-3 h-3" aria-hidden="true" />
                                <span>JSON</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => void onExportBenchmark(activeBenchmark.summary.sessionId, 'csv')}
                                className="h-7 px-2.5 bg-[#141210] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono flex items-center gap-1 cursor-pointer"
                              >
                                <Download className="w-3 h-3" aria-hidden="true" />
                                <span>CSV</span>
                              </button>
                            </>
                          )}
                        </div>
                      </div>

                      {activeBenchmarkTrials.length > 0 ? (
                        <div className="overflow-x-auto">
                          <table className="w-full text-left font-mono text-[11px] tabular-nums">
                            <thead>
                              <tr className="text-[9px] text-[#9C8C76] border-b border-[#2B251F]">
                                <th className="py-1.5 pr-2">MODE</th>
                                <th className="py-1.5 pr-2">STATUS</th>
                                <th className="py-1.5 pr-2">DIST</th>
                                <th className="py-1.5 pr-2">CLR</th>
                                <th className="py-1.5 pr-2">SCORE</th>
                                <th className="py-1.5">LATENCY</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[#1D1B18]">
                              {activeBenchmarkTrials.map((trial) => (
                                <tr key={trial.runId}>
                                  <td className="py-1.5 pr-2 text-[#F5EBD8]">{trial.mode}</td>
                                  <td className="py-1.5 pr-2 text-[#C8B99F]">{trial.status}</td>
                                  <td className="py-1.5 pr-2 text-[#F5EBD8]">{trial.distanceM ?? '—'}</td>
                                  <td className="py-1.5 pr-2 text-[#9BC5AC]">{trial.minClearanceM ?? '—'}</td>
                                  <td className="py-1.5 pr-2 text-[#F7B955]">{trial.selectedScore?.toFixed(1) ?? '—'}</td>
                                  <td className="py-1.5 text-[#C8B99F]">{trial.endToEndLatencyMs.toFixed(0)}ms</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <div className="text-[11px] font-mono text-[#9C8C76]">
                          Select a completed benchmark run to view archived trial telemetry.
                        </div>
                      )}
                    </div>
                  ) : null}
                </div>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
