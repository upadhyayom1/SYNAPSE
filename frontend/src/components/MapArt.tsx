import type { ScenarioPreset } from '../types/simulation';

export const MAP_PALETTES: Record<ScenarioPreset['theme'], {
  floor: string; alternate: string; grid: string; obstacle: string; edge: string; detail: string; accent: string;
}> = {
  forge: { floor: '#22272a', alternate: '#272c2e', grid: '#3d4445', obstacle: '#55443b', edge: '#aa7550', detail: '#d09a62', accent: '#d69a43' },
  dunes: { floor: '#34302a', alternate: '#3b352c', grid: '#5a4d3c', obstacle: '#675743', edge: '#b69a6c', detail: '#dbc193', accent: '#d69a43' },
  harbor: { floor: '#1e3036', alternate: '#243940', grid: '#365058', obstacle: '#435963', edge: '#79a0a9', detail: '#a4bdc0', accent: '#63b4bf' },
  garden: { floor: '#26332e', alternate: '#2c3a33', grid: '#405348', obstacle: '#426849', edge: '#7daa71', detail: '#b2c88a', accent: '#91bd8e' },
  frost: { floor: '#29383f', alternate: '#30434b', grid: '#50616a', obstacle: '#7294a3', edge: '#b9d8df', detail: '#e0eef0', accent: '#a7d8e4' },
  circuit: { floor: '#192b30', alternate: '#20353a', grid: '#325057', obstacle: '#25464a', edge: '#5daea8', detail: '#91dad1', accent: '#69c6bc' },
  canyon: { floor: '#3b302b', alternate: '#43342c', grid: '#62483a', obstacle: '#795345', edge: '#b78362', detail: '#d6a47b', accent: '#e3aa72' },
  orchard: { floor: '#29372c', alternate: '#304031', grid: '#475841', obstacle: '#4b6849', edge: '#91b579', detail: '#bed49a', accent: '#9acb83' },
  lunar: { floor: '#2c303a', alternate: '#343945', grid: '#505562', obstacle: '#565d6b', edge: '#a6afbf', detail: '#d3d9df', accent: '#bfc7e1' },
  plaza: { floor: '#383630', alternate: '#403e36', grid: '#5c584b', obstacle: '#726a56', edge: '#c1b08a', detail: '#e1ce9f', accent: '#ddba80' },
  wetland: { floor: '#243630', alternate: '#2b4139', grid: '#416058', obstacle: '#426351', edge: '#84b594', detail: '#b3d4aa', accent: '#8fd0b1' },
  quarantine: { floor: '#2a2b2c', alternate: '#323334', grid: '#4a4b4b', obstacle: '#5b4543', edge: '#bb7265', detail: '#e2a28a', accent: '#dc8f78' },
};

export function MapObstacle({ theme, x, y }: { theme: ScenarioPreset['theme']; x: number; y: number }) {
  const p = MAP_PALETTES[theme];
  const circle = ['garden', 'orchard', 'wetland', 'frost', 'lunar'].includes(theme);
  return (
    <g transform={`translate(${x}, ${y})`} pointerEvents="none" aria-hidden="true">
      {circle ? (
        <>
          <circle cx="0.5" cy="0.5" r="0.39" fill={p.obstacle} stroke={p.edge} strokeWidth="0.055" />
          <circle cx="0.5" cy="0.5" r={theme === 'lunar' ? '0.2' : '0.27'} fill="none" stroke={p.detail} strokeWidth="0.035" opacity="0.75" />
          {theme === 'orchard' || theme === 'garden' || theme === 'wetland' ? (
            <circle cx="0.42" cy="0.39" r="0.1" fill={p.detail} opacity="0.5" />
          ) : <circle cx="0.39" cy="0.37" r="0.045" fill={p.detail} />}
        </>
      ) : theme === 'canyon' || theme === 'dunes' ? (
        <>
          <path d="M .14 .75 L .31 .23 L .68 .16 L .86 .58 L .66 .86 Z" fill={p.obstacle} stroke={p.edge} strokeWidth=".05" />
          <path d="M .31 .23 L .48 .52 L .14 .75 M .48 .52 L .86 .58" fill="none" stroke={p.detail} strokeWidth=".03" opacity=".65" />
        </>
      ) : (
        <>
          <rect x=".12" y=".12" width=".76" height=".76" rx={theme === 'plaza' ? '.12' : '.035'} fill={p.obstacle} stroke={p.edge} strokeWidth=".055" />
          <path d="M .24 .35 H .76 M .24 .65 H .76" stroke={p.detail} strokeWidth=".035" opacity=".8" />
          {theme === 'circuit' || theme === 'harbor' ? <circle cx=".5" cy=".5" r=".075" fill={p.accent} /> : null}
        </>
      )}
    </g>
  );
}

export function MapFloorDetail({ theme, x, y }: { theme: ScenarioPreset['theme']; x: number; y: number }) {
  const p = MAP_PALETTES[theme];
  const seed = (x * 13 + y * 7) % 11;
  if (seed > 2) return null;
  return (
    <g transform={`translate(${x}, ${y})`} pointerEvents="none" aria-hidden="true" opacity=".34" stroke={p.detail} fill="none" strokeWidth=".025">
      {['forge', 'circuit', 'quarantine', 'harbor'].includes(theme) ? (
        <path d="M .12 .2 H .3 M .12 .2 V .4 M .7 .8 H .88 M .88 .6 V .8" />
      ) : ['garden', 'orchard', 'wetland'].includes(theme) ? (
        <path d="M .34 .74 Q .39 .48 .62 .28 M .4 .54 Q .25 .37 .24 .27 M .48 .46 Q .66 .46 .72 .55" />
      ) : ['frost', 'lunar'].includes(theme) ? (
        <circle cx=".5" cy=".5" r=".19" strokeDasharray=".06 .08" />
      ) : ['dunes', 'canyon'].includes(theme) ? (
        <path d="M .15 .58 Q .32 .45 .5 .58 T .85 .58 M .25 .72 Q .5 .61 .74 .72" />
      ) : <path d="M .17 .17 H .83 V .83 H .17 Z" />}
    </g>
  );
}

/** A map-specific chassis silhouette behind each existing agent glyph. */
export function MapRobotShell({ theme }: { theme: ScenarioPreset['theme'] }) {
  const p = MAP_PALETTES[theme];
  return (
    <g aria-hidden="true">
      {['garden', 'orchard', 'wetland', 'frost', 'lunar'].includes(theme) ? (
        <circle r=".43" fill={p.obstacle} stroke={p.accent} strokeWidth=".05" />
      ) : theme === 'canyon' || theme === 'dunes' ? (
        <path d="M -.4 -.15 L -.16 -.4 L .23 -.35 L .43 0 L .23 .35 L -.16 .4 L -.4 .15 Z" fill={p.obstacle} stroke={p.accent} strokeWidth=".05" />
      ) : (
        <rect x="-.42" y="-.38" width=".84" height=".76" rx={theme === 'plaza' ? '.18' : '.05'} fill={p.obstacle} stroke={p.accent} strokeWidth=".05" />
      )}
    </g>
  );
}

export function MapThumbnail({ preset }: { preset: ScenarioPreset }) {
  const p = MAP_PALETTES[preset.theme];
  return (
    <svg viewBox="0 0 16 16" className="w-full aspect-square rounded-[3px]" role="img" aria-label={`${preset.name} map preview`}>
      <rect width="16" height="16" fill={p.floor} />
      <path d="M0 4H16M0 8H16M0 12H16M4 0V16M8 0V16M12 0V16" stroke={p.grid} strokeWidth=".12" />
      {preset.obstacles.map(([r,c], i) => <rect key={i} x={c + .12} y={r + .12} width=".76" height=".76" rx={['garden','orchard','wetland','frost','lunar'].includes(preset.theme) ? '.38' : '.08'} fill={p.obstacle} stroke={p.edge} strokeWidth=".07" />)}
      <circle cx={preset.start.col + .5} cy={preset.start.row + .5} r=".4" fill="#53A99A" stroke="#101316" strokeWidth=".15" />
      <circle cx={preset.goal.col + .5} cy={preset.goal.row + .5} r=".4" fill="#D69A43" stroke="#101316" strokeWidth=".15" />
    </svg>
  );
}
