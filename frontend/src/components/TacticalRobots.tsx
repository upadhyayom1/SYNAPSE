import { RobotSpriteGroup } from './RobotSprite';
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

export function EfficiencyBotGroup(props: RobotSvgProps) { return <RobotSpriteGroup role="efficiency" {...props} />; }
export function SafetyBotGroup(props: RobotSvgProps) { return <RobotSpriteGroup role="safety" {...props} />; }
export function BaselineBotGroup(props: RobotSvgProps) { return <RobotSpriteGroup role="baseline" {...props} />; }
export function ExtraBotGroup({ color, scale = 1 }: { color: string; scale?: number }) {
  return <RobotSpriteGroup role="judge" color={color} scale={scale} />;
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
