import React, { useState } from 'react'
import { ChevronDown, LogOut, MessageSquare, Shield, Users } from 'lucide-react'
import ThinkingLogo from './ThinkingLogo'
import { SamThemePreference } from '../utils/samTheme'
import { AccessStateView } from './AccessLockScreen'
import { ModelSwitcherMenu } from './ModelSwitcherMenu'
import { AppearancePopover } from './AppearancePopover'
import { SamConfig } from '../types'

interface HeaderProps {
  onOpenLab?: () => void
  onOpenConfig?: () => void
  onConfigUpdated?: (cfg: SamConfig) => void
  mainSection?: 'chat' | 'team_room'
  onChangeMainSection?: (section: 'chat' | 'team_room') => void
  chatAskCount?: number
  teamAskCount?: number
  activeProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'local_gguf'
  activeModel?: string
  activeKeyLabel?: string
  isActive?: boolean
  themePreference?: SamThemePreference
  onChangeTheme?: (pref: SamThemePreference) => void
  isDark?: boolean
  accessState?: AccessStateView
  onSignOutAccess?: () => void
  onOpenAdminPortal?: () => void
}

const Header: React.FC<HeaderProps> = ({
  onOpenLab,
  onOpenConfig,
  onConfigUpdated,
  mainSection = 'chat',
  onChangeMainSection,
  chatAskCount = 0,
  teamAskCount = 0,
  activeProvider = 'gemini',
  activeModel = 'gemini-2.5-flash',
  activeKeyLabel = '',
  isActive = false,
  isDark = false,
  accessState,
  onSignOutAccess,
  onOpenAdminPortal,
}) => {
  const [isModelMenuOpen, setIsModelMenuOpen] = useState(false)
  const modelShortName = activeModel.includes('/')
    ? activeModel.split('/').pop() || activeModel
    : activeModel

  return (
    <header
      className={`relative w-full px-3 sm:px-5 py-2.5 flex items-center justify-between gap-2 sm:gap-3 transition-colors duration-200 z-30 backdrop-blur-md border-b shadow-2xs ${
        isDark
          ? 'bg-[#0F141B]/95 border-slate-800 text-slate-100'
          : 'bg-white/95 border-slate-200 text-slate-900'
      }`}
    >
      {/* Left Zone: Brand & Status */}
      <div className="flex items-center gap-2.5 min-w-0 flex-shrink-0">
        <div
          className={`w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0 border transition-all duration-300 ${
            isActive
              ? isDark
                ? 'bg-[#181C23] border-cyan-400/70 shadow-[0_0_16px_rgba(34,211,238,0.22)] ring-2 ring-cyan-400/20'
                : 'bg-white border-cyan-400 shadow-sm ring-2 ring-cyan-400/30'
              : isDark
                ? 'bg-[#181C23] border-slate-700/80 shadow-2xs'
                : 'bg-white border-slate-200 shadow-2xs'
          }`}
        >
          <ThinkingLogo isThinking={isActive} size={22} />
        </div>

        <div className="flex flex-col min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="font-bold text-sm tracking-tight whitespace-nowrap">
              SAM 9.1
            </span>
            {isActive && (
              <div
                className={`flex items-center gap-1 px-2 py-0.5 rounded-full border font-bold text-[0.625rem] tracking-wider shadow-2xs ${
                  isDark
                    ? 'bg-cyan-950/70 border-cyan-500/40'
                    : 'bg-gradient-to-r from-cyan-50 to-violet-50 border-cyan-200'
                }`}
              >
                <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 animate-ping" />
                <span className="animate-thinking-shimmer hidden sm:inline">WORKING</span>
              </div>
            )}
            {!isActive && (
              <div
                className={`hidden sm:flex items-center gap-1 px-2 py-0.5 rounded-full border font-medium text-[0.625rem] tracking-wider ${
                  isDark
                    ? 'bg-[#181C23] border-slate-700/80 text-slate-300'
                    : 'bg-slate-50 border-slate-200 text-slate-600'
                }`}
              >
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-breath" />
                <span>ONLINE</span>
              </div>
            )}
          </div>
          <span className="hidden xl:inline text-[0.625rem] text-slate-400 font-medium leading-tight">
            System Automation Manager
          </span>
        </div>
      </div>

      {/* Center Zone: Unified Workspace Switcher (SAM Chat | Multi-Agent Room) */}
      {onChangeMainSection && (
        <div
          className={`flex items-center rounded-xl border p-0.5 gap-0.5 shadow-2xs flex-shrink-0 ${
            isDark
              ? 'border-slate-700/80 bg-[#0A0E15]'
              : 'border-slate-200 bg-slate-100/90'
          }`}
          role="tablist"
          aria-label="SAM Workspace Sections"
        >
          <button
            type="button"
            role="tab"
            aria-selected={mainSection === 'chat'}
            aria-label="SAM Chat"
            title="SAM Chat"
            onClick={() => onChangeMainSection('chat')}
            className={`relative flex items-center justify-center w-9 h-8 rounded-lg text-xs font-semibold transition-all duration-200 cursor-pointer btn-tactile ${
              mainSection === 'chat'
                ? 'bg-[#0e7490] text-white shadow-xs sam-keep-white'
                : isDark
                  ? 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/70'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white/70'
            }`}
          >
            <MessageSquare size={16} />
            {chatAskCount > 0 && mainSection !== 'chat' && (
              <span
                className="absolute -top-1 -right-1 px-1 min-w-[16px] h-4 flex items-center justify-center rounded-full bg-purple-600 text-white sam-keep-white text-[0.5625rem] font-bold animate-pulse"
                title="Pending question waiting in SAM Chat"
              >
                {chatAskCount}
              </span>
            )}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={mainSection === 'team_room'}
            aria-label="Multi-Agent Room"
            title="Multi-Agent Room"
            onClick={() => onChangeMainSection('team_room')}
            className={`relative flex items-center justify-center w-9 h-8 rounded-lg text-xs font-semibold transition-all duration-200 cursor-pointer btn-tactile ${
              mainSection === 'team_room'
                ? 'bg-gradient-to-r from-indigo-600 to-purple-600 text-white shadow-xs sam-keep-white'
                : isDark
                  ? 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/70'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white/70'
            }`}
          >
            <Users size={16} />
            {teamAskCount > 0 && mainSection !== 'team_room' && (
              <span
                className="absolute -top-1 -right-1 px-1 min-w-[16px] h-4 flex items-center justify-center rounded-full bg-purple-600 text-white sam-keep-white text-[0.5625rem] font-bold animate-pulse"
                title="Pending subagent question waiting in Multi-Agent Room"
              >
                {teamAskCount}
              </span>
            )}
          </button>
        </div>
      )}

      {/* Right Zone: Model Switcher + Unified Appearance + Account */}
      <div className="flex items-center gap-1.5 sm:gap-2 min-w-0 flex-shrink-0">
        <div className="relative min-w-0">
          <button
            type="button"
            data-model-switcher-anchor="true"
            onClick={() => setIsModelMenuOpen((prev) => !prev)}
            className={`h-8 flex items-center gap-1.5 px-2.5 rounded-xl text-xs font-medium transition-all duration-200 shadow-2xs cursor-pointer border btn-tactile max-w-[160px] sm:max-w-[230px] ${
              isModelMenuOpen
                ? isDark
                  ? 'border-cyan-400/70 bg-slate-800 ring-2 ring-cyan-500/25 text-slate-100'
                  : 'border-cyan-400 bg-white ring-2 ring-cyan-400/20 text-slate-900'
                : isDark
                  ? 'border-slate-700/80 bg-[#181C23] hover:bg-[#262A32] text-slate-200 hover:border-cyan-500/40'
                  : 'border-slate-200 bg-slate-50/80 hover:bg-white text-slate-700 hover:border-cyan-300'
            }`}
            title={`Active Model: ${activeProvider} / ${activeModel}${activeKeyLabel ? ` (${activeKeyLabel})` : ''} — Click to switch model directly`}
          >
            <span
              className={`w-2 h-2 rounded-full flex-shrink-0 ${
                activeProvider === 'local_gguf'
                  ? 'bg-amber-400'
                  : activeProvider === 'nvidia'
                  ? 'bg-emerald-400'
                  : activeProvider === 'openrouter'
                  ? 'bg-indigo-400'
                  : activeProvider === 'agentrouter'
                  ? 'bg-violet-400'
                  : 'bg-cyan-400'
              }`}
            />
            <span className="truncate font-mono text-[0.6875rem]">{modelShortName}</span>
            {activeKeyLabel && (
              <span
                className={`hidden md:inline-block max-w-[84px] truncate px-1.5 py-0.2 rounded text-[0.625rem] font-medium border ${
                  isDark
                    ? 'bg-slate-900 border-slate-700 text-slate-300'
                    : 'bg-white border-slate-200 text-slate-500'
                }`}
              >
                {activeKeyLabel}
              </span>
            )}
            <ChevronDown
              size={12}
              className={`flex-shrink-0 transition-transform duration-150 ${
                isDark ? 'text-slate-400' : 'text-slate-400'
              } ${isModelMenuOpen ? 'rotate-180' : ''}`}
            />
          </button>

          <ModelSwitcherMenu
            open={isModelMenuOpen}
            activeProvider={activeProvider}
            activeModel={activeModel}
            activeKeyLabel={activeKeyLabel}
            dark={isDark}
            onClose={() => setIsModelMenuOpen(false)}
            onConfigUpdated={onConfigUpdated}
            onOpenSettings={() => {
              if (onOpenConfig) onOpenConfig()
              else onOpenLab?.()
            }}
          />
        </div>

        {/* Single Unified Global Theme + Text Size Control */}
        <AppearancePopover compact />

        {accessState?.isAdmin && onOpenAdminPortal && (
          <button
            type="button"
            onClick={onOpenAdminPortal}
            title="Open Firebase Access Admin Portal"
            className={`w-8 h-8 rounded-xl border flex items-center justify-center transition cursor-pointer btn-tactile flex-shrink-0 ${
              isDark
                ? 'border-cyan-500/35 bg-cyan-950/40 hover:bg-cyan-950 text-cyan-300'
                : 'border-cyan-200 bg-cyan-50/70 hover:bg-cyan-100 text-[#0e7490]'
            }`}
          >
            <Shield size={14} />
          </button>
        )}

        {accessState?.email && onSignOutAccess && (
          <button
            type="button"
            onClick={onSignOutAccess}
            title={`Signed in as ${accessState.email} — Sign Out & Lock`}
            className={`w-8 h-8 rounded-xl border flex items-center justify-center transition cursor-pointer btn-tactile flex-shrink-0 ${
              isDark
                ? 'border-slate-700/80 bg-[#181C23] hover:bg-rose-950/50 hover:border-rose-500/40 text-slate-400 hover:text-rose-300'
                : 'border-slate-200 bg-slate-50 hover:bg-rose-50 hover:border-rose-200 text-slate-500 hover:text-rose-600'
            }`}
          >
            <LogOut size={14} />
          </button>
        )}
      </div>
    </header>
  )
}

export default Header
