import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Play,
  Square,
  Download,
  Upload,
  CheckCircle2,
  AlertTriangle,
  Settings,
  KeyRound,
  FileSpreadsheet,
  Chrome,
  Plus,
  Trash2,
  Eye,
  EyeOff,
  Save,
  Lock,
  Sparkles,
} from 'lucide-react'
import samLogoImg from '../../assets/sam-logo.png'
import { AIProviderId, ProviderKeyProfile } from '../../types'
import {
  AUTOMATIONS_API,
  collectNodeOutputVarNames,
  RUNNER_API_ORIGIN,
  SamscriptWorkflow,
  uploadAutomationFile,
} from './types'
import { AuthVaultPanel } from './AuthVaultPanel'

const PROVIDER_CATALOG: Record<
  AIProviderId,
  { name: string; defaultBaseUrl: string; models: string[]; keyPlaceholder: string }
> = {
  gemini: {
    name: 'Gemini',
    defaultBaseUrl: '',
    models: [
      'gemini-2.5-flash',
      'gemini-2.5-pro',
      'gemini-2.5-flash-lite',
      'gemini-3.5-flash',
      'gemini-3.8-flash',
      'hydrogen',
      'neon',
      'carbon',
    ],
    keyPlaceholder: 'AIzaSy...',
  },
  nvidia: {
    name: 'NVIDIA NIM',
    defaultBaseUrl: 'https://integrate.api.nvidia.com/v1',
    models: [
      'meta/llama-3.3-70b-instruct',
      'meta/llama-3.1-405b-instruct',
      'meta/llama-3.1-70b-instruct',
      'deepseek-ai/deepseek-r1',
      'qwen/qwen2.5-72b-instruct',
    ],
    keyPlaceholder: 'nvapi-...',
  },
  openrouter: {
    name: 'OpenRouter',
    defaultBaseUrl: 'https://openrouter.ai/api/v1',
    models: [
      'anthropic/claude-3.5-sonnet',
      'anthropic/claude-3.7-sonnet',
      'openai/gpt-4o',
      'openai/gpt-4o-mini',
      'deepseek/deepseek-chat',
      'google/gemini-2.5-flash',
    ],
    keyPlaceholder: 'sk-or-v1-...',
  },
  agentrouter: {
    name: 'AgentRouter',
    defaultBaseUrl: 'https://agentrouter.org/v1/responses',
    models: ['gpt-6.1-sol', 'gpt-4o', 'o3-mini'],
    keyPlaceholder: 'sk-...',
  },
}

export default function StandaloneRunnerPage() {
  const [activeTab, setActiveTab] = useState<'run' | 'config' | 'auth'>('run')
  const [appName, setAppName] = useState<string>('SAM Automation App')
  const [appDesc, setAppDesc] = useState<string>('')
  const [workflows, setWorkflows] = useState<SamscriptWorkflow[]>([])
  const [selectedWfId, setSelectedWfId] = useState<string>('')
  const [usesSamtools, setUsesSamtools] = useState<boolean>(true)
  const [samtoolsConnected, setSamtoolsConnected] = useState<boolean>(false)
  const [requiredAuthProfiles, setRequiredAuthProfiles] = useState<Array<{ id: string; label?: string; auth_type?: string }>>([])

  // Run workflow state
  const [csvText, setCsvText] = useState<string>('')
  const [csvFileName, setCsvFileName] = useState<string>('')
  const [manualInputs, setManualInputs] = useState<Record<string, string>>({})
  const [isRunning, setIsRunning] = useState<boolean>(false)
  const [activeRunId, setActiveRunId] = useState<string | null>(null)
  const [logs, setLogs] = useState<string[]>([])
  const [finalResult, setFinalResult] = useState<any>(null)
  const [rowProgress, setRowProgress] = useState({ current: 0, total: 0, succeeded: 0, failed: 0 })
  const abortRef = useRef<AbortController | null>(null)

  // Configuration state
  const [provider, setProvider] = useState<AIProviderId>('gemini')
  const [geminiApiKey, setGeminiApiKey] = useState('')
  const [geminiModel, setGeminiModel] = useState('gemini-2.5-flash')
  const [nvidiaApiKey, setNvidiaApiKey] = useState('')
  const [nvidiaModel, setNvidiaModel] = useState('meta/llama-3.3-70b-instruct')
  const [nvidiaBaseUrl, setNvidiaBaseUrl] = useState('https://integrate.api.nvidia.com/v1')
  const [openrouterApiKey, setOpenrouterApiKey] = useState('')
  const [openrouterModel, setOpenrouterModel] = useState('anthropic/claude-3.5-sonnet')
  const [openrouterBaseUrl, setOpenrouterBaseUrl] = useState('https://openrouter.ai/api/v1')
  const [agentrouterApiKey, setAgentrouterApiKey] = useState('')
  const [agentrouterModel, setAgentrouterModel] = useState('gpt-6.1-sol')
  const [agentrouterBaseUrl, setAgentrouterBaseUrl] = useState('https://agentrouter.org/v1/responses')
  const [keyProfiles, setKeyProfiles] = useState<ProviderKeyProfile[]>([])
  const [activeKeyId, setActiveKeyId] = useState<string>('')
  const [aiNodesKeyId, setAiNodesKeyId] = useState<string>('')
  const [aiScrapModel, setAiScrapModel] = useState<string>('')
  const [aiMindModel, setAiMindModel] = useState<string>('')
  const [showSecrets, setShowSecrets] = useState<Record<string, boolean>>({})
  const [cfgNotice, setCfgNotice] = useState<string | null>(null)
  const [browserNotice, setBrowserNotice] = useState<string | null>(null)

  const currentWf = useMemo(
    () => workflows.find((w) => w.id === selectedWfId) || workflows[0] || null,
    [workflows, selectedWfId]
  )
  const outputVarSet = useMemo(
    () => collectNodeOutputVarNames(currentWf?.nodes || []),
    [currentWf]
  )

  useEffect(() => {
    setManualInputs({})
  }, [selectedWfId])

  const csvRowCount = useMemo(() => {
    const lines = csvText.split(/\r?\n/).filter((l) => l.trim().length > 0)
    return Math.max(0, lines.length - 1)
  }, [csvText])

  const loadMetaAndConfig = async () => {
    try {
      const [metaRes, cfgRes, stRes] = await Promise.all([
        fetch(`${AUTOMATIONS_API}/app-meta`).then((r) => r.json()).catch(() => null),
        fetch(`${AUTOMATIONS_API}/app-config`).then((r) => r.json()).catch(() => null),
        fetch(`${AUTOMATIONS_API}/samtools/status`).then((r) => r.json()).catch(() => null),
      ])
      if (metaRes?.status === 'ok') {
        const params = new URLSearchParams(window.location.search)
        setAppName(params.get('app') || metaRes.app_name || 'SAM Automation App')
        setAppDesc(metaRes.description || '')
        const list = Array.isArray(metaRes.workflows) ? metaRes.workflows : []
        setWorkflows(list)
        const wfParam = params.get('wf') || metaRes.default_workflow_id || list[0]?.id || ''
        setSelectedWfId(wfParam)
        setUsesSamtools(Boolean(metaRes.uses_samtools))
        setRequiredAuthProfiles(metaRes.required_auth_profiles || [])
      }
      if (stRes) setSamtoolsConnected(Boolean(stRes.connected))
      const cfg = cfgRes?.config || {}
      if (cfg.provider) setProvider(cfg.provider)
      if (cfg.geminiApiKey !== undefined) setGeminiApiKey(cfg.geminiApiKey || '')
      if (cfg.geminiModel) setGeminiModel(cfg.geminiModel)
      if (cfg.nvidiaApiKey !== undefined) setNvidiaApiKey(cfg.nvidiaApiKey || '')
      if (cfg.nvidiaModel) setNvidiaModel(cfg.nvidiaModel)
      if (cfg.nvidiaBaseUrl) setNvidiaBaseUrl(cfg.nvidiaBaseUrl)
      if (cfg.openrouterApiKey !== undefined) setOpenrouterApiKey(cfg.openrouterApiKey || '')
      if (cfg.openrouterModel) setOpenrouterModel(cfg.openrouterModel)
      if (cfg.openrouterBaseUrl) setOpenrouterBaseUrl(cfg.openrouterBaseUrl)
      if (cfg.agentrouterApiKey !== undefined) setAgentrouterApiKey(cfg.agentrouterApiKey || '')
      if (cfg.agentrouterModel) setAgentrouterModel(cfg.agentrouterModel)
      if (cfg.agentrouterBaseUrl) setAgentrouterBaseUrl(cfg.agentrouterBaseUrl)
      if (Array.isArray(cfg.keyProfiles)) setKeyProfiles(cfg.keyProfiles)
      if (cfg.activeKeyId) setActiveKeyId(cfg.activeKeyId)
      if (cfg.aiNodesKeyId) setAiNodesKeyId(cfg.aiNodesKeyId)
      if (cfg.aiScrapModel) setAiScrapModel(cfg.aiScrapModel)
      if (cfg.aiMindModel) setAiMindModel(cfg.aiMindModel)
    } catch {}
  }

  useEffect(() => {
    loadMetaAndConfig()
    const t = window.setInterval(async () => {
      try {
        const res = await fetch(`${AUTOMATIONS_API}/samtools/status`)
        const data = await res.json()
        setSamtoolsConnected(Boolean(data?.connected))
      } catch {}
    }, 3000)
    return () => window.clearInterval(t)
  }, [])

  const handleLaunchSamtoolsBrowser = async () => {
    setBrowserNotice(null)
    try {
      const res = await fetch(`${RUNNER_API_ORIGIN}/lab/samtools/launch-chrome`, { method: 'POST' })
      const data = await res.json()
      setBrowserNotice(data.remarks || (data.status === 'success' ? 'Browser launched.' : 'Launch failed.'))
    } catch (e: any) {
      setBrowserNotice(`Launch error: ${e?.message || String(e)}`)
    }
  }

  const handleUploadCsv = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setCsvFileName(f.name)
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') setCsvText(reader.result)
    }
    reader.readAsText(f)
  }

  const handleDownloadSampleCsv = async () => {
    if (!currentWf) return
    const res = await fetch(`${AUTOMATIONS_API}/workflows/${currentWf.id}/sample-csv`)
    const text = await res.text()
    const blob = new Blob([text], { type: 'text/csv;charset=utf-8;' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${currentWf.name.replace(/\s+/g, '_')}_sample.csv`
    a.click()
  }

  const handleStopRun = async () => {
    if (activeRunId) {
      fetch(`${AUTOMATIONS_API}/runs/${activeRunId}/stop`, { method: 'POST' }).catch(() => {})
    }
    abortRef.current?.abort()
    setIsRunning(false)
    setLogs((p) => [...p, '■ Stopped by user.'])
  }

  const handleRunWorkflow = async () => {
    if (!currentWf || isRunning) return
    setIsRunning(true)
    setLogs([])
    setFinalResult(null)
    setRowProgress({ current: 0, total: 0, succeeded: 0, failed: 0 })

    const ctrl = new AbortController()
    abortRef.current = ctrl

    try {
      const freshVars: Record<string, string> = {}
      for (const v of currentWf.variables.filter((x) => x.defaultValue.trim().length === 0)) {
        const val = manualInputs[v.name]
        if (val !== undefined && val !== '') {
          freshVars[v.name] = val
        }
      }
      const bodyPayload =
        currentWf.type === 'auto'
          ? { csv_text: csvText || undefined }
          : { variables: freshVars }

      const resp = await fetch(`${AUTOMATIONS_API}/workflows/${currentWf.id}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(bodyPayload),
        signal: ctrl.signal,
      })
      if (!resp.ok || !resp.body) {
        setLogs((p) => [...p, `⚠️ Failed to start run (${resp.status})`])
        setIsRunning(false)
        return
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() || ''
        for (const ln of lines) {
          const trimmed = ln.trim()
          if (!trimmed.startsWith('data:')) continue
          const jsonStr = trimmed.slice(5).trim()
          if (!jsonStr) continue
          try {
            const ev = JSON.parse(jsonStr)
            if (ev.run_id) setActiveRunId(ev.run_id)
            if (ev.type === 'run_started') {
              if (ev.total_rows !== undefined) {
                setRowProgress((r) => ({ ...r, total: ev.total_rows }))
                setLogs((p) => [...p, `▶ Started batch CSV run (${ev.total_rows} row(s)).`])
              } else {
                setLogs((p) => [...p, '▶ Started automation run.'])
              }
            } else if (ev.type === 'row_started') {
              setRowProgress((r) => ({ ...r, current: ev.row_index }))
              setLogs((p) => [...p, `\n--- Row #${ev.row_index} / ${ev.total_rows} ---`])
            } else if (ev.type === 'node_completed') {
              setLogs((p) => [...p, `  ✓ [${ev.kind}] ${ev.remarks || 'ok'} (${ev.duration_sec || 0}s)`])
            } else if (ev.type === 'node_failed') {
              setLogs((p) => [...p, `  ✕ [${ev.kind}] ERROR: ${ev.error}`])
            } else if (ev.type === 'node_log') {
              setLogs((p) => [...p, `    • ${ev.message}`])
            } else if (ev.type === 'row_completed') {
              setRowProgress((r) => ({
                ...r,
                current: ev.row_index,
                succeeded: r.succeeded + (ev.status === 'success' ? 1 : 0),
                failed: r.failed + (ev.status === 'success' ? 0 : 1),
              }))
            } else if (ev.type === 'run_completed') {
              setFinalResult(ev)
              const okRun =
                ev.status === 'success' ||
                (ev.succeeded_rows !== undefined && Number(ev.failed_rows || 0) === 0)
              const summaryTxt =
                ev.total_rows !== undefined
                  ? `✅ Automation run completed cleanly (${ev.succeeded_rows || 0}/${ev.total_rows} row(s) succeeded, ${ev.failed_rows || 0} failed).`
                  : okRun
                  ? `✅ Automation run completed cleanly (${ev.remark || 'ok'}).`
                  : `⚠️ Finished with status: ${ev.status || 'failed'} (${ev.error || ev.remark || ''})`
              setLogs((p) => [...p, summaryTxt])
            }
          } catch {}
        }
      }
    } catch (err: any) {
      if (err?.name !== 'AbortError') {
        setLogs((p) => [...p, `⚠️ Error: ${err?.message || String(err)}`])
      }
    } finally {
      setIsRunning(false)
    }
  }

  const handleSaveConfig = async () => {
    const activeModel =
      provider === 'gemini'
        ? geminiModel
        : provider === 'nvidia'
        ? nvidiaModel
        : provider === 'openrouter'
        ? openrouterModel
        : agentrouterModel

    const activeApiKey =
      provider === 'gemini'
        ? geminiApiKey
        : provider === 'nvidia'
        ? nvidiaApiKey
        : provider === 'openrouter'
        ? openrouterApiKey
        : agentrouterApiKey

    const payload = {
      provider,
      model: activeModel,
      apiKey: activeApiKey,
      activeKeyId,
      keyProfiles,
      geminiApiKey,
      geminiModel,
      nvidiaApiKey,
      nvidiaModel,
      nvidiaBaseUrl,
      openrouterApiKey,
      openrouterModel,
      openrouterBaseUrl,
      agentrouterApiKey,
      agentrouterModel,
      agentrouterBaseUrl,
      aiNodesKeyId,
      aiScrapModel,
      aiMindModel,
    }
    const res = await fetch(`${AUTOMATIONS_API}/app-config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (res.ok) {
      setCfgNotice('Configuration saved cleanly.')
      window.setTimeout(() => setCfgNotice(null), 2500)
    }
  }

  const addKeyProfile = (prov: AIProviderId) => {
    const id = `key_${prov}_${Date.now().toString(36)}`
    const next: ProviderKeyProfile = {
      id,
      provider: prov,
      label: `${PROVIDER_CATALOG[prov].name} Key`,
      apiKey: '',
      baseUrl: PROVIDER_CATALOG[prov].defaultBaseUrl || undefined,
      models: [PROVIDER_CATALOG[prov].models[0]],
    }
    setKeyProfiles((p) => [...p, next])
    if (!activeKeyId) setActiveKeyId(id)
  }

  const emptyVars = (currentWf?.variables || []).filter((v) => !v.defaultValue?.trim())
  const lockedVars = (currentWf?.variables || []).filter((v) => v.defaultValue?.trim())

  return (
    <div className="h-screen w-screen flex flex-col bg-[#080C14] text-gray-200 font-sans overflow-hidden">
      {/* Header */}
      <div className="px-6 py-3.5 bg-[#0F172A] border-b border-gray-800 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-white flex items-center justify-center p-1 shadow">
            <img src={samLogoImg} alt="SAM" className="w-7 h-7 object-contain" />
          </div>
          <div>
            <h1 className="text-sm font-bold text-white tracking-wide">{appName}</h1>
            <p className="text-[11px] text-gray-400">
              {appDesc || 'Standalone SAM Automation Runner with bundled SamTools Bridge'}
            </p>
          </div>
        </div>

        {/* 3 Main Tabs */}
        <div className="flex items-center gap-1.5 bg-gray-900 p-1 rounded-xl border border-gray-800">
          <button
            type="button"
            onClick={() => setActiveTab('run')}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition ${
              activeTab === 'run' ? 'bg-cyan-600 text-white shadow' : 'text-gray-400 hover:text-white'
            }`}
          >
            <FileSpreadsheet size={13} /> Run Workflow
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('config')}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition ${
              activeTab === 'config' ? 'bg-violet-600 text-white shadow' : 'text-gray-400 hover:text-white'
            }`}
          >
            <Settings size={13} /> Configuration
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('auth')}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition ${
              activeTab === 'auth' ? 'bg-amber-600 text-white shadow' : 'text-gray-400 hover:text-white'
            }`}
          >
            <KeyRound size={13} /> Auth Section
          </button>
        </div>

        {/* Browser SamTools Quick Pill */}
        <button
          type="button"
          onClick={handleLaunchSamtoolsBrowser}
          className={`px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition ${
            samtoolsConnected
              ? 'bg-emerald-950/60 border-emerald-500/40 text-emerald-300'
              : 'bg-gray-900 hover:bg-gray-800 border-gray-700 text-gray-300'
          }`}
          title="Launch Chrome preloaded with bundled SamTools Chrome extension"
        >
          <Chrome size={13} />
          <span>{samtoolsConnected ? 'SamTools Connected' : 'Launch SamTools Chrome'}</span>
        </button>
      </div>

      {browserNotice && (
        <div className="px-6 py-2 bg-cyan-950/40 border-b border-cyan-500/30 text-xs text-cyan-200 flex items-center justify-between">
          <span>{browserNotice}</span>
          <button onClick={() => setBrowserNotice(null)} className="text-gray-400 hover:text-white cursor-pointer">×</button>
        </div>
      )}

      {/* TAB 1: WORKFLOW RUNNER (Sample CSV Download + CSV Upload & Execution) */}
      {activeTab === 'run' && (
        <div className="flex-1 overflow-y-auto p-6">
          <div className="max-w-4xl mx-auto space-y-5">
            {workflows.length > 1 && (
              <div className="flex items-center gap-2 text-xs">
                <span className="text-gray-400 font-semibold">Workflow:</span>
                <select
                  value={currentWf?.id || ''}
                  onChange={(e) => setSelectedWfId(e.target.value)}
                  className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                >
                  {workflows.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name} ({w.type === 'auto' ? 'CSV Batch' : 'Manual'})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {usesSamtools && !samtoolsConnected && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="text-amber-200">
                  This workflow uses browser/SamTools actions or Login &amp; Capture. Launch Chrome with the bundled SamTools extension when running browser steps.
                </div>
                <button
                  type="button"
                  onClick={handleLaunchSamtoolsBrowser}
                  className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-bold cursor-pointer"
                >
                  Launch Browser
                </button>
              </div>
            )}

            {currentWf?.type === 'auto' ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-3">
                  <div className="text-xs font-bold text-cyan-300 uppercase tracking-wider">
                    Step 1 · Download Example CSV
                  </div>
                  <p className="text-xs text-gray-400 leading-relaxed">
                    Download the ready-to-fill CSV template containing the required input columns for{' '}
                    <span className="text-white font-semibold">{currentWf.name}</span>.
                  </p>
                  {currentWf.variables.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {currentWf.variables.map((v) => (
                        <span
                          key={v.name}
                          className="text-[10px] font-mono px-2 py-0.5 rounded bg-gray-900 border border-gray-700 text-cyan-200"
                        >
                          {v.name}
                        </span>
                      ))}
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={handleDownloadSampleCsv}
                    className="w-full py-2.5 px-4 rounded-xl bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-bold text-white flex items-center justify-center gap-2 cursor-pointer transition"
                  >
                    <Download size={14} className="text-cyan-400" />
                    Download Example CSV
                  </button>
                </div>

                <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-3">
                  <div className="text-xs font-bold text-violet-300 uppercase tracking-wider">
                    Step 2 · Upload Filled CSV &amp; Run
                  </div>
                  <label className="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-gray-700 hover:border-cyan-500/70 bg-gray-900/60 p-4 cursor-pointer transition text-center gap-1.5">
                    <Upload size={18} className="text-cyan-400" />
                    <span className="text-xs font-semibold text-white">
                      {csvFileName ? csvFileName : 'Click to upload CSV file'}
                    </span>
                    <span className="text-[10px] text-gray-400">
                      {csvFileName
                        ? `${csvRowCount} data row(s) detected`
                        : 'Or leave empty to dry-run sample row'}
                    </span>
                    <input type="file" accept=".csv,.txt" onChange={handleUploadCsv} className="hidden" />
                  </label>
                  <div className="flex gap-2">
                    {!isRunning ? (
                      <button
                        type="button"
                        onClick={handleRunWorkflow}
                        className="flex-1 py-2.5 px-4 rounded-xl bg-gradient-to-r from-cyan-600 to-violet-600 hover:from-cyan-500 hover:to-violet-500 text-xs font-bold text-white flex items-center justify-center gap-2 cursor-pointer shadow"
                      >
                        <Play size={14} /> Run Automation
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={handleStopRun}
                        className="flex-1 py-2.5 px-4 rounded-xl bg-rose-600 hover:bg-rose-500 text-xs font-bold text-white flex items-center justify-center gap-2 cursor-pointer"
                      >
                        <Square size={14} /> Stop Execution
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-4">
                <div className="text-xs font-bold text-cyan-300 uppercase tracking-wider">
                  Workflow Inputs &amp; Execution
                </div>
                {emptyVars.filter((v) => !outputVarSet.has(v.name.toLowerCase())).length === 0 ? (
                  <p className="text-xs text-gray-400">No runtime inputs required. Click Run to start.</p>
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {emptyVars
                      .filter((v) => !outputVarSet.has(v.name.toLowerCase()))
                      .map((v) => (
                      <div key={v.name}>
                        <label className="text-[11px] font-mono text-gray-300 flex items-center gap-1.5 mb-1">
                          <span>{v.name}</span>
                          {v.varType === 'file' && (
                            <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/40 text-emerald-300">
                              File
                            </span>
                          )}
                        </label>
                        <div className="flex items-center gap-2">
                          <input
                            type="text"
                            value={manualInputs[v.name] || ''}
                            onChange={(e) => setManualInputs((p) => ({ ...p, [v.name]: e.target.value }))}
                            placeholder={v.varType === 'file' ? `Upload or paste file path for ${v.name}...` : (v.description || `Enter ${v.name}`)}
                            className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                          />
                          {v.varType === 'file' && (
                            <label className="px-2.5 py-2 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer flex-shrink-0">
                              <Upload size={11} /> File
                              <input
                                type="file"
                                className="hidden"
                                onChange={async (e) => {
                                  const f = e.target.files?.[0]
                                  if (!f) return
                                  try {
                                    const savedPath = await uploadAutomationFile(f)
                                    setManualInputs((p) => ({ ...p, [v.name]: savedPath }))
                                  } catch {}
                                  e.target.value = ''
                                }}
                              />
                            </label>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {lockedVars.length > 0 && (
                  <div className="flex flex-wrap gap-2 text-[10px] text-amber-300">
                    {lockedVars.map((v) => (
                      <span key={v.name} className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-gray-900 border border-amber-500/30">
                        <Lock size={10} /> {v.name} = {v.defaultValue}
                      </span>
                    ))}
                  </div>
                )}
                <div>
                  {!isRunning ? (
                    <button
                      type="button"
                      onClick={handleRunWorkflow}
                      className="py-2.5 px-5 rounded-xl bg-gradient-to-r from-cyan-600 to-violet-600 text-xs font-bold text-white inline-flex items-center gap-2 cursor-pointer"
                    >
                      <Play size={14} /> Run Automation
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={handleStopRun}
                      className="py-2.5 px-5 rounded-xl bg-rose-600 text-xs font-bold text-white inline-flex items-center gap-2 cursor-pointer"
                    >
                      <Square size={14} /> Stop Execution
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Progress & Output */}
            {(isRunning || logs.length > 0 || finalResult) && (
              <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-bold text-white flex items-center gap-2">
                    <Sparkles size={14} className="text-cyan-400" />
                    <span>Execution Status &amp; Logs</span>
                    {rowProgress.total > 0 && (
                      <span className="text-[11px] font-mono text-cyan-300 bg-gray-900 px-2 py-0.5 rounded border border-gray-800">
                        Row {rowProgress.current}/{rowProgress.total} ({rowProgress.succeeded} ok · {rowProgress.failed} failed)
                      </span>
                    )}
                  </div>
                  {(finalResult?.output_csv_path || finalResult?.output_csv_ready) && activeRunId && (
                    <a
                      href={`${AUTOMATIONS_API}/runs/${activeRunId}/output-csv`}
                      download
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold inline-flex items-center gap-1.5"
                    >
                      <Download size={13} /> Download Output CSV
                    </a>
                  )}
                </div>
                <pre className="bg-[#080C14] border border-gray-800 rounded-xl p-3.5 text-[11px] font-mono text-cyan-100 max-h-80 overflow-y-auto whitespace-pre-wrap">
                  {logs.join('\n') || 'Running...'}
                </pre>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: CONFIGURATION (All 4 SAM Providers + Key Profiles + AI Node Models) */}
      {activeTab === 'config' && (
        <div className="flex-1 overflow-y-auto p-6">
          <div className="max-w-4xl mx-auto space-y-5">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-white">AI Provider, API Keys &amp; Models Configuration</h2>
                <p className="text-xs text-gray-400">Supports Gemini, NVIDIA NIM, OpenRouter, and AgentRouter + per-node overrides.</p>
              </div>
              <button
                type="button"
                onClick={handleSaveConfig}
                className="px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-600 to-violet-600 hover:from-cyan-500 hover:to-violet-500 text-xs font-bold text-white flex items-center gap-1.5 cursor-pointer shadow"
              >
                <Save size={14} /> Save Configuration
              </button>
            </div>

            {cfgNotice && (
              <div className="px-3.5 py-2 rounded-lg bg-emerald-950/60 border border-emerald-500/40 text-emerald-300 text-xs flex items-center gap-2">
                <CheckCircle2 size={14} /> {cfgNotice}
              </div>
            )}

            {/* Active Provider Selector */}
            <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-3">
              <div className="text-xs font-bold text-gray-300 uppercase">Primary AI Provider</div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {(['gemini', 'nvidia', 'openrouter', 'agentrouter'] as AIProviderId[]).map((pid) => (
                  <button
                    key={pid}
                    type="button"
                    onClick={() => setProvider(pid)}
                    className={`py-2 px-3 rounded-xl border text-xs font-bold cursor-pointer transition ${
                      provider === pid
                        ? 'bg-cyan-600/25 border-cyan-400 text-white'
                        : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'
                    }`}
                  >
                    {PROVIDER_CATALOG[pid].name}
                  </button>
                ))}
              </div>
            </div>

            {/* Per-Provider Credentials & Model Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {([
                {
                  id: 'gemini' as AIProviderId,
                  key: geminiApiKey,
                  setKey: setGeminiApiKey,
                  model: geminiModel,
                  setModel: setGeminiModel,
                },
                {
                  id: 'nvidia' as AIProviderId,
                  key: nvidiaApiKey,
                  setKey: setNvidiaApiKey,
                  model: nvidiaModel,
                  setModel: setNvidiaModel,
                  baseUrl: nvidiaBaseUrl,
                  setBaseUrl: setNvidiaBaseUrl,
                },
                {
                  id: 'openrouter' as AIProviderId,
                  key: openrouterApiKey,
                  setKey: setOpenrouterApiKey,
                  model: openrouterModel,
                  setModel: setOpenrouterModel,
                  baseUrl: openrouterBaseUrl,
                  setBaseUrl: setOpenrouterBaseUrl,
                },
                {
                  id: 'agentrouter' as AIProviderId,
                  key: agentrouterApiKey,
                  setKey: setAgentrouterApiKey,
                  model: agentrouterModel,
                  setModel: setAgentrouterModel,
                  baseUrl: agentrouterBaseUrl,
                  setBaseUrl: setAgentrouterBaseUrl,
                },
              ]).map((p) => {
                const meta = PROVIDER_CATALOG[p.id]
                const shown = Boolean(showSecrets[p.id])
                return (
                  <div key={p.id} className="rounded-2xl border border-gray-800 bg-[#0F172A] p-4 space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-white">{meta.name}</span>
                      {provider === p.id && (
                        <span className="text-[10px] px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-300 font-bold">
                          ACTIVE
                        </span>
                      )}
                    </div>
                    <div>
                      <label className="text-[10px] text-gray-400 block mb-1">API Key</label>
                      <div className="flex items-center gap-1.5">
                        <input
                          type={shown ? 'text' : 'password'}
                          value={p.key}
                          onChange={(e) => p.setKey(e.target.value)}
                          placeholder={meta.keyPlaceholder}
                          className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono"
                        />
                        <button
                          type="button"
                          onClick={() => setShowSecrets((s) => ({ ...s, [p.id]: !s[p.id] }))}
                          className="p-1.5 rounded-lg bg-gray-800 text-gray-400 hover:text-white cursor-pointer"
                        >
                          {shown ? <EyeOff size={13} /> : <Eye size={13} />}
                        </button>
                      </div>
                    </div>
                    <div>
                      <label className="text-[10px] text-gray-400 block mb-1">Model</label>
                      <div className="flex gap-1.5">
                        <select
                          value={meta.models.includes(p.model) ? p.model : '__custom__'}
                          onChange={(e) => {
                            if (e.target.value !== '__custom__') p.setModel(e.target.value)
                          }}
                          className="bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white"
                        >
                          {meta.models.map((m) => (
                            <option key={m} value={m}>{m}</option>
                          ))}
                          <option value="__custom__">Custom...</option>
                        </select>
                        <input
                          type="text"
                          value={p.model}
                          onChange={(e) => p.setModel(e.target.value)}
                          placeholder="Model ID"
                          className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono"
                        />
                      </div>
                    </div>
                    {p.baseUrl !== undefined && p.setBaseUrl && (
                      <div>
                        <label className="text-[10px] text-gray-400 block mb-1">Base URL</label>
                        <input
                          type="text"
                          value={p.baseUrl}
                          onChange={(e) => p.setBaseUrl?.(e.target.value)}
                          className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-gray-300 font-mono"
                        />
                      </div>
                    )}
                  </div>
                )
              })}
            </div>

            {/* Key Profiles & AI Nodes Default Overrides */}
            <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-bold text-white">AI Nodes Key &amp; Key Profiles (Optional)</div>
                <div className="flex gap-1.5">
                  {(['gemini', 'nvidia', 'openrouter', 'agentrouter'] as AIProviderId[]).map((pid) => (
                    <button
                      key={pid}
                      type="button"
                      onClick={() => addKeyProfile(pid)}
                      className="px-2 py-1 rounded bg-gray-800 hover:bg-gray-700 text-[10px] text-cyan-300 font-semibold flex items-center gap-1 cursor-pointer"
                    >
                      <Plus size={10} /> {PROVIDER_CATALOG[pid].name}
                    </button>
                  ))}
                </div>
              </div>

              {keyProfiles.map((kp, idx) => (
                <div key={kp.id} className="grid grid-cols-1 md:grid-cols-4 gap-2 bg-gray-900/80 border border-gray-800 rounded-xl p-2.5 items-center">
                  <input
                    type="text"
                    value={kp.label}
                    onChange={(e) =>
                      setKeyProfiles((arr) => arr.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))
                    }
                    placeholder="Profile label"
                    className="bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-white"
                  />
                  <input
                    type="password"
                    value={kp.apiKey}
                    onChange={(e) =>
                      setKeyProfiles((arr) => arr.map((x, i) => (i === idx ? { ...x, apiKey: e.target.value } : x)))
                    }
                    placeholder="API Key"
                    className="bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-white font-mono"
                  />
                  <input
                    type="text"
                    value={(kp.models || []).join(', ')}
                    onChange={(e) =>
                      setKeyProfiles((arr) =>
                        arr.map((x, i) =>
                          i === idx
                            ? { ...x, models: e.target.value.split(',').map((s) => s.trim()).filter(Boolean) }
                            : x
                        )
                      )
                    }
                    placeholder="Models (comma-separated)"
                    className="bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-white font-mono"
                  />
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setAiNodesKeyId(aiNodesKeyId === kp.id ? '' : kp.id)}
                      className={`px-2 py-1 rounded text-[10px] font-bold cursor-pointer ${
                        aiNodesKeyId === kp.id
                          ? 'bg-violet-600 text-white'
                          : 'bg-gray-800 text-gray-400 hover:text-white'
                      }`}
                    >
                      {aiNodesKeyId === kp.id ? 'AI Nodes Key ✓' : 'Use for AI Nodes'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setKeyProfiles((arr) => arr.filter((_, i) => i !== idx))}
                      className="p-1 text-gray-500 hover:text-rose-400 cursor-pointer"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              ))}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
                <div>
                  <label className="text-[10px] text-gray-400 block mb-1">Default AI Scrap Model Override (optional)</label>
                  <input
                    type="text"
                    value={aiScrapModel}
                    onChange={(e) => setAiScrapModel(e.target.value)}
                    placeholder="e.g. gemini-2.5-flash"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono"
                  />
                </div>
                <div>
                  <label className="text-[10px] text-gray-400 block mb-1">Default AI Mind Model Override (optional)</label>
                  <input
                    type="text"
                    value={aiMindModel}
                    onChange={(e) => setAiMindModel(e.target.value)}
                    placeholder="e.g. gemini-2.5-pro"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: AUTH VAULT (Manual Token + Login & Capture) */}
      {activeTab === 'auth' && (
        <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
          {requiredAuthProfiles.length > 0 && (
            <div className="px-6 py-2.5 bg-amber-950/30 border-b border-amber-500/30 text-xs text-amber-200 flex flex-wrap items-center gap-2">
              <span className="font-bold">Auth Profiles used by this workflow:</span>
              {requiredAuthProfiles.map((ap) => (
                <span key={ap.id} className="px-2 py-0.5 rounded bg-gray-900 border border-amber-500/40 font-mono text-[11px]">
                  {ap.label || ap.id} ({ap.auth_type || 'token'})
                </span>
              ))}
            </div>
          )}
          <div className="flex-1 flex min-h-0 overflow-hidden">
            <AuthVaultPanel />
          </div>
        </div>
      )}
    </div>
  )
}
