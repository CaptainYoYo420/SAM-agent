import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Check, ChevronRight, Cpu, Globe, Key, RefreshCw, Settings2, Sparkles, Zap } from 'lucide-react'
import { AIProviderId, ProviderKeyProfile, SamConfig } from '../types'

const LOCAL_API = 'http://127.0.0.1:8765'

const PRESET_MODELS: Record<Exclude<AIProviderId, 'local_gguf'>, string[]> = {
  gemini: [
    'gemini-2.5-flash',
    'gemini-2.5-pro',
    'gemini-2.5-flash-lite',
    'gemini-3.5-flash',
    'gemini-3.8-flash',
  ],
  nvidia: [
    'meta/llama-3.3-70b-instruct',
    'deepseek-ai/deepseek-r1',
    'qwen/qwen2.5-72b-instruct',
  ],
  openrouter: [
    'anthropic/claude-3.5-sonnet',
    'openai/gpt-4o',
    'deepseek/deepseek-chat',
    'google/gemini-2.5-flash',
  ],
  agentrouter: ['gpt-6.1-sol', 'gpt-4o', 'o3-mini'],
}

const PROVIDER_LABELS: Record<AIProviderId, { label: string; emoji: string }> = {
  gemini: { label: 'Gemini', emoji: '🔹' },
  nvidia: { label: 'NVIDIA NIM', emoji: '🟢' },
  openrouter: { label: 'OpenRouter', emoji: '🌐' },
  agentrouter: { label: 'AgentRouter', emoji: '⚡' },
  local_gguf: { label: 'Local GGUF', emoji: '🖥️' },
}

interface LocalModelInfo {
  id: string
  name?: string
  size_human?: string
  installed?: boolean
}

interface ModelSwitcherMenuProps {
  open: boolean
  activeProvider: AIProviderId
  activeModel: string
  activeKeyLabel?: string
  dark?: boolean
  onClose: () => void
  onConfigUpdated?: (cfg: SamConfig) => void
  onOpenSettings?: () => void
}

export const ModelSwitcherMenu: React.FC<ModelSwitcherMenuProps> = ({
  open,
  activeProvider,
  activeModel,
  activeKeyLabel = '',
  dark = false,
  onClose,
  onConfigUpdated,
  onOpenSettings,
}) => {
  const containerRef = useRef<HTMLDivElement>(null)
  const [loading, setLoading] = useState(false)
  const [savingKey, setSavingKey] = useState<string | null>(null)
  const [config, setConfig] = useState<SamConfig>({})
  const [localModels, setLocalModels] = useState<LocalModelInfo[]>([])
  const [loadedLocalId, setLoadedLocalId] = useState('')
  const [customModel, setCustomModel] = useState('')
  const [customProfileId, setCustomProfileId] = useState('')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setErrorMsg(null)
    setLoading(true)

    const loadAll = async () => {
      try {
        const [cfgRes, localRes] = await Promise.allSettled([
          window.samAPI.getConfig(),
          fetch(`${LOCAL_API}/local-models/status`).then((r) => (r.ok ? r.json() : null)),
        ])
        if (cancelled) return

        if (cfgRes.status === 'fulfilled' && cfgRes.value?.success && cfgRes.value?.config) {
          const cfg = cfgRes.value.config
          setConfig(cfg)
          const profiles: ProviderKeyProfile[] = Array.isArray(cfg.keyProfiles) ? cfg.keyProfiles : []
          setCustomProfileId(
            cfg.activeKeyId ||
              profiles.find((p) => p.provider === (cfg.provider || activeProvider))?.id ||
              profiles[0]?.id ||
              ''
          )
        }

        if (localRes.status === 'fulfilled' && localRes.value) {
          const rawLlm: LocalModelInfo[] = Array.isArray(localRes.value?.models?.llm)
            ? localRes.value.models.llm
            : []
          setLocalModels(rawLlm.filter((m) => m && m.installed !== false))
          setLoadedLocalId(String(localRes.value?.loaded_model_id || ''))
        }
      } catch (err: any) {
        if (!cancelled) setErrorMsg(err?.message || 'Failed to load models')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    loadAll()

    const onDocDown = (e: MouseEvent) => {
      const target = e.target as Node | null
      if (!target) return
      // Keep open when clicking the anchor pill itself (parent handles toggle cleanly)
      if (containerRef.current && !containerRef.current.contains(target)) {
        const anchor = (target as HTMLElement)?.closest?.('[data-model-switcher-anchor="true"]')
        if (!anchor) onClose()
      }
    }
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('mousedown', onDocDown)
    document.addEventListener('keydown', onEsc)
    return () => {
      cancelled = true
      document.removeEventListener('mousedown', onDocDown)
      document.removeEventListener('keydown', onEsc)
    }
  }, [open, activeProvider, onClose])

  const effectiveProfiles = useMemo<ProviderKeyProfile[]>(() => {
    const raw: ProviderKeyProfile[] = Array.isArray(config.keyProfiles) ? config.keyProfiles : []
    if (raw.length > 0) return raw

    const fallback: ProviderKeyProfile[] = []
    if (config.geminiApiKey) {
      fallback.push({
        id: 'legacy_gemini',
        provider: 'gemini',
        label: 'Gemini Key',
        apiKey: config.geminiApiKey,
        models: [config.geminiModel || 'gemini-2.5-flash'],
      })
    }
    if (config.nvidiaApiKey) {
      fallback.push({
        id: 'legacy_nvidia',
        provider: 'nvidia',
        label: 'NVIDIA Key',
        apiKey: config.nvidiaApiKey,
        baseUrl: config.nvidiaBaseUrl || 'https://integrate.api.nvidia.com/v1',
        models: [config.nvidiaModel || 'meta/llama-3.3-70b-instruct'],
      })
    }
    if (config.openrouterApiKey) {
      fallback.push({
        id: 'legacy_openrouter',
        provider: 'openrouter',
        label: 'OpenRouter Key',
        apiKey: config.openrouterApiKey,
        baseUrl: config.openrouterBaseUrl || 'https://openrouter.ai/api/v1',
        models: [config.openrouterModel || 'anthropic/claude-3.5-sonnet'],
      })
    }
    if (config.agentrouterApiKey) {
      fallback.push({
        id: 'legacy_agentrouter',
        provider: 'agentrouter',
        label: 'AgentRouter Key',
        apiKey: config.agentrouterApiKey,
        baseUrl: config.agentrouterBaseUrl || 'https://agentrouter.org/v1/responses',
        models: [config.agentrouterModel || 'gpt-6.1-sol'],
      })
    }
    return fallback
  }, [config])

  const applyCloudSelection = async (profile: ProviderKeyProfile, modelId: string) => {
    const cleanModel = modelId.trim()
    if (!cleanModel || savingKey) return
    const opKey = `${profile.id}:${cleanModel}`
    setSavingKey(opKey)
    setErrorMsg(null)
    try {
      const nextCfg: SamConfig = {
        ...config,
        provider: profile.provider,
        model: cleanModel,
        apiKey: profile.apiKey || config.apiKey || '',
        activeKeyId: profile.id.startsWith('legacy_') ? '' : profile.id,
      }
      if (profile.provider === 'gemini') {
        nextCfg.geminiModel = cleanModel
        if (profile.apiKey) nextCfg.geminiApiKey = profile.apiKey
      } else if (profile.provider === 'nvidia') {
        nextCfg.nvidiaModel = cleanModel
        if (profile.apiKey) nextCfg.nvidiaApiKey = profile.apiKey
        if (profile.baseUrl) nextCfg.nvidiaBaseUrl = profile.baseUrl
      } else if (profile.provider === 'openrouter') {
        nextCfg.openrouterModel = cleanModel
        if (profile.apiKey) nextCfg.openrouterApiKey = profile.apiKey
        if (profile.baseUrl) nextCfg.openrouterBaseUrl = profile.baseUrl
      } else if (profile.provider === 'agentrouter') {
        nextCfg.agentrouterModel = cleanModel
        if (profile.apiKey) nextCfg.agentrouterApiKey = profile.apiKey
        if (profile.baseUrl) nextCfg.agentrouterBaseUrl = profile.baseUrl
      }

      const res = await window.samAPI.updateConfig(nextCfg)
      if (res && res.success === false) {
        throw new Error(res.error || 'Failed to update model config')
      }
      setConfig(nextCfg)
      onConfigUpdated?.(nextCfg)
      onClose()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to switch model')
    } finally {
      setSavingKey(null)
    }
  }

  const applyLocalSelection = async (localModelId: string) => {
    const cleanId = localModelId.trim()
    if (!cleanId || savingKey) return
    setSavingKey(`local:${cleanId}`)
    setErrorMsg(null)
    try {
      const nextCfg: SamConfig = {
        ...config,
        provider: 'local_gguf',
        model: cleanId,
        localModel: cleanId,
        apiKey: 'local',
        activeKeyId: '',
      }
      const res = await window.samAPI.updateConfig(nextCfg)
      if (res && res.success === false) {
        throw new Error(res.error || 'Failed to switch local model')
      }
      setConfig(nextCfg)
      onConfigUpdated?.(nextCfg)
      onClose()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to switch local model')
    } finally {
      setSavingKey(null)
    }
  }

  if (!open) return null

  const activeProfId = config.activeKeyId || ''
  const customTargetProfile =
    effectiveProfiles.find((p) => p.id === customProfileId) ||
    effectiveProfiles.find((p) => p.provider === activeProvider) ||
    effectiveProfiles[0]

  return (
    <div
      ref={containerRef}
      className={`sam-popover-enter absolute right-0 top-full mt-2 w-[380px] max-w-[92vw] rounded-2xl border shadow-2xl z-50 overflow-hidden ${
        dark
          ? 'border-slate-700/80 bg-[#0F141B] text-slate-100 shadow-black/65'
          : 'border-slate-200 bg-white text-slate-900 shadow-slate-900/15'
      }`}
    >
      {/* Header */}
      <div
        className={`flex items-center justify-between px-3.5 py-2.5 border-b ${
          dark ? 'border-zinc-800 bg-zinc-950/60' : 'border-slate-100 bg-slate-50/80'
        }`}
      >
        <div className="min-w-0">
          <div className="text-[11px] font-bold uppercase tracking-wider text-cyan-600 flex items-center gap-1.5">
            <Sparkles className="w-3 h-3" />
            Quick Model Switcher
          </div>
          <div className={`text-[11px] truncate mt-0.5 ${dark ? 'text-zinc-400' : 'text-slate-500'}`}>
            Active: <span className="font-mono font-semibold">{activeModel}</span>
            {activeKeyLabel ? ` (${activeKeyLabel})` : ''}
          </div>
        </div>
        {loading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-cyan-600 shrink-0" />}
      </div>

      {/* Scrollable Body */}
      <div className="max-h-[420px] overflow-y-auto p-3 space-y-3">
        {errorMsg && (
          <div className="text-[11px] px-2.5 py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-600">
            {errorMsg}
          </div>
        )}

        {/* Cloud Key Profiles */}
        <div className="space-y-2">
          <div className="flex items-center justify-between px-1">
            <span className={`text-[10px] font-bold uppercase tracking-wider flex items-center gap-1 ${dark ? 'text-zinc-400' : 'text-slate-500'}`}>
              <Globe className="w-3 h-3" /> Cloud Key Profiles
            </span>
          </div>

          {effectiveProfiles.length === 0 ? (
            <div
              className={`rounded-xl border border-dashed p-3 text-center text-[11.5px] ${
                dark ? 'border-zinc-700 text-zinc-400' : 'border-slate-200 text-slate-500'
              }`}
            >
              No cloud API key profiles configured yet.
            </div>
          ) : (
            effectiveProfiles.map((prof) => {
              const pMeta = PROVIDER_LABELS[prof.provider] || { label: prof.provider, emoji: '🔹' }
              const basePresets =
                prof.provider !== 'local_gguf' ? PRESET_MODELS[prof.provider] || [] : []
              const mergedModels = Array.from(
                new Set([...(Array.isArray(prof.models) ? prof.models : []), ...basePresets])
              ).filter(Boolean)

              const isProfileActive =
                activeProvider === prof.provider &&
                (!activeProfId || activeProfId === prof.id || prof.id.startsWith('legacy_'))

              return (
                <div
                  key={prof.id}
                  className={`rounded-xl border p-2.5 space-y-2 transition-colors ${
                    isProfileActive
                      ? dark
                        ? 'border-cyan-500/45 bg-cyan-950/20'
                        : 'border-cyan-300 bg-cyan-50/40'
                      : dark
                        ? 'border-zinc-800 bg-zinc-950/40'
                        : 'border-slate-200 bg-slate-50/50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="text-xs">{pMeta.emoji}</span>
                      <span className="text-[12px] font-semibold truncate">{prof.label || pMeta.label}</span>
                      <span
                        className={`text-[9.5px] px-1.5 py-0.5 rounded font-semibold uppercase ${
                          dark ? 'bg-zinc-800 text-zinc-300' : 'bg-white text-slate-500 border border-slate-200'
                        }`}
                      >
                        {pMeta.label}
                      </span>
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 text-[10px] font-medium shrink-0 ${
                        prof.apiKey ? 'text-emerald-600' : 'text-amber-600'
                      }`}
                    >
                      <Key className="w-2.5 h-2.5" />
                      {prof.apiKey ? 'Key ready' : 'Missing key'}
                    </span>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {mergedModels.slice(0, 8).map((mdl) => {
                      const isCurrent =
                        isProfileActive && activeModel === mdl
                      const isBusy = savingKey === `${prof.id}:${mdl}`
                      return (
                        <button
                          key={mdl}
                          type="button"
                          disabled={Boolean(savingKey)}
                          onClick={() => applyCloudSelection(prof, mdl)}
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-[11px] font-mono transition cursor-pointer ${
                            isCurrent
                              ? 'border-cyan-600 bg-[#0e7490] text-white sam-keep-white shadow-xs'
                              : dark
                                ? 'border-zinc-700 bg-zinc-900 text-zinc-200 hover:border-cyan-500/60 hover:bg-zinc-800'
                                : 'border-slate-200 bg-white text-slate-700 hover:border-cyan-400 hover:bg-cyan-50/60'
                          }`}
                        >
                          {isCurrent && <Check className="w-3 h-3 shrink-0" />}
                          <span className="truncate max-w-[200px]">{mdl}</span>
                          {isBusy && <RefreshCw className="w-2.5 h-2.5 animate-spin ml-0.5" />}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )
            })
          )}

          {/* Quick Custom Model Input */}
          {customTargetProfile && (
            <div
              className={`rounded-xl border p-2 flex items-center gap-1.5 ${
                dark ? 'border-zinc-800 bg-zinc-950/50' : 'border-slate-200 bg-slate-50/70'
              }`}
            >
              {effectiveProfiles.length > 1 && (
                <select
                  value={customTargetProfile.id}
                  onChange={(e) => setCustomProfileId(e.target.value)}
                  className={`max-w-[105px] rounded-lg border px-1.5 py-1 text-[10.5px] font-medium outline-none ${
                    dark
                      ? 'border-zinc-700 bg-zinc-900 text-zinc-200'
                      : 'border-slate-200 bg-white text-slate-700'
                  }`}
                >
                  {effectiveProfiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label || p.provider}
                    </option>
                  ))}
                </select>
              )}
              <input
                type="text"
                value={customModel}
                onChange={(e) => setCustomModel(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && customModel.trim()) {
                    e.preventDefault()
                    applyCloudSelection(customTargetProfile, customModel)
                  }
                }}
                placeholder="Custom model ID..."
                className={`flex-1 min-w-0 rounded-lg border px-2 py-1 text-[11px] font-mono outline-none ${
                  dark
                    ? 'border-zinc-700 bg-zinc-900 text-zinc-100 placeholder-zinc-500 focus:border-cyan-500'
                    : 'border-slate-200 bg-white text-slate-900 placeholder-slate-400 focus:border-cyan-500'
                }`}
              />
              <button
                type="button"
                disabled={!customModel.trim() || Boolean(savingKey)}
                onClick={() => applyCloudSelection(customTargetProfile, customModel)}
                className="px-2.5 py-1 rounded-lg bg-[#0e7490] hover:bg-[#155e75] disabled:opacity-45 text-white sam-keep-white text-[11px] font-semibold cursor-pointer inline-flex items-center gap-1 shrink-0"
              >
                <Zap className="w-3 h-3" />
                Use
              </button>
            </div>
          )}
        </div>

        {/* Local GGUF Offline Models */}
        <div className="space-y-1.5 pt-1 border-t border-slate-200/70">
          <div className="flex items-center justify-between px-1">
            <span className={`text-[10px] font-bold uppercase tracking-wider flex items-center gap-1 ${dark ? 'text-zinc-400' : 'text-slate-500'}`}>
              <Cpu className="w-3 h-3" /> Local Offline Models (GGUF)
            </span>
          </div>

          {localModels.length === 0 ? (
            <div
              className={`rounded-xl border border-dashed px-3 py-2 text-[11px] ${
                dark ? 'border-zinc-700 text-zinc-400' : 'border-slate-200 text-slate-500'
              }`}
            >
              No local GGUF models downloaded yet. Download models in Settings → Local Models.
            </div>
          ) : (
            <div className="space-y-1">
              {localModels.map((m) => {
                const isCurrent = activeProvider === 'local_gguf' && activeModel === m.id
                const isLoaded = loadedLocalId === m.id
                return (
                  <button
                    key={m.id}
                    type="button"
                    disabled={Boolean(savingKey)}
                    onClick={() => applyLocalSelection(m.id)}
                    className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl border text-left transition cursor-pointer ${
                      isCurrent
                        ? 'border-cyan-600 bg-[#0e7490] text-white sam-keep-white shadow-xs'
                        : dark
                          ? 'border-zinc-800 bg-zinc-950/40 text-zinc-200 hover:border-cyan-500/50 hover:bg-zinc-800'
                          : 'border-slate-200 bg-slate-50/70 text-slate-800 hover:border-cyan-400 hover:bg-cyan-50/40'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-xs">🖥️</span>
                      <div className="min-w-0">
                        <div className="text-[11.5px] font-semibold truncate">{m.name || m.id}</div>
                        <div className={`text-[10px] font-mono truncate ${isCurrent ? 'text-cyan-100 sam-keep-white' : 'text-slate-400'}`}>
                          {m.id}{m.size_human ? ` • ${m.size_human}` : ''}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {isLoaded && (
                        <span
                          className={`text-[9.5px] px-1.5 py-0.5 rounded font-semibold ${
                            isCurrent ? 'bg-white/20 text-white sam-keep-white' : 'bg-emerald-500/15 text-emerald-600'
                          }`}
                        >
                          Loaded
                        </span>
                      )}
                      {isCurrent && <Check className="w-3.5 h-3.5 shrink-0" />}
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Footer */}
      {onOpenSettings && (
        <div
          className={`px-3 py-2 border-t ${
            dark ? 'border-zinc-800 bg-zinc-950/70' : 'border-slate-100 bg-slate-50/80'
          }`}
        >
          <button
            type="button"
            onClick={() => {
              onClose()
              onOpenSettings()
            }}
            className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-[11.5px] font-medium transition cursor-pointer ${
              dark
                ? 'text-zinc-300 hover:bg-zinc-800 hover:text-white'
                : 'text-slate-600 hover:bg-slate-200/70 hover:text-slate-900'
            }`}
          >
            <span className="flex items-center gap-1.5">
              <Settings2 className="w-3.5 h-3.5 text-cyan-600" />
              Manage API Keys, Failover & Downloads (Lab)
            </span>
            <ChevronRight className="w-3.5 h-3.5 opacity-60" />
          </button>
        </div>
      )}
    </div>
  )
}
