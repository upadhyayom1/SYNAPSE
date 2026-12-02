import { Bot, Gavel, ScanLine, ShieldCheck } from 'lucide-react';
import type { AgentId } from '../types/simulation';

const roleIcons = {
  efficiency: Bot,
  safety: ShieldCheck,
  baseline: ScanLine,
  judge: Gavel,
  verifier: ShieldCheck,
} as const;

const roleColors = {
  efficiency: '#F7B955',
  safety: '#9BC5AC',
  baseline: '#B7AA94',
  judge: '#E9D2A9',
  verifier: '#7AD7A6',
} as const;

export function RobotSprite({ role = 'efficiency', size = 48, className = '' }: {
  role?: AgentId | 'verifier'; size?: number; className?: string;
}) {
  const Icon = roleIcons[role];
  return (
    <Icon size={size} color={roleColors[role]} strokeWidth={1.7} aria-hidden="true"
      className={`robot-portrait shrink-0 ${className}`} />
  );
}

export function RobotSpriteGroup({ role, scale = 1, emphasized = false, color }: {
  role: AgentId; scale?: number; emphasized?: boolean; color?: string;
}) {
  const Icon = roleIcons[role];
  const tint = color ?? roleColors[role];
  return (
    <g transform={`scale(${scale})`}>
      <ellipse cy=".37" rx=".38" ry=".1" fill="#000" opacity=".55" />
      <ellipse cy=".38" rx=".4" ry=".12" fill="none" stroke={tint}
        strokeWidth={emphasized ? '.045' : '.025'} />
      <circle cy="-.08" r=".36" fill="#101715" stroke={tint} strokeWidth=".035" />
      <Icon x="-.24" y="-.32" width=".48" height=".48" color={tint}
        strokeWidth={2} aria-hidden="true" />
    </g>
  );
}
