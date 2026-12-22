import { useCallback, useEffect, useState } from 'react'

export type SamTheme = 'dark' | 'light'
export type SamThemePreference = 'system' | 'dark' | 'light'
export type SubagentThemePreference = 'sync' | 'dark' | 'light'

export const SAM_THEME_STORAGE_KEY = 'sam_ui_theme'
export const SAM_TEXT_SCALE_STORAGE_KEY = 'sam_ui_text_scale'
const SAM_THEME_EVENT = 'sam-theme-change'
const SAM_TEXT_SCALE_EVENT = 'sam-text-scale-change'

export const SAM_TEXT_SCALE_MIN = 0.85
export const SAM_TEXT_SCALE_MAX = 1.3
export const SAM_TEXT_SCALE_DEFAULT = 1.0

export const SAM_TEXT_SCALE_PRESETS = [
  { id: 'compact', label: 'S', title: 'Compact (90%)', scale: 0.9 },
  { id: 'default', label: 'M', title: 'Default (100%)', scale: 1.0 },
  { id: 'comfortable', label: 'L', title: 'Comfortable (112%)', scale: 1.12 },
  { id: 'large', label: 'XL', title: 'Large (125%)', scale: 1.25 },
] as const

/** Detect the current OS/system color scheme ('dark' | 'light'). */
export function getSystemSamTheme(): SamTheme {
  try {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
    }
  } catch {}
  return 'dark'
}

/** Read persisted theme preference ('system' | 'dark' | 'light', defaulting to 'system'). */
export function getStoredSamThemePreference(): SamThemePreference {
  try {
    const val = window.localStorage.getItem(SAM_THEME_STORAGE_KEY)
    if (val === 'light' || val === 'dark' || val === 'system') return val
    return 'system'
  } catch {
    return 'system'
  }
}

export function resolveSamTheme(pref: SamThemePreference): SamTheme {
  return pref === 'system' ? getSystemSamTheme() : pref
}

/** Read resolved Dark/Light theme for initial render (follows system when unset or 'system'). */
export function getStoredSamTheme(): SamTheme {
  return resolveSamTheme(getStoredSamThemePreference())
}

/** Persist and broadcast unified System/Dark/Light preference across all Electron BrowserWindows. */
export function setStoredSamTheme(pref: SamThemePreference): void {
  try {
    window.localStorage.setItem(SAM_THEME_STORAGE_KEY, pref)
  } catch {}
  const resolved = resolveSamTheme(pref)
  try {
    document.documentElement.dataset.samTheme = resolved
    document.documentElement.style.colorScheme = resolved
    window.dispatchEvent(new CustomEvent<SamThemePreference>(SAM_THEME_EVENT, { detail: pref }))
  } catch {}
}

/** Clamp text scale to safe desktop bounds [0.85, 1.30] rounded to 2 decimals. */
export function clampSamTextScale(raw: number): number {
  if (!Number.isFinite(raw)) return SAM_TEXT_SCALE_DEFAULT
  const clamped = Math.min(SAM_TEXT_SCALE_MAX, Math.max(SAM_TEXT_SCALE_MIN, raw))
  return Math.round(clamped * 100) / 100
}

export function getStoredSamTextScale(): number {
  try {
    const raw = window.localStorage.getItem(SAM_TEXT_SCALE_STORAGE_KEY)
    if (!raw) return SAM_TEXT_SCALE_DEFAULT
    return clampSamTextScale(parseFloat(raw))
  } catch {
    return SAM_TEXT_SCALE_DEFAULT
  }
}

export function applySamTextScaleToDocument(scale: number): void {
  const safe = clampSamTextScale(scale)
  try {
    document.documentElement.style.setProperty('--sam-text-scale', String(safe))
    document.documentElement.style.fontSize = `${Math.round(safe * 1600) / 100}px`
  } catch {}
}

export function setStoredSamTextScale(scale: number): void {
  const safe = clampSamTextScale(scale)
  try {
    window.localStorage.setItem(SAM_TEXT_SCALE_STORAGE_KEY, String(safe))
  } catch {}
  applySamTextScaleToDocument(safe)
  try {
    window.dispatchEvent(new CustomEvent<number>(SAM_TEXT_SCALE_EVENT, { detail: safe }))
  } catch {}
}

// Apply theme + text scale synchronously at module evaluation to avoid first-paint flicker
if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  const initTheme = getStoredSamTheme()
  document.documentElement.dataset.samTheme = initTheme
  document.documentElement.style.colorScheme = initTheme
  applySamTextScaleToDocument(getStoredSamTextScale())
}

/**
 * Shared System/Dark/Light whole-app theme state synchronized live across
 * OS `prefers-color-scheme`, localStorage across Electron windows, and header toggles.
 */
export function useSamTheme() {
  const [preference, setPreferenceState] = useState<SamThemePreference>(() =>
    getStoredSamThemePreference()
  )
  const [systemTheme, setSystemTheme] = useState<SamTheme>(() => getSystemSamTheme())

  const theme: SamTheme = preference === 'system' ? systemTheme : preference

  useEffect(() => {
    document.documentElement.dataset.samTheme = theme
    document.documentElement.style.colorScheme = theme
  }, [theme])

  useEffect(() => {
    const mq =
      typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null

    const onMediaChange = (e: MediaQueryListEvent) => {
      setSystemTheme(e.matches ? 'dark' : 'light')
    }

    const onCustom = (e: Event) => {
      const next = (e as CustomEvent<SamThemePreference>).detail
      if (next === 'light' || next === 'dark' || next === 'system') {
        setPreferenceState(next)
      }
    }

    const onStorage = (e: StorageEvent) => {
      if (e.key === SAM_THEME_STORAGE_KEY) {
        const val = e.newValue
        setPreferenceState(val === 'light' || val === 'dark' || val === 'system' ? val : 'system')
      }
    }

    mq?.addEventListener?.('change', onMediaChange)
    window.addEventListener(SAM_THEME_EVENT, onCustom)
    window.addEventListener('storage', onStorage)
    return () => {
      mq?.removeEventListener?.('change', onMediaChange)
      window.removeEventListener(SAM_THEME_EVENT, onCustom)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const setTheme = useCallback((next: SamThemePreference) => {
    setPreferenceState(next)
    setStoredSamTheme(next)
  }, [])

  const toggleTheme = useCallback(() => {
    const next: SamThemePreference = theme === 'dark' ? 'light' : 'dark'
    setPreferenceState(next)
    setStoredSamTheme(next)
  }, [theme])

  return {
    theme,
    preference,
    systemTheme,
    isLight: theme === 'light',
    setTheme,
    toggleTheme,
  }
}

/**
 * Shared whole-app typography scale hook (`85%` to `130%`) synced across all windows.
 */
export function useSamTypographyScale() {
  const [scale, setScaleState] = useState<number>(() => getStoredSamTextScale())

  useEffect(() => {
    applySamTextScaleToDocument(scale)
  }, [scale])

  useEffect(() => {
    const onCustom = (e: Event) => {
      const next = clampSamTextScale(Number((e as CustomEvent<number>).detail))
      setScaleState(next)
    }
    const onStorage = (e: StorageEvent) => {
      if (e.key === SAM_TEXT_SCALE_STORAGE_KEY) {
        const val = e.newValue ? clampSamTextScale(parseFloat(e.newValue)) : SAM_TEXT_SCALE_DEFAULT
        setScaleState(val)
      }
    }
    window.addEventListener(SAM_TEXT_SCALE_EVENT, onCustom)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(SAM_TEXT_SCALE_EVENT, onCustom)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const setScale = useCallback((next: number) => {
    const safe = clampSamTextScale(next)
    setScaleState(safe)
    setStoredSamTextScale(safe)
  }, [])

  const resetScale = useCallback(() => {
    setScaleState(SAM_TEXT_SCALE_DEFAULT)
    setStoredSamTextScale(SAM_TEXT_SCALE_DEFAULT)
  }, [])

  return {
    scale,
    percentage: Math.round(scale * 100),
    setScale,
    resetScale,
  }
}

/** Unified compatibility alias forwarding Subagent views strictly to the global whole-app theme. */
export function useSubagentTheme() {
  const { theme, preference, isLight, setTheme } = useSamTheme()
  const setPreference = useCallback(
    (next: SubagentThemePreference) => {
      setTheme(next === 'sync' ? 'system' : next)
    },
    [setTheme]
  )
  return {
    preference: (preference === 'system' ? 'sync' : preference) as SubagentThemePreference,
    effectiveTheme: theme,
    isLight,
    setPreference,
  }
}
