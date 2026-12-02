import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyEvent, canOpenMissionResult, compareCursor, fromSnapshot, parseEvent, terminal } from './live';
import { MutationKeys } from './client';
import { loadDebateEvents } from './backend';
import {
  buildAgentConfigs,
  buildDebateInput,
  buildJudgeWeights,
  eventsToDebateLog,
  pickModelProfile,
  projectLiveDebateToSimulation,
  visualGridToWireGrid,
  wireGridToVisualGrid,
} from './mappers';
import type { Schema, Snapshot, WireEvent } from './types';

const snapshot: Snapshot = {
  sessionId: 'run',
  environmentRevision: 1,
  status: 'RUNNING',
  stateVersion: 2,
  cursor: '99-9',
  source: 'redis',
  attempt: 1,
};

const event: WireEvent = {
  v: 1,
  eventId: 'event',
  sessionId: 'run',
  attempt: 1,
  environmentRevision: 1,
  type: 'path.generated',
  timestamp: '2026-11-29T00:00:00Z',
  round: 1,
  agentId: 'alpha',
  payload: {
    candidateId: 'c1',
    revision: 1,
    status: 'found',
    path: [{ row: 0, col: 1 }],
  },
};

test('Redis cursor compares numeric components without floating point precision loss', () => {
  assert.equal(compareCursor('100-0', '99-99'), 1);
  assert.equal(compareCursor('100-10', '100-9'), 1);
  assert.equal(compareCursor('9007199254740993-0', '9007199254740992-0'), 1);
  assert.throws(() => compareCursor('bad', '1-0'));
});

test('validation rejects corrupt JSON, unsupported versions and missing canonical payload fields', () => {
  assert.equal(parseEvent(JSON.stringify(event)).type, event.type);
  assert.throws(() => parseEvent('{'));
  assert.throws(() => parseEvent(JSON.stringify({ ...event, v: 2 })));
  assert.throws(() => parseEvent(JSON.stringify({ ...event, payload: {} })));
});

test('logical IDs deduplicate across new stream IDs; late events cannot roll back projection', () => {
  const first = applyEvent(fromSnapshot(snapshot), event, '100-0', 'debates');
  assert.equal(first.candidates.c1.path?.[0].col, 1);
  assert.equal(applyEvent(first, event, '100-1', 'debates'), first);
  assert.equal(applyEvent(first, { ...event, eventId: 'old' }, '99-10', 'debates'), first);
});

test('scope guards and benchmark child events', () => {
  for (const mutation of [{ sessionId: 'foreign' }, { attempt: 2 }, { environmentRevision: 2 }]) {
    assert.throws(() => applyEvent(fromSnapshot(snapshot), { ...event, ...mutation }, '100-0', 'debates'));
  }
  const result = applyEvent(fromSnapshot(snapshot), { ...event, sessionId: 'trial-child' }, '100-0', 'benchmarks');
  assert.equal(result.events.length, 1);
  assert.equal(Object.keys(result.candidates).length, 0);
});

test('verified metrics merge with original paths; terminal means committed', () => {
  const first = applyEvent(fromSnapshot(snapshot), event, '100-0', 'debates');
  const verified = applyEvent(
    first,
    { ...event, eventId: 'verify', type: 'path.verified', payload: { candidateId: 'c1', evidenceId: 'ev1', valid: false } },
    '100-1',
    'debates'
  );
  assert.equal(verified.candidates.c1.path?.length, 1);
  assert.equal(verified.candidates.c1.valid, false);
  const done = applyEvent(
    verified,
    { ...event, eventId: 'done', type: 'debate.failed', payload: { status: 'FAILED', stateVersion: 7 } },
    '100-2',
    'debates'
  );
  assert.equal(done.snapshot.archiveStatus, 'COMMITTED');
  assert.ok(terminal(done.snapshot.status));
  assert.ok(!terminal('ARCHIVE_PENDING'));
});

test('bounded live transcript preserves logical deduplication', () => {
  let p = fromSnapshot(snapshot);
  for (let i = 0; i < 450; i++) {
    p = applyEvent(p, { ...event, eventId: `e${i}` }, `100-${i}`, 'debates');
  }
  assert.equal(p.events.length, 400);
  assert.equal(p.seen.size, 450);
});

test('mutation keys survive retries for identical payloads only', () => {
  const keys = new MutationKeys();
  const first = keys.key('/debates', { title: 'one' });
  assert.equal(keys.key('/debates', { title: 'one' }), first);
  assert.notEqual(keys.key('/debates', { title: 'two' }), first);
  keys.done('/debates', { title: 'one' });
  assert.notEqual(keys.key('/debates', { title: 'one' }), first);
});

test('non-square canonical grid round-trips row/col obstacles and preserves non-blocked terrain', () => {
  const wire = {
    rows: 3,
    cols: 7,
    start: { row: 1, col: 0 },
    goal: { row: 1, col: 6 },
    cells: [
      { point: { row: 2, col: 5 }, blocked: true },
      { point: { row: 0, col: 3 }, blocked: false, terrainCost: 3, energyCost: 2, riskScore: 0.4 },
    ],
  };
  const visual = wireGridToVisualGrid(wire);
  assert.equal(visual.obstacles[2][5], true);
  assert.equal(visual.obstacles[0][3], false);
  assert.equal(visual.goal.col, 6);

  const rebuilt = visualGridToWireGrid(visual, wire.cells);
  const terrain = rebuilt.cells?.find((c) => c.point.row === 0 && c.point.col === 3);
  assert.equal(terrain?.terrainCost, 3);
  assert.equal(terrain?.energyCost, 2);
});

test('buildJudgeWeights always sums to 1.0 and buildDebateInput preserves budgets and agent count', () => {
  for (const eff of [10, 25, 50, 75, 90]) {
    const w = buildJudgeWeights(eff);
    const total =
      (w.distanceM ?? 0) +
      (w.travelTimeS ?? 0) +
      (w.turns ?? 0) +
      (w.energy ?? 0) +
      (w.minClearanceM ?? 0) +
      (w.computeMs ?? 0);
    assert.ok(Math.abs(total - 1.0) < 1e-3, `Expected weights sum ~1.0, got ${total}`);
  }

  const agents = buildAgentConfigs(4);
  assert.equal(agents.length, 4);
  const input = buildDebateInput({
    title: 'Test sector',
    grid: {
      rows: 5,
      cols: 5,
      start: { row: 0, col: 0 },
      goal: { row: 4, col: 4 },
      obstacles: Array.from({ length: 5 }, () => Array(5).fill(false)),
    },
    priorities: { efficiencyWeight: 45, minClearanceTarget: 1, maxDebateRounds: 3 },
    participantCount: 4,
  });
  assert.equal(input.agents.length, 4);
  assert.equal(input.budgets?.maxRounds, 3);
  assert.equal(input.budgets?.requireRebuttalRound, true);
  assert.equal(input.environment.mission.minClearanceM, 0);
  const safety = input.agents.find((a) => a.objective === 'safety');
  assert.equal(safety?.plannerParams?.risk_weight, 4);
});

test('projectLiveDebateToSimulation projects live candidates and verdict events', () => {
  const agents = buildAgentConfigs(2);
  const grid = {
    rows: 3,
    cols: 3,
    start: { row: 0, col: 0 },
    goal: { row: 0, col: 2 },
    obstacles: Array.from({ length: 3 }, () => Array(3).fill(false)),
  };
  let p = fromSnapshot({ ...snapshot, status: 'RUNNING' });
  p = applyEvent(
    p,
    {
      ...event,
      eventId: 'ev-eff',
      agentId: 'agent_efficiency',
      payload: {
        candidateId: 'cand-eff',
        revision: 1,
        status: 'found',
        path: [{ row: 0, col: 0 }, { row: 0, col: 1 }, { row: 0, col: 2 }],
      },
    },
    '100-0',
    'debates'
  );
  p = applyEvent(
    p,
    {
      ...event,
      eventId: 'ev-ver',
      agentId: 'agent_efficiency',
      type: 'path.verified',
      payload: {
        candidateId: 'cand-eff',
        evidenceId: 'ev1',
        valid: true,
        metrics: {
          distanceM: 2,
          turns: 0,
          travelTimeS: 2,
          energy: 2,
          minClearanceM: 1,
          objectiveCost: 2,
          nodesExpanded: 4,
          computeMs: 0.4,
        },
      },
    },
    '100-1',
    'debates'
  );
  const verdictEvent = parseEvent(JSON.stringify({
      ...event,
      eventId: 'ev-judge',
      agentId: null,
      type: 'judge.verdict',
      payload: {
        outcome: 'selected',
        selectedCandidateId: 'cand-eff',
        rationale: 'Shortest collision-free route.',
        criteriaVersion: '1.0.0',
        weights: { distance_m: 0.5, min_clearance_m: 0.5 },
        normalizedWeights: { distance_m: 0.5, min_clearance_m: 0.5 },
        anchors: {},
        scoreTolerance: 2,
        tieBreakPolicy: 'clearance_then_distance_then_id',
        environmentRevision: 1,
        rankedCandidates: [
          {
            agentId: 'agent_efficiency',
            candidateId: 'cand-eff',
            rank: 1,
            revision: 1,
            totalScore: 92.4,
            verifiedDistanceM: 2,
            verifiedClearanceM: 1,
            policyVersion: '1.0.0',
            tieBreakPolicy: 'clearance_then_distance_then_id',
            metrics: Object.fromEntries([
              ['distance_m', 'lower_is_better', 2, 0.92],
              ['min_clearance_m', 'higher_is_better', 1, 0.928],
            ].map(([metricKey, direction, rawValue, utility]) => [metricKey, {
              metricKey, direction, rawValue, utility, unit: 'm', lowerAnchor: 0, upperAnchor: 10,
              originalWeight: 0.5, normalizedWeight: 0.5, weightedContribution: Number(utility) * 50,
            }])),
          },
        ],
      },
    }));
  p = applyEvent(p, verdictEvent, '100-2', 'debates');

  const input = {
    projection: p,
    grid,
    priorities: { efficiencyWeight: 50, minClearanceTarget: 1, maxDebateRounds: 2 },
    participantCount: 2,
    agents,
  };
  const sim = projectLiveDebateToSimulation(input);

  assert.equal(sim.mode, 'live_debate');
  assert.equal(sim.efficiencyInitial.id, 'cand-eff');
  assert.equal(sim.verdict.feasible, true);
  assert.equal(sim.verdict.selectedProposalId, 'cand-eff');
  assert.equal(sim.selectedProposal?.metrics?.distance, 2);
  assert.equal(sim.verdict.scores[0].efficiencyScore, 92);
  assert.equal(sim.verdict.scores[0].safetyScore, 92.8);

  const snapshotAfterVerdict: Snapshot = {
    ...p.snapshot,
    candidateSummaries: Object.values(p.candidates),
    verdict: verdictEvent.payload,
  };
  const restored = projectLiveDebateToSimulation({
    ...input,
    projection: fromSnapshot(snapshotAfterVerdict),
  });
  assert.deepEqual(restored.verdict, sim.verdict);
  assert.deepEqual(restored.selectedProposal?.path, sim.selectedProposal?.path);

  const noVerdict = projectLiveDebateToSimulation({ ...input, projection: fromSnapshot(snapshot) });
  assert.equal(noVerdict.verdict.deterministicCheckPassed, false);
  for (const status of ['RUNNING', 'PAUSED', 'FINALIZING', 'ARCHIVE_PENDING']) {
    const pending = { ...sim, serverStatus: status };
    assert.equal(canOpenMissionResult(pending, 'verdict'), false);
    assert.equal(canOpenMissionResult(pending, 'replay'), false);
  }
  const completed = { ...sim, serverStatus: 'COMPLETED' };
  assert.equal(canOpenMissionResult(completed, 'verdict'), true);
  assert.equal(canOpenMissionResult(completed, 'replay'), true);
  const failed = { ...noVerdict, serverStatus: 'FAILED' };
  assert.equal(canOpenMissionResult(failed, 'verdict'), true);
  assert.equal(canOpenMissionResult(failed, 'replay'), false);
  assert.equal(canOpenMissionResult({ ...sim, mode: 'algorithm_demo' }, 'verdict'), true);
  const aborted = projectLiveDebateToSimulation({
    ...input,
    projection: {
      ...p,
      snapshot: { ...p.snapshot, status: 'COMPLETED' },
      events: [...p.events, {
        ...event,
        type: 'agent.failed',
        agentId: agents[1].agentId,
        payload: { code: 'INVALID_STRUCTURED_OUTPUT' },
      }],
      verdict: { ...p.verdict!, outcome: 'execution_failure', selectedCandidateId: null },
    },
  });
  assert.equal(aborted.comparison.outcome, 'unavailable');
  assert.equal(aborted.verdict.scores.length, 1);
  assert.deepEqual(aborted.agentFailures, [{ agent: agents[1].name, code: 'INVALID_STRUCTURED_OUTPUT' }]);
  assert.equal(canOpenMissionResult(aborted, 'replay'), false);

});

test('pickModelProfile defaults to server primary and supports switching to Ollama or Gemini', () => {
  const caps = {
    schemaVersion: 1,
    models: [
      { provider: 'groq', modelId: 'openai/gpt-oss-120b', configured: true },
      { provider: 'ollama', modelId: 'gemma4:12b-mlx', configured: true },
      { provider: 'gemini', modelId: 'gemini-2.5-flash', configured: false },
    ],
    objectives: ['shortest_path', 'safety'] as const,
    planners: ['astar', 'risk_astar'] as const,
    workers: { debate: true, benchmark: true },
    maxAgents: 8,
    maxRounds: 5,
    maxActiveDebates: 2,
    maxActiveBenchmarks: 1,
    maxGridDimension: 60,
    features: [],
  } as any;

  const autoProfile = pickModelProfile(caps);
  assert.equal(autoProfile.provider, 'groq');
  assert.equal(autoProfile.modelId, 'openai/gpt-oss-120b');
  assert.equal(autoProfile.fallbackProvider, undefined);

  const ollamaProfile = pickModelProfile(caps, { provider: 'ollama', fallbackProvider: 'groq' });
  assert.equal(ollamaProfile.provider, 'ollama');
  assert.equal(ollamaProfile.modelId, 'gemma4:12b-mlx');
  assert.equal(ollamaProfile.fallbackProvider, 'groq');
  assert.equal(ollamaProfile.fallbackModelId, 'openai/gpt-oss-120b');

  const geminiProfile = pickModelProfile(caps, { provider: 'gemini' });
  assert.equal(geminiProfile.provider, 'gemini');
  assert.equal(geminiProfile.modelId, 'gemini-2.5-flash');
});


test('complete debate follows archive cursors and reads structured replay records', async () => {
  const argument: Schema<'Argument'> = {
    messageId: 'arg-5',
    sessionId: event.sessionId,
    roundNumber: 5,
    phase: 'rebuttal',
    speakerId: 'alpha',
    speakerName: 'Alpha',
    argumentType: 'rebuttal',
    summary: 'This route has verified clearance.',
    claims: [{
      targetCandidateId: 'c1', environmentRevision: 1, metricName: 'min_clearance_m',
      statement: 'Clearance is 2 m.', evidenceId: 'e1', claimedValue: 2, unit: 'm', verified: true,
    }],
  };
  const record: Schema<'RecordedArgument'> = { argument, status: 'accepted', createdAt: event.timestamp };
  const verified: WireEvent = { ...event, eventId: 'verified', round: 0, type: 'path.verified', payload: { valid: true } };
  const rebuttal: WireEvent = { ...event, eventId: 'reb', round: 5, type: 'rebuttal.completed', payload: record };
  const verdict: WireEvent = { ...event, eventId: 'verdict', round: 5, type: 'judge.verdict', payload: { outcome: 'selected', rationale: 'Route chosen.' } };
  const seen: (string | undefined)[] = [];
  const history = await loadDebateEvents(async (cursor) => {
    seen.push(cursor);
    return cursor
      ? { items: [{ event: rebuttal, cursor: '2-0' }, { event: verdict, cursor: '3-0' }], hasMore: false, source: 'mongo', traceComplete: true, nextCursor: null }
      : { items: [{ event: verified, cursor: '1-0' }], hasMore: true, source: 'mongo', traceComplete: true, nextCursor: 'next' };
  });
  const entries = eventsToDebateLog(history.events, { alpha: 'Alpha' }, [record]);
  assert.deepEqual(seen, [undefined, 'next']);
  assert.deepEqual(entries.map((entry) => entry.phase), ['verification', 'debate', 'verdict']);
  assert.equal(entries[1].roundNumber, 5);
  assert.equal(entries[1].body, argument.summary);
  assert.deepEqual(entries[1].evidenceMetrics, [{ label: 'min clearance m', value: '2 m', tone: 'positive' }]);
  assert.equal(history.traceComplete, true);
  await assert.rejects(loadDebateEvents(async () => ({
    items: [], hasMore: true, source: 'mongo', nextCursor: 'stuck', traceComplete: null,
  })), /Invalid debate history cursor/);
});
