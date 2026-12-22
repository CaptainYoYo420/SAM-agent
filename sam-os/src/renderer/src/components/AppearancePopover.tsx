import React, { useEffect, useRef, useState } from 'react'
import { Monitor, Moon, RotateCcw, Sun, Type } from 'lucide-react'
import {
  SAM_TEXT_SCALE_MAX,
  SAM_TEXT_SCALE_MIN,
  SAM_TEXT_SCALE_PRESETS,
  SamThemePreference,
  useSamTheme,
  useSamTypographyScale,
} from '../utils/samTheme'

interface AppearancePopoverProps {
  compact?: boolean
}

export const AppearancePopover: React.FC<AppearancePopoverProps> = ({ compact = false }) => {
  const { theme, preference, setTheme } = useSamTheme()
  const { scale, percentage, setScale, resetScale } = useSamTypographyScale()
  const [open, setOpen] = useState(false)
  const popoverRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const isDark = theme === 'dark'

  useEffect(() => {
    if (!open) return
    const handleOutside = (e: MouseEvent) => {
      const t = e.target as Node | null
      if (!t) return
      if (popoverRef.current?.contains(t) || triggerRef.current?.contains(t)) return
      setOpen(false)
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [open])

  const ThemeIcon = preference === 'system' ? Monitor : isDark ? Moon : Sun

  return (
    <div className="relative flex-shrink-0">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-label="Global Appearance and Text Size"
        title={`Appearance — Theme: ${preference} (${theme}) · Text: ${percentage}%`}
        className={`h-8 rounded-xl border px-2.5 flex items-center gap-1.5 text-xs font-medium cursor-pointer transition-all btn-tactile ${
          open
            ? isDark
              ? 'border-cyan-400/60 bg-slate-800 text-cyan-200 ring-2 ring-cyan-500/25'
              : 'border-cyan-400 bg-white text-cyan-800 ring-2 ring-cyan-500/20'
            : isDark
              ? 'border-slate-700/80 bg-slate-900/90 hover:bg-slate-800 text-slate-200 hover:border-cyan-500/40'
              : 'border-slate-200 bg-slate-50/90 hover:bg-white text-slate-700 hover:border-cyan-300'
        }`}
      >
        <ThemeIcon size={14} className={isDark ? 'text-cyan-300' : 'text-[#0e7490]'} />
        {!compact && (
          <span className="hidden lg:inline text-[0.75rem] font-semibold">
            {isDark ? 'Dark' : 'Light'}
          </span>
        )}
        <span
          className={`text-[0.6875rem] font-mono px-1.5 py-0.2 rounded-md border ${
            isDark
              ? 'bg-slate-950/70 border-slate-700/80 text-slate-300'
              : 'bg-white border-slate-200 text-slate-500'
          }`}
        >
          Aa {percentage}%
        </span>
      </button>

      {open && (
        <div
          ref={popoverRef}
          className={`sam-popover-enter absolute right-0 top-full mt-2 w-[300px] max-w-[92vw] rounded-2xl border shadow-2xl z-50 p-3.5 space-y-3.5 ${
            isDark
              ? 'border-slate-700/80 bg-[#0F141B] text-slate-100 shadow-black/65'
              : 'border-slate-200 bg-white text-slate-900 shadow-slate-900/15'
          }`}
        >
          {/* Global Theme Section */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className={`text-[0.6875rem] font-bold uppercase tracking-wider ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>
                Whole-App Theme
              </span>
              <span className={`text-[0.6875rem] font-mono ${isDark ? 'text-cyan-300' : 'text-[#0e7490]'}`}>
                Synced everywhere
              </span>
            </div>
            <div
              className={`grid grid-cols-3 gap-1 p-1 rounded-xl border ${
                isDark ? 'border-slate-800 bg-[#0A0E15]' : 'border-slate-200 bg-slate-100/80'
              }`}
              role="group"
              aria-label="Global Theme Mode"
            >
              {(
                [
                  ['system', 'System', Monitor],
                  ['light', 'Light', Sun],
                  ['dark', 'Dark', Moon],
                ] as Array<[SamThemePreference, string, any]>
              ).map(([prefVal, label, Icon]) => {
                const active = preference === prefVal
                return (
                  <button
                    key={prefVal}
                    type="button"
                    onClick={() => setTheme(prefVal)}
                    className={`py-1.5 px-2 rounded-lg text-[0.75rem] font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-all btn-tactile ${
                      active
                        ? 'bg-[#0e7490] text-white sam-keep-white shadow-xs'
                        : isDark
                          ? 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/70'
                          : 'text-slate-600 hover:text-slate-900 hover:bg-white/70'
                    }`}
                  >
                    <Icon size={13} />
                    <span>{label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className={`border-t ${isDark ? 'border-slate-800' : 'border-slate-100'}`} />

          {/* Global Text Size Scaling Section */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span
                className={`text-[0.6875rem] font-bold uppercase tracking-wider flex items-center gap-1 ${
                  isDark ? 'text-slate-400' : 'text-slate-500'
                }`}
              >
                <Type size={12} /> Text Size
              </span>
              <div className="flex items-center gap-1.5">
                <span className={`text-[0.75rem] font-mono font-semibold ${isDark ? 'text-cyan-300' : 'text-[#0e7490]'}`}>
                  {percentage}%
                </span>
                {percentage !== 100 && (
                  <button
                    type="button"
                    onClick={resetScale}
                    title="Reset text size to 100%"
                    className={`p-1 rounded-md cursor-pointer transition ${
                      isDark ? 'text-slate-400 hover:text-white hover:bg-slate-800' : 'text-slate-400 hover:text-slate-800 hover:bg-slate-100'
                    }`}
                  >
                    <RotateCcw size={11} />
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-4 gap-1.5">
              {SAM_TEXT_SCALE_PRESETS.map((preset) => {
                const isActive = Math.abs(scale - preset.scale) < 0.015
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => setScale(preset.scale)}
                    title={preset.title}
                    className={`py-1.5 rounded-lg border text-center cursor-pointer transition-all btn-tactile ${
                      isActive
                        ? 'border-cyan-500 bg-[#0e7490] text-white sam-keep-white shadow-xs'
                        : isDark
                          ? 'border-slate-800 bg-[#181C23] text-slate-300 hover:border-slate-600'
                          : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-cyan-300'
                    }`}
                  >
                    <div className="text-[0.75rem] font-bold leading-none">{preset.label}</div>
                    <div
                      className={`text-[0.625rem] mt-0.5 font-mono ${
                        isActive ? 'text-cyan-100 sam-keep-white' : isDark ? 'text-slate-500' : 'text-slate-400'
                      }`}
                    >
                      {Math.round(preset.scale * 100)}%
                    </div>
                  </button>
                )
              })}
            </div>

            <div className="pt-1 flex items-center gap-2.5">
              <span className={`text-[0.6875rem] font-semibold ${isDark ? 'text-slate-500' : 'text-slate-400'}`}>A</span>
              <input
                type="range"
                min={Math.round(SAM_TEXT_SCALE_MIN * 100)}
                max={Math.round(SAM_TEXT_SCALE_MAX * 100)}
                step={2}
                value={percentage}
                onChange={(e) => setScale(Number(e.target.value) / 100)}
                aria-label="Adjust global text size percentage"
                className="flex-1 accent-cyan-500 cursor-pointer h-1.5"
              />
              <span className={`text-[0.9375rem] font-bold ${isDark ? 'text-slate-200' : 'text-slate-700'}`}>A</span>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
