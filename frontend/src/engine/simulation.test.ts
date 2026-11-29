import test from 'node:test';
import assert from 'node:assert/strict';
import {
  computeClearanceMap,
  runAStar,
  runWeightedDijkstra,
  verifyPath,
} from './pathfinding';
import { createGridFromPreset, GRID_SIZE_DIMENSIONS, SCENARIO_PRESETS } from './presets';
import { runFullSimulation } from './debateEngine';
import { buildInitialMissionArchive, computeAggregateStats } from '../data/mockArchive';
import { computeHeadingDegrees, interpolateRobotPose } from '../components/TacticalRobots';

test('Tight Bottleneck 16x16: A* chooses shortest breach while Weighted Dijkstra chooses wider clearance corridor', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'tight-bottleneck')!;
  const grid = createGridFromPreset(preset, 'standard');
  assert.equal(grid.rows, 16);
  assert.equal(grid.cols, 16);
  const clearanceMap = computeClearanceMap(grid);

  const astar = runAStar(grid, clearanceMap, 0);
  const dijkstra = runWeightedDijkstra(grid, clearanceMap, 3.2);

  assert.ok(astar.path && astar.path.length > 0, 'A* must find a path');
  assert.ok(dijkstra.path && dijkstra.path.length > 0, 'Weighted Dijkstra must find a path');
  assert.ok(astar.frontierNodes.length > 0, 'A* should report open-set frontier nodes');
  assert.ok(dijkstra.frontierNodes.length > 0, 'Weighted Dijkstra should report open-set frontier nodes');

  const astarVer = verifyPath(grid, astar.path, clearanceMap, 2, astar.nodesExpanded, astar.computeMs);
  const dijkVer = verifyPath(grid, dijkstra.path, clearanceMap, 2, dijkstra.nodesExpanded, dijkstra.computeMs);

  assert.equal(astarVer.verification.valid, true);
  assert.equal(dijkVer.verification.valid, true);
  assert.ok(astarVer.metrics!.distance < dijkVer.metrics!.distance, 'A* should be strictly shorter');
  assert.ok(
    dijkVer.metrics!.meanClearance > astarVer.metrics!.meanClearance,
    'Weighted Dijkstra should achieve higher mean obstacle clearance'
  );
  assert.ok(
    dijkVer.metrics!.tightCellsCount < astarVer.metrics!.tightCellsCount,
    'Weighted Dijkstra should reduce obstacle-adjacent tight cells'
  );
});

test('Deterministic verifier rejects diagonal jumps and obstacle collisions', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'tight-bottleneck')!;
  const grid = createGridFromPreset(preset);
  const clearanceMap = computeClearanceMap(grid);

  const diagonalPath = [
    grid.start,
    { row: grid.start.row + 1, col: grid.start.col + 1 },
    grid.goal,
  ];
  const diagResult = verifyPath(grid, diagonalPath, clearanceMap, 1, 5, 0.2);
  assert.equal(diagResult.verification.valid, false);
  assert.equal(diagResult.verification.adjacentStepsOnly, false);

  const collisionPath = [
    grid.start,
    { row: 3, col: 6 },
    grid.goal,
  ];
  const colResult = verifyPath(grid, collisionPath, clearanceMap, 1, 5, 0.2);
  assert.equal(colResult.verification.valid, false);
  assert.equal(colResult.verification.collisionFree, false);
});

test('Judge verdict adapts cleanly to Efficiency vs. Safety mission priorities', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'tight-bottleneck')!;
  const grid = createGridFromPreset(preset);

  const safetyPrioritySim = runFullSimulation(grid, {
    efficiencyWeight: 20,
    minClearanceTarget: 2,
    maxDebateRounds: 2,
  });

  const speedPrioritySim = runFullSimulation(grid, {
    efficiencyWeight: 90,
    minClearanceTarget: 1,
    maxDebateRounds: 2,
  });

  assert.equal(safetyPrioritySim.verdict.feasible, true);
  assert.equal(safetyPrioritySim.verdict.selectedAgent, 'safety');
  assert.equal(speedPrioritySim.verdict.feasible, true);
  assert.equal(speedPrioritySim.verdict.selectedAgent, 'efficiency');
});

test('No-Solution Trap scenario cleanly reports infeasibility without fabricating a route', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'no-solution-trap')!;
  const grid = createGridFromPreset(preset);

  const sim = runFullSimulation(grid, {
    efficiencyWeight: 50,
    minClearanceTarget: 1,
    maxDebateRounds: 2,
  });

  assert.equal(sim.verdict.feasible, false);
  assert.equal(sim.selectedProposal, null);
  assert.equal(sim.verdict.deterministicCheckPassed, false);
  assert.equal(sim.comparison.outcome, 'infeasible');
  assert.ok(sim.debateLog.length >= 3, 'Should still produce structured failure audit entries');
});

test('Open Terrain scenario demonstrates honest baseline parity', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'open-terrain')!;
  const grid = createGridFromPreset(preset);

  const sim = runFullSimulation(grid, {
    efficiencyWeight: 50,
    minClearanceTarget: 1,
    maxDebateRounds: 2,
  });

  assert.equal(sim.verdict.feasible, true);
  assert.equal(sim.comparison.outcome, 'baseline_parity');
});

test('Initial mission archive generates verified diverse outcomes and coherent aggregate statistics', () => {
  const archive = buildInitialMissionArchive();
  assert.equal(archive.length, 6);

  const stats = computeAggregateStats(archive);
  assert.equal(stats.totalMissions, 6);
  assert.equal(stats.feasibleMissions, 5);
  assert.equal(stats.infeasibleMissions, 1);
  assert.ok(stats.efficiencyWins >= 1, 'Archive should include Efficiency Agent wins');
  assert.ok(stats.safetyWins >= 1, 'Archive should include Safety Agent wins');
  assert.ok(stats.debateImprovedCount >= 1, 'Archive should include debate improvement cases');
  assert.ok(stats.parityCount >= 1, 'Archive should include honest baseline parity cases');
  assert.ok(
    stats.avgMultiAgentLatencyMs > stats.avgBaselineLatencyMs,
    'Multi-agent latency should honestly exceed single-agent baseline latency'
  );
});

test('All 12 themed presets scale cleanly across 12x12, 16x16, and 20x20 grid dimensions', () => {
  assert.equal(SCENARIO_PRESETS.length, 12);
  assert.equal(new Set(SCENARIO_PRESETS.map((p) => p.theme)).size, 12);
  assert.equal(new Set(SCENARIO_PRESETS.map((p) => p.name)).size, 12);

  for (const size of ['compact', 'standard', 'extended'] as const) {
    const dim = GRID_SIZE_DIMENSIONS[size];
    for (const preset of SCENARIO_PRESETS) {
      const scaled = createGridFromPreset(preset, size);
      assert.equal(scaled.rows, dim.rows);
      assert.equal(scaled.cols, dim.cols);
      assert.equal(scaled.obstacles[scaled.start.row][scaled.start.col], false);
      assert.equal(scaled.obstacles[scaled.goal.row][scaled.goal.col], false);
      const sim = runFullSimulation(scaled, {
        efficiencyWeight: preset.recommendedEfficiency,
        minClearanceTarget: preset.recommendedClearance,
        maxDebateRounds: 2,
      });
      if (preset.id === 'no-solution-trap') {
        assert.equal(sim.verdict.feasible, false, `No-Solution Trap must remain sealed at ${size}`);
      } else {
        assert.equal(sim.verdict.feasible, true, `${preset.name} must stay feasible at ${size}`);
      }
    }
  }
});

test('Custom rectangular arenas preserve legal start and goal and route feasibility at limits', () => {
  for (const dimensions of [{ rows: 8, cols: 8 }, { rows: 13, cols: 27 }, { rows: 32, cols: 32 }]) {
    for (const preset of SCENARIO_PRESETS) {
      const grid = createGridFromPreset(preset, dimensions);
      assert.equal(grid.rows, dimensions.rows);
      assert.equal(grid.cols, dimensions.cols);
      assert.equal(grid.obstacles[grid.start.row][grid.start.col], false);
      assert.equal(grid.obstacles[grid.goal.row][grid.goal.col], false);
      const result = runFullSimulation(grid, { efficiencyWeight: 50, minClearanceTarget: 1, maxDebateRounds: 2 });
      assert.equal(result.verdict.feasible, preset.id !== 'no-solution-trap', `${preset.name} at ${dimensions.rows}×${dimensions.cols}`);
    }
  }
  assert.throws(() => createGridFromPreset(SCENARIO_PRESETS[0], { rows: 7, cols: 16 }), RangeError);
  assert.throws(() => createGridFromPreset(SCENARIO_PRESETS[0], { rows: 16, cols: 33 }), RangeError);
});

test('Participant count changes actual verified proposals and recorded demo comparisons', () => {
  const grid = createGridFromPreset(SCENARIO_PRESETS.find((p) => p.id === 'open-terrain')!);
  const priorities = { efficiencyWeight: 50, minClearanceTarget: 1, maxDebateRounds: 2 };
  for (const count of [2, 5, 8]) {
    const result = runFullSimulation(grid, priorities, count);
    assert.equal(result.mode, 'algorithm_demo');
    assert.equal(result.participantCount, count);
    assert.equal(2 + (result.additionalProposals?.length ?? 0), count);
    assert.equal(result.verdict.scores.filter((score) => !score.proposalId.endsWith('-r2')).length, count);
    assert.ok(result.additionalProposals?.every((proposal) => proposal.verification.valid));
    assert.equal(result.debateLog.filter((entry) => entry.id.startsWith('prop-extra-')).length, count - 2);
    assert.equal(result.debateLog.filter((entry) => entry.id.startsWith('extra-challenge-')).length, count - 2);
  }
  assert.throws(() => runFullSimulation(grid, priorities, 1), RangeError);
  assert.throws(() => runFullSimulation(grid, priorities, 9), RangeError);
});

test('Robot heading rotation helper computes cardinal movement directions accurately', () => {
  const samplePath = [
    { row: 5, col: 2 },
    { row: 5, col: 3 }, // East -> 0°
    { row: 6, col: 3 }, // South -> 90°
    { row: 6, col: 2 }, // West -> 180°
    { row: 5, col: 2 }, // North -> -90°
  ];
  assert.equal(computeHeadingDegrees(samplePath, 0), 0);
  assert.equal(computeHeadingDegrees(samplePath, 1), 0);
  assert.equal(computeHeadingDegrees(samplePath, 2), 90);
  assert.equal(computeHeadingDegrees(samplePath, 3), 180);
  assert.equal(computeHeadingDegrees(samplePath, 4), -90);
});

test('Structured debate emits 4 distinct rounds with timestamps and deterministic verification strips', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'tight-bottleneck')!;
  const grid = createGridFromPreset(preset, 'standard');
  const sim = runFullSimulation(grid, {
    efficiencyWeight: 45,
    minClearanceTarget: 2,
    maxDebateRounds: 2,
  });

  const roundNumbers = new Set(sim.debateLog.map((e) => e.roundNumber));
  assert.deepEqual(Array.from(roundNumbers).sort(), [1, 2, 3, 4]);
  assert.ok(sim.debateLog.every((e) => e.timestampLabel.startsWith('T+')));
  assert.ok(
    sim.debateLog.some((e) => e.verificationRecord && e.verificationRecord.valid === true),
    'Debate log should attach verified deterministic strips'
  );
});

test('Open Terrain retains proposal honestly without fabricating artificial revision', () => {
  const preset = SCENARIO_PRESETS.find((p) => p.id === 'open-terrain')!;
  const grid = createGridFromPreset(preset, 'standard');
  const sim = runFullSimulation(grid, {
    efficiencyWeight: 50,
    minClearanceTarget: 1,
    maxDebateRounds: 2,
  });

  assert.equal(sim.revisedProposal, null);
  assert.ok(
    sim.debateLog.some((e) => e.claimType.includes('RETAINED')),
    'Should record honest proposal retention when paths match'
  );
});

test('Smooth robot pose interpolation computes exact mid-step coordinates, corner easing, and goal arrival', () => {
  const path = [
    { row: 2, col: 1 },
    { row: 2, col: 2 },
    { row: 3, col: 2 },
  ];

  const startPose = interpolateRobotPose(path, 0)!;
  assert.equal(startPose.x, 1.5);
  assert.equal(startPose.y, 2.5);
  assert.equal(startPose.angle, 0);
  assert.equal(startPose.arrived, false);

  const midPose = interpolateRobotPose(path, 0.5)!;
  assert.equal(midPose.x, 2.0);
  assert.equal(midPose.y, 2.5);
  assert.equal(midPose.arrived, false);

  const cornerPose = interpolateRobotPose(path, 1.0)!;
  assert.equal(cornerPose.x, 2.5);
  assert.equal(cornerPose.y, 2.5);
  assert.ok(cornerPose.angle > 0 && cornerPose.angle < 90, 'Should ease heading around corner');

  const endPose = interpolateRobotPose(path, 2.0)!;
  assert.equal(endPose.x, 2.5);
  assert.equal(endPose.y, 3.5);
  assert.equal(endPose.angle, 90);
  assert.equal(endPose.arrived, true);
});

