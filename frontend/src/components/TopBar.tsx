import { motion } from 'motion/react';
import {
  Archive,
  BarChart3,
  Cpu,
  Crosshair,
  LayoutGrid,
  Play,
  Plus,
  Settings,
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
}: TopBarProps) {
  const inSetupStage = activeSection === 'mission-lab' && missionStage === 'setup';

  const handlePrimaryCta = () => {
    if (inSetupStage) {
      onLaunchSimulation();
    } else {
      onCreateNewMission();
    }
  };

  return (
    <header className="min-h-12 shrink-0 bg-[#17233C] border-b border-[#344766] px-3 lg:px-5 flex flex-wrap md:flex-nowrap items-center justify-between gap-x-3 lg:gap-x-8">
      {/* Zone 1: Single-element Brand Wordmark */}
      <button
        type="button"
        onClick={() => onSelectSection('overview')}
        className="flex items-center gap-2.5 whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#FFC86A]"
      >
        <BrandMark size={20} />
        <span className="font-display text-[15px] font-semibold tracking-tight text-[#F4F6FB]">
          RoboDebate
        </span>
        <span className="hidden xl:inline-flex px-2 py-0.5 text-[9px] font-mono tracking-wider text-[#72E1CF] border border-[#72E1CF]/40 rounded-md">LOCAL DEMO</span>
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
              className={`relative h-full px-2 md:px-1 flex items-center gap-1.5 text-[12px] lg:text-[13px] font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#FFC86A] ${
                isActive
                  ? 'text-[#F4F6FB]'
                  : 'text-[#B7C6DD] hover:text-[#F4F6FB]'
              }`}
            >
              <Icon
                className={`w-3.5 h-3.5 shrink-0 ${
                  isActive ? 'text-[#FFC86A]' : 'text-[#8EA4C2]'
                }`}
                aria-hidden="true"
              />
              <span>{item.label}</span>
              {isActive && (
                <motion.span
                  layoutId="nav-active-underline"
                  transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                  aria-hidden="true"
                  className="absolute bottom-0 left-0 right-0 h-[2px] bg-[#FFC86A]"
                />
              )}
            </button>
          );
        })}
      </nav>

      {/* Zone 3: Separate Settings Utility + Single Primary CTA */}
      <div className="flex items-center gap-2.5 shrink-0">
        <button
          type="button"
          aria-label="Settings"
          aria-current={activeSection === 'settings' ? 'page' : undefined}
          onClick={() => onSelectSection('settings')}
          className={`h-8 w-8 border rounded-[2px] flex items-center justify-center transition-colors cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#FFC86A] ${
            activeSection === 'settings'
              ? 'bg-[#223351] border-[#FFC86A] text-[#F4F6FB]'
              : 'bg-[#0C1427] border-[#344766] text-[#B7C6DD] hover:border-[#607697] hover:text-[#F4F6FB]'
          }`}
        >
          <Settings className="w-3.5 h-3.5" aria-hidden="true" />
        </button>

        <button
          type="button"
          onClick={handlePrimaryCta}
          aria-label={inSetupStage ? 'Launch simulation' : 'New mission'}
          disabled={isSimRunning}
          className="h-8 w-8 sm:w-auto sm:px-3.5 bg-[#0C1427] hover:bg-[#223351] border border-[#FFC86A]/70 hover:border-[#FFC86A] text-[#F4F6FB] disabled:opacity-40 text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center justify-center gap-1.5 whitespace-nowrap shrink-0 transition-colors cursor-pointer disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F6FB]"
        >
          {inSetupStage ? (
            <>
              <Play className="w-3.5 h-3.5 text-[#FFC86A] fill-current" aria-hidden="true" />
              <span className="hidden sm:inline">{isSimRunning ? 'Running...' : 'Launch Simulation'}</span>
            </>
          ) : (
            <>
              <Plus className="w-3.5 h-3.5 text-[#FFC86A]" aria-hidden="true" />
              <span className="hidden sm:inline">New Mission</span>
            </>
          )}
        </button>
      </div>
    </header>
  );
}
