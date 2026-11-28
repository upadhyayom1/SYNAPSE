import type { AgentId } from '../types/simulation';

interface AgentGlyphProps {
  role: AgentId | 'verifier';
  size?: number;
  className?: string;
}

/**
 * Geometric military-tactical insignias ensuring agent identity
 * is legible by shape alone without relying solely on color.
 */
export function AgentGlyph({ role, size = 16, className = '' }: AgentGlyphProps) {
  switch (role) {
    case 'efficiency':
      // Precision diamond chevron (A* speed vector)
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 20 20"
          fill="none"
          aria-hidden="true"
          className={className}
        >
          <polygon
            points="10,2 18,10 10,18 2,10"
            stroke="#D69A43"
            strokeWidth="1.5"
            fill="#D69A43"
            fillOpacity="0.16"
          />
          <polyline
            points="8,7 12,10 8,13"
            stroke="#D69A43"
            strokeWidth="1.6"
            strokeLinecap="square"
            strokeLinejoin="miter"
          />
        </svg>
      );

    case 'safety':
      // Armored hexagon shield (Weighted Dijkstra clearance buffer)
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 20 20"
          fill="none"
          aria-hidden="true"
          className={className}
        >
          <polygon
            points="10,2 17,6 17,14 10,18 3,14 3,6"
            stroke="#53A99A"
            strokeWidth="1.5"
            fill="#53A99A"
            fillOpacity="0.16"
          />
          <rect
            x="7.5"
            y="7.5"
            width="5"
            height="5"
            stroke="#53A99A"
            strokeWidth="1.3"
          />
        </svg>
      );

    case 'judge':
      // Calibrated crosshair reticle (Arbitration & Verdict)
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 20 20"
          fill="none"
          aria-hidden="true"
          className={className}
        >
          <rect
            x="3"
            y="3"
            width="14"
            height="14"
            stroke="#D9DDE0"
            strokeWidth="1.5"
            fill="#D9DDE0"
            fillOpacity="0.1"
          />
          <line x1="10" y1="1" x2="10" y2="5" stroke="#D9DDE0" strokeWidth="1.4" />
          <line x1="10" y1="15" x2="10" y2="19" stroke="#D9DDE0" strokeWidth="1.4" />
          <line x1="1" y1="10" x2="5" y2="10" stroke="#D9DDE0" strokeWidth="1.4" />
          <line x1="15" y1="10" x2="19" y2="10" stroke="#D9DDE0" strokeWidth="1.4" />
          <rect x="8.5" y="8.5" width="3" height="3" fill="#D9DDE0" />
        </svg>
      );

    case 'baseline':
      // Dashed hollow square reference frame (Single-Agent Baseline)
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 20 20"
          fill="none"
          aria-hidden="true"
          className={className}
        >
          <rect
            x="3.5"
            y="3.5"
            width="13"
            height="13"
            stroke="#8B98A5"
            strokeWidth="1.4"
            strokeDasharray="3 2"
          />
          <line x1="6.5" y1="10" x2="13.5" y2="10" stroke="#8B98A5" strokeWidth="1.4" />
        </svg>
      );

    case 'verifier':
      // Deterministic audit gate bracket
      return (
        <svg
          width={size}
          height={size}
          viewBox="0 0 20 20"
          fill="none"
          aria-hidden="true"
          className={className}
        >
          <path
            d="M6 3H3V17H6M14 3H17V17H14"
            stroke="#65A982"
            strokeWidth="1.5"
            strokeLinecap="square"
          />
          <polyline
            points="6.5,10.5 9,13 13.5,7.5"
            stroke="#65A982"
            strokeWidth="1.6"
            strokeLinecap="square"
            strokeLinejoin="miter"
          />
        </svg>
      );
  }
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
      <rect x="2" y="2" width="20" height="20" stroke="#39444B" strokeWidth="1.5" fill="#0B0E10" />
      <path d="M5 17L10 7L14 13L19 7" stroke="#D69A43" strokeWidth="1.8" strokeLinecap="square" />
      <path d="M5 17L10 17L14 11L19 11" stroke="#53A99A" strokeWidth="1.6" strokeDasharray="2.5 2" />
      <rect x="4" y="15.5" width="3" height="3" fill="#E5E8E8" />
      <rect x="17.5" y="5.5" width="3" height="3" fill="#E5E8E8" />
    </svg>
  );
}
