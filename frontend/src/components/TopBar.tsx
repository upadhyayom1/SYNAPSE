import { motion } from 'motion/react';
import {
  Archive,
  BarChart3,
  Cpu,
  Crosshair,
  LayoutGrid,
  LogIn,
  Play,
  Plus,
  Settings,
  User,
} from 'lucide-react';
import type { AppSection, MissionStage } from '../types/simulation';
import { BrandMark } from './AgentGlyph';

interface TopBarProps {
  activeSection: AppSection;
  onSelectSection: (section: AppSection) => void;
  missionStage: MissionStage;
  isSimRunning: boolean;
  onCreateNewMission: () => void;
  onLaunchSimulation: () => void;
  modeBadge?: { label: string; tone: 'live' | 'preview' | 'local' };
  accountLabel?: string | null;
  onAccountClick?: () => void;
}

const NAV_ITEMS: { id: Exclude<AppSection, 'settings'>; label: string; icon: typeof LayoutGrid }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutGrid },
  { id: 'mission-lab', label: 'Mission Lab', icon: Crosshair },
  { id: 'archive', label: 'Debate Archive', icon: Archive },
  { id: 'benchmarks', label: 'Benchmarks', icon: BarChart3 },
  { id: 'registry', label: 'Agent Registry', icon: Cpu },
];

export function TopBar({
  activeSection,
  onSelectSection,
  missionStage,
  isSimRunning,
  onCreateNewMission,
  onLaunchSimulation,
  modeBadge,
  accountLabel,
  onAccountClick,
}: TopBarProps) {
  const inSetupStage = activeSection === 'mission-lab' && missionStage === 'setup';

  const handlePrimaryCta = () => {
    if (inSetupStage) {
      onLaunchSimulation();
    } else {
      onCreateNewMission();
    }
  };

  const badgeToneClass =
    modeBadge?.tone === 'live'
      ? 'text-[#7AD7A6] border-[#7AD7A6]/40'
      : modeBadge?.tone === 'preview'
      ? 'text-[#9BC5AC] border-[#9BC5AC]/40'
      : 'text-[#F7B955] border-[#F7B955]/40';

  return (
    <header className="min-h-12 shrink-0 bg-[#191715] border-b border-[#3A3026] px-3 lg:px-5 flex flex-wrap md:flex-nowrap items-center justify-between gap-x-3 lg:gap-x-8">
      {/* Zone 1: Single-element Brand Wordmark */}
      <button
        type="button"
        onClick={() => onSelectSection('overview')}
        className="flex items-center gap-2.5 whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#F7B955]"
      >
        <BrandMark size={20} />
        <span className="font-display text-[15px] font-semibold tracking-tight text-[#F5EBD8]">
          RoboDebate
        </span>
        <span className={`hidden xl:inline-flex px-2 py-0.5 text-[9px] font-mono tracking-wider border rounded-md ${badgeToneClass}`}>
          {modeBadge?.label ?? 'LOCAL DEMO'}
        </span>
      </button>

      {/* Zone 2: Primary 5-Section Industrial Navigation */}
      <nav
        aria-label="Primary navigation"
        className="order-3 md:order-none w-full md:w-auto flex items-center gap-1 md:gap-5 h-9 md:h-12 overflow-x-auto"
      >
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              aria-current={isActive ? 'page' : undefined}
              onClick={() => onSelectSection(item.id)}
              className={`relative h-full px-2 md:px-1 flex items-center gap-1.5 text-[12px] lg:text-[13px] font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#F7B955] ${
                isActive
                  ? 'text-[#F5EBD8]'
                  : 'text-[#C8B99F] hover:text-[#F5EBD8]'
              }`}
            >
              <Icon
                className={`w-3.5 h-3.5 shrink-0 ${
                  isActive ? 'text-[#F7B955]' : 'text-[#9C8C76]'
                }`}
                aria-hidden="true"
              />
              <span>{item.label}</span>
              {isActive && (
                <motion.span
                  layoutId="nav-active-underline"
                  transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                  aria-hidden="true"
                  className="absolute bottom-0 left-0 right-0 h-[2px] bg-[#F7B955]"
                />
              )}
            </button>
          );
        })}
      </nav>

      {/* Zone 3: Account + Settings Utility + Single Primary CTA */}
      <div className="flex items-center gap-2 shrink-0">
        {onAccountClick && (
          <button
            type="button"
            onClick={onAccountClick}
            className="h-8 px-2.5 bg-[#090909] hover:bg-[#29241F] border border-[#3A3026] hover:border-[#806B50] text-[#C8B99F] hover:text-[#F5EBD8] text-[11px] font-mono rounded-[2px] flex items-center gap-1.5 whitespace-nowrap cursor-pointer"
          >
            {accountLabel ? (
              <>
                <User className="w-3.5 h-3.5 text-[#7AD7A6]" aria-hidden="true" />
                <span className="hidden lg:inline max-w-[110px] truncate">{accountLabel}</span>
              </>
            ) : (
              <>
                <LogIn className="w-3.5 h-3.5 text-[#F7B955]" aria-hidden="true" />
                <span className="hidden sm:inline">Sign In</span>
              </>
            )}
          </button>
        )}

        <button
          type="button"
          aria-label="Settings"
          aria-current={activeSection === 'settings' ? 'page' : undefined}
          onClick={() => onSelectSection('settings')}
          className={`h-8 w-8 border rounded-[2px] flex items-center justify-center transition-colors cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#F7B955] ${
            activeSection === 'settings'
              ? 'bg-[#29241F] border-[#F7B955] text-[#F5EBD8]'
              : 'bg-[#090909] border-[#3A3026] text-[#C8B99F] hover:border-[#806B50] hover:text-[#F5EBD8]'
          }`}
        >
          <Settings className="w-3.5 h-3.5" aria-hidden="true" />
        </button>

        <button
          type="button"
          onClick={handlePrimaryCta}
          aria-label={inSetupStage ? 'Launch simulation' : 'New mission'}
          disabled={isSimRunning}
          className="h-8 w-8 sm:w-auto sm:px-3.5 bg-[#090909] hover:bg-[#29241F] border border-[#F7B955]/70 hover:border-[#F7B955] text-[#F5EBD8] disabled:opacity-40 text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-1.5 whitespace-nowrap shrink-0 transition-colors cursor-pointer disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F5EBD8]"
        >
          {inSetupStage ? (
            <>
              <Play className="w-3.5 h-3.5 text-[#F7B955] fill-current" aria-hidden="true" />
              <span className="hidden sm:inline">{isSimRunning ? 'Running...' : 'Launch Simulation'}</span>
            </>
          ) : (
            <>
              <Plus className="w-3.5 h-3.5 text-[#F7B955]" aria-hidden="true" />
              <span className="hidden sm:inline">New Mission</span>
            </>
          )}
        </button>
      </div>
    </header>
  );
}
