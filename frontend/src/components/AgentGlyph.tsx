import { RobotSprite } from './RobotSprite';
import type { AgentId } from '../types/simulation';

interface AgentGlyphProps {
  role: AgentId | 'verifier';
  size?: number;
  className?: string;
}

/** Shared character identities in configuration, debate and results. */
export function AgentGlyph({ role, size = 16, className = '' }: AgentGlyphProps) {
  return <RobotSprite role={role} size={size} className={className} />;
}

export function BrandMark({ size = 20 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect x="2" y="2" width="20" height="20" stroke="#806B50" strokeWidth="1.5" fill="#080706" />
      <path d="M5 17L10 7L14 13L19 7" stroke="#F7B955" strokeWidth="1.8" strokeLinecap="square" />
      <path d="M5 17L10 17L14 11L19 11" stroke="#9BC5AC" strokeWidth="1.6" strokeDasharray="2.5 2" />
      <rect x="4" y="15.5" width="3" height="3" fill="#F5EBD8" />
      <rect x="17.5" y="5.5" width="3" height="3" fill="#F5EBD8" />
    </svg>
  );
}
