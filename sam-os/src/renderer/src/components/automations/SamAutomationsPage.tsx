import React, { useEffect, useState } from 'react'
import {
  Workflow,
  Boxes,
  Bot,
  Save,
  Play,
  Plus,
  Trash2,
  Cpu,
  CheckCircle2,
  X,
  KeyRound,
  Download,
  Upload,
  Package,
  Loader2,
  AlertTriangle,
  Mic,
  NotebookPen,
  Webhook,
  Activity,
  MessageCircle,
} from 'lucide-react'
import { useSamTheme } from '../../utils/samTheme'
import { AppearancePopover } from '../AppearancePopover'
import { LiveVoiceProvider, useLiveVoice } from '../../context/LiveVoiceContext'
import LiveTextareaOverlay from '../LiveTextareaOverlay'
import ImplementationPlanCard from '../ImplementationPlanCard'
import SubagentPreviewCard from '../SubagentPreviewCard'
import SubagentTeamPanel from './SubagentTeamPanel'
import ChannelsWebhooksPanel from './ChannelsWebhooksPanel'
import SystemLogsPanel from './SystemLogsPanel'
import ChannelChatsPanel from './ChannelChatsPanel'
import {
  AUTOMATIONS_API,
  NodeManifest,
  NodeRunStatus,
  SamscriptType,
  SamscriptWorkflow,
} from './types'
import { VariablesBar } from './VariablesBar'
import { SamscriptCanvas } from './SamscriptCanvas'
import { NodeInspectorPanel } from './NodeInspectorPanel'
import { RunWorkflowDrawer } from './RunWorkflowDrawer'
import { AutomationLabsPanel } from './AutomationLabsPanel'
import { AuthVaultPanel } from './AuthVaultPanel'

const createBlankWorkflow = (type: SamscriptType): SamscriptWorkflow => ({
  id: '',
  type,
  name: type === 'auto' ? 'Untitled Auto-samscript (CSV)' : 'Untitled M-samscript',
  description: '',
  variables: [],
  nodes: [
    {
      id: 'node_start',
      kind: 'start',
      label: 'Start',
      position: { x: 260, y: 40 },
      config: {},
      inputModes: {},
    },
    ...(type === 'manual'
      ? [
          {
            id: 'node_end',
            kind: 'end',
            label: 'End Node',
            position: { x: 260, y: 340 },
            config: { remark: 'Completed successfully', return_variables: [] },
            inputModes: {},
          },
        ]
      : []),
  ],
  edges: [],
})

function SamAutomationsPageInner() {
  const live = useLiveVoice()
  const { theme, isLight, toggleTheme } = useSamTheme()
  const [sectionTab, setSectionTab] = useState<'node_based' | 'labs' | 'auth_vault' | 'subagent' | 'channels' | 'channel_chats' | 'system_logs'>(() => {
    try {
      const hash = window.location.hash
      const params = new URLSearchParams(hash.includes('?') ? hash.split('?')[1] : '')
      const t = params.get('tab')
      if (t && ['node_based', 'labs', 'auth_vault', 'subagent', 'channels', 'channel_chats', 'system_logs'].includes(t)) {
        return t as 'node_based' | 'labs' | 'auth_vault' | 'subagent' | 'channels' | 'channel_chats' | 'system_logs'
      }
    } catch {}
    return 'node_based'
  })
  const [isCanvasFullscreen, setIsCanvasFullscreen] = useState(false)
  const [dismissedPlanKey, setDismissedPlanKey] = useState('')
  const [dismissedDraftKey, setDismissedDraftKey] = useState('')
  const [workflows, setWorkflows] = useState<SamscriptWorkflow[]>([])
  const [currentWf, setCurrentWf] = useState<SamscriptWorkflow>(() => createBlankWorkflow('manual'))
  const [nodeManifests, setNodeManifests] = useState<NodeManifest[]>([])
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [runStatuses, setRunStatuses] = useState<Record<string, NodeRunStatus>>({})
  const [isRunDrawerOpen, setIsRunDrawerOpen] = useState(false)
  const [saveModalOpen, setSaveModalOpen] = useState(false)
  const [saveToast, setSaveToast] = useState<string | null>(null)
  const [layaStatus, setLayaStatus] = useState<{ loaded: boolean; mode: string }>({
    loaded: false,
    mode: 'laya_fast_semantic',
  })
  const [exportModalOpen, setExportModalOpen] = useState(false)
  const [exportAppFormat, setExportAppFormat] = useState<'deb' | 'exe'>('deb')
  const [exportAppName, setExportAppName] = useState('')
  const [exportAppDesc, setExportAppDesc] = useState('')
  const [exportIncludeMb, setExportIncludeMb] = useState(true)
  const [exportBuilding, setExportBuilding] = useState(false)
  const [exportResult, setExportResult] = useState<any>(null)
  const [exportError, setExportError] = useState<string | null>(null)

  const fetchNodeAddons = async () => {
    try {
      const res = await fetch(`${AUTOMATIONS_API}/addons/nodes`)
      const data = await res.json()
      setNodeManifests(data.nodes || [])
    } catch {}
  }

  const fetchWorkflows = async () => {
    try {
      const res = await fetch(`${AUTOMATIONS_API}/workflows`)
      const data = await res.json()
      setWorkflows(data.workflows || [])
    } catch {}
  }

  const fetchLayaStatus = async () => {
    try {
      const res = await fetch(`${AUTOMATIONS_API}/laya/status`)
      const data = await res.json()
      setLayaStatus({ loaded: Boolean(data.loaded), mode: data.mode || 'uninitialized' })
    } catch {}
  }

  useEffect(() => {
    fetchNodeAddons()
    fetchWorkflows()
    fetchLayaStatus()

    const refreshAll = () => {
      fetchNodeAddons()
      fetchWorkflows()
    }
    const onVisChange = () => {
      if (document.visibilityState === 'visible') {
        refreshAll()
      }
    }
    window.addEventListener('focus', refreshAll)
    document.addEventListener('visibilitychange', onVisChange)
    return () => {
      window.removeEventListener('focus', refreshAll)
      document.removeEventListener('visibilitychange', onVisChange)
    }
  }, [])

  useEffect(() => {
    if (sectionTab === 'node_based' || sectionTab === 'labs') {
      fetchNodeAddons()
      fetchWorkflows()
    }
  }, [sectionTab])

  const { subscribeEvents, updateUiContext } = live

  // Real-time refresh when SAM Live creates/updates nodes or samscripts
  useEffect(() => {
    return subscribeEvents((evt) => {
      if (evt.type === 'addons_updated') {
        fetchNodeAddons()
      } else if (evt.type === 'workflow_updated') {
        fetchWorkflows()
        if (evt.workflow && evt.workflow.id && evt.workflow.id === currentWf.id) {
          setCurrentWf(evt.workflow)
        }
      }
    })
  }, [subscribeEvents, currentWf.id])

  // Sync Automations Studio context (workflow & selected node) to active Gemini Live session
  useEffect(() => {
    const sel = currentWf.nodes.find((n) => n.id === selectedNodeId)
    updateUiContext({
      page: 'automations',
      section: sectionTab,
      workflow_id: currentWf.id,
      workflow_name: currentWf.name,
      selected_node_id: selectedNodeId || '',
      selected_node_kind: sel?.kind || '',
      selected_node_label: sel?.label || '',
    })
  }, [updateUiContext, sectionTab, currentWf.id, currentWf.name, selectedNodeId, currentWf.nodes])

  const handleSaveWorkflow = async (overrideName?: string, overrideDesc?: string): Promise<SamscriptWorkflow | undefined> => {
    const payload: SamscriptWorkflow = {
      ...currentWf,
      name: (overrideName ?? currentWf.name).trim() || 'Untitled Samscript',
      description: overrideDesc ?? currentWf.description,
    }
    const res = await fetch(`${AUTOMATIONS_API}/workflows`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    const data = await res.json()
    if (data.workflow) {
      setCurrentWf(data.workflow)
      await fetchWorkflows()
      setSaveModalOpen(false)
      setSaveToast(`Saved "${data.workflow.name}"`)
      setTimeout(() => setSaveToast(null), 2500)
      return data.workflow as SamscriptWorkflow
    }
    return undefined
  }

  const handleOpenRun = async () => {
    // Auto-save current graph before opening Runner so backend runs exact latest canvas
    await handleSaveWorkflow()
    setIsRunDrawerOpen(true)
  }

  const handleDeleteWorkflow = async (id: string) => {
    await fetch(`${AUTOMATIONS_API}/workflows/${id}`, { method: 'DELETE' })
    if (currentWf.id === id) {
      setCurrentWf(createBlankWorkflow('manual'))
      setSelectedNodeId(null)
    }
    fetchWorkflows()
  }

  const handleWarmupLaya = async () => {
    setLayaStatus((s) => ({ ...s, mode: 'loading (~421M weights)...' }))
    const res = await fetch(`${AUTOMATIONS_API}/laya/warmup`, { method: 'POST' })
    const data = await res.json()
    setLayaStatus({ loaded: Boolean(data.loaded), mode: data.mode || 'laya_fast_semantic' })
  }

  const handleExportWorkflow = async () => {
    const saved = await handleSaveWorkflow()
    const targetId = saved?.id || currentWf.id
    if (!targetId) return
    const res = await fetch(`${AUTOMATIONS_API}/workflows/${targetId}/export`)
    const data = await res.json()
    if (!res.ok) {
      setSaveToast(data.detail || 'Export failed')
      setTimeout(() => setSaveToast(null), 2500)
      return
    }
    const slug = ((saved?.name || currentWf.name) || targetId).replace(/[^a-zA-Z0-9_-]+/g, '_').toLowerCase()
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${slug}.samscript.json`
    a.click()
    setSaveToast(`Exported "${slug}.samscript.json"`)
    setTimeout(() => setSaveToast(null), 2500)
  }

  const handleImportWorkflowFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f) return
    try {
      const parsed = JSON.parse(await f.text())
      const res = await fetch(`${AUTOMATIONS_API}/workflows/import`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ payload: parsed, overwrite: true }),
      })
      const data = await res.json()
      if (!res.ok) {
        setSaveToast(data.detail || 'Import failed')
        setTimeout(() => setSaveToast(null), 3000)
        return
      }
      await fetchNodeAddons()
      await fetchWorkflows()
      if (data.workflow) {
        setCurrentWf(data.workflow)
        setSelectedNodeId(null)
        setRunStatuses({})
      }
      setSaveToast(`Imported "${data.workflow?.name || 'Samscript'}" (+${data.imported_nodes?.length || 0} nodes)`)
      setTimeout(() => setSaveToast(null), 3000)
    } catch {
      setSaveToast('Invalid Samscript JSON file')
      setTimeout(() => setSaveToast(null), 2500)
    }
  }

  const handleOpenBuildApp = async () => {
    const saved = await handleSaveWorkflow()
    const targetName = saved?.name || currentWf.name || 'SAM Automation App'
    const targetDesc = saved?.description || currentWf.description || ''
    setExportAppName(targetName)
    setExportAppDesc(targetDesc)
    setExportResult(null)
    setExportError(null)
    setExportModalOpen(true)
  }

  const handleBuildStandaloneApp = async () => {
    if (!currentWf.id || exportBuilding) return
    setExportBuilding(true)
    setExportResult(null)
    setExportError(null)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/workflows/${currentWf.id}/export-app`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_format: exportAppFormat,
          app_name: exportAppName.trim() || currentWf.name,
          app_description: exportAppDesc.trim() || currentWf.description,
          include_memorybases: exportIncludeMb,
        }),
      })
      const data = await res.json()
      if (!res.ok) {
        setExportError(data.detail || 'App packaging failed.')
      } else {
        setExportResult(data)
      }
    } catch (err: any) {
      setExportError(err?.message || 'Build request failed.')
    } finally {
      setExportBuilding(false)
    }
  }

  const selectedNode = currentWf.nodes.find((n) => n.id === selectedNodeId) || null
  const selectedManifest = selectedNode
    ? nodeManifests.find((m) => m.kind === selectedNode.kind)
    : undefined

  const activeUiTheme = theme

  return (
    <div
      data-sam-theme={activeUiTheme}
      className="sam-themed-root h-screen w-screen flex flex-col bg-[#080C14] text-gray-200 font-sans overflow-hidden"
    >
      {/* Top SAM OS Automations Header */}
      {!isCanvasFullscreen && (
        <div className="px-4 py-2.5 bg-[#0F172A] border-b border-gray-800 flex flex-wrap items-center justify-between gap-3 flex-shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-500 to-violet-600 flex items-center justify-center text-white shadow-md flex-shrink-0">
            <Workflow size={17} />
          </div>
          <div className="min-w-0">
            <h1 className="text-sm font-bold text-white tracking-wide flex items-center gap-2 truncate">
              SAM OS · Automations Studio
            </h1>
            <p className="text-[0.6875rem] text-gray-400 hidden xl:block truncate">
              Native SAM OS visual samscript workflows, pluggable nodes &amp; subagent orchestration
            </p>
          </div>
        </div>

        {/* Section Tabs: Node-Based | Automation Labs | Auth Vault | Subagent | Channels | Chats | Logs */}
        <div className="flex items-center gap-1 bg-gray-900/90 p-1 rounded-xl border border-gray-800 overflow-x-auto no-scrollbar max-w-full">
          <button
            type="button"
            onClick={() => setSectionTab('node_based')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'node_based'
                ? 'bg-cyan-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Workflow size={13} />
            <span>Node-Based</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('labs')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'labs'
                ? 'bg-violet-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Boxes size={13} />
            <span>Labs</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('auth_vault')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'auth_vault'
                ? 'bg-amber-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <KeyRound size={13} />
            <span>Auth Vault</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('subagent')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'subagent'
                ? 'bg-indigo-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Bot size={13} />
            <span>Subagents</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('channels')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'channels'
                ? 'bg-emerald-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Webhook size={13} />
            <span>Channels</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('channel_chats')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'channel_chats'
                ? 'bg-teal-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <MessageCircle size={13} />
            <span>WA &amp; TG</span>
          </button>

          <button
            type="button"
            onClick={() => setSectionTab('system_logs')}
            className={`px-2.5 h-8 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap flex-shrink-0 ${
              sectionTab === 'system_logs'
                ? 'bg-sky-600 text-white sam-keep-white shadow'
                : 'text-gray-400 hover:text-white'
            }`}
          >
            <Activity size={13} />
            <span>Logs</span>
          </button>
        </div>

        {/* Right Global Appearance + Notepad + Toast */}
        <div className="flex items-center gap-2 flex-shrink-0">
          {saveToast && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-950/70 border border-emerald-500/40 text-emerald-300 text-[0.6875rem] flex items-center gap-1">
              <CheckCircle2 size={12} /> {saveToast}
            </span>
          )}
          <AppearancePopover compact />
          <button
            type="button"
            onClick={live.openNotepadWindow}
            className="h-8 px-2.5 rounded-xl bg-gray-900 hover:bg-gray-800 border border-gray-700 text-xs font-semibold text-emerald-300 flex items-center gap-1.5 cursor-pointer flex-shrink-0"
            title="Open Separate Live Notepad Window (auto-saved to ~/sam_workspace/notes/)"
          >
            <NotebookPen size={13} />
            <span className="hidden md:inline">Notepad</span>
          </button>
          <button
            type="button"
            onClick={live.toggleLive}
            className={`px-2.5 py-1.5 rounded-lg border text-[11px] font-bold flex items-center gap-1.5 cursor-pointer transition ${
              live.isLiveOpen
                ? 'bg-gradient-to-r from-violet-600 to-cyan-600 border-cyan-400 text-white shadow'
                : 'bg-gray-900 hover:bg-gray-800 border-gray-700 text-cyan-300'
            }`}
            title="Discuss nodes & workflows with SAM Gemini 3.8 Live"
          >
            <Mic size={12} />
            <span>{live.isLiveOpen ? 'Live On' : 'Live Voice'}</span>
          </button>
          <button
            type="button"
            onClick={handleWarmupLaya}
            className="px-2.5 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 border border-gray-700 text-[11px] font-mono text-gray-300 flex items-center gap-1.5 cursor-pointer"
            title="Laya (~421M) runs directly inside sam-os. Click to preload weights."
          >
            <Cpu size={12} className={layaStatus.loaded ? 'text-emerald-400' : 'text-violet-400'} />
            <span>Laya: {layaStatus.loaded ? '421M Ready' : layaStatus.mode}</span>
          </button>
        </div>
        </div>
      )}

      {/* SECTION 1: NODE-BASED AUTOMATIONS (PHASE 1) */}
      {sectionTab === 'node_based' && (
        <div className="flex-1 flex min-h-0 overflow-hidden">
          {/* Far Left Saved Workflows Library */}
          {!isCanvasFullscreen && (
            <div className="w-60 border-r border-gray-800 bg-[#090D16] flex flex-col p-3 gap-3 flex-shrink-0">
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setCurrentWf(createBlankWorkflow('manual'))
                  setSelectedNodeId(null)
                  setRunStatuses({})
                }}
                className="py-1.5 px-2 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/30 border border-cyan-500/40 text-cyan-300 text-[11px] font-bold flex items-center justify-center gap-1 cursor-pointer"
              >
                <Plus size={12} /> M-script
              </button>
              <button
                type="button"
                onClick={() => {
                  setCurrentWf(createBlankWorkflow('auto'))
                  setSelectedNodeId(null)
                  setRunStatuses({})
                }}
                className="py-1.5 px-2 rounded-lg bg-amber-600/20 hover:bg-amber-600/30 border border-amber-500/40 text-amber-300 text-[11px] font-bold flex items-center justify-center gap-1 cursor-pointer"
              >
                <Plus size={12} /> Auto-CSV
              </button>
            </div>

            <div className="flex items-center justify-between px-1">
              <span className="text-[10px] font-bold text-gray-500 uppercase tracking-wider">
                Saved Samscripts ({workflows.length})
              </span>
              <label
                title="Import Samscript (.samscript.json or workflow JSON)"
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-gray-800 hover:bg-gray-700 border border-gray-700 text-[10px] font-semibold text-cyan-300 cursor-pointer"
              >
                <Upload size={10} /> Import
                <input
                  type="file"
                  accept=".json"
                  onChange={handleImportWorkflowFile}
                  className="hidden"
                />
              </label>
            </div>

            <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
              {workflows.map((wf) => (
                <div
                  key={wf.id}
                  onClick={() => {
                    setCurrentWf(wf)
                    setSelectedNodeId(null)
                    setRunStatuses({})
                  }}
                  className={`rounded-xl border p-2.5 cursor-pointer transition ${
                    currentWf.id === wf.id
                      ? 'bg-gray-800/90 border-cyan-500/60'
                      : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span
                      className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded ${
                        wf.type === 'auto'
                          ? 'bg-amber-500/20 text-amber-300'
                          : 'bg-cyan-500/20 text-cyan-300'
                      }`}
                    >
                      {wf.type === 'auto' ? 'Auto' : 'M-Type'}
                    </span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleDeleteWorkflow(wf.id)
                      }}
                      className="p-0.5 text-gray-500 hover:text-rose-400 cursor-pointer"
                    >
                      <Trash2 size={11} />
                    </button>
                  </div>
                  <div className="text-xs font-bold text-white truncate mt-1">{wf.name}</div>
                  <div className="text-[10px] text-gray-400 truncate">
                    {wf.nodes?.length || 0} nodes • {wf.variables?.length || 0} vars
                  </div>
                </div>
              ))}
            </div>
          </div>
          )}

          {/* Center Workflow Builder Area */}
          <div className="flex-1 flex flex-col min-w-0">
            {/* Script Title & Action Toolbar */}
            {!isCanvasFullscreen && (
              <>
                <div className="px-4 py-2.5 bg-[#0F172A]/80 border-b border-gray-800 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0 flex-1">
                <select
                  value={currentWf.type}
                  onChange={(e) =>
                    setCurrentWf((prev) => ({
                      ...prev,
                      type: e.target.value as SamscriptType,
                    }))
                  }
                  className="bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-xs font-bold text-cyan-300 cursor-pointer"
                >
                  <option value="manual">M-samscript (Manual Tool)</option>
                  <option value="auto">Auto-samscript (CSV Loop)</option>
                </select>
                <input
                  type="text"
                  value={currentWf.name}
                  onChange={(e) => setCurrentWf((p) => ({ ...p, name: e.target.value }))}
                  placeholder="Workflow name..."
                  className="bg-transparent border-b border-gray-800 focus:border-cyan-500 text-sm font-bold text-white focus:outline-none min-w-[200px]"
                />
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleExportWorkflow}
                  className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-bold text-cyan-300 flex items-center gap-1.5 cursor-pointer"
                  title="Export Samscript + custom nodes as portable .samscript.json"
                >
                  <Download size={13} /> Export
                </button>
                <button
                  type="button"
                  onClick={handleOpenBuildApp}
                  className="px-3 py-1.5 rounded-lg bg-violet-950/70 hover:bg-violet-900/80 border border-violet-500/40 text-xs font-bold text-violet-200 flex items-center gap-1.5 cursor-pointer"
                  title="Build standalone installable desktop app (.deb / .exe)"
                >
                  <Package size={13} /> Build App
                </button>
                <button
                  type="button"
                  onClick={() => setSaveModalOpen(true)}
                  className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-bold text-gray-200 flex items-center gap-1.5 cursor-pointer"
                >
                  <Save size={13} /> Save Script
                </button>
                <button
                  type="button"
                  onClick={handleOpenRun}
                  title="Save & Run Samscript (R or Ctrl+Enter)"
                  className="px-4 py-1.5 rounded-lg bg-gradient-to-r from-cyan-600 to-emerald-600 hover:from-cyan-500 hover:to-emerald-500 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer shadow"
                >
                  <Play size={13} /> Run
                </button>
              </div>
            </div>

            {/* Declared Variables Bar */}
            <VariablesBar
              workflowType={currentWf.type}
              variables={currentWf.variables}
              onChange={(nextVars) => setCurrentWf((p) => ({ ...p, variables: nextVars }))}
            />
              </>
            )}

            {/* Visual Graph Canvas + Right Node Inspector */}
            <div className="flex-1 flex min-h-0 overflow-hidden">
              <SamscriptCanvas
                workflowType={currentWf.type}
                nodes={currentWf.nodes}
                edges={currentWf.edges}
                nodeManifests={nodeManifests}
                variables={currentWf.variables}
                selectedNodeId={selectedNodeId}
                runStatuses={runStatuses}
                isFullscreen={isCanvasFullscreen}
                theme={theme}
                onToggleTheme={toggleTheme}
                onToggleFullscreen={() => setIsCanvasFullscreen((v) => !v)}
                onRunWorkflow={isRunDrawerOpen ? undefined : handleOpenRun}
                onSelectNode={setSelectedNodeId}
                onChangeNodes={(nextNodes) => setCurrentWf((p) => ({ ...p, nodes: nextNodes }))}
                onChangeEdges={(nextEdges) => setCurrentWf((p) => ({ ...p, edges: nextEdges }))}
                onChangeVariables={(nextVars) => setCurrentWf((p) => ({ ...p, variables: nextVars }))}
              />

              {(!isCanvasFullscreen || selectedNode) && (
                <NodeInspectorPanel
                  workflowType={currentWf.type}
                  node={selectedNode}
                  manifest={selectedManifest}
                  variables={currentWf.variables}
                  onUpdateNode={(patch) => {
                    if (!selectedNode) return
                    setCurrentWf((p) => ({
                      ...p,
                      nodes: p.nodes.map((n) => (n.id === selectedNode.id ? { ...n, ...patch } : n)),
                    }))
                  }}
                  onDeleteNode={(id) => {
                    setCurrentWf((p) => ({
                      ...p,
                      nodes: p.nodes.filter((n) => n.id !== id),
                      edges: p.edges.filter((e) => e.source !== id && e.target !== id),
                    }))
                    setSelectedNodeId(null)
                  }}
                />
              )}
            </div>
          </div>
        </div>
      )}

      {/* SECTION 2: AUTOMATION LABS (PLUGGABLE NODES & TOOLS CODE STUDIO) */}
      {sectionTab === 'labs' && <AutomationLabsPanel onRegistryUpdated={fetchNodeAddons} />}

      {/* SECTION 3: AUTH VAULT (JWT / SESSION LOGIN & CAPTURE) */}
      {sectionTab === 'auth_vault' && <AuthVaultPanel />}

      {/* SECTION 4: SUBAGENT AUTOMATION (PHASE 2 TEMPLATE STUDIO & TEAM ROOMS) */}
      {sectionTab === 'subagent' && <SubagentTeamPanel nodes={nodeManifests} />}

      {/* SECTION 5: CHANNELS & WEBHOOKS (WHATSAPP QR/CLOUD, TELEGRAM, INSTAGRAM, WEBHOOKS) */}
      {sectionTab === 'channels' && <ChannelsWebhooksPanel onOpenChats={() => setSectionTab('channel_chats')} />}

      {/* SECTION 6: DEDICATED WHATSAPP & TELEGRAM CHAT MANAGER */}
      {sectionTab === 'channel_chats' && <ChannelChatsPanel />}

      {/* SECTION 7: SYSTEM ACTIVITY LOGS (LAST 100 API, CHAT & SUBAGENT EVENTS) */}
      {sectionTab === 'system_logs' && <SystemLogsPanel />}

      {/* Save Script Modal (Name & Description) */}
      {saveModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-[#0F172A] border border-gray-700 p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-white">Save {currentWf.type === 'auto' ? 'Auto-samscript' : 'M-samscript'}</h3>
              <button
                type="button"
                onClick={() => setSaveModalOpen(false)}
                className="text-gray-400 hover:text-white cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="text-[11px] font-bold text-gray-400 block mb-1">Script Name</label>
                <input
                  type="text"
                  value={currentWf.name}
                  onChange={(e) => setCurrentWf((p) => ({ ...p, name: e.target.value }))}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>
              <div>
                <label className="text-[11px] font-bold text-gray-400 block mb-1">Description</label>
                <textarea
                  rows={3}
                  value={currentWf.description}
                  onChange={(e) => setCurrentWf((p) => ({ ...p, description: e.target.value }))}
                  placeholder="Describe inputs and what this samscript automates..."
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setSaveModalOpen(false)}
                className="px-3 py-1.5 rounded-lg bg-gray-800 text-xs text-gray-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleSaveWorkflow()}
                className="px-4 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-bold text-white cursor-pointer"
              >
                Save Script
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Standalone Desktop App Builder Modal (.deb / .exe) */}
      {exportModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl bg-[#0F172A] border border-violet-500/40 p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Package size={16} className="text-violet-400" />
                <h3 className="text-sm font-bold text-white">Build Standalone App Installer (.deb / .exe)</h3>
              </div>
              <button
                type="button"
                onClick={() => setExportModalOpen(false)}
                className="text-gray-400 hover:text-white cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>

            <p className="text-[11px] text-gray-400 leading-relaxed">
              Packages <span className="text-white font-semibold">{currentWf.name}</span>, its custom nodes, and the SamTools Chrome extension into an isolated app with Example CSV download, CSV upload runner, Multi-Provider AI Config, and Auth Vault (without exposing your personal API keys).
            </p>

            <div className="space-y-3">
              <div>
                <label className="text-[11px] font-bold text-gray-400 block mb-1">Target Package Format</label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setExportAppFormat('deb')}
                    className={`py-2 px-3 rounded-xl border text-xs font-bold cursor-pointer transition ${
                      exportAppFormat === 'deb'
                        ? 'bg-cyan-600/25 border-cyan-400 text-white'
                        : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'
                    }`}
                  >
                    Linux Installer (.deb)
                  </button>
                  <button
                    type="button"
                    onClick={() => setExportAppFormat('exe')}
                    className={`py-2 px-3 rounded-xl border text-xs font-bold cursor-pointer transition ${
                      exportAppFormat === 'exe'
                        ? 'bg-violet-600/25 border-violet-400 text-white'
                        : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white'
                    }`}
                  >
                    Windows Installer (.exe)
                  </button>
                </div>
              </div>

              <div>
                <label className="text-[11px] font-bold text-gray-400 block mb-1">Application Name</label>
                <input
                  type="text"
                  value={exportAppName}
                  onChange={(e) => setExportAppName(e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>

              <div>
                <label className="text-[11px] font-bold text-gray-400 block mb-1">Description</label>
                <textarea
                  rows={2}
                  value={exportAppDesc}
                  onChange={(e) => setExportAppDesc(e.target.value)}
                  placeholder="Optional description shown in the team app header..."
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>

              <label className="flex items-center gap-2 text-xs text-gray-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={exportIncludeMb}
                  onChange={(e) => setExportIncludeMb(e.target.checked)}
                />
                <span>Include referenced Automation Memorybases</span>
              </label>
            </div>

            {exportError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-3 text-xs text-rose-200 flex items-start gap-2">
                <AlertTriangle size={14} className="text-rose-400 mt-0.5 flex-shrink-0" />
                <span>{exportError}</span>
              </div>
            )}

            {exportResult && (
              <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/30 p-3.5 text-xs text-emerald-200 space-y-2">
                <div className="font-bold flex items-center gap-1.5">
                  <CheckCircle2 size={14} className="text-emerald-400" />
                  <span>
                    {exportResult.status === 'ok'
                      ? `Built ${exportResult.file_name} (${exportResult.size_mb || '?'} MB)`
                      : `Prepared Windows Project: ${exportResult.file_name}`}
                  </span>
                </div>
                <div className="text-[11px] font-mono bg-gray-950/80 border border-gray-800 rounded p-2 break-all text-cyan-200">
                  {exportResult.artifact_path}
                </div>
                {exportResult.install_command && (
                  <div className="text-[11px] font-mono text-gray-300">
                    Install: <code className="text-emerald-300">{exportResult.install_command}</code>
                  </div>
                )}
                {exportResult.message && (
                  <p className="text-[11px] text-amber-200">{exportResult.message}</p>
                )}
                {exportResult.status === 'ok' && exportResult.file_name && (
                  <a
                    href={`${AUTOMATIONS_API}/exports/${encodeURIComponent(exportResult.file_name)}/download`}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold"
                  >
                    <Download size={12} /> Download Package
                  </a>
                )}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setExportModalOpen(false)}
                className="px-3 py-1.5 rounded-lg bg-gray-800 text-xs text-gray-300 cursor-pointer"
              >
                Close
              </button>
              <button
                type="button"
                disabled={exportBuilding}
                onClick={handleBuildStandaloneApp}
                className="px-4 py-1.5 rounded-lg bg-gradient-to-r from-cyan-600 to-violet-600 hover:from-cyan-500 hover:to-violet-500 disabled:opacity-50 text-xs font-bold text-white flex items-center gap-1.5 cursor-pointer"
              >
                {exportBuilding ? <Loader2 size={13} className="animate-spin" /> : <Package size={13} />}
                <span>{exportBuilding ? 'Packaging...' : `Build ${exportAppFormat === 'deb' ? '.deb Installer' : '.exe Package'}`}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Live Voice Inline Bar + Editable Implementation Plan & Subagent Draft Dock inside Automations Studio */}
      {(live.isLiveOpen ||
        (live.activePlan &&
          dismissedPlanKey !== `${live.activePlan.plan_id}:${live.activePlan.version}`) ||
        (live.activeSubagentDraft &&
          dismissedDraftKey !==
            `${live.activeSubagentDraft.draft_id}:${live.activeSubagentDraft.version}`)) && (
        <div className="px-4 py-2 bg-[#090F1D] border-t border-gray-800 space-y-2 flex-shrink-0">
          {live.activePlan &&
            dismissedPlanKey !== `${live.activePlan.plan_id}:${live.activePlan.version}` && (
              <ImplementationPlanCard
                plan={live.activePlan}
                dark={activeUiTheme !== 'light'}
                isLiveOpen={live.isLiveOpen}
                onPlanUpdated={(updated, editedByUser) =>
                  live.notifyPlanUpdated(updated, editedByUser)
                }
                onSendVoiceEdit={(instruction) => live.sendLiveText(instruction)}
                onApproveAndBuild={(plan, resumedInTurn) => {
                  if (resumedInTurn) return
                  live.sendLiveText(
                    `Approved plan "${plan.title}" (${plan.plan_id}). Proceed to build the remaining steps now.`
                  )
                }}
                onDismiss={() => {
                  setDismissedPlanKey(
                    `${live.activePlan?.plan_id}:${live.activePlan?.version}`
                  )
                  live.setActivePlan(null)
                }}
              />
            )}
          {live.activeSubagentDraft &&
            dismissedDraftKey !==
              `${live.activeSubagentDraft.draft_id}:${live.activeSubagentDraft.version}` && (
              <SubagentPreviewCard
                draft={live.activeSubagentDraft}
                onDraftUpdated={(d) => live.setActiveSubagentDraft(d)}
                onApproved={(sub) => {
                  live.setActiveSubagentDraft(null)
                  live.sendLiveText(`Approved and activated subagent "@${sub.handle}".`)
                }}
                onAskSamEdit={(instruction) => live.sendLiveText(instruction)}
                onDismiss={() =>
                  setDismissedDraftKey(
                    `${live.activeSubagentDraft?.draft_id}:${live.activeSubagentDraft?.version}`
                  )
                }
              />
            )}
          {live.isLiveOpen && <LiveTextareaOverlay compact={true} />}
        </div>
      )}

      {/* Live Execution Runner Drawer */}
      <RunWorkflowDrawer
        workflow={currentWf}
        isOpen={isRunDrawerOpen}
        onClose={() => setIsRunDrawerOpen(false)}
        onNodeStatusChange={setRunStatuses}
      />
    </div>
  )
}

export default function SamAutomationsPage() {
  return (
    <LiveVoiceProvider pageRole="automations" enableWakeWord={false}>
      <SamAutomationsPageInner />
    </LiveVoiceProvider>
  )
}
