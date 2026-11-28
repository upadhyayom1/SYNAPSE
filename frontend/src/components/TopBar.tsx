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
    <header className="h-12 shrink-0 bg-[#171C20] border-b border-[#252D32] px-4 lg:px-5 flex items-center justify-between gap-4 lg:gap-8">
      {/* Zone 1: Single-element Brand Wordmark */}
      <button
        type="button"
        onClick={() => onSelectSection('overview')}
        className="flex items-center gap-2.5 whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#D69A43]"
      >
        <BrandMark size={20} />
        <span className="font-display text-[15px] font-semibold tracking-tight text-[#E5E8E8]">
          RoboDebate
        </span>
      </button>

      {/* Zone 2: Primary 5-Section Industrial Navigation */}
      <nav
        aria-label="Primary navigation"
        className="flex items-center gap-1 md:gap-5 h-full overflow-x-auto"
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
              className={`relative h-full px-2 md:px-1 flex items-center gap-1.5 text-[12px] lg:text-[13px] font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#D69A43] ${
                isActive
                  ? 'text-[#E5E8E8]'
                  : 'text-[#929DA1] hover:text-[#E5E8E8]'
              }`}
            >
              <Icon
                className={`w-3.5 h-3.5 shrink-0 ${
                  isActive ? 'text-[#D69A43]' : 'text-[#657176]'
                }`}
                aria-hidden="true"
              />
              <span>{item.label}</span>
              {isActive && (
                <motion.span
                  layoutId="nav-active-underline"
                  transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                  aria-hidden="true"
                  className="absolute bottom-0 left-0 right-0 h-[2px] bg-[#D69A43]"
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
          className={`h-8 w-8 border rounded-[2px] flex items-center justify-center transition-colors cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#D69A43] ${
            activeSection === 'settings'
              ? 'bg-[#1D2429] border-[#D69A43] text-[#E5E8E8]'
              : 'bg-[#101316] border-[#252D32] text-[#929DA1] hover:border-[#39444B] hover:text-[#E5E8E8]'
          }`}
        >
          <Settings className="w-3.5 h-3.5" aria-hidden="true" />
        </button>

        <button
          type="button"
          onClick={handlePrimaryCta}
          disabled={isSimRunning}
          className="h-8 px-3.5 bg-[#101316] hover:bg-[#1D2429] border border-[#D69A43]/70 hover:border-[#D69A43] text-[#E5E8E8] disabled:opacity-40 text-[12px] font-semibold tracking-wide rounded-[2px] flex items-center gap-1.5 whitespace-nowrap shrink-0 transition-colors cursor-pointer disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E5E8E8]"
        >
          {inSetupStage ? (
            <>
              <Play className="w-3.5 h-3.5 text-[#D69A43] fill-current" aria-hidden="true" />
              <span>{isSimRunning ? 'Running...' : 'Launch Simulation'}</span>
            </>
          ) : (
            <>
              <Plus className="w-3.5 h-3.5 text-[#D69A43]" aria-hidden="true" />
              <span>New Mission</span>
            </>
          )}
        </button>
      </div>
    </header>
  );
}
