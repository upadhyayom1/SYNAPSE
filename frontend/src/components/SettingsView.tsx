import { useState } from 'react';
import { Check, Cpu, KeyRound, LogIn, LogOut, RotateCcw, Shield, Trash2 } from 'lucide-react';
import type {
  AppSettings,
  GridPresetSize,
  LlmFallbackPreference,
  LlmProviderPreference,
} from '../types/simulation';
import {
  pickModelProfile,
  type AuthResponse,
  type Capabilities,
  type SessionSummary,
  type UsageSummary,
} from '../api/mappers';
import { GRID_SIZE_DIMENSIONS } from '../engine/presets';

interface SettingsViewProps {
  settings: AppSettings;
  capabilities?: Capabilities | null;
  onChangeSettings: (next: AppSettings) => void;
  onResetSettings: () => void;
  onApplyToActiveMission: () => void;
  appliedToast: boolean;
  auth?: AuthResponse | null;
  usage?: UsageSummary | null;
  authSessions?: SessionSummary[];
  onUpdateProfile?: (displayName: string) => Promise<void>;
  onChangePassword?: (currentPassword: string, newPassword: string) => Promise<void>;
  onRevokeSession?: (id: string) => Promise<void>;
  onSignOut?: () => Promise<void>;
  onSignOutAll?: () => Promise<void>;
  onOpenSignIn?: () => void;
}

function ToggleRow({
  label,
  description,
  checked,
  onChange,
}: {
  label: string;
  description: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-2.5 border-b border-[#2B251F] last:border-b-0">
      <div>
        <div className="text-[13px] font-medium text-[#F5EBD8]">{label}</div>
        <div className="text-[11px] text-[#C8B99F]">{description}</div>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`w-11 h-6 border rounded-[2px] relative transition-colors cursor-pointer shrink-0 ${
          checked
            ? 'bg-[#F7B955]/20 border-[#F7B955]'
            : 'bg-[#080706] border-[#554633]'
        }`}
      >
        <span
          className={`absolute top-0.5 left-0.5 w-4 h-4 transition-transform ${
            checked ? 'translate-x-5 bg-[#F7B955]' : 'translate-x-0 bg-[#9C8C76]'
          }`}
        />
      </button>
    </div>
  );
}

export function SettingsView({
  settings,
  capabilities,
  onChangeSettings,
  onResetSettings,
  onApplyToActiveMission,
  appliedToast,
  auth,
  usage,
  authSessions = [],
  onUpdateProfile,
  onChangePassword,
  onRevokeSession,
  onSignOut,
  onSignOutAll,
  onOpenSignIn,
}: SettingsViewProps) {
  const [displayNameDraft, setDisplayNameDraft] = useState(auth?.user.displayName ?? '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [accountMessage, setAccountMessage] = useState<string | null>(null);
  const [accountError, setAccountError] = useState<string | null>(null);

  const update = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    onChangeSettings({ ...settings, [key]: value });
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-[#090909]">
      <div className="max-w-[1160px] mx-auto px-4 lg:px-6 py-5 space-y-5">
        {/* Header */}
        <section className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 border-b border-[#3A3026] pb-4">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#C8B99F]">
              SYSTEM CONFIGURATION · LOCAL WORKSPACE PREFERENCES
            </div>
            <h1 className="font-display text-[22px] font-semibold text-[#F5EBD8]">
              Simulation & Interface Settings
            </h1>
            <p className="text-[13px] text-[#C8B99F] mt-1">
              Configure default arena dimensions, agent priority weights, animation pacing, and tactical grid telemetry overlays.
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onResetSettings}
              className="h-9 px-3 bg-[#191715] hover:bg-[#29241F] border border-[#554633] text-[#C8B99F] hover:text-[#F5EBD8] text-[11px] font-mono uppercase rounded-[2px] flex items-center gap-1.5 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Reset Defaults</span>
            </button>
            <button
              type="button"
              onClick={onApplyToActiveMission}
              className="h-9 px-3.5 bg-[#F7B955] hover:bg-[#FFD78D] text-[#080706] text-[12px] font-semibold rounded-[2px] flex items-center gap-1.5 cursor-pointer whitespace-nowrap"
            >
              {appliedToast && <Check className="w-3.5 h-3.5" aria-hidden="true" />}
              <span>{appliedToast ? 'Applied to Lab' : 'Apply to Mission Lab'}</span>
            </button>
          </div>
        </section>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Panel 1: Default Map Dimensions & Mission Priorities */}
          <section className="bg-[#191715] border border-[#3A3026]">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026]">
              <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                Default Map & Mission Priorities
              </h2>
            </div>

            <div className="p-4 space-y-4">
              {/* Default Map Dimensions */}
              <div className="space-y-1.5">
                <label className="text-[11px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                  Default Arena Dimensions
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {(['compact', 'standard', 'extended'] as Exclude<GridPresetSize, 'custom'>[]).map((size) => {
                    const dim = GRID_SIZE_DIMENSIONS[size];
                    const active = settings.defaultGridSize === size;
                    return (
                      <button
                        key={size}
                        type="button"
                        onClick={() => update('defaultGridSize', size)}
                        className={`p-2.5 border rounded-[2px] text-left cursor-pointer transition-colors ${
                          active
                            ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                            : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:border-[#806B50]'
                        }`}
                      >
                        <div className="text-[11px] font-mono font-semibold text-[#F5EBD8]">
                          {dim.cols}×{dim.rows}
                        </div>
                        <div className="text-[10px] font-mono uppercase text-[#9C8C76]">
                          {size}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Default Priority Balance */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[11px] font-mono tabular-nums">
                  <span className="text-[#F7B955]">
                    EFFICIENCY {settings.defaultEfficiencyWeight}%
                  </span>
                  <span className="text-[#9BC5AC]">
                    SAFETY {100 - settings.defaultEfficiencyWeight}%
                  </span>
                </div>
                <input
                  type="range"
                  min={10}
                  max={90}
                  step={5}
                  value={settings.defaultEfficiencyWeight}
                  onChange={(e) =>
                    update('defaultEfficiencyWeight', Number(e.target.value))
                  }
                  aria-label="Default efficiency versus safety priority"
                  className="tactical-slider w-full"
                />
                <div className="flex items-center justify-between text-[10px] font-mono text-[#9C8C76]">
                  <span>Safety-Biased Default</span>
                  <span>Speed-Biased Default</span>
                </div>
              </div>

              {/* Clearance & Debate Rounds */}
              <div className="grid grid-cols-2 gap-3 pt-1">
                <div className="space-y-1.5">
                  <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                    Default Min Clearance
                  </span>
                  <div className="grid grid-cols-3 gap-1">
                    {[0, 1, 2].map((clr) => (
                      <button
                        key={clr}
                        type="button"
                        onClick={() => update('defaultMinClearance', clr)}
                        className={`h-8 border rounded-[2px] text-[11px] font-mono cursor-pointer ${
                          settings.defaultMinClearance === clr
                            ? 'bg-[#29241F] border-[#9BC5AC] text-[#F5EBD8]'
                            : 'bg-[#090909] border-[#3A3026] text-[#C8B99F]'
                        }`}
                      >
                        {clr}c
                      </button>
                    ))}
                  </div>
                </div>

                <div className="space-y-1.5">
                  <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                    Default Debate Rounds
                  </span>
                  <div className="grid grid-cols-3 gap-1">
                    {[1, 2, 3].map((r) => (
                      <button
                        key={r}
                        type="button"
                        onClick={() => update('defaultMaxDebateRounds', r)}
                        className={`h-8 border rounded-[2px] text-[11px] font-mono cursor-pointer ${
                          settings.defaultMaxDebateRounds === r
                            ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                            : 'bg-[#090909] border-[#3A3026] text-[#C8B99F]'
                        }`}
                      >
                        R{r}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* Panel 2: Animation Speed & Reduced Motion */}
          <section className="bg-[#191715] border border-[#3A3026]">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026]">
              <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                Simulation Pacing & Motion
              </h2>
            </div>

            <div className="p-4 space-y-3">
              <div className="space-y-1.5 pb-2 border-b border-[#2B251F]">
                <span className="text-[11px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                  Default Replay & Animation Speed
                </span>
                <div className="grid grid-cols-3 gap-2">
                  {([0.5, 1, 2] as const).map((spd) => (
                    <button
                      key={spd}
                      type="button"
                      onClick={() => update('playbackSpeed', spd)}
                      className={`h-8 border rounded-[2px] text-[11px] font-mono cursor-pointer ${
                        settings.playbackSpeed === spd
                          ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                          : 'bg-[#090909] border-[#3A3026] text-[#C8B99F]'
                      }`}
                    >
                      {spd}x {spd === 1 ? '(Standard)' : spd === 0.5 ? '(Slow)' : '(Fast)'}
                    </button>
                  ))}
                </div>
              </div>

              <ToggleRow
                label="Auto-Advance Workflow Stages"
                description="Progress automatically through Analysis, Debate, Verdict, and Replay during simulation runs."
                checked={settings.autoAdvanceStages}
                onChange={(v) => update('autoAdvanceStages', v)}
              />
              <ToggleRow
                label="Instant Stage Resolution"
                description="Skip timed staging cadence and compute all debate rounds immediately on launch."
                checked={settings.instantTransitions}
                onChange={(v) => update('instantTransitions', v)}
              />
              <ToggleRow
                label="Reduced Motion"
                description="Disable smooth transcript scrolling and minimize transition delays across the interface."
                checked={settings.reducedMotion}
                onChange={(v) => update('reducedMotion', v)}
              />
            </div>
          </section>

          {/* Panel 3: Tactical Grid Display Preferences */}
          <section className="bg-[#191715] border border-[#3A3026] lg:col-span-2">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026]">
              <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                Tactical Grid & Interface Display Preferences
              </h2>
            </div>

            <div className="p-4 grid grid-cols-1 md:grid-cols-2 gap-x-8">
              <div>
                <ToggleRow
                  label="Coordinate Axes Labels"
                  description="Display alphanumeric row (A–P) and column (1–20) reference axes along the arena perimeter."
                  checked={settings.showCoordinateAxes}
                  onChange={(v) => update('showCoordinateAxes', v)}
                />
                <ToggleRow
                  label="Tactical Crosshair Ticks"
                  description="Render precision + intersection markers every two cells across open grid surfaces."
                  checked={settings.showCrosshairTicks}
                  onChange={(v) => update('showCrosshairTicks', v)}
                />
                <ToggleRow
                  label="Obstacle Diagonal Hatching"
                  description="Fill structural obstacles with industrial diagonal hatch patterns instead of solid blocks."
                  checked={settings.showObstacleHatch}
                  onChange={(v) => update('showObstacleHatch', v)}
                />
              </div>

              <div>
                <ToggleRow
                  label="Default Clearance Proximity Field"
                  description="Enable the obstacle-distance hazard shading overlay when initializing new missions."
                  checked={settings.defaultShowClearanceField}
                  onChange={(v) => update('defaultShowClearanceField', v)}
                />
                <ToggleRow
                  label="Show Single-Agent Baseline by Default"
                  description="Overlay the dashed conventional single-agent A* route during setup and analysis stages."
                  checked={settings.defaultShowBaseline}
                  onChange={(v) => update('defaultShowBaseline', v)}
                />
              </div>
            </div>
          </section>

          {/* Panel 3B: LLM Provider & Local Model Selection */}
          <section className="bg-[#191715] border border-[#3A3026] lg:col-span-2">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Cpu className="w-4 h-4 text-[#F7B955]" aria-hidden="true" />
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  LLM Provider &amp; Model Engine
                </h2>
              </div>
              <span className="text-[10px] font-mono text-[#9C8C76] uppercase tracking-[0.08em]">
                {(() => {
                  const active = pickModelProfile(capabilities, {
                    provider: settings.llmProviderPreference,
                    modelId: settings.llmModelPreference,
                    fallbackProvider: settings.llmFallbackPreference,
                  });
                  return `ACTIVE: ${active.provider.toUpperCase()} · ${active.modelId}${
                    active.fallbackProvider ? ` · FALLBACK: ${active.fallbackProvider.toUpperCase()}` : ''
                  }`;
                })()}
              </span>
            </div>

            <div className="p-4 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
                {(
                  [
                    {
                      id: 'auto' as LlmProviderPreference,
                      title: 'Auto (Server Default)',
                      sub: 'Uses the server primary provider (Groq) or next ready option',
                    },
                    {
                      id: 'ollama' as LlmProviderPreference,
                      title: 'Local Ollama',
                      sub: 'Zero rate limits · Gemma 4 / local host LLM',
                    },
                    {
                      id: 'groq' as LlmProviderPreference,
                      title: 'Groq Cloud',
                      sub: 'Fast cloud inference (requires GROQ_API_KEY)',
                    },
                    {
                      id: 'gemini' as LlmProviderPreference,
                      title: 'Google Gemini',
                      sub: 'Gemini Flash cloud API (requires GEMINI_API_KEY)',
                    },
                  ] as const
                ).map((opt) => {
                  const selected = settings.llmProviderPreference === opt.id;
                  const matchingModels = (capabilities?.models ?? []).filter((m) =>
                    opt.id === 'auto' ? m.configured : m.provider === opt.id
                  );
                  const ready = matchingModels.some((m) => m.configured);
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => {
                        const firstForProv = (capabilities?.models ?? []).find(
                          (m) => m.provider === opt.id
                        );
                        onChangeSettings({
                          ...settings,
                          llmProviderPreference: opt.id,
                          llmModelPreference:
                            opt.id === 'auto'
                              ? ''
                              : firstForProv?.modelId ??
                                (opt.id === 'ollama'
                                  ? 'gemma4:12b-mlx'
                                  : opt.id === 'groq'
                                    ? 'openai/gpt-oss-120b'
                                    : 'gemini-2.5-flash'),
                        });
                      }}
                      className={`p-3 border rounded-[2px] text-left cursor-pointer transition-colors ${
                        selected
                          ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
                          : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:border-[#806B50]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[12px] font-semibold text-[#F5EBD8]">
                          {opt.title}
                        </span>
                        <span
                          className={`text-[9px] font-mono uppercase px-1.5 py-0.5 border ${
                            ready
                              ? 'border-[#7AD7A6]/50 text-[#7AD7A6] bg-[#14241C]'
                              : 'border-[#554633] text-[#9C8C76] bg-[#080706]'
                          }`}
                        >
                          {capabilities
                            ? ready
                              ? 'READY'
                              : opt.id === 'ollama'
                                ? 'OFFLINE'
                                : 'NO KEY'
                            : 'DEFAULT'}
                        </span>
                      </div>
                      <div className="text-[10px] text-[#9C8C76] mt-1 leading-snug">{opt.sub}</div>
                    </button>
                  );
                })}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                <label className="block space-y-1">
                  <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                    Model Tag / ID
                  </span>
                  <select
                    value={settings.llmModelPreference}
                    onChange={(e) => update('llmModelPreference', e.target.value)}
                    className="game-input w-full text-[12px]"
                  >
                    <option value="">Automatic (match selected provider)</option>
                    {Array.from(
                      new Set([
                        ...(capabilities?.models ?? [])
                          .filter(
                            (m) =>
                              settings.llmProviderPreference === 'auto' ||
                              m.provider === settings.llmProviderPreference
                          )
                          .map((m) => `${m.provider}::${m.modelId}::${m.configured ? 'ready' : 'unavailable'}`),
                        ...(settings.llmProviderPreference === 'ollama' ||
                        settings.llmProviderPreference === 'auto'
                          ? ['ollama::gemma4:12b-mlx::default']
                          : []),
                      ])
                    ).map((entry) => {
                      const [prov, modId, status] = entry.split('::');
                      return (
                        <option key={`${prov}:${modId}`} value={modId}>
                          {prov} / {modId} ({status})
                        </option>
                      );
                    })}
                  </select>
                </label>

                <label className="block space-y-1">
                  <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F] block">
                    Optional Fallback Provider
                  </span>
                  <select
                    value={settings.llmFallbackPreference}
                    onChange={(e) =>
                      update('llmFallbackPreference', e.target.value as LlmFallbackPreference)
                    }
                    className="game-input w-full text-[12px]"
                  >
                    <option value="none">None (Strict single provider)</option>
                    <option value="auto">Auto (Next ready configured provider)</option>
                    <option value="ollama">Local Ollama</option>
                    <option value="groq">Groq Cloud</option>
                    <option value="gemini">Google Gemini</option>
                  </select>
                </label>
              </div>
              <p className="text-[11px] text-[#9C8C76]">
                Local Ollama uses the Gemma 4 model on your machine without cloud TPM limits; you can switch to Groq or Gemini here anytime before launching a debate or benchmark.
              </p>
            </div>
          </section>

          {/* Panel 4: Account, Sessions & Quota (FastAPI Backend Auth) */}
          <section className="bg-[#191715] border border-[#3A3026] lg:col-span-2">
            <div className="px-4 py-3 bg-[#141210] border-b border-[#3A3026] flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Shield className="w-4 h-4 text-[#F7B955]" aria-hidden="true" />
                <h2 className="font-display text-[14px] font-semibold text-[#F5EBD8]">
                  Backend Account, Active Sessions & Storage Usage
                </h2>
              </div>
              {auth ? (
                <div className="flex items-center gap-2">
                  {onSignOut && (
                    <button
                      type="button"
                      onClick={() => void onSignOut()}
                      className="h-7 px-2.5 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] text-[#C8B99F] hover:text-[#F5EBD8] text-[10px] font-mono rounded-[2px] flex items-center gap-1 cursor-pointer"
                    >
                      <LogOut className="w-3 h-3" aria-hidden="true" />
                      <span>Sign Out</span>
                    </button>
                  )}
                  {onSignOutAll && (
                    <button
                      type="button"
                      onClick={() => void onSignOutAll()}
                      className="h-7 px-2.5 bg-[#090909] hover:bg-[#422526] border border-[#3A3026] text-[#FF8B83] text-[10px] font-mono rounded-[2px] cursor-pointer"
                    >
                      Revoke All Sessions
                    </button>
                  )}
                </div>
              ) : (
                onOpenSignIn && (
                  <button
                    type="button"
                    onClick={onOpenSignIn}
                    className="h-7 px-3 bg-[#F7B955] text-[#080706] text-[11px] font-semibold rounded-[2px] flex items-center gap-1 cursor-pointer"
                  >
                    <LogIn className="w-3 h-3" aria-hidden="true" />
                    <span>Sign In to Backend</span>
                  </button>
                )
              )}
            </div>

            <div className="p-4">
              {!auth ? (
                <p className="text-[12px] text-[#C8B99F]">
                  Running in local offline demo mode. Sign in to connect persisted MongoDB runs, saved maps, custom agent presets, and multi-arm server benchmarks.
                </p>
              ) : (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                  <div className="space-y-4">
                    <div className="text-[11px] font-mono text-[#C8B99F]">
                      Signed in as <strong className="text-[#F5EBD8]">{auth.user.email}</strong>
                    </div>

                    {usage && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-[10px] tabular-nums">
                        <div className="p-2 bg-[#080706] border border-[#2B251F]">
                          <div className="text-[#9C8C76]">ARCHIVED 30D</div>
                          <div className="text-[14px] text-[#F5EBD8] font-semibold">
                            {usage.archivedDebatesLast30Days}
                          </div>
                        </div>
                        <div className="p-2 bg-[#080706] border border-[#2B251F]">
                          <div className="text-[#9C8C76]">ACTIVE DEBATES</div>
                          <div className="text-[14px] text-[#7AD7A6] font-semibold">
                            {usage.activeDebates}/{usage.maxActiveDebates}
                          </div>
                        </div>
                        <div className="p-2 bg-[#080706] border border-[#2B251F]">
                          <div className="text-[#9C8C76]">ACTIVE BENCH</div>
                          <div className="text-[14px] text-[#F7B955] font-semibold">
                            {usage.activeBenchmarks}/{usage.maxActiveBenchmarks}
                          </div>
                        </div>
                        <div className="p-2 bg-[#080706] border border-[#2B251F]">
                          <div className="text-[#9C8C76]">TOKENS 30D</div>
                          <div className="text-[14px] text-[#F5EBD8] font-semibold">
                            {usage.modelTokensLast30Days ?? '—'}
                          </div>
                        </div>
                      </div>
                    )}

                    {onUpdateProfile && (
                      <form
                        className="flex items-end gap-2"
                        onSubmit={async (e) => {
                          e.preventDefault();
                          setAccountError(null);
                          setAccountMessage(null);
                          try {
                            await onUpdateProfile(displayNameDraft.trim());
                            setAccountMessage('Profile updated.');
                          } catch (err) {
                            setAccountError(err instanceof Error ? err.message : 'Update failed');
                          }
                        }}
                      >
                        <label className="flex-1 text-[10px] font-mono text-[#C8B99F] space-y-1">
                          <span>DISPLAY NAME</span>
                          <input
                            type="text"
                            required
                            maxLength={80}
                            value={displayNameDraft}
                            onChange={(e) => setDisplayNameDraft(e.target.value)}
                            className="game-input w-full text-[12px]"
                          />
                        </label>
                        <button
                          type="submit"
                          className="h-9 px-3 bg-[#141210] hover:bg-[#29241F] border border-[#806B50] text-[11px] font-mono text-[#F5EBD8] cursor-pointer"
                        >
                          Save Name
                        </button>
                      </form>
                    )}

                    {onChangePassword && (
                      <form
                        className="space-y-2 p-3 bg-[#090909] border border-[#3A3026]"
                        onSubmit={async (e) => {
                          e.preventDefault();
                          setAccountError(null);
                          setAccountMessage(null);
                          try {
                            await onChangePassword(currentPassword, newPassword);
                            setCurrentPassword('');
                            setNewPassword('');
                            setAccountMessage('Password rotated and cookie refreshed.');
                          } catch (err) {
                            setAccountError(err instanceof Error ? err.message : 'Password change failed');
                          }
                        }}
                      >
                        <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase text-[#C8B99F]">
                          <KeyRound className="w-3 h-3 text-[#F7B955]" aria-hidden="true" />
                          <span>Rotate Password</span>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <input
                            type="password"
                            required
                            placeholder="Current password"
                            value={currentPassword}
                            onChange={(e) => setCurrentPassword(e.target.value)}
                            className="game-input text-[12px]"
                          />
                          <input
                            type="password"
                            required
                            minLength={12}
                            maxLength={128}
                            placeholder="New password (12+ chars)"
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            className="game-input text-[12px]"
                          />
                        </div>
                        <button
                          type="submit"
                          className="h-8 px-3 bg-[#141210] hover:bg-[#29241F] border border-[#554633] text-[11px] font-mono text-[#F5EBD8] cursor-pointer"
                        >
                          Update Password
                        </button>
                      </form>
                    )}

                    {accountMessage && <div className="text-[11px] font-mono text-[#7AD7A6]">{accountMessage}</div>}
                    {accountError && <div className="text-[11px] font-mono text-[#FF8B83]">{accountError}</div>}
                  </div>

                  <div className="space-y-2">
                    <div className="text-[10px] font-mono uppercase tracking-[0.1em] text-[#C8B99F]">
                      Active Browser Sessions ({authSessions.length})
                    </div>
                    <div className="space-y-1.5 max-h-[240px] overflow-y-auto">
                      {authSessions.map((sess) => (
                        <div
                          key={sess.authSessionId}
                          className="p-2.5 bg-[#090909] border border-[#3A3026] flex items-center justify-between gap-2 text-[11px] font-mono"
                        >
                          <div className="min-w-0">
                            <div className="text-[#F5EBD8] truncate">
                              {sess.current ? '● Current Session' : `Session ${sess.authSessionId.slice(0, 8)}`}
                            </div>
                            <div className="text-[10px] text-[#9C8C76]">
                              Last active: {new Date(sess.lastSeenAt).toLocaleString()}
                            </div>
                          </div>
                          {onRevokeSession && (
                            <button
                              type="button"
                              onClick={() => void onRevokeSession(sess.authSessionId)}
                              className="h-7 px-2 bg-[#141210] hover:bg-[#422526] border border-[#3A3026] text-[#FF8B83] text-[10px] flex items-center gap-1 cursor-pointer"
                            >
                              <Trash2 className="w-3 h-3" aria-hidden="true" />
                              <span>Revoke</span>
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
