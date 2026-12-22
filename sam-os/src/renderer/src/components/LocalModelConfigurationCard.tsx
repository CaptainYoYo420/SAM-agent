import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  Cpu,
  HardDrive,
  Download,
  Trash2,
  Play,
  Square,
  RefreshCw,
  Search,
  Sparkles,
  GitBranch,
  Bot,
  CheckCircle2,
  AlertTriangle,
  Zap,
  X,
  Save,
} from 'lucide-react'
import { AIProviderId } from '../types'

const LOCAL_API = 'http://127.0.0.1:8765'

export interface LocalModelEntry {
  id: string
  repo_id: string
  filename: string
  model_type: 'decision' | 'llm' | 'extractor'
  engine?: 'gguf' | 'gliner'
  label: string
  file_path: string
  size_bytes: number
  quant: string
  exists?: boolean
}

export interface LocalRuntimeConfig {
  executionMode: 'auto' | 'gpu' | 'cpu'
  gpuLayers: number
  contextSize: number
  kvCacheType: 'q8_0' | 'q4_0' | 'f16'
  flashAttn: boolean
  threads: number
  hfToken: string
  defaultDecisionModelId: string
  defaultLlmModelId: string
  defaultExtractorModelId: string
  multiModelEnabled: boolean
  maxLoadedModels: number
}

interface LoadedModelInfo {
  id: string
  label: string
  model_type: 'decision' | 'llm' | 'extractor'
  engine: 'gguf' | 'gliner'
  backend: string
  size_bytes: number
  gpu_layers: number
  context_size: number
  loaded_at: number
}

interface CatalogPreset {
  id: string
  model_type: 'decision' | 'llm' | 'extractor'
  engine?: 'gguf' | 'gliner'
  label: string
  repo_id: string
  filename: string
  quant: string
  approx_size_gb: number
  recommended_for: string
}

interface HfRepoFile {
  filename: string
  size_bytes: number
  size_gb: number
  quant: string
  engine?: 'gguf' | 'gliner'
  recommended: boolean
}

interface DownloadJob {
  download_id: string
  repo_id: string
  filename: string
  model_type: 'decision' | 'llm' | 'extractor'
  label: string
  status: 'starting' | 'downloading' | 'completed' | 'failed' | 'cancelled'
  progress_pct: number
  downloaded_bytes: number
  total_bytes: number
  error?: string | null
  model_id?: string
}

interface HardwareInfo {
  cpu_cores: number
  ram_total_gb: number
  ram_available_gb: number
  has_nvidia_gpu: boolean
  gpus: Array<{ name: string; vram_total_mb: number; vram_free_mb: number; driver_version: string }>
  cuda_version?: string
  engine_kind?: string
  native_cuda_installed?: boolean
  native_cpu_installed?: boolean
  llama_cpp_installed: boolean
  llama_cpp_version: string
  llama_cpp_gpu_offload: boolean
  cuda_offload_ready: boolean
  needs_cuda_engine_build: boolean
  resolved_backend: string
}

interface EngineInstallJob {
  job_id: string
  variant: 'cuda' | 'cpu'
  status: 'starting' | 'downloading' | 'extracting' | 'completed' | 'failed'
  stage: string
  progress_pct: number
  downloaded_bytes: number
  total_bytes: number
  tag?: string
  cuda_version?: string
  error?: string | null
}

interface LocalModelConfigurationCardProps {
  activeProvider: AIProviderId
  activeLocalModel: string
  onUseLocalLlmForChat: (modelId: string) => void
  onModelsChanged?: (
    llmModels: LocalModelEntry[],
    decisionModels: LocalModelEntry[],
    extractorModels: LocalModelEntry[]
  ) => void
}

function fmtBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 MB'
  const gb = bytes / (1024 ** 3)
  if (gb >= 1) return `${gb.toFixed(2)} GB`
  return `${(bytes / (1024 ** 2)).toFixed(0)} MB`
}

async function parseApiJson(res: Response): Promise<any> {
  const txt = await res.text()
  try {
    return txt ? JSON.parse(txt) : {}
  } catch {
    return { detail: txt || `HTTP ${res.status} ${res.statusText}` }
  }
}

export const LocalModelConfigurationCard: React.FC<LocalModelConfigurationCardProps> = ({
  activeProvider,
  activeLocalModel,
  onUseLocalLlmForChat,
  onModelsChanged,
}) => {
  const [modelTab, setModelTab] = useState<'llm' | 'decision' | 'extractor'>('llm')
  const [hardware, setHardware] = useState<HardwareInfo | null>(null)
  const [runtimeCfg, setRuntimeCfg] = useState<LocalRuntimeConfig>({
    executionMode: 'auto',
    gpuLayers: -1,
    contextSize: 4096,
    kvCacheType: 'q8_0',
    flashAttn: true,
    threads: 0,
    hfToken: '',
    defaultDecisionModelId: '',
    defaultLlmModelId: '',
    defaultExtractorModelId: '',
    multiModelEnabled: false,
    maxLoadedModels: 3,
  })
  const [decisionModels, setDecisionModels] = useState<LocalModelEntry[]>([])
  const [llmModels, setLlmModels] = useState<LocalModelEntry[]>([])
  const [extractorModels, setExtractorModels] = useState<LocalModelEntry[]>([])
  const [downloads, setDownloads] = useState<DownloadJob[]>([])
  const [loadedModelId, setLoadedModelId] = useState('')
  const [loadedBackend, setLoadedBackend] = useState('')
  const [loadedExtractorId, setLoadedExtractorId] = useState('')
  const [loadedExtractorDevice, setLoadedExtractorDevice] = useState('')
  const [loadedModels, setLoadedModels] = useState<LoadedModelInfo[]>([])
  const [loadedTotalSizeBytes, setLoadedTotalSizeBytes] = useState(0)
  const [selectedPoolIds, setSelectedPoolIds] = useState<string[]>([])
  const [loadingPool, setLoadingPool] = useState(false)
  const [catalogDecision, setCatalogDecision] = useState<CatalogPreset[]>([])
  const [catalogLlm, setCatalogLlm] = useState<CatalogPreset[]>([])
  const [catalogExtractor, setCatalogExtractor] = useState<CatalogPreset[]>([])

  const [repoInput, setRepoInput] = useState('')
  const [inspecting, setInspecting] = useState(false)
  const [inspectedRepo, setInspectedRepo] = useState<string>('')
  const [inspectedFiles, setInspectedFiles] = useState<HfRepoFile[]>([])
  const [suggestedRepos, setSuggestedRepos] = useState<Array<{ id: string; downloads: number; likes: number; pipeline_tag?: string }>>([])
  const [glinerCrossOffer, setGlinerCrossOffer] = useState<{ repo_id: string; size_bytes: number } | null>(null)
  const [loadingModelId, setLoadingModelId] = useState('')
  const [savingSettings, setSavingSettings] = useState(false)
  const [installingCuda, setInstallingCuda] = useState(false)
  const [engineInstallJob, setEngineInstallJob] = useState<EngineInstallJob | null>(null)
  const [statusNote, setStatusNote] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const onModelsChangedRef = useRef(onModelsChanged)
  onModelsChangedRef.current = onModelsChanged

  const refreshStatus = useCallback(async () => {
    try {
      const res = await fetch(`${LOCAL_API}/local-models/status`)
      if (!res.ok) return
      const data = await res.json()
      if (data.hardware) setHardware(data.hardware)
      if (data.runtime_config) setRuntimeCfg(data.runtime_config)
      const activeEngJob = data.runtime_install?.active_jobs?.[0]
      if (activeEngJob) {
        setEngineInstallJob(activeEngJob)
        setInstallingCuda(true)
      }
      const decList: LocalModelEntry[] = data.models?.decision || []
      const llmList: LocalModelEntry[] = data.models?.llm || []
      const extList: LocalModelEntry[] = data.models?.extractor || []
      setDecisionModels(decList)
      setLlmModels(llmList)
      setExtractorModels(extList)
      setDownloads(Array.isArray(data.downloads) ? data.downloads : [])
      setLoadedModelId(String(data.loaded_model_id || ''))
      setLoadedBackend(String(data.loaded_backend || ''))
      setLoadedExtractorId(String(data.loaded_extractor_id || ''))
      setLoadedExtractorDevice(String(data.loaded_extractor_device || ''))
      setLoadedModels(Array.isArray(data.loaded_models) ? data.loaded_models : [])
      setLoadedTotalSizeBytes(Number(data.loaded_total_size_bytes || 0))
      onModelsChangedRef.current?.(llmList, decList, extList)
    } catch {}
  }, [])

  useEffect(() => {
    refreshStatus()
    fetch(`${LOCAL_API}/local-models/catalog`)
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d.decision)) setCatalogDecision(d.decision)
        if (Array.isArray(d.llm)) setCatalogLlm(d.llm)
        if (Array.isArray(d.extractor)) setCatalogExtractor(d.extractor)
      })
      .catch(() => {})
  }, [])

  const hasActiveDownloads = downloads.some((d) => d.status === 'starting' || d.status === 'downloading')

  useEffect(() => {
    if (!hasActiveDownloads) return
    const timer = setInterval(() => {
      refreshStatus()
    }, 900)
    return () => clearInterval(timer)
  }, [hasActiveDownloads, refreshStatus])

  const handleSaveRuntimeSettings = async (overridePatch?: Partial<LocalRuntimeConfig>) => {
    setSavingSettings(true)
    setErrorMsg(null)
    setStatusNote(null)
    try {
      const payload = { ...runtimeCfg, ...(overridePatch || {}) }
      const res = await fetch(`${LOCAL_API}/local-models/settings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const data = await parseApiJson(res)
      if (!res.ok) throw new Error(data.detail || 'Failed saving local runtime settings')
      if (data.runtime_config) setRuntimeCfg(data.runtime_config)
      setStatusNote('Local hardware & engine settings saved.')
      await refreshStatus()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed saving local runtime settings')
    } finally {
      setSavingSettings(false)
    }
  }

  const handleInspectRepo = async (overrideRepo?: string) => {
    const repo = (overrideRepo ?? repoInput).trim()
    if (!repo) return
    if (overrideRepo) setRepoInput(overrideRepo)
    setInspecting(true)
    setErrorMsg(null)
    setStatusNote(null)
    setInspectedFiles([])
    setSuggestedRepos([])
    setGlinerCrossOffer(null)
    try {
      const res = await fetch(`${LOCAL_API}/local-models/inspect-repo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_id: repo, model_type: modelTab, hf_token: runtimeCfg.hfToken || undefined }),
      })
      const data = await parseApiJson(res)
      if (!res.ok) throw new Error(data.detail || 'Failed inspecting Hugging Face repo')
      setInspectedRepo(data.repo_id || repo)
      setInspectedFiles(data.files || [])
      setSuggestedRepos(Array.isArray(data.suggested_repos) ? data.suggested_repos : [])
      if ((data.files || []).length === 0) {
        if (data.is_extractor_repo && modelTab !== 'extractor') {
          setGlinerCrossOffer({
            repo_id: data.repo_id || repo,
            size_bytes: Number(data.extractor_size_bytes || 0),
          })
          setStatusNote(data.reason || `'${repo}' is a GLiNER Extractor model! Download it to Extractor Models below.`)
        } else if (Array.isArray(data.suggested_repos) && data.suggested_repos.length > 0) {
          setStatusNote(data.reason || `Select a matching repo below for '${repo}'.`)
        } else {
          setErrorMsg(data.reason || `No compatible model files found in '${repo}'.`)
        }
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed inspecting Hugging Face repository')
    } finally {
      setInspecting(false)
    }
  }

  const handleStartDownload = async (
    repoId: string,
    filename: string,
    modelType: 'decision' | 'llm' | 'extractor',
    label: string,
    quantHint = 'Q4_K_M'
  ) => {
    setErrorMsg(null)
    setStatusNote(null)
    setGlinerCrossOffer(null)
    try {
      const res = await fetch(`${LOCAL_API}/local-models/download`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          repo_id: repoId,
          filename,
          model_type: modelType,
          label,
          quant_hint: quantHint,
          hf_token: runtimeCfg.hfToken || undefined,
        }),
      })
      const data = await parseApiJson(res)
      if (!res.ok) throw new Error(data.detail || 'Failed starting download')
      const typeLabel =
        modelType === 'decision' ? 'Decision Model' : modelType === 'extractor' ? 'GLiNER Extractor' : 'Local LLM'
      setStatusNote(`Downloading ${label || repoId} as ${typeLabel}...`)
      if (modelType === 'extractor') setModelTab('extractor')
      await refreshStatus()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Download failed to start')
    }
  }

  const handleCancelDownload = async (downloadId: string) => {
    await fetch(`${LOCAL_API}/local-models/downloads/${downloadId}/cancel`, { method: 'POST' }).catch(() => {})
    refreshStatus()
  }

  const handleLoadModel = async (modelId: string, keepExisting?: boolean) => {
    setLoadingModelId(modelId)
    setErrorMsg(null)
    try {
      const res = await fetch(`${LOCAL_API}/local-models/load`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model_id: modelId,
          keep_existing: typeof keepExisting === 'boolean' ? keepExisting : runtimeCfg.multiModelEnabled,
        }),
      })
      const data = await parseApiJson(res)
      if (!res.ok) throw new Error(data.detail || 'Failed loading model into memory')
      const loadedEntry = Array.isArray(data.loaded_models)
        ? data.loaded_models.find((lm: LoadedModelInfo) => lm.id === modelId)
        : null
      const dev =
        loadedEntry?.backend ??
        (data.loaded_extractor_id === modelId ? data.loaded_extractor_device : data.loaded_backend)
      setStatusNote(`Loaded '${modelId}' on ${String(dev || 'cpu').toUpperCase()}.`)
      await refreshStatus()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Load failed')
    } finally {
      setLoadingModelId('')
    }
  }

  const handleLoadMultiple = async (ids: string[]) => {
    const cleanIds = ids.filter((id) => Boolean(id))
    if (cleanIds.length === 0) {
      setErrorMsg('Select at least one downloaded model to load simultaneously.')
      return
    }
    setLoadingPool(true)
    setErrorMsg(null)
    setStatusNote(null)
    try {
      const res = await fetch(`${LOCAL_API}/local-models/load-multiple`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_ids: cleanIds, enable_multi_mode: true }),
      })
      const data = await parseApiJson(res)
      if (!res.ok) throw new Error(data.detail || 'Failed loading selected models simultaneously')
      const loadedList: string[] = Array.isArray(data.loaded) ? data.loaded : []
      const errMap: Record<string, string> = data.errors && typeof data.errors === 'object' ? data.errors : {}
      const errCount = Object.keys(errMap).length
      if (loadedList.length > 0) {
        setStatusNote(
          `Simultaneously loaded ${loadedList.length} model(s) in RAM/VRAM` +
            (errCount > 0 ? ` (${errCount} skipped due to error)` : '.')
        )
      }
      if (errCount > 0) {
        setErrorMsg(
          Object.entries(errMap)
            .map(([k, v]) => `${k}: ${v}`)
            .join(' | ')
        )
      }
      await refreshStatus()
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed loading multiple models')
    } finally {
      setLoadingPool(false)
    }
  }

  const handleUnloadModel = async (targetModelId?: string) => {
    await fetch(`${LOCAL_API}/local-models/unload`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(targetModelId ? { model_id: targetModelId } : {}),
    }).catch(() => {})
    setStatusNote(
      targetModelId
        ? `Unloaded '${targetModelId}' from memory.`
        : 'Unloaded all local models and freed RAM/VRAM.'
    )
    refreshStatus()
  }

  const togglePoolSelection = (modelId: string) => {
    setSelectedPoolIds((prev) =>
      prev.includes(modelId) ? prev.filter((id) => id !== modelId) : [...prev, modelId]
    )
  }

  const handleDeleteModel = async (modelId: string) => {
    await fetch(`${LOCAL_API}/local-models/${encodeURIComponent(modelId)}`, { method: 'DELETE' }).catch(() => {})
    setStatusNote('Removed local GGUF model from disk.')
    refreshStatus()
  }

  const handleInstallLlamaBackend = async (variant: 'cuda' | 'cpu' = 'cuda') => {
    setInstallingCuda(true)
    setErrorMsg(null)
    setStatusNote(null)
    try {
      const endpoint =
        variant === 'cuda'
          ? `${LOCAL_API}/local-models/install-cuda-backend`
          : `${LOCAL_API}/local-models/install-cpu-backend`
      const res = await fetch(endpoint, { method: 'POST' })
      const data = await parseApiJson(res)
      if (data.status !== 'ok') {
        throw new Error(data.error || data.remarks || `llama.cpp ${variant.toUpperCase()} runtime install failed`)
      }

      if (data.started && data.job?.job_id) {
        setEngineInstallJob(data.job)
        const jobId = String(data.job.job_id)
        let done = false
        while (!done) {
          await new Promise((r) => setTimeout(r, 900))
          const pollRes = await fetch(`${LOCAL_API}/local-models/engine/status?job_id=${encodeURIComponent(jobId)}`)
          const pollData = await parseApiJson(pollRes)
          if (pollData.hardware) setHardware(pollData.hardware)
          const job = pollData.job as EngineInstallJob | undefined
          if (!job) break
          setEngineInstallJob(job)
          if (job.status === 'completed') {
            done = true
            setStatusNote(
              variant === 'cuda'
                ? `NVIDIA CUDA llama.cpp engine (${job.tag || 'latest'}) installed and ready — no restart required!`
                : `CPU llama.cpp engine (${job.tag || 'latest'}) installed and ready!`
            )
            await refreshStatus()
          } else if (job.status === 'failed') {
            throw new Error(job.error || job.stage || `llama.cpp ${variant.toUpperCase()} installation failed`)
          }
        }
      } else {
        setStatusNote(`llama.cpp ${variant.toUpperCase()} engine is ready!`)
        await refreshStatus()
      }
    } catch (err: any) {
      setErrorMsg(err?.message || `llama.cpp ${variant.toUpperCase()} engine installation failed`)
    } finally {
      setInstallingCuda(false)
    }
  }

  const allDownloadedModels: LocalModelEntry[] = [
    ...llmModels,
    ...decisionModels,
    ...extractorModels,
  ].filter((m) => m.exists !== false)
  const effectiveLoadedCount =
    loadedModels.length > 0
      ? loadedModels.length
      : (loadedModelId ? 1 : 0) + (loadedExtractorId ? 1 : 0)
  const activeInstalledList =
    modelTab === 'decision' ? decisionModels : modelTab === 'extractor' ? extractorModels : llmModels
  const activeCatalog =
    modelTab === 'decision' ? catalogDecision : modelTab === 'extractor' ? catalogExtractor : catalogLlm

  return (
    <div className="bg-[#111827]/90 border border-cyan-900/50 rounded-xl p-5 shadow-sm space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-gray-800">
        <div className="flex items-center gap-2.5">
          <HardDrive size={17} className="text-cyan-400" />
          <div>
            <h2 className="text-sm font-bold text-white">Local Model Configuration (Embedded llama.cpp · GGUF)</h2>
            <p className="text-[11px] text-gray-400">
              Download Hugging Face GGUF &amp; GLiNER models directly inside SAM OS with zero external apps — supports loading multiple models at the same time.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {effectiveLoadedCount > 0 && (
            <button
              type="button"
              onClick={() => handleUnloadModel()}
              className="px-2.5 py-1 rounded-lg bg-amber-950/60 hover:bg-amber-900/70 border border-amber-500/40 text-amber-200 text-[11px] font-semibold flex items-center gap-1 cursor-pointer"
              title="Unload all active local models to reclaim RAM/VRAM"
            >
              <Square size={11} />
              <span>Unload All ({effectiveLoadedCount})</span>
            </button>
          )}
          <button
            type="button"
            onClick={refreshStatus}
            className="p-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 border border-gray-700 text-gray-300 cursor-pointer"
            title="Refresh Hardware & Local Models"
          >
            <RefreshCw size={13} />
          </button>
        </div>
      </div>

      {/* Hardware & NVIDIA CUDA Auto-Detection Panel */}
      <div className="rounded-xl border border-gray-800 bg-gray-950/75 p-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span
              className={`px-2 py-0.5 rounded-full font-mono font-bold border ${
                hardware?.cuda_offload_ready
                  ? 'bg-emerald-950/60 border-emerald-500/50 text-emerald-300'
                  : hardware?.has_nvidia_gpu
                  ? 'bg-amber-950/60 border-amber-500/50 text-amber-300'
                  : 'bg-cyan-950/60 border-cyan-500/40 text-cyan-300'
              }`}
            >
              {hardware?.cuda_offload_ready
                ? 'NVIDIA CUDA GPU Ready'
                : hardware?.has_nvidia_gpu
                ? 'NVIDIA GPU Detected (CUDA Engine Recommended)'
                : 'CPU Execution Mode'}
            </span>
            <span className="text-gray-300 font-mono">
              CPU: {hardware?.cpu_cores ?? '—'} cores · RAM: {hardware?.ram_available_gb ?? '—'}/{hardware?.ram_total_gb ?? '—'} GB
            </span>
            {hardware?.gpus?.[0] && (
              <span className="text-emerald-300 font-mono">
                GPU: {hardware.gpus[0].name} ({Math.round((hardware.gpus[0].vram_total_mb || 0) / 1024)} GB VRAM
                {hardware.cuda_version ? ` · CUDA ${hardware.cuda_version}` : ''})
              </span>
            )}
            <span className="text-gray-400 font-mono">
              Engine: {hardware?.llama_cpp_installed ? hardware.llama_cpp_version : 'auto-downloads on first run'}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {!hardware?.llama_cpp_installed && !hardware?.has_nvidia_gpu && (
              <button
                type="button"
                disabled={installingCuda}
                onClick={() => handleInstallLlamaBackend('cpu')}
                className="px-2.5 py-1 rounded-lg bg-cyan-700 hover:bg-cyan-600 disabled:opacity-50 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
              >
                <Download size={12} />
                <span>{installingCuda ? 'Installing CPU Engine...' : 'Install llama.cpp Engine'}</span>
              </button>
            )}
            {hardware?.needs_cuda_engine_build && (
              <button
                type="button"
                disabled={installingCuda}
                onClick={() => handleInstallLlamaBackend('cuda')}
                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
              >
                <Zap size={12} />
                <span>{installingCuda ? 'Installing CUDA Engine...' : 'Enable NVIDIA CUDA Acceleration'}</span>
              </button>
            )}
          </div>
        </div>

        {engineInstallJob && (engineInstallJob.status === 'starting' || engineInstallJob.status === 'downloading' || engineInstallJob.status === 'extracting') && (
          <div className="rounded-lg border border-emerald-700/40 bg-emerald-950/20 px-3 py-2 space-y-1.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-emerald-200 truncate">{engineInstallJob.stage}</span>
              <span className="font-mono text-emerald-300 flex-shrink-0">
                {engineInstallJob.total_bytes > 0
                  ? `${engineInstallJob.progress_pct}% (${fmtBytes(engineInstallJob.downloaded_bytes)} / ${fmtBytes(engineInstallJob.total_bytes)})`
                  : engineInstallJob.status}
              </span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-gray-800 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-500 to-cyan-400 transition-all duration-300"
                style={{ width: `${Math.max(5, engineInstallJob.progress_pct || 5)}%` }}
              />
            </div>
          </div>
        )}

        {/* Portable Hardware Configuration Controls */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          <div>
            <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">
              Device Mode (Portable)
            </label>
            <select
              value={runtimeCfg.executionMode}
              onChange={(e) =>
                setRuntimeCfg((p) => ({ ...p, executionMode: e.target.value as 'auto' | 'gpu' | 'cpu' }))
              }
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white cursor-pointer"
            >
              <option value="auto">Auto (CUDA GPU if found, else CPU)</option>
              <option value="gpu">Force NVIDIA CUDA GPU</option>
              <option value="cpu">Force CPU Only</option>
            </select>
          </div>

          <div>
            <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">
              GPU Offload Layers (-1 = All)
            </label>
            <input
              type="number"
              value={runtimeCfg.gpuLayers}
              onChange={(e) => setRuntimeCfg((p) => ({ ...p, gpuLayers: Number(e.target.value) }))}
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white font-mono"
            />
          </div>

          <div>
            <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">
              Context Window (n_ctx)
            </label>
            <select
              value={runtimeCfg.contextSize}
              onChange={(e) => setRuntimeCfg((p) => ({ ...p, contextSize: Number(e.target.value) }))}
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white font-mono cursor-pointer"
            >
              <option value={2048}>2048 tokens (Lowest RAM)</option>
              <option value={4096}>4096 tokens (Balanced)</option>
              <option value={8192}>8192 tokens (RTX 4050 GPU)</option>
              <option value={16384}>16384 tokens (Long Context)</option>
            </select>
          </div>

          <div>
            <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">
              KV Cache Memory Quant
            </label>
            <select
              value={runtimeCfg.kvCacheType}
              onChange={(e) =>
                setRuntimeCfg((p) => ({ ...p, kvCacheType: e.target.value as 'q8_0' | 'q4_0' | 'f16' }))
              }
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white font-mono cursor-pointer"
            >
              <option value="q8_0">q8_0 (Saves ~50% VRAM)</option>
              <option value="q4_0">q4_0 (Ultra-Low Memory)</option>
              <option value="f16">f16 (Unquantized)</option>
            </select>
          </div>

          <div className="flex items-end gap-2">
            <label className="flex items-center gap-1.5 text-[11px] text-gray-300 cursor-pointer pb-1.5">
              <input
                type="checkbox"
                checked={runtimeCfg.flashAttn}
                onChange={(e) => setRuntimeCfg((p) => ({ ...p, flashAttn: e.target.checked }))}
                className="accent-cyan-500"
              />
              <span>FlashAttn</span>
            </label>
            <button
              type="button"
              disabled={savingSettings}
              onClick={() => handleSaveRuntimeSettings()}
              className="flex-1 py-1.5 px-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-bold flex items-center justify-center gap-1 cursor-pointer"
            >
              <Save size={12} />
              <span>{savingSettings ? 'Saving...' : 'Save HW'}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Simultaneous Multi-Model Pool Section */}
      <div className="rounded-xl border border-violet-800/45 bg-gray-950/75 p-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cpu size={14} className="text-violet-400" />
            <div>
              <div className="text-xs font-bold text-white">
                Multi-Model Simultaneous Loader (Keep Multiple Models Active)
              </div>
              <div className="text-[10px] text-gray-400">
                Keep Decision, Extractor (GLiNER), and Chat/AI-Node LLMs loaded in RAM/VRAM together with zero swap delay.
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-[11px] font-semibold text-gray-200 cursor-pointer bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1">
              <input
                type="checkbox"
                checked={runtimeCfg.multiModelEnabled}
                onChange={(e) => {
                  const next = e.target.checked
                  setRuntimeCfg((p) => ({ ...p, multiModelEnabled: next }))
                  handleSaveRuntimeSettings({ multiModelEnabled: next })
                }}
                className="accent-violet-500"
              />
              <span>Multi-Model Mode</span>
            </label>

            <select
              value={runtimeCfg.maxLoadedModels}
              onChange={(e) => {
                const cap = Number(e.target.value)
                setRuntimeCfg((p) => ({ ...p, maxLoadedModels: cap }))
                handleSaveRuntimeSettings({ maxLoadedModels: cap })
              }}
              className="bg-gray-900 border border-gray-700 rounded-lg px-2 py-1 text-[11px] text-white font-mono cursor-pointer"
              title="Maximum models kept in RAM/VRAM at the same time"
            >
              <option value={2}>Max 2 Models</option>
              <option value={3}>Max 3 Models</option>
              <option value={4}>Max 4 Models</option>
              <option value={6}>Max 6 Models</option>
              <option value={8}>Max 8 Models</option>
            </select>

            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-violet-950/60 border border-violet-500/40 text-violet-200">
              {effectiveLoadedCount} / {runtimeCfg.maxLoadedModels} Active
              {loadedTotalSizeBytes > 0 ? ` · ${fmtBytes(loadedTotalSizeBytes)}` : ''}
            </span>
          </div>
        </div>

        {/* Active Resident Pool */}
        {loadedModels.length > 0 && (
          <div className="space-y-1.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-300">
              Currently Loaded in Memory ({loadedModels.length})
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
              {loadedModels.map((lm) => (
                <div
                  key={lm.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-emerald-500/35 bg-emerald-950/20 px-2.5 py-1.5 text-xs"
                >
                  <div className="min-w-0 flex items-center gap-1.5">
                    <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-gray-800 text-cyan-300">
                      {lm.model_type}
                    </span>
                    <span className="font-semibold text-white truncate">{lm.label}</span>
                    <span className="text-[10px] font-mono text-emerald-300 flex-shrink-0">
                      {lm.backend.toUpperCase()} · {fmtBytes(lm.size_bytes)}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleUnloadModel(lm.id)}
                    className="px-2 py-0.5 rounded bg-amber-950/60 hover:bg-amber-900/70 border border-amber-500/40 text-amber-200 text-[10px] font-semibold cursor-pointer flex-shrink-0"
                  >
                    Unload
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Batch Selector Across All Downloaded Categories */}
        {allDownloadedModels.length > 0 ? (
          <div className="space-y-2 pt-1 border-t border-gray-800/70">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400">
                Select Downloaded Models to Keep Loaded Together
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    setSelectedPoolIds(
                      selectedPoolIds.length === allDownloadedModels.length
                        ? []
                        : allDownloadedModels.map((m) => m.id)
                    )
                  }
                  className="px-2 py-1 rounded bg-gray-900 hover:bg-gray-800 border border-gray-700 text-[10px] font-semibold text-gray-300 cursor-pointer"
                >
                  {selectedPoolIds.length === allDownloadedModels.length ? 'Clear Selection' : 'Select All'}
                </button>
                <button
                  type="button"
                  disabled={loadingPool || selectedPoolIds.length === 0}
                  onClick={() => handleLoadMultiple(selectedPoolIds)}
                  className="px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-45 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
                >
                  <Play size={11} />
                  <span>
                    {loadingPool
                      ? 'Loading Pool...'
                      : `Load Selected Together (${selectedPoolIds.length})`}
                  </span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
              {allDownloadedModels.map((m) => {
                const checked = selectedPoolIds.includes(m.id)
                const activeSlot = loadedModels.find((lm) => lm.id === m.id)
                const typeBadge =
                  m.model_type === 'decision'
                    ? 'Decision'
                    : m.model_type === 'extractor'
                    ? 'GLiNER'
                    : 'LLM'
                return (
                  <label
                    key={m.id}
                    className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-xs cursor-pointer transition ${
                      checked || activeSlot
                        ? 'bg-violet-950/25 border-violet-500/45'
                        : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePoolSelection(m.id)}
                        className="accent-violet-500 flex-shrink-0"
                      />
                      <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-gray-800 text-cyan-300 flex-shrink-0">
                        {typeBadge}
                      </span>
                      <span className="text-gray-100 font-semibold truncate">{m.label}</span>
                    </div>
                    <div className="flex items-center gap-1.5 flex-shrink-0">
                      <span className="text-[10px] font-mono text-gray-400">{fmtBytes(m.size_bytes)}</span>
                      {activeSlot && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">
                          ACTIVE
                        </span>
                      )}
                    </div>
                  </label>
                )
              })}
            </div>
          </div>
        ) : (
          <div className="text-[11px] text-gray-500">
            Download two or more models below (LLM, Decision, or GLiNER Extractor) to batch-load them simultaneously here.
          </div>
        )}
      </div>

      {/* Feedback Messages */}
      {statusNote && (
        <div className="px-3 py-2 rounded-lg bg-emerald-950/50 border border-emerald-500/40 text-xs text-emerald-200 flex items-center gap-2">
          <CheckCircle2 size={14} className="text-emerald-400 flex-shrink-0" />
          <span>{statusNote}</span>
        </div>
      )}
      {errorMsg && (
        <div className="px-3 py-2 rounded-lg bg-rose-950/50 border border-rose-500/40 text-xs text-rose-200 flex items-center gap-2">
          <AlertTriangle size={14} className="text-rose-400 flex-shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Active Downloads */}
      {downloads.some((d) => d.status === 'starting' || d.status === 'downloading' || d.status === 'failed') && (
        <div className="space-y-2 rounded-xl border border-cyan-800/40 bg-gray-950/60 p-3">
          <div className="text-[10px] font-bold uppercase tracking-wider text-cyan-300">
            Hugging Face Downloads
          </div>
          {downloads
            .filter((d) => d.status !== 'cancelled')
            .slice(-4)
            .map((dl) => (
              <div key={dl.download_id} className="space-y-1 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-gray-200 truncate">
                    [{dl.model_type === 'decision' ? 'Decision' : 'LLM'}] {dl.filename || dl.repo_id}
                  </span>
                  <div className="flex items-center gap-2 flex-shrink-0">
                    <span className="text-[11px] font-mono text-cyan-300">
                      {dl.status === 'downloading'
                        ? `${dl.progress_pct}% (${fmtBytes(dl.downloaded_bytes)} / ${fmtBytes(dl.total_bytes)})`
                        : dl.status === 'failed'
                        ? `Failed: ${dl.error || 'error'}`
                        : dl.status}
                    </span>
                    {(dl.status === 'starting' || dl.status === 'downloading') && (
                      <button
                        type="button"
                        onClick={() => handleCancelDownload(dl.download_id)}
                        className="p-1 text-gray-400 hover:text-rose-400 cursor-pointer"
                        title="Cancel download"
                      >
                        <X size={12} />
                      </button>
                    )}
                  </div>
                </div>
                {(dl.status === 'starting' || dl.status === 'downloading') && (
                  <div className="h-1.5 w-full rounded-full bg-gray-800 overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-cyan-500 to-violet-500 transition-all duration-300"
                      style={{ width: `${Math.max(4, dl.progress_pct)}%` }}
                    />
                  </div>
                )}
              </div>
            ))}
        </div>
      )}

      {/* Three Dedicated Model Categories: 1) LLM Models  2) Decision Models  3) Extractor Models */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2 bg-gray-950/70 p-1 rounded-xl border border-gray-800">
        <button
          type="button"
          onClick={() => setModelTab('llm')}
          className={`py-2 px-3 rounded-lg text-xs font-bold flex items-center justify-center gap-2 cursor-pointer transition ${
            modelTab === 'llm'
              ? 'bg-gradient-to-r from-cyan-600/30 to-violet-600/30 border border-cyan-500/50 text-white'
              : 'text-gray-400 hover:text-gray-200'
          }`}
        >
          <Bot size={14} className="text-cyan-400" />
          <span>LLM Models — Chat &amp; AI Nodes ({llmModels.length})</span>
        </button>

        <button
          type="button"
          onClick={() => setModelTab('decision')}
          className={`py-2 px-3 rounded-lg text-xs font-bold flex items-center justify-center gap-2 cursor-pointer transition ${
            modelTab === 'decision'
              ? 'bg-gradient-to-r from-violet-600/30 to-fuchsia-600/30 border border-violet-500/50 text-white'
              : 'text-gray-400 hover:text-gray-200'
          }`}
        >
          <GitBranch size={14} className="text-violet-400" />
          <span>Decision Models — Decision Node ({decisionModels.length})</span>
        </button>

        <button
          type="button"
          onClick={() => setModelTab('extractor')}
          className={`py-2 px-3 rounded-lg text-xs font-bold flex items-center justify-center gap-2 cursor-pointer transition ${
            modelTab === 'extractor'
              ? 'bg-gradient-to-r from-emerald-600/30 to-teal-600/30 border border-emerald-500/50 text-white'
              : 'text-gray-400 hover:text-gray-200'
          }`}
        >
          <Sparkles size={14} className="text-emerald-400" />
          <span>Extractor — GLiNER (AI_Scrap) ({extractorModels.length})</span>
        </button>
      </div>

      {/* Installed Models in Selected Category */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider">
            Downloaded{' '}
            {modelTab === 'decision'
              ? 'Decision'
              : modelTab === 'extractor'
              ? 'Entity Extractor (GLiNER)'
              : 'Local LLM'}{' '}
            Models ({activeInstalledList.length})
          </span>
          <span className="text-[10px] text-gray-500">
            Stored in ~/.sam/local_models/files
          </span>
        </div>

        {activeInstalledList.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-800 bg-gray-950/40 p-4 text-center text-xs text-gray-400">
            No{' '}
            {modelTab === 'decision'
              ? 'Decision GGUF'
              : modelTab === 'extractor'
              ? 'GLiNER Extractor'
              : 'LLM GGUF'}{' '}
            models downloaded yet. Download one from the Hugging Face presets or custom repo search below.
          </div>
        ) : (
          <div className="space-y-2">
            {activeInstalledList.map((m) => {
              const activePoolEntry = loadedModels.find((lm) => lm.id === m.id)
              const isLoaded =
                Boolean(activePoolEntry) || loadedModelId === m.id || loadedExtractorId === m.id
              const effectiveDevice =
                activePoolEntry?.backend ||
                (loadedExtractorId === m.id ? loadedExtractorDevice : loadedBackend)
              const isDefaultDecision = runtimeCfg.defaultDecisionModelId === m.id
              const isDefaultLlm = runtimeCfg.defaultLlmModelId === m.id
              const isDefaultExtractor = runtimeCfg.defaultExtractorModelId === m.id
              const isActiveChat = activeProvider === 'local_gguf' && activeLocalModel === m.id

              return (
                <div
                  key={m.id}
                  className={`rounded-xl border p-3 flex flex-wrap items-center justify-between gap-2 ${
                    isActiveChat || isDefaultDecision || isDefaultExtractor
                      ? 'bg-cyan-950/20 border-cyan-500/50'
                      : 'bg-gray-900/70 border-gray-800'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-bold text-white truncate">{m.label}</span>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 text-cyan-300">
                        {m.quant}
                      </span>
                      <span className="text-[10px] font-mono text-gray-400">{fmtBytes(m.size_bytes)}</span>
                      {isLoaded && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">
                          LOADED ({String(effectiveDevice || 'cpu').toUpperCase()})
                        </span>
                      )}
                      {isActiveChat && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-200 border border-cyan-500/40">
                          ACTIVE IN SAM CHAT
                        </span>
                      )}
                      {modelTab === 'decision' && isDefaultDecision && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-violet-500/20 text-violet-200 border border-violet-500/40">
                          DEFAULT DECISION
                        </span>
                      )}
                      {modelTab === 'extractor' && isDefaultExtractor && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200 border border-emerald-500/40">
                          DEFAULT EXTRACTOR
                        </span>
                      )}
                      {modelTab === 'llm' && isDefaultLlm && (
                        <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200 border border-emerald-500/40">
                          DEFAULT LLM
                        </span>
                      )}
                    </div>
                    <div className="text-[10px] font-mono text-gray-500 truncate">
                      {m.repo_id} · {m.filename}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 flex-shrink-0">
                    {!isLoaded ? (
                      <button
                        type="button"
                        disabled={loadingModelId === m.id}
                        onClick={() => handleLoadModel(m.id)}
                        className="px-2.5 py-1 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-[11px] font-semibold text-gray-200 flex items-center gap-1 cursor-pointer"
                      >
                        <Play size={11} />
                        <span>
                          {loadingModelId === m.id
                            ? 'Loading...'
                            : runtimeCfg.multiModelEnabled && effectiveLoadedCount > 0
                            ? 'Load Alongside'
                            : 'Preload'}
                        </span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleUnloadModel(m.id)}
                        className="px-2.5 py-1 rounded-lg bg-amber-950/60 hover:bg-amber-900/70 border border-amber-500/40 text-[11px] font-semibold text-amber-200 flex items-center gap-1 cursor-pointer"
                      >
                        <Square size={11} />
                        <span>Unload</span>
                      </button>
                    )}

                    {modelTab === 'decision' ? (
                      <button
                        type="button"
                        onClick={() => handleSaveRuntimeSettings({ defaultDecisionModelId: m.id })}
                        className="px-2.5 py-1 rounded-lg bg-violet-600/25 hover:bg-violet-600/40 border border-violet-500/40 text-[11px] font-bold text-violet-200 cursor-pointer"
                      >
                        Set Default Decision
                      </button>
                    ) : modelTab === 'extractor' ? (
                      <button
                        type="button"
                        onClick={() => handleSaveRuntimeSettings({ defaultExtractorModelId: m.id })}
                        className="px-2.5 py-1 rounded-lg bg-emerald-600/25 hover:bg-emerald-600/40 border border-emerald-500/40 text-[11px] font-bold text-emerald-200 cursor-pointer"
                      >
                        Set Default Extractor
                      </button>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => handleSaveRuntimeSettings({ defaultLlmModelId: m.id })}
                          className="px-2 py-1 rounded-lg bg-gray-800 hover:bg-emerald-600/30 border border-gray-700 text-[11px] font-semibold text-gray-200 cursor-pointer"
                          title="Set as Default Local LLM"
                        >
                          Default LLM
                        </button>
                        <button
                          type="button"
                          onClick={() => onUseLocalLlmForChat(m.id)}
                          className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer border ${
                            isActiveChat
                              ? 'bg-cyan-600 border-cyan-400 text-white'
                              : 'bg-cyan-600/25 hover:bg-cyan-600/40 border-cyan-500/50 text-cyan-200'
                          }`}
                        >
                          {isActiveChat ? 'Active for Chat' : 'Use in SAM Chat'}
                        </button>
                      </>
                    )}

                    <button
                      type="button"
                      onClick={() => handleDeleteModel(m.id)}
                      className="p-1.5 rounded-lg text-gray-500 hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer"
                      title="Delete GGUF file"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Hugging Face GGUF Presets + Custom Repo Downloader */}
      <div className="rounded-xl border border-gray-800 bg-gray-950/60 p-3.5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-bold text-white">
            <Sparkles size={13} className="text-cyan-400" />
            <span>
              Hugging Face Downloader (
              {modelTab === 'decision'
                ? 'Decision Models'
                : modelTab === 'extractor'
                ? 'Extractor / GLiNER Models'
                : 'LLM Models'}
              )
            </span>
          </div>
          <input
            type="password"
            value={runtimeCfg.hfToken}
            onChange={(e) => setRuntimeCfg((p) => ({ ...p, hfToken: e.target.value }))}
            placeholder="Optional HF Token (for gated repos)"
            className="w-56 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-[11px] text-white font-mono focus:outline-none focus:border-cyan-500"
          />
        </div>

        {/* Custom Hugging Face Repo Search */}
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={repoInput}
            onChange={(e) => setRepoInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                handleInspectRepo()
              }
            }}
            placeholder={
              modelTab === 'extractor'
                ? 'GLiNER repo ID or keywords (e.g. knowledgator/modern-gliner-bi-large-v1.0 or gliner)'
                : 'Repo ID, URL, or keywords (e.g. bartowski/Qwen2.5-7B-Instruct-GGUF or qwen2.5 3b)'
            }
            className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
          />
          <button
            type="button"
            disabled={inspecting || !repoInput.trim()}
            onClick={() => handleInspectRepo()}
            className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
          >
            <Search size={12} />
            <span>
              {inspecting
                ? 'Checking...'
                : modelTab === 'extractor'
                ? 'Search / Inspect GLiNER'
                : 'Search / Inspect .gguf'}
            </span>
          </button>
        </div>

        {/* Cross-tab GLiNER Offer when pasted into LLM/Decision */}
        {glinerCrossOffer && (
          <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 p-2.5 flex items-center justify-between gap-2 text-xs">
            <div className="min-w-0">
              <div className="font-mono text-emerald-200 truncate">{glinerCrossOffer.repo_id}</div>
              <div className="text-[10px] text-gray-300">
                Detected GLiNER Entity Extractor ({fmtBytes(glinerCrossOffer.size_bytes)}) — runs in-process for AI_Scrap!
              </div>
            </div>
            <button
              type="button"
              onClick={() =>
                handleStartDownload(
                  glinerCrossOffer.repo_id,
                  'pytorch_model.bin',
                  'extractor',
                  glinerCrossOffer.repo_id.split('/').pop() || glinerCrossOffer.repo_id,
                  'GLiNER'
                )
              }
              className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer flex-shrink-0"
            >
              <Download size={11} />
              <span>Download into Extractor (AI_Scrap)</span>
            </button>
          </div>
        )}

        {/* Matching HF GGUF Repos when searching by keyword or non-GGUF base repo */}
        {suggestedRepos.length > 0 && (
          <div className="max-h-44 overflow-y-auto rounded-lg border border-violet-800/40 bg-gray-900/90 p-2 space-y-1">
            <div className="text-[10px] font-mono text-violet-300 px-1 pb-1">
              Matching {modelTab === 'extractor' ? 'GLiNER' : 'GGUF'} Repositories on Hugging Face — click to inspect
            </div>
            {suggestedRepos.map((sr) => (
              <button
                key={sr.id}
                type="button"
                onClick={() => handleInspectRepo(sr.id)}
                className="w-full text-left flex items-center justify-between gap-2 px-2 py-1.5 rounded-md hover:bg-gray-800/90 text-xs cursor-pointer"
              >
                <span className="font-mono text-cyan-200 truncate">{sr.id}</span>
                <span className="text-[10px] font-mono text-gray-400 flex-shrink-0">
                  ↓ {sr.downloads.toLocaleString()}
                </span>
              </button>
            ))}
          </div>
        )}

        {/* Inspected HF Repo GGUF Files */}
        {inspectedFiles.length > 0 && (
          <div className="max-h-48 overflow-y-auto rounded-lg border border-cyan-800/40 bg-gray-900/90 p-2 space-y-1">
            <div className="text-[10px] font-mono text-cyan-300 px-1 pb-1">
              {inspectedRepo} — {inspectedFiles.length} {modelTab === 'extractor' ? 'Extractor weight file(s)' : 'GGUF file(s)'}
            </div>
            {inspectedFiles.map((f) => (
              <div
                key={f.filename}
                className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-md hover:bg-gray-800/80 text-xs"
              >
                <div className="min-w-0 flex items-center gap-2">
                  <span className="font-mono text-gray-200 truncate">{f.filename}</span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 text-cyan-300">
                    {f.quant}
                  </span>
                  <span className="text-[10px] font-mono text-gray-400">
                    {f.size_bytes ? fmtBytes(f.size_bytes) : `${f.size_gb} GB`}
                  </span>
                  {f.recommended && (
                    <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300">
                      REC
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() =>
                    handleStartDownload(
                      inspectedRepo,
                      f.filename,
                      modelTab,
                      `${inspectedRepo.split('/').pop()} (${f.quant})`,
                      f.quant
                    )
                  }
                  className="px-2.5 py-1 rounded bg-cyan-600/25 hover:bg-cyan-600/45 border border-cyan-500/40 text-cyan-200 text-[11px] font-bold flex items-center gap-1 cursor-pointer flex-shrink-0"
                >
                  <Download size={11} />
                  <span>
                    Download (
                    {modelTab === 'decision'
                      ? 'Decision'
                      : modelTab === 'extractor'
                      ? 'Extractor'
                      : 'LLM'}
                    )
                  </span>
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Curated Recommended Presets */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
          {activeCatalog.map((preset) => {
            const alreadyInstalled = activeInstalledList.some(
              (m) => m.repo_id === preset.repo_id && m.filename.toLowerCase() === preset.filename.toLowerCase()
            )
            return (
              <div
                key={preset.id}
                className="rounded-xl border border-gray-800 bg-gray-900/60 p-2.5 flex items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <div className="text-xs font-bold text-gray-100 truncate">{preset.label}</div>
                  <div className="text-[10px] font-mono text-cyan-300/80 truncate">
                    {preset.repo_id} · {preset.quant} · ~{preset.approx_size_gb} GB
                  </div>
                  <div className="text-[10px] text-gray-500 truncate">{preset.recommended_for}</div>
                </div>
                <button
                  type="button"
                  disabled={alreadyInstalled}
                  onClick={() =>
                    handleStartDownload(
                      preset.repo_id,
                      preset.filename,
                      preset.model_type,
                      preset.label,
                      preset.quant
                    )
                  }
                  className={`px-2.5 py-1.5 rounded-lg text-[11px] font-bold flex items-center gap-1 flex-shrink-0 cursor-pointer border ${
                    alreadyInstalled
                      ? 'bg-emerald-950/40 border-emerald-700/40 text-emerald-300 cursor-default'
                      : 'bg-cyan-600/20 hover:bg-cyan-600/35 border-cyan-500/40 text-cyan-200'
                  }`}
                >
                  {alreadyInstalled ? <CheckCircle2 size={12} /> : <Download size={12} />}
                  <span>{alreadyInstalled ? 'Installed' : 'Download'}</span>
                </button>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
