import type { Coord } from '../types/simulation';

/**
 * Computes top-down heading angle in degrees (0 = East, 90 = South, 180 = West, -90 = North)
 * from a path and active step index.
 */
export function computeHeadingDegrees(path: Coord[] | null, stepIndex: number): number {
  if (!path || path.length < 2) return 0;
  const clamped = Math.max(0, Math.min(path.length - 1, stepIndex));
  const from = clamped > 0 ? path[clamped - 1] : path[0];
  const to = clamped > 0 ? path[clamped] : path[1];
  const dr = to.row - from.row;
  const dc = to.col - from.col;
  return (Math.atan2(dr, dc) * 180) / Math.PI;
}

export interface InterpolatedRobotPose {
  x: number;
  y: number;
  angle: number;
  stepIndex: number;
  arrived: boolean;
  currentCoord: Coord;
}

/**
 * Shortest-arc angular interpolation between two headings in degrees.
 */
function lerpAngleDegrees(fromDeg: number, toDeg: number, t: number): number {
  let diff = ((toDeg - fromDeg + 540) % 360) - 180;
  if (diff < -180) diff += 360;
  return fromDeg + diff * t;
}

/**
 * Computes smooth continuous robot position (in grid cell-center coordinates) and
 * smooth directional corner rotation for a floating-point progress value (0 .. path.length - 1).
 */
export function interpolateRobotPose(
  path: Coord[] | null,
  progress: number
): InterpolatedRobotPose | null {
  if (!path || path.length === 0) return null;
  if (path.length === 1) {
    return {
      x: path[0].col + 0.5,
      y: path[0].row + 0.5,
      angle: 0,
      stepIndex: 0,
      arrived: true,
      currentCoord: path[0],
    };
  }

  const maxIdx = path.length - 1;
  const clamped = Math.max(0, Math.min(maxIdx, progress));
  const idx = Math.min(maxIdx - 1, Math.floor(clamped));
  const frac = clamped - idx;
  const from = path[idx];
  const to = path[idx + 1];

  const x = from.col + (to.col - from.col) * frac + 0.5;
  const y = from.row + (to.row - from.row) * frac + 0.5;

  const segAngle = (Math.atan2(to.row - from.row, to.col - from.col) * 180) / Math.PI;
  let angle = segAngle;

  // Smoothly turn into the upcoming corner during the last 25% of the segment
  if (idx + 2 < path.length && frac > 0.75) {
    const next = path[idx + 2];
    const nextAngle = (Math.atan2(next.row - to.row, next.col - to.col) * 180) / Math.PI;
    if (Math.abs(nextAngle - segAngle) > 1) {
      const turnT = (frac - 0.75) / 0.25;
      angle = lerpAngleDegrees(segAngle, nextAngle, turnT * 0.5);
    }
  } else if (idx > 0 && frac < 0.25) {
    const prev = path[idx - 1];
    const prevAngle = (Math.atan2(from.row - prev.row, from.col - prev.col) * 180) / Math.PI;
    if (Math.abs(segAngle - prevAngle) > 1) {
      const turnT = 0.5 + (frac / 0.25) * 0.5;
      angle = lerpAngleDegrees(prevAngle, segAngle, turnT);
    }
  }

  const stepIndex = Math.round(clamped);
  return {
    x,
    y,
    angle,
    stepIndex,
    arrived: clamped >= maxIdx - 0.001,
    currentCoord: path[stepIndex],
  };
}

export function formatHeadingCardinal(angleDeg: number): string {
  const norm = ((Math.round(angleDeg) % 360) + 360) % 360;
  if (norm >= 315 || norm < 45) return 'EAST (090°)';
  if (norm >= 45 && norm < 135) return 'SOUTH (180°)';
  if (norm >= 135 && norm < 225) return 'WEST (270°)';
  return 'NORTH (000°)';
}

interface RobotSvgProps {
  /** Scale multiplier relative to a 1x1 grid cell (default 1) */
  scale?: number;
  emphasized?: boolean;
}

/**
 * Efficiency Bot — Compact directional angular rover with forward-facing optical sensor
 * and muted amber identification markings. Drawn facing +X (East) centered at (0,0).
 */
export function EfficiencyBotGroup({ scale = 1, emphasized = false }: RobotSvgProps) {
  return (
    <g transform={`scale(${scale})`}>
      {/* Dual side track treads */}
      <rect
        x="-0.34"
        y="-0.33"
        width="0.54"
        height="0.11"
        rx="0.02"
        fill="#12171B"
        stroke="#485761"
        strokeWidth="0.03"
      />
      <rect
        x="-0.34"
        y="0.22"
        width="0.54"
        height="0.11"
        rx="0.02"
        fill="#12171B"
        stroke="#485761"
        strokeWidth="0.03"
      />
      {/* Angular tapered wedge chassis */}
      <polygon
        points="-0.30,-0.24 0.14,-0.22 0.36,-0.08 0.36,0.08 0.14,0.22 -0.30,0.24 -0.36,0.12 -0.36,-0.12"
        fill="#1A2228"
        stroke={emphasized ? '#F2BE68' : '#FFC86A'}
        strokeWidth={emphasized ? '0.055' : '0.042'}
        strokeLinejoin="miter"
      />
      {/* Amber hull identification chevrons */}
      <polygon
        points="-0.18,-0.14 0.04,-0.14 0.12,0 0.04,0.14 -0.18,0.14 -0.10,0"
        fill="#FFC86A"
        fillOpacity="0.88"
      />
      {/* Rear heat-sink vent */}
      <line x1="-0.28" y1="-0.11" x2="-0.28" y2="0.11" stroke="#8EA4C2" strokeWidth="0.04" />
      {/* Forward-facing optical rangefinder sensor */}
      <rect x="0.21" y="-0.10" width="0.10" height="0.20" fill="#081121" stroke="#FFC86A" strokeWidth="0.025" />
      <line x1="0.27" y1="-0.07" x2="0.27" y2="0.07" stroke="#F5CE87" strokeWidth="0.04" />
      {/* Directional nose emitter cone */}
      <polygon points="0.37,-0.06 0.49,-0.13 0.49,0.13 0.37,0.06" fill="#FFC86A" fillOpacity="0.22" />
    </g>
  );
}

/**
 * Safety Bot — Armoured hexagonal rover with teal identification markings
 * and circular proximity radar sensor. Drawn facing +X (East) centered at (0,0).
 */
export function SafetyBotGroup({ scale = 1, emphasized = false }: RobotSvgProps) {
  return (
    <g transform={`scale(${scale})`}>
      {/* Subtle circular proximity sensor halo */}
      <circle
        cx="0"
        cy="0"
        r="0.46"
        fill="none"
        stroke="#72E1CF"
        strokeWidth="0.028"
        strokeDasharray="0.11 0.08"
        strokeOpacity={emphasized ? '0.78' : '0.45'}
        className="arena-sensor-sweep"
      />
      {/* Heavy armoured hexagonal hull */}
      <polygon
        points="-0.22,-0.34 0.20,-0.34 0.38,0 0.20,0.34 -0.22,0.34 -0.38,0"
        fill="#182226"
        stroke={emphasized ? '#7AD0C1' : '#72E1CF'}
        strokeWidth={emphasized ? '0.055' : '0.044'}
        strokeLinejoin="miter"
      />
      {/* Corner composite armour plates */}
      <polyline
        points="-0.18,-0.25 0.14,-0.25 0.27,0 0.14,0.25 -0.18,0.25"
        fill="none"
        stroke="#395254"
        strokeWidth="0.035"
      />
      {/* Teal forward bumper stripes */}
      <line x1="0.18" y1="-0.22" x2="0.30" y2="-0.04" stroke="#72E1CF" strokeWidth="0.05" />
      <line x1="0.18" y1="0.22" x2="0.30" y2="0.04" stroke="#72E1CF" strokeWidth="0.05" />
      {/* Circular central proximity sensor turret */}
      <circle cx="-0.02" cy="0" r="0.16" fill="#081121" stroke="#72E1CF" strokeWidth="0.04" />
      <circle cx="-0.02" cy="0" r="0.06" fill="#72E1CF" />
      {/* Forward heading index notch */}
      <line x1="0.14" y1="0" x2="0.32" y2="0" stroke="#8CE0D2" strokeWidth="0.04" />
    </g>
  );
}

/**
 * Baseline Bot — Minimal wireframe schematic representation for the conventional
 * single-agent planner. Drawn facing +X (East) centered at (0,0).
 */
export function BaselineBotGroup({ scale = 1, emphasized = false }: RobotSvgProps) {
  return (
    <g transform={`scale(${scale})`}>
      <rect
        x="-0.28"
        y="-0.24"
        width="0.54"
        height="0.48"
        fill="#081121"
        fillOpacity="0.65"
        stroke="#A9BCD8"
        strokeWidth={emphasized ? '0.05' : '0.035'}
        strokeDasharray="0.12 0.06"
      />
      <polyline
        points="-0.06,-0.14 0.16,0 -0.06,0.14"
        fill="none"
        stroke="#C5CFD8"
        strokeWidth="0.042"
      />
      <circle cx="-0.14" cy="0" r="0.04" fill="#A9BCD8" />
    </g>
  );
}

/** Distinct compact scout silhouette for optional local planner participants. */
export function ExtraBotGroup({ color, scale = 1 }: { color: string; scale?: number }) {
  return (
    <g transform={`scale(${scale})`}>
      <path d="M-.32-.26L.16-.3L.39 0L.16.3L-.32.26Z" fill="#17233C" stroke={color} strokeWidth=".055" />
      <path d="M-.17-.18L.14 0L-.17.18" fill="none" stroke={color} strokeWidth=".065" />
      <circle cx=".15" cy="0" r=".085" fill="#F4F6FB" />
      <path d="M-.25-.34V.34" stroke="#081121" strokeWidth=".08" />
    </g>
  );
}

/**
 * Standalone miniature SVG badge for displaying any robot in the Right Panel or Legend.
 */
export function RobotPreviewIcon({
  role,
  size = 24,
}: {
  role: 'efficiency' | 'safety' | 'baseline';
  size?: number;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="-0.55 -0.55 1.1 1.1"
      aria-hidden="true"
      className="shrink-0"
    >
      {role === 'efficiency' && <EfficiencyBotGroup scale={1} emphasized />}
      {role === 'safety' && <SafetyBotGroup scale={1} emphasized />}
      {role === 'baseline' && <BaselineBotGroup scale={1} emphasized />}
    </svg>
  );
}
