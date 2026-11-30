import Ajv from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import schema from '../contracts/generated/events.json';
import { eventNames } from '../contracts/generated/eventNames';
import { ApiError, apiUrl, request } from './client';
import type { SimulationResult } from '../types/simulation';
import type { RunKind, Schema, Snapshot, WireEvent } from './types';
import type { RoboDebateSSEEventV1 } from '../contracts/generated/events';
const ajv = new Ajv({ strict: false, allErrors: false }); addFormats(ajv);
const validate = ajv.compile<RoboDebateSSEEventV1>(schema);
export const terminal = (status?: string) => ['COMPLETED', 'FAILED', 'CANCELLED'].includes(status ?? '');
export function canOpenMissionResult(simulation: SimulationResult | null, stage: 'verdict' | 'replay'): boolean {
  if (!simulation) return false;
  if (simulation.mode !== 'live_debate') return true;
  return terminal(simulation.serverStatus) &&
    (stage === 'verdict' || Boolean(simulation.verdict.feasible && simulation.selectedProposal?.path?.length));
}
export function compareCursor(a: string, b: string) { if (!/^\d+-\d+$/.test(a) || !/^\d+-\d+$/.test(b)) throw new Error('Invalid stream cursor'); const aa = a.split('-').map(BigInt), bb = b.split('-').map(BigInt); return aa[0] === bb[0] ? (aa[1] > bb[1] ? 1 : aa[1] < bb[1] ? -1 : 0) : aa[0] > bb[0] ? 1 : -1; }
export function parseEvent(raw: string): WireEvent { const e = JSON.parse(raw); if (e.v !== 1) throw new Error(`Unsupported event schema version: ${e.v}`); if (!validate(e)) throw new Error('Invalid event received; reconnect to recover the canonical state.'); return e as WireEvent; }
export type CandidateProjection = { candidateId: string; agentId?: string; revision?: number; parentCandidateId?: string | null; algorithm?: string; path?: Schema<'GridPoint'>[] | null; status?: string; valid?: boolean; metrics?: Schema<'VerifiedMetrics'> | null; evidenceId?: string; violations?: Schema<'ViolationRecord'>[] };
export interface Projection { snapshot: Snapshot; events: WireEvent[]; candidates: Record<string, CandidateProjection>; seen: Set<string>; verdict?: Schema<'JudgeVerdict'>; }
export function fromSnapshot(snapshot: Snapshot): Projection { return { snapshot, events: [], seen: new Set(), candidates: Object.fromEntries((snapshot.candidateSummaries ?? []).filter(c => typeof c.candidateId === 'string').map(c => [c.candidateId, c as CandidateProjection])), verdict: snapshot.verdict as Schema<'JudgeVerdict'> | undefined }; }
export function applyEvent(state: Projection, event: WireEvent, cursor: string, kind: RunKind): Projection {
  if (compareCursor(cursor, state.snapshot.cursor) <= 0 || state.seen.has(event.eventId)) return state;
  if (kind === 'debates' && (event.sessionId !== state.snapshot.sessionId || event.attempt !== state.snapshot.attempt || event.environmentRevision !== state.snapshot.environmentRevision)) throw new Error('Event scope changed. Refresh the authoritative state.');
  const payload = event.payload ?? {}; const seen = new Set(state.seen); seen.add(event.eventId); if (seen.size > 5000) seen.delete(seen.values().next().value!);
  const snapshot = { ...state.snapshot, cursor, round: Math.max(state.snapshot.round ?? 0, event.round ?? 0) };
  if (event.sessionId === snapshot.sessionId && typeof payload.stateVersion === 'number' && payload.stateVersion >= snapshot.stateVersion) { snapshot.stateVersion = payload.stateVersion; if (typeof payload.status === 'string') snapshot.status = payload.status as Snapshot['status']; }
  if (terminal(snapshot.status)) snapshot.archiveStatus = 'COMMITTED';
  if (snapshot.status === 'FINALIZING' || snapshot.status === 'ARCHIVE_PENDING') snapshot.archiveStatus = 'PENDING';
  let candidates = state.candidates;
  if (kind === 'debates' && (event.type === 'path.generated' || event.type === 'path.verified')) { const id = String(payload.candidateId); candidates = { ...candidates, [id]: { ...candidates[id], ...payload, candidateId: id, agentId: event.agentId ?? candidates[id]?.agentId } }; }
  return { snapshot, seen, candidates, events: [...state.events, event].slice(-400), verdict: event.type === 'judge.verdict' && kind === 'debates' ? payload as Schema<'JudgeVerdict'> : state.verdict };
}
export class LiveConnection {
  private source?: EventSource; private controller = new AbortController(); private timer?: ReturnType<typeof setTimeout>; private flushTimer?: ReturnType<typeof setTimeout>; private stopped = false; private retries = 0; private state?: Projection;
  constructor(private kind: RunKind, private sid: string, private emit: (p: Projection) => void, private status: (s: string, e?: unknown) => void) {}
  async start() {
    this.source?.close(); this.status(this.retries ? 'Reconnecting' : 'Loading snapshot');
    try {
      const snapshot = await request<Snapshot>(`/${this.kind}/${this.sid}/state`, { signal: this.controller.signal }); if (this.stopped) return;
      this.state = fromSnapshot(snapshot); this.emit(this.state);
      if (terminal(snapshot.status) || snapshot.source === 'mongo') { this.status('Archived'); return; }
      this.source = new EventSource(apiUrl(`/${this.kind}/${this.sid}/stream?after=${encodeURIComponent(snapshot.cursor)}`), { withCredentials: true });
      this.source.onopen = () => { this.status('Live'); this.retries = 0; };
      for (const name of eventNames) this.source.addEventListener(name, (frame: MessageEvent) => {
        try { if (!this.state || this.stopped) return; const event = parseEvent(frame.data); this.state = applyEvent(this.state, event, frame.lastEventId, this.kind);
          if (terminal(this.state.snapshot.status)) {
            clearTimeout(this.flushTimer);
            this.flushTimer = undefined;
            this.source?.close(); this.emit(this.state); this.status('Archived');
          } else if (!this.flushTimer) {
            this.flushTimer = setTimeout(() => { this.flushTimer = undefined; if (this.state && !this.stopped) this.emit(this.state); }, 40);
          }
        } catch (e) { this.reconnect(e); }
      });
      this.source.addEventListener('stream.reset', () => this.reconnect(new Error('Stream reset; restoring snapshot and history.')));
      this.source.onerror = () => this.reconnect(new Error('Connection interrupted; recovering from the server.'));
    } catch (e) { if (!this.stopped) { if (e instanceof ApiError && [401,403,404].includes(e.status)) { this.stop(); this.status('Unavailable', e); } else this.reconnect(e); } }
  }
  private reconnect(error: unknown) { this.source?.close(); if (this.stopped || this.timer) return; this.status('Disconnected', error); if (++this.retries > 6) { this.status('Retry required', error); return; } this.timer = setTimeout(() => { this.timer = undefined; void this.start(); }, Math.min(15000, 700 * 2 ** this.retries)); }
  stop() { this.stopped = true; this.source?.close(); this.controller.abort(); clearTimeout(this.timer); clearTimeout(this.flushTimer); }
}
