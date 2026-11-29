import type { AgentId } from '../types/simulation';

export const ROBOT_SPRITES = {
  efficiency: { x: 12, y: 266, width: 352, height: 490 },
  safety: { x: 377, y: 266, width: 382, height: 490 },
  baseline: { x: 773, y: 266, width: 380, height: 490 },
  judge: { x: 1200, y: 266, width: 300, height: 490 },
} as const;

export function RobotSprite({ role = 'efficiency', size = 48, className = '' }: {
  role?: AgentId | 'verifier'; size?: number; className?: string;
}) {
  const crop = ROBOT_SPRITES[role === 'verifier' ? 'judge' : role];
  return <svg width={size} height={size} viewBox={`${crop.x} ${crop.y} ${crop.width} ${crop.height}`} aria-hidden="true" className={`robot-portrait shrink-0 ${className}`}>
    <svg x={crop.x} y={crop.y} width={crop.width} height={crop.height} viewBox={`${crop.x} ${crop.y} ${crop.width} ${crop.height}`} overflow="hidden">
      <image href="/art/brass-robots.png" width="1536" height="1024" />
    </svg>
  </svg>;
}

/** Upright character sprites keep their faces legible as they travel across the arena. */
export function RobotSpriteGroup({ role, scale = 1, emphasized = false, color }: {
  role: AgentId; scale?: number; emphasized?: boolean; color?: string;
}) {
  const crop = ROBOT_SPRITES[role];
  const tint = color ?? (role === 'safety' ? '#9BC5AC' : role === 'baseline' ? '#B7AA94' : '#F7B955');
  return <g transform={`scale(${scale})`}>
    <ellipse cy=".37" rx=".38" ry=".1" fill="#000" opacity=".55" />
    <ellipse cy=".38" rx=".4" ry=".12" fill="none" stroke={tint} strokeWidth={emphasized ? '.045' : '.025'} />
    <svg x="-.45" y="-.55" width=".9" height="1" viewBox={`${crop.x} ${crop.y} ${crop.width} ${crop.height}`}>
      <svg x={crop.x} y={crop.y} width={crop.width} height={crop.height} viewBox={`${crop.x} ${crop.y} ${crop.width} ${crop.height}`} overflow="hidden">
      <image href="/art/brass-robots.png" width="1536" height="1024" />
    </svg>
    </svg>
  </g>;
}
