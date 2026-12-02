import { MutationKeys, download, request } from './client';
import type { Agent, Grid, Page, Schema, Snapshot, WireEvent } from './types';
import {
  buildAgentConfigs,
  buildServerPreviewSimulation,
  hydrateArchivedDebateToRecord,
  eventsToDebateLog,
  roleForAgentId,
  visualGridToWireGrid,
  type AuthResponse,
  type BenchmarkDetail,
  type BenchmarkRunRecord,
  type Capabilities,
  type DebateDetail,
  type DebateResults,
  type MapView,
  type PathResultAdapter,
  type PresetView,
  type RunSummary,
  type Scenario,
  type SessionSummary,
  type UsageSummary,
} from './mappers';
import type { GridConfig, MissionPriorities, MissionRecord, SimulationResult } from '../types/simulation';

export const mutationKeys = new MutationKeys();

export const backendApi = {
  // Auth & Account
  me: (signal?: AbortSignal) => request<AuthResponse>('/auth/me', { signal }),
  login: (body: { email: string; password: string }) =>
    request<AuthResponse>('/auth/login', { method: 'POST', body }),
  register: (body: { email: string; password: string; displayName: string }) =>
    request<AuthResponse>('/auth/register', { method: 'POST', body }),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  logoutAll: () => request<void>('/auth/logout-all', { method: 'POST' }),
  listAuthSessions: () => request<SessionSummary[]>('/auth/sessions'),
  revokeAuthSession: (authSessionId: string) =>
    request<void>(`/auth/sessions/${encodeURIComponent(authSessionId)}`, { method: 'DELETE' }),
  getUsage: () => request<UsageSummary>('/users/me/usage'),
  updateProfile: (body: Schema<'ProfileUpdate'>) =>
    request<Schema<'UserProfile'>>('/users/me', { method: 'PATCH', body }),
  changePassword: (body: Schema<'PasswordChange'>) =>
    request<AuthResponse>('/users/me/password', { method: 'POST', body }),

  // Discovery
  capabilities: (signal?: AbortSignal) => request<Capabilities>('/capabilities', { signal }),
  scenarios: (signal?: AbortSignal) => request<Scenario[]>('/scenarios', { signal }),

  // Maps CRUD
  listMaps: (limit = 20, cursor?: string) =>
    request<Page<MapView>>(
      `/maps?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  createMap: async (name: string, grid: Grid) => {
    const body = { name, grid };
    const key = mutationKeys.key('/maps', body);
    const created = await request<MapView>('/maps', { method: 'POST', body, key });
    mutationKeys.done('/maps', body);
    return created;
  },
  updateMap: (id: string, name: string, grid: Grid, expectedRevision: number) =>
    request<MapView>(`/maps/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: { name, grid, expectedRevision },
    }),
  deleteMap: (id: string) =>
    request<void>(`/maps/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Agent Presets CRUD
  listPresets: (limit = 20, cursor?: string) =>
    request<Page<PresetView>>(
      `/agent-presets?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  createPreset: async (name: string, agent: Agent) => {
    const body = { name, agent };
    const key = mutationKeys.key('/agent-presets', body);
    const created = await request<PresetView>('/agent-presets', { method: 'POST', body, key });
    mutationKeys.done('/agent-presets', body);
    return created;
  },
  updatePreset: (id: string, name: string, agent: Agent, expectedRevision: number) =>
    request<PresetView>(`/agent-presets/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: { name, agent, expectedRevision },
    }),
  deletePreset: (id: string) =>
    request<void>(`/agent-presets/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Deterministic Python Navigation
  validateNavigation: (environment: Schema<'EnvironmentInput'>) =>
    request<Schema<'NavigationValidation'>>('/navigation/validate', {
      method: 'POST',
      body: environment,
    }),
  previewNavigation: (body: {
    environment: Schema<'EnvironmentInput'>;
    planner: Agent['defaultPlanner'];
    objective: Agent['objective'];
  }) =>
    request<PathResultAdapter>('/navigation/preview', {
      method: 'POST',
      body,
    }),

  // Debates lifecycle & history
  listDebates: (limit = 12, cursor?: string) =>
    request<Page<RunSummary>>(
      `/debates?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  createDebate: async (body: Schema<'DebateInput'>) => {
    const path = '/debates';
    const key = mutationKeys.key(path, body);
    const created = await request<Schema<'RunCreation'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return created;
  },
  getDebate: (sid: string) => request<DebateDetail>(`/debates/${encodeURIComponent(sid)}`),
  getDebateState: (sid: string) =>
    request<Snapshot>(`/debates/${encodeURIComponent(sid)}/state`),
  getDebateResults: (sid: string) =>
    request<DebateResults>(`/debates/${encodeURIComponent(sid)}/results`),
  getDebateEvents: (sid: string, limit = 100, cursor?: string) =>
    request<Schema<'ReplayPage'>>(
      `/debates/${encodeURIComponent(sid)}/events?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  renameDebate: (sid: string, title: string, expectedMetadataVersion: number) =>
    request<RunSummary>(`/debates/${encodeURIComponent(sid)}`, {
      method: 'PATCH',
      body: { title, expectedMetadataVersion },
    }),
  deleteDebate: (sid: string) =>
    request<void>(`/debates/${encodeURIComponent(sid)}`, { method: 'DELETE' }),
  commandDebate: async (
    sid: string,
    action: 'start' | 'pause' | 'resume' | 'cancel',
    expectedVersion: number
  ) => {
    const path = `/debates/${encodeURIComponent(sid)}/${action}`;
    const body = { expectedVersion };
    const key = mutationKeys.key(path, body);
    const receipt = await request<Schema<'CommandReceipt'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return receipt;
  },
  submitChallenge: async (
    sid: string,
    expectedVersion: number,
    reason: string,
    targetAgentId?: string
  ) => {
    const path = `/debates/${encodeURIComponent(sid)}/challenge`;
    const body = {
      expectedVersion,
      reason,
      ...(targetAgentId ? { targetAgentId } : {}),
    };
    const key = mutationKeys.key(path, body);
    const receipt = await request<Schema<'CommandReceipt'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return receipt;
  },
  requestExtraRound: async (sid: string, expectedVersion: number, reason: string) => {
    const path = `/debates/${encodeURIComponent(sid)}/round-request`;
    const body = { expectedVersion, reason };
    const key = mutationKeys.key(path, body);
    const receipt = await request<Schema<'CommandReceipt'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return receipt;
  },
  overrideVerdict: async (sid: string, candidateId: string, reason: string) => {
    const path = `/debates/${encodeURIComponent(sid)}/override`;
    const body = { candidateId, reason };
    const key = mutationKeys.key(path, body);
    const choice = await request<Schema<'HumanChoice'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return choice;
  },
  rerunDebate: async (sid: string, title?: string) => {
    const path = `/debates/${encodeURIComponent(sid)}/rerun`;
    const body = title ? { title } : {};
    const key = mutationKeys.key(path, body);
    const created = await request<Schema<'RunCreation'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return created;
  },
  replanDebate: async (sid: string, environment: Schema<'EnvironmentInput'>, title?: string) => {
    const path = `/debates/${encodeURIComponent(sid)}/replan`;
    const body = { environment, ...(title ? { title } : {}) };
    const key = mutationKeys.key(path, body);
    const created = await request<Schema<'RunCreation'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return created;
  },
  exportDebate: (sid: string, format: 'json' | 'csv') =>
    download(
      `/debates/${encodeURIComponent(sid)}/export?format=${format}`,
      `debate-${sid}.${format}`
    ),

  // Benchmarks
  listBenchmarks: (limit = 12, cursor?: string) =>
    request<Page<RunSummary>>(
      `/benchmarks?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  createBenchmark: async (body: Schema<'BenchmarkInput'>) => {
    const path = '/benchmarks';
    const key = mutationKeys.key(path, body);
    const receipt = await request<Schema<'CommandReceipt'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return receipt;
  },
  getBenchmark: (sid: string) =>
    request<BenchmarkDetail>(`/benchmarks/${encodeURIComponent(sid)}`),
  getBenchmarkTrials: (sid: string, limit = 50, cursor?: string) =>
    request<Page<BenchmarkRunRecord>>(
      `/benchmarks/${encodeURIComponent(sid)}/trials?limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    ),
  cancelBenchmark: async (sid: string, expectedVersion: number) => {
    const path = `/benchmarks/${encodeURIComponent(sid)}/cancel`;
    const body = { expectedVersion };
    const key = mutationKeys.key(path, body);
    const receipt = await request<Schema<'CommandReceipt'>>(path, { method: 'POST', body, key });
    mutationKeys.done(path, body);
    return receipt;
  },
  exportBenchmark: (sid: string, format: 'json' | 'csv') =>
    download(
      `/benchmarks/${encodeURIComponent(sid)}/export?format=${format}`,
      `benchmark-${sid}.${format}`
    ),
};

export async function runServerNavigationPreview(params: {
  grid: GridConfig;
  priorities: MissionPriorities;
  participantCount: number;
  capabilities?: Capabilities | null;
  terrainCells?: Grid['cells'];
  customPresets?: PresetView[];
}): Promise<SimulationResult> {
  const { grid, priorities, participantCount, capabilities, terrainCells, customPresets } = params;
  const environment: Schema<'EnvironmentInput'> = {
    grid: visualGridToWireGrid(grid, terrainCells),
    mission: {
      schemaVersion: 1,
      environmentRevision: 1,
      missionProfile: 'standard',
      allowedMovement: 'four',
      robotRadiusM: 0,
      robotSpeedMps: 1.0,
      turnDelayS: 0,
      minClearanceM: 0.0,
      requireCheckpoints: false,
      maxSearchExpansions: 50000,
      notes: '',
    },
  };

  await backendApi.validateNavigation(environment);

  const agents = buildAgentConfigs(participantCount, capabilities, customPresets);
  const previewJobs = [
    ...agents.map((a) => ({
      agentId: a.agentId,
      name: a.name,
      role: roleForAgentId(a.agentId, a.objective) as 'efficiency' | 'safety',
      planner: a.defaultPlanner ?? 'astar',
      objective: a.objective,
    })),
    {
      agentId: '__baseline__',
      name: 'Baseline Bot (Single-Agent A*)',
      role: 'baseline' as const,
      planner: 'astar' as const,
      objective: 'shortest_path' as const,
    },
  ];

  const adapters = await Promise.all(
    previewJobs.map(async (job) => {
      const adapter = await backendApi.previewNavigation({
        environment,
        planner: job.planner,
        objective: job.objective,
      });
      return {
        agentId: job.agentId,
        name: job.name,
        role: job.role,
        algorithm: job.planner,
        adapter,
      };
    })
  );

  return buildServerPreviewSimulation({
    grid,
    priorities,
    participantCount,
    previews: adapters,
  });
}

export async function loadDebateEvents(
  fetchPage: (cursor?: string) => Promise<Schema<'ReplayPage'>>
): Promise<{ events: WireEvent[]; traceComplete: boolean }> {
  const events: WireEvent[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  while (true) {
    const page = await fetchPage(cursor);
    events.push(...page.items.map((item) => item.event));
    if (!page.hasMore) return { events, traceComplete: page.traceComplete === true };
    if (!page.nextCursor || seen.has(page.nextCursor)) throw new Error('Invalid debate history cursor.');
    seen.add(page.nextCursor);
    cursor = page.nextCursor;
  }
}

export async function loadCompleteDebate(sessionId: string) {
  const [detail, results, history] = await Promise.all([
    backendApi.getDebate(sessionId),
    backendApi.getDebateResults(sessionId),
    loadDebateEvents((cursor) => backendApi.getDebateEvents(sessionId, 100, cursor)),
  ]);
  const names = Object.fromEntries(detail.config.agents.map((agent) => [agent.agentId, agent.name]));
  return {
    entries: eventsToDebateLog(history.events, names, results.result?.messages),
    traceComplete: history.traceComplete,
  };
}

export async function hydrateDebateRecord(
  summary: RunSummary,
  indexNumber: number
): Promise<MissionRecord> {
  const detail = await backendApi.getDebate(summary.sessionId);
  let results: DebateResults | null = null;
  if (summary.archiveStatus === 'COMMITTED') {
    results = await backendApi.getDebateResults(summary.sessionId);
  }
  const page = await backendApi.getDebateEvents(summary.sessionId, 100).catch(() => null);
  return hydrateArchivedDebateToRecord({
    summary,
    detail,
    results,
    events: (page?.items ?? []).map((item) => item.event),
    indexNumber,
  });
}
