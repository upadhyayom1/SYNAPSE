import type { CSSProperties } from 'react';

/** Ambient decoration is deliberately independent of navigation and debate state. */
export function ClockworkScene() {
  return <div aria-hidden="true" className="clockwork-embers">
    {Array.from({ length: 12 }, (_, i) => <i key={i} style={{ '--x': `${35 + i * 5.3}%`, '--delay': `${-i * .73}s` } as CSSProperties} />)}
    <svg className="clockwork-dial" viewBox="0 0 100 100" fill="none">
      <circle cx="50" cy="50" r="46" stroke="currentColor" strokeWidth="2" />
      <circle cx="50" cy="50" r="40" stroke="currentColor" strokeDasharray="1 5" strokeWidth="4" />
      <path d="M50 50L33 35" stroke="currentColor" strokeWidth="3" />
      <path className="clockwork-hand" d="M50 55V18" stroke="currentColor" strokeWidth="2" />
      <circle cx="50" cy="50" r="4" fill="currentColor" />
    </svg>
  </div>;
}
