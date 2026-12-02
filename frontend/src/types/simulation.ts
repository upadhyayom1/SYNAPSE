export interface Coord {
  row: number;
  col: number;
}

export type AgentId = 'efficiency' | 'safety' | 'judge' | 'baseline';

export type AppSection =
  | 'overview'
  | 'mission-lab'
  | 'archive'
  | 'benchmarks'
  | 'registry'
  | 'settings';

export type MissionStage =
  | 'setup'
  | 'analysis'
  | 'debate'
  | 'verdict'
  | 'replay';

export type EditorTool = 'obstacle' | 'erase' | 'start' | 'goal' | 'select';

export type RouteFocus = 'all' | 'efficiency' | 'safety' | 'baseline';

export type GridPresetSize = 'compact' | 'standard' | 'extended' | 'custom';

export type LlmProviderPreference = 'auto' | 'ollama' | 'groq' | 'gemini';
export type LlmFallbackPreference = 'none' | 'auto' | 'ollama' | 'groq' | 'gemini';

export interface AppSettings {
  defaultGridSize: Exclude<GridPresetSize, 'custom'>;
  defaultEfficiencyWeight: number;
  defaultMinClearance: number;
  defaultMaxDebateRounds: number;
  playbackSpeed: 0.5 | 1 | 2;
  instantTransitions: boolean;
  reducedMotion: boolean;
  showCoordinateAxes: boolean;
  showCrosshairTicks: boolean;
  defaultShowClearanceField: boolean;
  showObstacleHatch: boolean;
  defaultShowBaseline: boolean;
  autoAdvanceStages: boolean;
  llmProviderPreference: LlmProviderPreference;
  llmModelPreference: string;
  llmFallbackPreference: LlmFallbackPreference;
}

export interface GridConfig {
  rows: number;
  cols: number;
  start: Coord;
  goal: Coord;
  obstacles: boolean[][];
}

export interface MissionPriorities {
  /** 0 to 100; safetyWeight is always 100 - efficiencyWeight */
  efficiencyWeight: number;
  /** Minimum desired obstacle clearance in cells (0, 1, or 2) */
  minClearanceTarget: number;
  /** Maximum debate rounds (1 to 3) */
  maxDebateRounds: number;
}

export interface VerificationChecks {
  valid: boolean;
  startMatches: boolean;
  goalMatches: boolean;
  withinBounds: boolean;
  adjacentStepsOnly: boolean;
  collisionFree: boolean;
  meetsClearanceTarget: boolean;
  failureReasons: string[];
}

export interface PathMetrics {
  distance: number;
  weightedCost: number;
  minClearance: number;
  meanClearance: number;
  tightCellsCount: number;
  nodesExpanded: number;
  computeMs: number;
  turnsCount: number;
}

export interface AgentProposal {
  id: string;
  agent: 'efficiency' | 'safety' | 'baseline';
  label: string;
  algorithm: string;
  isRevision: boolean;
  path: Coord[] | null;
  expandedOrder: Coord[];
  frontierNodes: Coord[];
  metrics: PathMetrics | null;
  verification: VerificationChecks;
  chokepoints: Coord[];
}

export interface VerificationRecordStrip {
  label: string;
  valid: boolean;
  distance: number | null;
  minClearance: number | null;
  weightedCost: number | null;
  expandedNodes: number;
  collisions: number;
}

export interface DebateEntry {
  id: string;
  phase: 'proposals' | 'verification' | 'debate' | 'verdict';
  roundNumber: number;
  roundLabel: string;
  roundCode: string;
  timestampLabel: string;
  speaker: AgentId | 'verifier';
  speakerLabel: string;
  associatedAgent?: 'efficiency' | 'safety';
  claimType: string;
  headline: string;
  body: string;
  citedCoords: Coord[];
  evidenceMetrics: {
    label: string;
    value: string;
    tone?: 'neutral' | 'positive' | 'warning' | 'error';
  }[];
  verificationRecord?: VerificationRecordStrip;
  triggersRevision?: 'efficiency' | 'safety';
}

export interface ScoreBreakdown {
  proposalId: string;
  agent: 'efficiency' | 'safety';
  label: string;
  efficiencyScore: number;
  safetyScore: number;
  clearancePenalty: number;
  compositeScore: number;
  feasible: boolean;
}

export interface JudgeVerdict {
  feasible: boolean;
  selectedProposalId: string | null;
  selectedAgent: 'efficiency' | 'safety' | null;
  selectedLabel: string;
  rationaleHeadline: string;
  rationaleBody: string;
  serverOutcome?: string;
  deterministicCheckPassed: boolean;
  scores: ScoreBreakdown[];
}

export interface BaselineComparison {
  outcome:
    | 'debate_improved'
    | 'baseline_parity'
    | 'baseline_faster_tradeoff'
    | 'infeasible'
    | 'unavailable';
  summaryHeadline: string;
  summaryDetail: string;
  distanceDelta: number | null;
  weightedCostDelta: number | null;
  minClearanceDelta: number | null;
  meanClearanceDelta: number | null;
  tightCellsDelta: number | null;
  compositeScoreDelta: number | null;
  multiAgentComposite: number | null;
  baselineComposite: number | null;
}

export interface SimulationResult {
  runId: string;
  /** Execution origin: local algorithm demo, Python backend navigation preview, or live LangGraph AI debate. */
  mode?: 'algorithm_demo' | 'server_preview' | 'live_debate';
  serverSessionId?: string;
  serverStatus?: string;
  serverError?: string | null;
  stopReason?: string | null;
  agentFailures?: { agent: string; code: string }[];
  participantCount?: number;
  gridSnapshot: GridConfig;
  priorities: MissionPriorities;
  clearanceMap: number[][];
  efficiencyInitial: AgentProposal;
  safetyInitial: AgentProposal;
  additionalProposals?: AgentProposal[];
  revisedProposal: AgentProposal | null;
  baselineProposal: AgentProposal;
  selectedProposal: AgentProposal | null;
  debateLog: DebateEntry[];
  debateHistoryStatus?: 'loading' | 'partial' | 'unavailable';
  verdict: JudgeVerdict;
  comparison: BaselineComparison;
}

export interface ScenarioPreset {
  id: string;
  code: string;
  name: string;
  summary: string;
  /** Visual treatment only; route eligibility still comes from GridConfig. */
  theme: 'forge' | 'dunes' | 'harbor' | 'garden' | 'frost' | 'circuit' | 'canyon' | 'orchard' | 'lunar' | 'plaza' | 'wetland' | 'quarantine';
  challenge: string;
  recommendedEfficiency: number;
  recommendedClearance: number;
  start: Coord;
  goal: Coord;
  obstacles: [number, number][];
}

export interface MissionRecord {
  id: string;
  missionCode: string;
  scenarioName: string;
  sectorCode: string;
  timestamp: string;
  debateRoundsExecuted: number;
  multiAgentLatencyMs: number;
  baselineLatencyMs: number;
  simulation: SimulationResult;
  serverSessionId?: string;
  serverStatus?: string;
  metadataVersion?: number;
  archiveStatus?: string;
  parentSessionId?: string | null;
  outcomeTag?: string | null;
}
