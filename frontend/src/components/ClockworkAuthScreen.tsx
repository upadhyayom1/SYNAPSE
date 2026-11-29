import { useState, type FormEvent } from 'react';
import { ArrowRight, KeyRound, Play, ShieldCheck, UserPlus } from 'lucide-react';
import { ApiError } from '../api/client';
import { backendApi } from '../api/backend';
import type { AuthResponse } from '../api/mappers';
import { BrandMark } from './AgentGlyph';
import { ClockworkScene } from './ClockworkScene';

interface ClockworkAuthScreenProps {
  initialError?: unknown;
  onAuthenticated: (auth: AuthResponse) => void;
  onContinueLocalDemo: () => void;
}

function formatAuthError(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) {
    return err.requestId ? `${err.message} (${err.code} · ${err.requestId})` : err.message;
  }
  if (err instanceof Error) return err.message;
  return 'Authentication failed. Check backend connectivity and try again.';
}

export function ClockworkAuthScreen({
  initialError,
  onAuthenticated,
  onContinueLocalDemo,
}: ClockworkAuthScreenProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(initialError);

  const errorText = formatAuthError(error);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (pending) return;
    setPending(true);
    setError(undefined);
    try {
      const auth =
        mode === 'register'
          ? await backendApi.register({
              email: email.trim(),
              password,
              displayName: displayName.trim(),
            })
          : await backendApi.login({
              email: email.trim(),
              password,
            });
      setPassword('');
      onAuthenticated(auth);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="game-shell min-h-screen w-screen overflow-y-auto bg-[#090909] text-[#F5EBD8] flex items-center justify-center p-4 lg:p-8">
      <div className="w-full max-w-[1040px] clockwork-hero rounded-[5px] grid grid-cols-1 lg:grid-cols-[1.1fr_0.9fr] gap-8 items-center">
        <ClockworkScene />

        {/* Left Clockwork Narrative Column */}
        <div className="relative z-10 space-y-4">
          <div className="flex items-center gap-2.5">
            <BrandMark size={26} />
            <span className="clockwork-eyebrow">RoboDebate · Authenticated Workshop</span>
          </div>

          <h1 className="clockwork-title">
            Every route.
            <br />
            <span>Proven in debate.</span>
          </h1>

          <p className="text-[13px] text-[#C8B99F] leading-relaxed max-w-[440px]">
            Sign in to connect your Clockwork Laboratory directly to the FastAPI, Redis SSE, MongoDB archive, and LangGraph multi-agent orchestration engine.
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2 max-w-[460px]">
            <div className="bg-[#090909]/80 border border-[#3A3026] p-3 space-y-1">
              <div className="text-[10px] font-mono text-[#F7B955] uppercase tracking-[0.1em]">
                Live SSE Arena
              </div>
              <p className="text-[11px] text-[#C8B99F]">
                Real-time worker streams, verified paths, pause/resume & human interventions.
              </p>
            </div>
            <div className="bg-[#090909]/80 border border-[#3A3026] p-3 space-y-1">
              <div className="text-[10px] font-mono text-[#9BC5AC] uppercase tracking-[0.1em]">
                Durable Archive
              </div>
              <p className="text-[11px] text-[#C8B99F]">
                Saved grids, custom agent presets, multi-arm benchmarks & JSON/CSV exports.
              </p>
            </div>
          </div>

          <div className="pt-2">
            <button
              type="button"
              onClick={onContinueLocalDemo}
              className="h-9 px-3.5 bg-[#080706]/85 hover:bg-[#29241F] border border-[#806B50] text-[#C8B99F] hover:text-[#F5EBD8] text-[11px] font-mono flex items-center gap-2 cursor-pointer"
            >
              <Play className="w-3.5 h-3.5 text-[#F7B955]" aria-hidden="true" />
              <span>Explore Offline Algorithm Demo (No Sign-In)</span>
            </button>
          </div>
        </div>

        {/* Right Sign-In / Registration Card */}
        <form
          onSubmit={handleSubmit}
          className="relative z-10 game-glass-panel p-5 lg:p-6 space-y-4"
        >
          <div className="flex items-center justify-between border-b border-[#3A3026] pb-3">
            <div>
              <div className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#9C8C76]">
                {mode === 'login' ? 'WORKSHOP ACCESS' : 'NEW OPERATOR'}
              </div>
              <h2 className="font-display text-[18px] font-semibold text-[#F5EBD8]">
                {mode === 'login' ? 'Sign In to Backend' : 'Create Account'}
              </h2>
            </div>

            <div className="flex border border-[#3A3026] bg-[#080706]">
              <button
                type="button"
                onClick={() => {
                  setMode('login');
                  setError(undefined);
                }}
                className={`px-2.5 py-1 text-[10px] font-mono cursor-pointer ${
                  mode === 'login'
                    ? 'bg-[#29241F] text-[#F7B955]'
                    : 'text-[#9C8C76] hover:text-[#F5EBD8]'
                }`}
              >
                SIGN IN
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode('register');
                  setError(undefined);
                }}
                className={`px-2.5 py-1 text-[10px] font-mono cursor-pointer ${
                  mode === 'register'
                    ? 'bg-[#29241F] text-[#F7B955]'
                    : 'text-[#9C8C76] hover:text-[#F5EBD8]'
                }`}
              >
                REGISTER
              </button>
            </div>
          </div>

          {mode === 'register' && (
            <label className="block space-y-1">
              <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F]">
                Display Name
              </span>
              <input
                type="text"
                name="displayName"
                required
                maxLength={80}
                autoComplete="name"
                placeholder="Ada Lovelace"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="game-input w-full text-[13px]"
              />
            </label>
          )}

          <label className="block space-y-1">
            <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F]">
              Email Address
            </span>
            <input
              type="email"
              name="email"
              required
              autoComplete="email"
              placeholder="operator@robodebate.local"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="game-input w-full text-[13px]"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-[10px] font-mono uppercase tracking-[0.08em] text-[#C8B99F]">
              Password
            </span>
            <input
              type="password"
              name="password"
              required
              minLength={12}
              maxLength={128}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              placeholder="12–128 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="game-input w-full text-[13px]"
            />
            <span className="block text-[10px] font-mono text-[#9C8C76]">
              HttpOnly session cookie + CSRF protection enabled. Minimum 12 characters.
            </span>
          </label>

          {errorText && (
            <div
              role="alert"
              className="p-2.5 bg-[#FF8B83]/10 border border-[#FF8B83]/60 text-[11px] font-mono text-[#FF8B83]"
            >
              {errorText}
            </div>
          )}

          <button
            type="submit"
            disabled={pending}
            className="game-button w-full h-10 text-[12px] flex items-center justify-center gap-2 disabled:opacity-50"
          >
            {mode === 'login' ? (
              <KeyRound className="w-4 h-4" aria-hidden="true" />
            ) : (
              <UserPlus className="w-4 h-4" aria-hidden="true" />
            )}
            <span>
              {pending
                ? 'Connecting to FastAPI...'
                : mode === 'login'
                ? 'Sign In & Open Laboratory'
                : 'Register & Open Laboratory'}
            </span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>

          <div className="flex items-center justify-between pt-2 border-t border-[#2B251F] text-[10px] font-mono text-[#9C8C76]">
            <span className="flex items-center gap-1 text-[#7AD7A6]">
              <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Same-origin /api proxy</span>
            </span>
            <button
              type="button"
              onClick={() => {
                setMode(mode === 'login' ? 'register' : 'login');
                setError(undefined);
              }}
              className="text-[#F7B955] hover:text-[#F5EBD8] cursor-pointer"
            >
              {mode === 'login' ? 'Need an account?' : 'Already registered?'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
