import type { components } from '../contracts/generated/api';
export type Schema<K extends keyof components['schemas']> = components['schemas'][K];
export type RunKind = 'debates' | 'benchmarks';
export type Page<T> = { items: T[]; hasMore: boolean; nextCursor?: string | null };
export type WireEvent = Schema<'DebateEvent'>;
export type Grid = Schema<'GridConfig'>;
export type Agent = Schema<'AgentConfig'>;
export type Snapshot = Schema<'Snapshot'>;
