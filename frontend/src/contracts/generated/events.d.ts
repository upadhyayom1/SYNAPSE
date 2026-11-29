/* Generated from contracts/events.schema.json. Do not edit. */

export type RoboDebateSSEEventV1 =
  | AgentFailed
  | AgentStarted
  | ArchiveFinalizing
  | ArchivePending
  | ArgumentCompleted
  | BenchmarkCancelled
  | BenchmarkCompleted
  | BenchmarkFailed
  | ChallengeCreated
  | DebateCancelled
  | DebateCompleted
  | DebateFailed
  | DebateInitialized
  | DebatePaused
  | DebateResumed
  | DebateStarted
  | ExecutionCancellationDetected
  | ExecutionClaimed
  | ExecutionCommandAccepted
  | ExecutionFailed
  | ExecutionPaused
  | ExecutionRecoveredIncomplete
  | InterventionReceived
  | InterventionResolved
  | JudgeStarted
  | JudgeVerdict
  | PathGenerated
  | PathVerified
  | ProposalReceived
  | ProposalRevised
  | RebuttalCompleted
  | RoundCompleted
  | RoundStarted
  | SessionCreated
  | ToolCalled
  | ToolCompleted;
export type AgentFailed = DebateEvent & {
  type?: "agent.failed";
  [k: string]: unknown;
};
export type Agentid = string | null;
export type Attempt = number;
export type Environmentrevision = number;
export type Eventid = string;
export type Round = number;
export type Sessionid = string;
export type Timestamp = string;
export type Type = string;
export type V = number;
export type AgentStarted = DebateEvent & {
  type?: "agent.started";
  [k: string]: unknown;
};
export type ArchiveFinalizing = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "archive.finalizing";
  [k: string]: unknown;
};
export type ArchivePending = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "archive.pending";
  [k: string]: unknown;
};
export type ArgumentCompleted = DebateEvent & {
  type?: "argument.completed";
  [k: string]: unknown;
};
export type BenchmarkCancelled = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "benchmark.cancelled";
  [k: string]: unknown;
};
export type BenchmarkCompleted = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "benchmark.completed";
  [k: string]: unknown;
};
export type BenchmarkFailed = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "benchmark.failed";
  [k: string]: unknown;
};
export type ChallengeCreated = DebateEvent & {
  type?: "challenge.created";
  [k: string]: unknown;
};
export type DebateCancelled = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "debate.cancelled";
  [k: string]: unknown;
};
export type DebateCompleted = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "debate.completed";
  [k: string]: unknown;
};
export type DebateFailed = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "debate.failed";
  [k: string]: unknown;
};
export type DebateInitialized = DebateEvent & {
  type?: "debate.initialized";
  [k: string]: unknown;
};
export type DebatePaused = DebateEvent & {
  type?: "debate.paused";
  [k: string]: unknown;
};
export type DebateResumed = DebateEvent & {
  type?: "debate.resumed";
  [k: string]: unknown;
};
export type DebateStarted = DebateEvent & {
  type?: "debate.started";
  [k: string]: unknown;
};
export type ExecutionCancellationDetected = DebateEvent & {
  type?: "execution.cancellation_detected";
  [k: string]: unknown;
};
export type ExecutionClaimed = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "execution.claimed";
  [k: string]: unknown;
};
export type ExecutionCommandAccepted = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "execution.command_accepted";
  [k: string]: unknown;
};
export type ExecutionFailed = DebateEvent & {
  type?: "execution.failed";
  [k: string]: unknown;
};
export type ExecutionPaused = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "execution.paused";
  [k: string]: unknown;
};
export type ExecutionRecoveredIncomplete = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "execution.recovered_incomplete";
  [k: string]: unknown;
};
export type InterventionReceived = DebateEvent & {
  type?: "intervention.received";
  [k: string]: unknown;
};
export type InterventionResolved = DebateEvent & {
  type?: "intervention.resolved";
  [k: string]: unknown;
};
export type JudgeStarted = DebateEvent & {
  type?: "judge.started";
  [k: string]: unknown;
};
export type JudgeVerdict = DebateEvent & {
  payload?: JudgeVerdict1;
  type?: "judge.verdict";
  [k: string]: unknown;
};
/**
 * Optimization direction for normalized scoring utilities.
 */
export type MetricDirection = "lower_is_better" | "higher_is_better";
export type Lower = number;
export type Metrickey = string;
export type Unit = string;
export type Upper = number;
export type Constraintsatisfactionsummary = string;
export type Criteriaversion = string;
export type Debateinfluencesummary = string;
export type Debateinfluencedoutcome = boolean;
export type Degradedaijudgment = boolean;
export type Environmentrevision1 = number;
export type Evidenceids = string[];
export type Agentid1 = string;
export type Candidateid = string;
/**
 * @minItems 1
 */
export type Reasons = [ExclusionReason, ...ExclusionReason[]];
export type Code = string;
export type Message = string;
export type Revision = number;
export type Excludedcandidates = ExcludedCandidate[];
export type Fallbackreason = string | null;
export type Fallbackused = boolean;
export type Actualmodelid = string | null;
export type Actualprovider = string | null;
export type Fallbackreason1 = string | null;
export type Fallbackused1 = boolean;
export type Inputtokens = number | null;
export type Latencyms = number;
export type Modelcalls = number;
export type Outputtokens = number | null;
export type Repairattempts = number;
export type Toolcalls = number;
export type Totaltokens = number | null;
export type Keytradeoffs = string[];
export type Manualoverride = {
  [k: string]: unknown;
} | null;
/**
 * Typed outcome of the evaluation and judging stage.
 */
export type JudgeDecisionOutcome =
  | "selected"
  | "selected_with_fallback"
  | "no_feasible_candidate"
  | "search_limit"
  | "proven_infeasible"
  | "invalid_candidates"
  | "execution_failure";
export type Agentid2 = string;
export type Candidateid1 = string;
export type Loweranchor = number;
export type Metrickey1 = string;
export type Normalizedweight = number;
export type Originalweight = number;
export type Rawvalue = number;
export type Unit1 = string;
export type Upperanchor = number;
export type Utility = number;
export type Weightedcontribution = number;
export type Policyversion = string;
export type Rank = number;
export type Revision1 = number;
/**
 * Deterministic tie-break order when candidate scores are tied.
 */
export type TieBreakPolicy = "clearance_then_distance_then_id" | "distance_then_clearance_then_id";
export type Totalscore = number;
export type Verifiedclearancem = number;
export type Verifieddistancem = number;
export type Rankedcandidates = CandidateScoreBreakdown[];
export type Rationale = string;
export type Candidateid2 = string;
export type Reason = string;
export type Rejectedalternatives = AlternativeSummary[];
export type Repairattempted = boolean;
export type Schemaversion = number;
export type Scoretolerance = number;
export type Selectedcandidateid = string | null;
export type Selectionpolicyused = string;
export type Validationerrors = string[];
export type PathGenerated = DebateEvent & {
  payload?: {
    candidateId: string;
    revision: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "path.generated";
  [k: string]: unknown;
};
export type PathVerified = DebateEvent & {
  payload?: {
    candidateId: string;
    evidenceId: string;
    valid: boolean;
    [k: string]: unknown;
  };
  type?: "path.verified";
  [k: string]: unknown;
};
export type ProposalReceived = DebateEvent & {
  payload?: {
    candidateId: string;
    objective: string;
    proposalId: string;
    strategySummary: string;
    [k: string]: unknown;
  };
  type?: "proposal.received";
  [k: string]: unknown;
};
export type ProposalRevised = DebateEvent & {
  type?: "proposal.revised";
  [k: string]: unknown;
};
export type RebuttalCompleted = DebateEvent & {
  type?: "rebuttal.completed";
  [k: string]: unknown;
};
export type RoundCompleted = DebateEvent & {
  type?: "round.completed";
  [k: string]: unknown;
};
export type RoundStarted = DebateEvent & {
  type?: "round.started";
  [k: string]: unknown;
};
export type SessionCreated = DebateEvent & {
  payload?: {
    stateVersion: number;
    status: string;
    [k: string]: unknown;
  };
  type?: "session.created";
  [k: string]: unknown;
};
export type ToolCalled = DebateEvent & {
  payload?: {
    phase: string;
    toolCallId: string;
    toolName: string;
    [k: string]: unknown;
  };
  type?: "tool.called";
  [k: string]: unknown;
};
export type ToolCompleted = DebateEvent & {
  payload?: ToolCallRecord;
  type?: "tool.completed";
  [k: string]: unknown;
};
export type Candidateid3 = string | null;
export type Durationms = number;
export type Errorcode = string | null;
export type Evidenceid = string | null;
export type Outputsummary = string;
/**
 * Five execution phases supported by the reusable agent runtime.
 */
export type DebatePhase = "proposal" | "argument" | "challenge" | "rebuttal" | "refinement";
export type Status = "ok" | "rejected" | "error" | "duplicate_skipped";
export type Toolcallid = string;
export type Toolname = string;

/**
 * Canonical transport-independent execution event envelope.
 */
export interface DebateEvent {
  agentId: Agentid;
  attempt: Attempt;
  environmentRevision: Environmentrevision;
  eventId: Eventid;
  payload: Payload;
  round: Round;
  sessionId: Sessionid;
  timestamp: Timestamp;
  type: Type;
  v: V;
}
export interface Payload {
  [k: string]: unknown;
}
/**
 * Validated final decision record produced by the judging subsystem.
 */
export interface JudgeVerdict1 {
  anchors: Anchors;
  constraintSatisfactionSummary?: Constraintsatisfactionsummary;
  criteriaVersion: Criteriaversion;
  debateInfluenceSummary?: Debateinfluencesummary;
  debateInfluencedOutcome?: Debateinfluencedoutcome;
  degradedAiJudgment?: Degradedaijudgment;
  environmentRevision: Environmentrevision1;
  evidenceIds?: Evidenceids;
  excludedCandidates?: Excludedcandidates;
  fallbackReason?: Fallbackreason;
  fallbackUsed?: Fallbackused;
  judgeUsage?: UsageMetrics;
  keyTradeOffs?: Keytradeoffs;
  manualOverride?: Manualoverride;
  normalizedWeights: Normalizedweights;
  outcome: JudgeDecisionOutcome;
  rankedCandidates?: Rankedcandidates;
  rationale: Rationale;
  rejectedAlternatives?: Rejectedalternatives;
  repairAttempted?: Repairattempted;
  schemaVersion?: Schemaversion;
  scoreTolerance: Scoretolerance;
  selectedCandidateId?: Selectedcandidateid;
  selectionPolicyUsed?: Selectionpolicyused;
  tieBreakPolicy: TieBreakPolicy;
  validationErrors?: Validationerrors;
  weights: Weights;
}
export interface Anchors {
  [k: string]: MetricAnchor;
}
/**
 * Fixed scenario-level normalization bounds [lower, upper].
 */
export interface MetricAnchor {
  direction: MetricDirection;
  lower: Lower;
  metricKey: Metrickey;
  unit?: Unit;
  upper: Upper;
}
/**
 * Candidate excluded prior to scoring alongside all failure reasons.
 */
export interface ExcludedCandidate {
  agentId: Agentid1;
  candidateId: Candidateid;
  reasons: Reasons;
  revision: Revision;
}
/**
 * Typed reason a candidate failed deterministic eligibility checks.
 */
export interface ExclusionReason {
  code: Code;
  details?: Details;
  message: Message;
}
export interface Details {
  [k: string]: unknown;
}
/**
 * Observed model and tool usage recorded for a single agent invocation.
 */
export interface UsageMetrics {
  actualModelId?: Actualmodelid;
  actualProvider?: Actualprovider;
  fallbackReason?: Fallbackreason1;
  fallbackUsed?: Fallbackused1;
  inputTokens?: Inputtokens;
  latencyMs?: Latencyms;
  modelCalls?: Modelcalls;
  outputTokens?: Outputtokens;
  repairAttempts?: Repairattempts;
  toolCalls?: Toolcalls;
  totalTokens?: Totaltokens;
}
export interface Normalizedweights {
  [k: string]: number;
}
/**
 * Complete deterministic scoring record for one eligible candidate.
 */
export interface CandidateScoreBreakdown {
  agentId: Agentid2;
  candidateId: Candidateid1;
  metrics: Metrics;
  policyVersion: Policyversion;
  rank: Rank;
  revision: Revision1;
  tieBreakPolicy: TieBreakPolicy;
  totalScore: Totalscore;
  verifiedClearanceM: Verifiedclearancem;
  verifiedDistanceM: Verifieddistancem;
}
export interface Metrics {
  [k: string]: MetricScoreDetail;
}
/**
 * Transparent per-metric normalization and weighted score contribution.
 */
export interface MetricScoreDetail {
  direction: MetricDirection;
  lowerAnchor: Loweranchor;
  metricKey: Metrickey1;
  normalizedWeight: Normalizedweight;
  originalWeight: Originalweight;
  rawValue: Rawvalue;
  unit: Unit1;
  upperAnchor: Upperanchor;
  utility: Utility;
  weightedContribution: Weightedcontribution;
}
/**
 * Judge explanation for why a competing candidate was not chosen.
 */
export interface AlternativeSummary {
  candidateId: Candidateid2;
  reason: Reason;
}
export interface Weights {
  [k: string]: number;
}
/**
 * Auditable record of a single tool invocation inside an agent runtime turn.
 */
export interface ToolCallRecord {
  candidateId?: Candidateid3;
  durationMs?: Durationms;
  errorCode?: Errorcode;
  evidenceId?: Evidenceid;
  outputSummary?: Outputsummary;
  phase: DebatePhase;
  sanitizedArgs?: Sanitizedargs;
  status: Status;
  toolCallId: Toolcallid;
  toolName: Toolname;
}
export interface Sanitizedargs {
  [k: string]: unknown;
}
