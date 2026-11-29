import type { ReactNode } from 'react';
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

/** Broad painted scenery underneath the editable grid; it never changes traversability. */
export function MapBackdrop({ theme, rows, cols }: { theme: ScenarioPreset['theme']; rows: number; cols: number }) {
  const p = MAP_PALETTES[theme];
  const organic = ['garden', 'orchard', 'wetland', 'dunes', 'canyon'].includes(theme);
  return (
    <g transform={`scale(${cols / 16} ${rows / 16})`} pointerEvents="none" aria-hidden="true">
      <rect width="16" height="16" fill={p.floor} />
      {organic ? (
        <>
          <path d="M0 2 Q3 .5 5 1.6 T10 1.1 T16 2.2 V5 Q12 4.1 9 5.3 T2 4.2 L0 4.8Z" fill={p.accent} opacity=".27" />
          <path d="M0 11 Q4 9.6 7 11.2 T16 10.5 V14 Q12 13 9 14 T0 13Z" fill={p.detail} opacity=".2" />
          <path d="M1 6Q5 4.6 8 6.4T15 6.1M1 9Q5 7.6 8 9.4T15 9.1" fill="none" stroke={p.detail} strokeWidth=".22" opacity=".17" />
        </>
      ) : (
        <>
          <path d="M0 2H16M0 6H16M0 10H16M0 14H16" stroke={p.detail} strokeWidth=".42" opacity=".14" />
          <path d="M3 0V16M8 0V16M13 0V16" stroke={p.accent} strokeWidth=".25" opacity=".13" />
          <path d="M0 0H4V2H0ZM12 14H16V16H12Z" fill={p.accent} opacity=".19" />
        </>
      )}
      {theme === 'harbor' && <path d="M0 0H2V16H0ZM14 0H16V16H14Z" fill="#43869d" opacity=".36" />}
      {theme === 'lunar' && <><circle cx="3" cy="12" r="2" fill="#a9b2c5" opacity=".14"/><circle cx="12" cy="3" r="2.5" fill="#d0d3df" opacity=".11"/></>}
      {theme === 'plaza' && <circle cx="8" cy="8" r="4" fill="none" stroke={p.detail} strokeWidth=".55" opacity=".18" />}
      {theme === 'circuit' && <path d="M0 8H4L5 7H10L12 5H16M2 14L5 11H13L16 8" fill="none" stroke={p.accent} strokeWidth=".22" opacity=".28" />}
    </g>
  );
}

export function MapObstacle({ theme, x, y }: { theme: ScenarioPreset['theme']; x: number; y: number }) {
  const p = MAP_PALETTES[theme];
  const dark = '#14202b';
  let art: ReactNode;
  switch (theme) {
    case 'forge':
      art = <><rect x=".12" y=".17" width=".76" height=".68" rx=".08" fill="#704b37" stroke={dark} strokeWidth=".08"/><path d="M.19.3H.81M.19.72H.81" stroke="#d89852" strokeWidth=".07"/><circle cx=".5" cy=".51" r=".19" fill="#252b30" stroke="#e2ac6d" strokeWidth=".07"/><circle cx=".5" cy=".51" r=".07" fill="#ffcb72"/></>;
      break;
    case 'dunes':
      art = <><path d="M.11.72L.24.34.54.17.83.32.9.7.59.87.25.84Z" fill="#a27e54" stroke={dark} strokeWidth=".075"/><path d="M.24.34L.51.47.83.32M.51.47L.59.87" fill="none" stroke="#e1bd81" strokeWidth=".055"/><path d="M.2.72L.43.68" stroke="#66513d" strokeWidth=".06"/></>;
      break;
    case 'harbor':
      art = <><rect x=".13" y=".14" width=".74" height=".74" rx=".04" fill="#9b6d49" stroke={dark} strokeWidth=".075"/><path d="M.18.22L.5.38.82.22M.18.79L.5.63.82.79M.5.38V.63" fill="none" stroke="#e4b582" strokeWidth=".07"/><path d="M.3.18V.82M.7.18V.82" stroke="#634733" strokeWidth=".04"/></>;
      break;
    case 'garden':
      art = <><rect x=".16" y=".2" width=".68" height=".66" rx=".18" fill="#567b55" stroke={dark} strokeWidth=".075"/><path d="M.18.54Q.42.21.8.39M.22.7Q.52.48.8.64" fill="none" stroke="#b0d287" strokeWidth=".07"/><circle cx=".55" cy=".36" r=".08" fill="#c6e19a"/></>;
      break;
    case 'frost':
      art = <><path d="M.5.08L.74.35.83.75.52.91.16.73.25.33Z" fill="#75b1c7" stroke={dark} strokeWidth=".075"/><path d="M.5.08L.52.91M.25.33L.74.35M.16.73L.52.53.83.75" fill="none" stroke="#e7faff" strokeWidth=".055"/><path d="M.5.08L.74.35.52.53Z" fill="#c6eef4" opacity=".7"/></>;
      break;
    case 'circuit':
      art = <><rect x=".12" y=".17" width=".76" height=".68" rx=".09" fill="#315d62" stroke={dark} strokeWidth=".075"/><rect x=".24" y=".28" width=".52" height=".42" rx=".035" fill="#16343d" stroke="#7edbd1" strokeWidth=".055"/><path d="M.34.78H.66M.35.44H.65" stroke="#b1f2dc" strokeWidth=".07"/><circle cx=".73" cy=".78" r=".035" fill="#ffe080"/></>;
      break;
    case 'canyon':
      art = <><path d="M.12.78L.2.39.37.22.76.22.88.49.78.83.4.9Z" fill="#a9684e" stroke={dark} strokeWidth=".075"/><path d="M.2.39L.42.51.76.22M.42.51L.4.9" fill="none" stroke="#e7a87c" strokeWidth=".07"/><path d="M.54.33L.72.33" stroke="#efc49a" strokeWidth=".045"/></>;
      break;
    case 'orchard':
      art = <><ellipse cx=".5" cy=".78" rx=".18" ry=".1" fill="#283927"/><rect x=".44" y=".46" width=".12" height=".31" fill="#8a6747" stroke={dark} strokeWidth=".04"/><circle cx=".36" cy=".38" r=".23" fill="#679e5e" stroke={dark} strokeWidth=".065"/><circle cx=".63" cy=".37" r=".23" fill="#78b16c" stroke={dark} strokeWidth=".065"/><circle cx=".51" cy=".23" r=".22" fill="#9bc878" stroke={dark} strokeWidth=".065"/><circle cx=".33" cy=".31" r=".055" fill="#e2b474"/></>;
      break;
    case 'lunar':
      art = <><ellipse cx=".5" cy=".52" rx=".41" ry=".35" fill="#747b90" stroke={dark} strokeWidth=".075"/><ellipse cx=".5" cy=".48" rx=".27" ry=".19" fill="#394454" stroke="#d0d4df" strokeWidth=".065"/><path d="M.2.48Q.5.18.82.48" fill="none" stroke="#e4e4ed" strokeWidth=".06"/><circle cx=".73" cy=".7" r=".045" fill="#aeb8c8"/></>;
      break;
    case 'plaza':
      art = <><circle cx=".5" cy=".51" r=".38" fill="#9e9071" stroke={dark} strokeWidth=".08"/><circle cx=".5" cy=".51" r=".26" fill="#4b8b9e" stroke="#e6cd94" strokeWidth=".065"/><circle cx=".5" cy=".51" r=".11" fill="#d9d0ae"/><path d="M.5.2V.32M.5.7V.82M.2.5H.32M.68.5H.8" stroke="#dcecf0" strokeWidth=".045"/></>;
      break;
    case 'wetland':
      art = <><ellipse cx=".5" cy=".69" rx=".37" ry=".2" fill="#487c72" stroke={dark} strokeWidth=".065"/><path d="M.27.76Q.26.39.36.19M.5.78Q.48.33.55.13M.72.77Q.69.36.79.26" fill="none" stroke="#a4c778" strokeWidth=".08" strokeLinecap="round"/><path d="M.32.37L.19.29M.55.31L.69.23M.7.48L.83.42" stroke="#d1dda2" strokeWidth=".055"/></>;
      break;
    case 'quarantine':
      art = <><rect x=".1" y=".17" width=".8" height=".66" rx=".035" fill="#6c5051" stroke={dark} strokeWidth=".08"/><path d="M.17.31H.83M.17.69H.83" stroke="#edb083" strokeWidth=".075"/><path d="M.37.22L.63.78M.57.22L.83.69" stroke="#eac271" strokeWidth=".075"/><rect x=".42" y=".4" width=".16" height=".19" fill="#283035" stroke="#ffcc76" strokeWidth=".04"/></>;
  }
  return (
    <g transform={`translate(${x}, ${y})`} pointerEvents="none" aria-hidden="true">
      <ellipse cx=".51" cy=".84" rx=".38" ry=".1" fill="#0b1420" opacity=".6" />
      {art}
      <path d="M.14.12H.34" stroke={p.detail} strokeWidth=".03" opacity=".6" />
    </g>
  );
}

export function MapFloorDetail({ theme, x, y }: { theme: ScenarioPreset['theme']; x: number; y: number }) {
  const p = MAP_PALETTES[theme];
  const seed = (x * 13 + y * 7) % 11;
  return (
    <g transform={`translate(${x}, ${y})`} pointerEvents="none" aria-hidden="true" fill="none">
      <path d="M.035.96V.035H.96" stroke={p.detail} strokeWidth=".025" opacity=".22" />
      <path d="M.1.96H.96V.1" stroke="#08121d" strokeWidth=".05" opacity=".32" />
      {seed <= 2 && (
        <g opacity=".53" stroke={p.detail} strokeWidth=".035">
          {['forge', 'circuit', 'quarantine', 'harbor'].includes(theme) ? (
            <><path d="M.17.25H.32M.17.25V.4M.68.76H.83M.83.6V.76"/><circle cx=".5" cy=".5" r=".04" fill={p.accent}/></>
          ) : ['garden', 'orchard', 'wetland'].includes(theme) ? (
            <><path d="M.34.74Q.39.48.62.28M.4.54Q.25.37.24.27M.48.46Q.66.46.72.55"/><circle cx=".72" cy=".57" r=".04" fill={p.detail}/></>
          ) : ['frost', 'lunar'].includes(theme) ? (
            <><circle cx=".5" cy=".5" r=".2" strokeDasharray=".08 .08"/><circle cx=".22" cy=".24" r=".04" fill={p.detail}/></>
          ) : ['dunes', 'canyon'].includes(theme) ? (
            <path d="M.12.58Q.32.43.5.58T.88.58M.22.74Q.5.62.77.74" />
          ) : <path d="M.17.17H.83V.83H.17Z" />}
        </g>
      )}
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
  const obstacleSet = new Set(preset.obstacles.map(([r, c]) => `${r},${c}`));
  return (
    <svg viewBox="0 0 16 16" className="w-full aspect-square rounded-[3px]" role="img" aria-label={`${preset.name} map preview`}>
      <rect width="16" height="16" fill={p.floor} />
      <MapBackdrop theme={preset.theme} rows={16} cols={16} />
      {Array.from({length: 16}, (_, r) => Array.from({length: 16}, (_, c) => <g key={`${r}-${c}`}><rect x={c} y={r} width="1" height="1" fill={(r+c)%2 ? p.alternate : p.floor} fillOpacity=".74" stroke={p.grid} strokeWidth=".017"/>{!obstacleSet.has(`${r},${c}`) && <MapFloorDetail theme={preset.theme} x={c} y={r}/>}</g>))}
      {preset.obstacles.map(([r,c], i) => <MapObstacle key={i} theme={preset.theme} x={c} y={r} />)}
      <circle cx={preset.start.col + .5} cy={preset.start.row + .5} r=".4" fill="#9BC5AC" stroke="#090909" strokeWidth=".15" />
      <circle cx={preset.goal.col + .5} cy={preset.goal.row + .5} r=".4" fill="#F7B955" stroke="#090909" strokeWidth=".15" />
    </svg>
  );
}
