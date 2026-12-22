import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Bot,
  Plus,
  Save,
  Trash2,
  CheckCircle2,
  AlertTriangle,
  Play,
  Terminal,
  Boxes,
  Wrench,
  BookOpen,
  Users,
  Send,
  Square,
  FolderOpen,
  Paperclip,
  ChevronDown,
  ChevronRight,
  Brain,
  Film,
  FileText,
  Sparkles,
  Copy,
  Check,
  PanelRightOpen,
  PanelRightClose,
  PanelLeftOpen,
  PanelLeftClose,
  Upload,
  ExternalLink,
  AtSign,
  ArrowRight,
  Clock,
  Sun,
  Moon,
  Lock,
  Unlock,
  Database,
  Search,
} from 'lucide-react'
import {
  ExecutionStep,
  ProjectSession,
  SubagentTemplate,
  TeamMessage,
  ArtifactRecord,
} from '../../types'
import { useLiveVoice } from '../../context/LiveVoiceContext'
import { useSamTheme } from '../../utils/samTheme'
import { ThinkingBlock } from '../ThinkingBlock'
import { ThinkingLogo } from '../ThinkingLogo'
import { MarkdownRenderer } from '../MarkdownRenderer'
import { AskUserCard } from '../AskUserCard'
import { formatWorkingDuration } from '../../utils/formatDuration'
import {
  AUTOMATIONS_API,
  AutomationToolDef,
  NodeManifest,
  SUBAGENTS_API,
  uploadAutomationFile,
} from './types'

interface SubagentTeamPanelProps {
  nodes?: NodeManifest[]
  mode?: 'full' | 'rooms_only' | 'agents_only'
  onOpenAgentsBuilder?: () => void
}

interface LiveAgentState {
  handle: string
  name: string
  stage: string
  status: string
  message: string
  thoughts?: string[]
  steps?: ExecutionStep[]
  active_step?: {
    step_num?: number
    action?: string
    command?: string
    status?: string
  } | null
  status_logs?: string[]
  provider?: string
  model?: string
  elapsed_sec?: number
  turn?: number
}

const ArtifactPreviewCard: React.FC<{ artifact: ArtifactRecord; isLight?: boolean }> = ({
  artifact,
  isLight = false,
}) => {
  const mediaUrl = `${SUBAGENTS_API}/media?path=${encodeURIComponent(artifact.path)}`
  const sizeKb = artifact.size_bytes ? `${Math.max(1, Math.round(artifact.size_bytes / 1024))} KB` : ''

  return (
    <div
      className={`mt-2.5 rounded-xl border p-3 space-y-2 max-w-md shadow-sm ${
        isLight
          ? 'border-slate-200 bg-slate-50/95'
          : 'border-slate-700/80 bg-slate-950/95'
      }`}
    >
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <div
          className={`flex items-center gap-1.5 min-w-0 font-semibold ${
            isLight ? 'text-cyan-800' : 'text-cyan-200'
          }`}
        >
          {artifact.kind === 'video' ? <Film size={13} /> : <FileText size={13} />}
          <span className="truncate">{artifact.filename || artifact.path.split('/').pop()}</span>
        </div>
        <div className="flex items-center gap-1.5 flex-shrink-0">
          <span className={`text-[10px] font-mono ${isLight ? 'text-slate-500' : 'text-slate-400'}`}>
            {artifact.kind} {sizeKb && `· ${sizeKb}`}
          </span>
          {window.samAPI?.openPath && (
            <button
              type="button"
              onClick={() => window.samAPI?.openPath?.(artifact.path)}
              className={`p-1 rounded cursor-pointer ${
                isLight
                  ? 'bg-white border border-slate-200 hover:bg-slate-100 text-cyan-700'
                  : 'bg-slate-800 hover:bg-slate-700 text-cyan-300'
              }`}
              title="Open file"
            >
              <ExternalLink size={11} />
            </button>
          )}
        </div>
      </div>
      {artifact.kind === 'video' && (
        <video
          src={mediaUrl}
          controls
          preload="metadata"
          className={`w-full max-h-56 rounded-lg border bg-black ${
            isLight ? 'border-slate-200' : 'border-slate-800'
          }`}
        />
      )}
      {artifact.kind === 'image' && (
        <img
          src={mediaUrl}
          alt={artifact.summary || artifact.filename}
          className={`max-h-52 rounded-lg border object-contain ${
            isLight ? 'border-slate-200' : 'border-slate-800'
          }`}
        />
      )}
      <div
        className={`text-[10px] font-mono truncate ${isLight ? 'text-slate-500' : 'text-slate-400'}`}
        title={artifact.path}
      >
        {artifact.path}
      </div>
    </div>
  )
}

export const SubagentTeamPanel: React.FC<SubagentTeamPanelProps> = ({
  nodes: propNodes = [],
  mode = 'full',
  onOpenAgentsBuilder,
}) => {
  const live = useLiveVoice()
  const { isLight } = useSamTheme()
  const [sidebarTab, setSidebarTab] = useState<'specialists' | 'rooms'>(
    mode === 'agents_only' ? 'specialists' : 'rooms'
  )
  const effectiveSidebarTab =
    mode === 'rooms_only' ? 'rooms' : mode === 'agents_only' ? 'specialists' : sidebarTab
  const [fetchedNodes, setFetchedNodes] = useState<NodeManifest[]>([])
  const nodes = propNodes.length > 0 ? propNodes : fetchedNodes
  const [subagents, setSubagents] = useState<SubagentTemplate[]>([])
  const [projects, setProjects] = useState<ProjectSession[]>([])
  const [selectedHandle, setSelectedHandle] = useState<string>('')
  const [selectedProjectId, setSelectedProjectId] = useState<string>('')

  // Studio Editor State
  const [editorTab, setEditorTab] = useState<'template' | 'playbook' | 'memory' | 'test'>('template')
  const [editTpl, setEditTpl] = useState<SubagentTemplate | null>(null)
  const [allTools, setAllTools] = useState<AutomationToolDef[]>([])
  const [aiModelOptions, setAiModelOptions] = useState<
    Array<{
      value: string
      label: string
      key_id?: string
      provider?: string
      model?: string
      has_key?: string
    }>
  >([])
  const [skillsList, setSkillsList] = useState<any[]>([])
  const [episodesList, setEpisodesList] = useState<any[]>([])
  const [memStats, setMemStats] = useState<any>(null)
  const [memScopes, setMemScopes] = useState<any[]>([])
  const [memDatasets, setMemDatasets] = useState<any[]>([])
  const [memPasteName, setMemPasteName] = useState('')
  const [memPasteText, setMemPasteText] = useState('')
  const [memIngesting, setMemIngesting] = useState(false)
  const [memQueryInput, setMemQueryInput] = useState('')
  const [memQueryScope, setMemQueryScope] = useState('')
  const [memQueryHits, setMemQueryHits] = useState<any[]>([])
  const [nodeSearch, setNodeSearch] = useState('')
  const [newAgentHandle, setNewAgentHandle] = useState('')
  const [saving, setSaving] = useState(false)
  const [validating, setValidating] = useState(false)
  const [statusBanner, setStatusBanner] = useState<{ ok: boolean; text: string } | null>(null)

  // Quick Run Sandbox State
  const [runTaskPrompt, setRunTaskPrompt] = useState('')
  const [runningDirect, setRunningDirect] = useState(false)
  const [directResult, setDirectResult] = useState<any | null>(null)

  // Team Room State
  const [newProjectTitle, setNewProjectTitle] = useState('')
  const [roomMessages, setRoomMessages] = useState<TeamMessage[]>([])
  const [roomArtifacts, setRoomArtifacts] = useState<ArtifactRecord[]>([])
  const [composerText, setComposerText] = useState('')
  const [attachedFiles, setAttachedFiles] = useState<string[]>([])
  const [roomStatusText, setRoomStatusText] = useState<string>('')
  const [liveAgents, setLiveAgents] = useState<Record<string, LiveAgentState>>({})
  const [showRightDrawer, setShowRightDrawer] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 1120 : true
  )
  const [showLeftRail, setShowLeftRail] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 880 : true
  )
  const [sendingMsg, setSendingMsg] = useState(false)
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null)
  const [copiedSamId, setCopiedSamId] = useState<string | null>(null)
  const [mentionQuery, setMentionQuery] = useState<string | null>(null)
  const [mentionActiveIdx, setMentionActiveIdx] = useState<number>(0)
  const [liveTickSec, setLiveTickSec] = useState<number>(0)
  const feedEndRef = useRef<HTMLDivElement | null>(null)
  const composerRef = useRef<HTMLTextAreaElement | null>(null)

  const loadAll = useCallback(async () => {
    try {
      const [subRes, projRes, toolsRes, aiOptRes] = await Promise.all([
        fetch(`${SUBAGENTS_API}`).then((r) => r.json()),
        fetch(`${SUBAGENTS_API}/projects`).then((r) => r.json()),
        fetch(`${AUTOMATIONS_API}/addons/tools`).then((r) => r.json()),
        fetch(`${AUTOMATIONS_API}/ai-options`).then((r) => r.json()).catch(() => ({ options: [] })),
      ])
      const sList: SubagentTemplate[] = subRes.subagents || []
      const pList: ProjectSession[] = projRes.projects || []
      setSubagents(sList)
      setProjects(pList)
      setAllTools([...(toolsRes.builtin_tools || []), ...(toolsRes.addon_tools || [])])
      if (Array.isArray(aiOptRes?.options)) {
        setAiModelOptions(aiOptRes.options)
      }
      if (!selectedHandle && sList.length > 0) {
        setSelectedHandle(sList[0].handle)
      }
      if (!selectedProjectId && pList.length > 0) {
        setSelectedProjectId(pList[0].project_id)
      }
    } catch {}
  }, [selectedHandle, selectedProjectId])

  const loadAgentDetail = useCallback(async (handle: string) => {
    if (!handle) return
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(handle)}`)
      if (res.ok) {
        const data = await res.json()
        setEditTpl(data.subagent || null)
        setSkillsList(data.skills || [])
        setEpisodesList(data.episodes || [])
        setMemStats(data.memory_stats || null)
        setMemScopes(data.memory_scopes || [])
        setMemDatasets(data.datasets || [])
      }
    } catch {}
  }, [])

  const handleToggleMemoryLock = async () => {
    if (!editTpl) return
    const nextLocked = !(editTpl.memory_profile?.memory_locked ?? false)
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/memory/lock`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ locked: nextLocked }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data?.detail || 'Failed to update HippoGraph memory lock')
      setEditTpl({
        ...editTpl,
        memory_profile: { ...(editTpl.memory_profile || {}), memory_locked: Boolean(data.memory_locked) },
      })
      setStatusBanner({
        ok: true,
        text: data.memory_locked
          ? `🔒 HippoGraph memory LOCKED for @${editTpl.handle} (read-only: multi-user chats will not be saved into HippoGraph).`
          : `🔓 HippoGraph memory UNLOCKED for @${editTpl.handle}.`,
      })
    } catch (err: any) {
      setStatusBanner({ ok: false, text: err?.message || 'Memory lock toggle failed' })
    }
  }

  const handleIngestDatasetFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file || !editTpl) return
    setMemIngesting(true)
    setStatusBanner(null)
    try {
      const form = new FormData()
      form.append('file', file)
      form.append('dataset_name', memPasteName || file.name)
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/memory/ingest-file`, {
        method: 'POST',
        body: form,
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data?.detail || 'Dataset import failed')
      setStatusBanner({
        ok: true,
        text: `Indexed ${data.chunks_indexed} chunks from ${data.filename} into @${editTpl.handle}'s HippoGraph (${data.elapsed_ms}ms).`,
      })
      await loadAgentDetail(editTpl.handle)
    } catch (err: any) {
      setStatusBanner({ ok: false, text: err?.message || 'Dataset upload error' })
    } finally {
      setMemIngesting(false)
    }
  }

  const handleIngestDatasetText = async () => {
    if (!editTpl || !memPasteText.trim()) return
    setMemIngesting(true)
    setStatusBanner(null)
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/memory/ingest-text`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          raw_text: memPasteText,
          dataset_name: memPasteName || 'Custom Knowledge',
          filename: `${(memPasteName || 'knowledge').replace(/\s+/g, '_')}.md`,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data?.detail || 'Ingest failed')
      setMemPasteText('')
      setMemPasteName('')
      setStatusBanner({
        ok: true,
        text: `Indexed ${data.chunks_indexed} HippoGraph knowledge chunks (${data.elapsed_ms}ms).`,
      })
      await loadAgentDetail(editTpl.handle)
    } catch (err: any) {
      setStatusBanner({ ok: false, text: err?.message || 'Text ingest error' })
    } finally {
      setMemIngesting(false)
    }
  }

  const handleQueryHippoGraph = async () => {
    if (!editTpl || !memQueryInput.trim()) return
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/memory/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: memQueryInput,
          top_k: 6,
          scopes: memQueryScope ? [memQueryScope] : null,
        }),
      })
      const data = await res.json()
      setMemQueryHits(data.matches || [])
    } catch {}
  }

  const handleClearMemoryScope = async (scope: string) => {
    if (!editTpl) return
    await fetch(
      `${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/memory/scope?scope=${encodeURIComponent(scope)}`,
      { method: 'DELETE' }
    )
    await loadAgentDetail(editTpl.handle)
  }

  const loadProjectFeed = useCallback(async (projectId: string) => {
    if (!projectId) return
    try {
      const res = await fetch(`${SUBAGENTS_API}/projects/${encodeURIComponent(projectId)}/feed`)
      if (res.ok) {
        const data = await res.json()
        setRoomMessages(data.messages || [])
        setRoomArtifacts(data.artifacts || [])
        if (Array.isArray(data.roster) && data.roster.length > 0) {
          setSubagents(data.roster)
        }
        const activeState = data.active_status
        if (activeState && activeState.status === 'running' && activeState.active_agents) {
          setLiveAgents(activeState.active_agents)
          if (activeState.message) {
            setRoomStatusText(activeState.message)
          }
        } else {
          setLiveAgents({})
          setRoomStatusText('')
        }
      }
    } catch {}
  }, [])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  useEffect(() => {
    if (propNodes.length > 0) return
    fetch(`${AUTOMATIONS_API}/nodes`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (Array.isArray(d?.nodes)) setFetchedNodes(d.nodes)
      })
      .catch(() => {})
  }, [propNodes.length])

  useEffect(() => {
    if (effectiveSidebarTab === 'specialists' && selectedHandle) {
      loadAgentDetail(selectedHandle)
    }
  }, [effectiveSidebarTab, selectedHandle, loadAgentDetail])

  useEffect(() => {
    if (effectiveSidebarTab === 'rooms' && selectedProjectId) {
      loadProjectFeed(selectedProjectId)
    }
  }, [effectiveSidebarTab, selectedProjectId, loadProjectFeed])

  useEffect(() => {
    const runningCount = Object.keys(liveAgents).length
    if (runningCount === 0) {
      setLiveTickSec(0)
      return
    }
    const timer = setInterval(() => {
      setLiveTickSec((prev) => prev + 1)
    }, 1000)
    return () => clearInterval(timer)
  }, [Object.keys(liveAgents).length])

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [roomMessages.length, Object.keys(liveAgents).length])

  useEffect(() => {
    const unsub = live.subscribeEvents((evt) => {
      if (evt?.type === 'subagents_updated' || evt?.type === 'subagent_preview_updated') {
        loadAll()
        if (selectedHandle && (evt.handle === selectedHandle || evt.subagent?.handle === selectedHandle)) {
          loadAgentDetail(selectedHandle)
        }
      } else if (evt?.type === 'team_room_message' && evt.project_id === selectedProjectId) {
        const sender = String(evt.message?.sender || '')
        if (sender) {
          setLiveAgents((prev) => {
            if (!prev[sender]) return prev
            const next = { ...prev }
            delete next[sender]
            return next
          })
        }
        loadProjectFeed(selectedProjectId)
      } else if (evt?.type === 'team_room_status' && (!evt.project_id || evt.project_id === selectedProjectId)) {
        if (evt.status === 'idle' || evt.status === 'stopped' || evt.project_status === 'idle' || evt.project_status === 'stopped') {
          setRoomStatusText('')
          setLiveAgents({})
        } else {
          if (evt.message) {
            setRoomStatusText(`${evt.handle ? `@${evt.handle}: ` : ''}${evt.message}`)
          }
          if (evt.active_agents && typeof evt.active_agents === 'object') {
            setLiveAgents(evt.active_agents)
          } else if (evt.handle) {
            if (evt.stage === 'done') {
              setLiveAgents((prev) => {
                const next = { ...prev }
                delete next[evt.handle]
                return next
              })
            } else {
              setLiveAgents((prev) => ({
                ...prev,
                [evt.handle]: evt as LiveAgentState,
              }))
            }
          }
        }
      } else if (evt?.type === 'team_room_handoff_to_sam' && evt.project_id === selectedProjectId) {
        loadProjectFeed(selectedProjectId)
      }
    })
    return unsub
  }, [live, loadAll, loadAgentDetail, loadProjectFeed, selectedHandle, selectedProjectId])

  const groupedNodes = useMemo(() => {
    const q = nodeSearch.trim().toLowerCase()
    const map: Record<string, NodeManifest[]> = {}
    for (const n of nodes) {
      const hay = `${n.kind} ${n.title} ${n.group || n.category}`.toLowerCase()
      if (q && !hay.includes(q)) continue
      const g = n.group || n.category || 'Custom'
      if (!map[g]) map[g] = []
      map[g].push(n)
    }
    return Object.entries(map).sort(([a], [b]) => a.localeCompare(b))
  }, [nodes, nodeSearch])

  const activeProject = useMemo(
    () => projects.find((p) => p.project_id === selectedProjectId) || null,
    [projects, selectedProjectId]
  )

  const handleCreateSubagent = async () => {
    const clean = newAgentHandle.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_')
    if (!clean) return
    const res = await fetch(`${SUBAGENTS_API}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        handle: clean,
        name: clean.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
        role: 'Specialized SAM subagent.',
        status: 'draft',
        system_prompt: `You are @${clean}, a specialist subagent.`,
        playbook_md: `# ${clean} Playbook\n\nDocument domain recipes and validation checks here.`,
        terminal: { enabled: true, cwd: '', mode: 'scoped', allowed_commands: ['python3'] },
        allowed_tools: ['read_file', 'write_code', 'explore_folder', 'find_file', 'notepad', 'save_skill', 'save_memory', 'get_memories'],
        allowed_nodes: [],
      }),
    })
    if (res.ok) {
      setNewAgentHandle('')
      await loadAll()
      setSelectedHandle(clean)
      setSidebarTab('specialists')
    }
  }

  const handleSaveTemplate = async () => {
    if (!editTpl) return
    setSaving(true)
    setStatusBanner(null)
    try {
      const res = await fetch(`${SUBAGENTS_API}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editTpl),
      })
      const data = await res.json()
      if (res.ok) {
        setEditTpl(data.subagent)
        setStatusBanner({
          ok: Boolean(data.validation?.valid ?? true),
          text: data.validation?.valid
            ? `Saved @${editTpl.handle} + subagent.md and passed validation.`
            : `Saved @${editTpl.handle} with warnings: ${(data.validation?.errors || data.validation?.warnings || []).join('; ')}`,
        })
        await loadAll()
      } else {
        setStatusBanner({ ok: false, text: data?.detail || 'Save failed.' })
      }
    } finally {
      setSaving(false)
    }
  }

  const handleValidate = async () => {
    if (!editTpl) return
    setValidating(true)
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/validate`, {
        method: 'POST',
      })
      const data = await res.json()
      const val = data.validation || {}
      setStatusBanner({
        ok: Boolean(val.valid),
        text: val.valid
          ? `Validated @${editTpl.handle}: ${val.compiled_node_tools?.length || 0} native node tool(s) compiled cleanly.`
          : `Validation issues: ${[...(val.errors || []), ...(val.warnings || [])].join('; ')}`,
      })
      await loadAgentDetail(editTpl.handle)
      await loadAll()
    } finally {
      setValidating(false)
    }
  }

  const handleDeleteSubagent = async () => {
    if (!editTpl) return
    const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}`, { method: 'DELETE' })
    if (res.ok) {
      setSelectedHandle('')
      setEditTpl(null)
      await loadAll()
    }
  }

  const handleRunDirectTest = async () => {
    if (!editTpl || !runTaskPrompt.trim()) return
    setRunningDirect(true)
    setDirectResult(null)
    try {
      const res = await fetch(`${SUBAGENTS_API}/${encodeURIComponent(editTpl.handle)}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task: runTaskPrompt.trim() }),
      })
      const data = await res.json()
      setDirectResult(data.result || data)
      await loadAgentDetail(editTpl.handle)
    } finally {
      setRunningDirect(false)
    }
  }

  const handleCreateProject = async () => {
    if (!newProjectTitle.trim()) return
    const res = await fetch(`${SUBAGENTS_API}/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: newProjectTitle.trim(),
        members: subagents.map((s) => s.handle),
      }),
    })
    if (res.ok) {
      const data = await res.json()
      setNewProjectTitle('')
      await loadAll()
      if (data.project?.project_id) {
        setSelectedProjectId(data.project.project_id)
        setSidebarTab('rooms')
      }
    }
  }

  const handleSendRoomMessage = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedProjectId || (!composerText.trim() && attachedFiles.length === 0)) return
    setSendingMsg(true)
    const msg = composerText.trim()
    const files = [...attachedFiles]
    setComposerText('')
    setAttachedFiles([])
    try {
      await fetch(`${SUBAGENTS_API}/projects/${encodeURIComponent(selectedProjectId)}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          content: msg,
          sender: 'dev',
          sender_name: 'Dev',
          input_files: files,
          wait_for_completion: false,
        }),
      })
      await loadProjectFeed(selectedProjectId)
    } finally {
      setSendingMsg(false)
    }
  }

  const handleAttachRoomFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    try {
      const path = await uploadAutomationFile(file)
      setAttachedFiles((prev) => [...prev, path])
    } catch {}
  }

  const handleStopRoom = async () => {
    if (!selectedProjectId) return
    await fetch(`${SUBAGENTS_API}/projects/${encodeURIComponent(selectedProjectId)}/stop`, { method: 'POST' })
    setRoomStatusText('')
    setLiveAgents({})
  }

  const activeCoordMode: 'coordinator_sam' | 'direct_peer' =
    activeProject?.coordination_mode === 'direct_peer' ? 'direct_peer' : 'coordinator_sam'

  const handleToggleCoordinationMode = async (mode: 'coordinator_sam' | 'direct_peer') => {
    if (!selectedProjectId) return
    const res = await fetch(`${SUBAGENTS_API}/projects/${encodeURIComponent(selectedProjectId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ coordination_mode: mode }),
    })
    if (res.ok) {
      const data = await res.json()
      if (data.project) {
        setProjects((prev) =>
          prev.map((p) => (p.project_id === selectedProjectId ? data.project : p))
        )
      }
      await loadProjectFeed(selectedProjectId)
    }
  }

  const handleUploadIntoSharedAndMention = async (
    targetHandle: string,
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const files = Array.from(e.target.files || [])
    e.target.value = ''
    if (!selectedProjectId || files.length === 0) return
    setSendingMsg(true)
    try {
      const uploadedPaths: string[] = []
      for (const f of files) {
        const p = await uploadAutomationFile(f)
        uploadedPaths.push(p)
      }
      const names = uploadedPaths.map((p) => p.split('/').pop()).join(', ')
      await fetch(`${SUBAGENTS_API}/projects/${encodeURIComponent(selectedProjectId)}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          content: `@${targetHandle} Uploaded requested media into the project shared folder (${names}). Please proceed.`,
          sender: 'dev',
          sender_name: 'Dev',
          input_files: uploadedPaths,
          wait_for_completion: false,
        }),
      })
      await loadProjectFeed(selectedProjectId)
    } finally {
      setSendingMsg(false)
    }
  }

  const mentionCandidates = useMemo(() => {
    const list = [
      {
        handle: 'sam',
        name: 'Main SAM',
        role: 'Team Leader, Builder & Asset Provider (provides missing files/media into shared/)',
        nodes: [] as string[],
        isSam: true,
      },
      ...subagents
        .filter((s) => s.status !== 'paused')
        .map((s) => ({
          handle: s.handle,
          name: s.name,
          role: s.role,
          nodes: s.allowed_nodes || [],
          isSam: false,
        })),
    ]
    if (mentionQuery === null) return []
    const q = mentionQuery.toLowerCase()
    return list.filter(
      (item) =>
        !q ||
        item.handle.toLowerCase().includes(q) ||
        item.name.toLowerCase().includes(q) ||
        item.role.toLowerCase().includes(q)
    )
  }, [subagents, mentionQuery])

  const insertMentionToken = (handle: string) => {
    if (mentionQuery !== null) {
      const updated = composerText.replace(/@[a-zA-Z0-9_-]*$/, `@${handle} `)
      setComposerText(updated)
    } else {
      setComposerText((prev) => `${prev ? prev.trimEnd() + ' ' : ''}@${handle} `)
    }
    setMentionQuery(null)
    setMentionActiveIdx(0)
    setTimeout(() => composerRef.current?.focus(), 20)
  }

  const handleComposerChange = (val: string) => {
    setComposerText(val)
    const match = val.match(/(?:^|\s)@([a-zA-Z0-9_-]*)$/)
    if (match) {
      setMentionQuery(match[1] || '')
      setMentionActiveIdx(0)
    } else {
      setMentionQuery(null)
    }
  }

  const activeLiveAgentsList = useMemo(() => Object.values(liveAgents), [liveAgents])
  const isRoomRunning = activeLiveAgentsList.length > 0 || Boolean(roomStatusText)
  const roomAskPrompts = useMemo(
    () =>
      (live.pendingAskPrompts || []).filter(
        (p) => p.scope === 'team_room' && (!p.project_id || p.project_id === selectedProjectId)
      ),
    [live.pendingAskPrompts, selectedProjectId]
  )

  const toggleAllowedNode = (kind: string) => {
    if (!editTpl) return
    const exists = editTpl.allowed_nodes.includes(kind)
    setEditTpl({
      ...editTpl,
      allowed_nodes: exists
        ? editTpl.allowed_nodes.filter((k) => k !== kind)
        : [...editTpl.allowed_nodes, kind],
    })
  }

  const toggleAllowedTool = (name: string) => {
    if (!editTpl) return
    const exists = editTpl.allowed_tools.includes(name)
    setEditTpl({
      ...editTpl,
      allowed_tools: exists
        ? editTpl.allowed_tools.filter((t) => t !== name)
        : [...editTpl.allowed_tools, name],
    })
  }

  return (
    <div
      className={`flex-1 flex min-h-0 overflow-hidden transition-colors duration-200 ${
        isLight ? 'bg-slate-100 text-slate-900' : 'bg-[#080C14] text-gray-200'
      }`}
    >
      {/* Left Sidebar: Team Rooms & Specialists */}
      {showLeftRail && (
      <div
        className={`w-64 lg:w-72 border-r flex flex-col p-3 gap-3 flex-shrink-0 transition-colors ${
          isLight ? 'border-slate-200 bg-white' : 'border-slate-800 bg-[#0F141B]'
        }`}
      >

        {mode === 'full' ? (
          <div
            className={`grid grid-cols-2 gap-1.5 p-1 rounded-xl border ${
              isLight ? 'bg-slate-100 border-slate-200' : 'bg-slate-900 border-slate-800'
            }`}
          >
            <button
              type="button"
              onClick={() => setSidebarTab('rooms')}
              className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer transition ${
                sidebarTab === 'rooms'
                  ? 'bg-indigo-600 text-white sam-keep-white shadow-xs'
                  : isLight
                    ? 'text-slate-600 hover:text-slate-900'
                    : 'text-slate-400 hover:text-white'
              }`}
            >
              <Users size={13} /> Rooms ({projects.length})
            </button>
            <button
              type="button"
              onClick={() => setSidebarTab('specialists')}
              className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer transition ${
                sidebarTab === 'specialists'
                  ? 'bg-cyan-600 text-white sam-keep-white shadow-xs'
                  : isLight
                    ? 'text-slate-600 hover:text-slate-900'
                    : 'text-slate-400 hover:text-white'
              }`}
            >
              <Bot size={13} /> Agents ({subagents.length})
            </button>
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2 px-1">
            <div className="flex items-center gap-1.5">
              {effectiveSidebarTab === 'rooms' ? <Users size={13} className="text-indigo-500" /> : <Bot size={13} className="text-cyan-500" />}
              <span className={`text-xs font-bold ${isLight ? 'text-slate-800' : 'text-white'}`}>
                {effectiveSidebarTab === 'rooms'
                  ? `Project Rooms (${projects.length})`
                  : `Specialist Agents (${subagents.length})`}
              </span>
            </div>
            {mode === 'rooms_only' && onOpenAgentsBuilder && (
              <button
                type="button"
                onClick={onOpenAgentsBuilder}
                className={`text-[10px] font-semibold px-2 py-1 rounded-lg border cursor-pointer transition ${
                  isLight
                    ? 'border-slate-200 bg-slate-50 text-cyan-700 hover:bg-cyan-50'
                    : 'border-slate-700 bg-slate-900 text-cyan-300 hover:bg-slate-800'
                }`}
                title="Create or edit specialist subagents in Developer Laboratory"
              >
                Agent Builder →
              </button>
            )}
          </div>
        )}

        {effectiveSidebarTab === 'rooms' ? (
          <>
            <div className="flex items-center gap-1.5">
              <input
                value={newProjectTitle}
                onChange={(e) => setNewProjectTitle(e.target.value)}
                placeholder="New project room title..."
                className={`flex-1 min-w-0 border rounded-lg px-2.5 py-1.5 text-xs focus:outline-none focus:border-indigo-500 ${
                  isLight
                    ? 'bg-slate-50 border-slate-300 text-slate-900 placeholder:text-slate-400'
                    : 'bg-slate-900 border-slate-700 text-white'
                }`}
              />
              <button
                type="button"
                onClick={handleCreateProject}
                className="p-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white sam-keep-white cursor-pointer"
                title="Create Project Room"
              >
                <Plus size={14} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
              {projects.map((p) => {
                const runningHere = p.status === 'running' || (p.project_id === selectedProjectId && isRoomRunning)
                const pendingAskHere = (live.pendingAskPrompts || []).some(
                  (ap) => ap.scope === 'team_room' && ap.project_id === p.project_id
                )
                const isSelected = selectedProjectId === p.project_id
                return (
                  <button
                    key={p.project_id}
                    type="button"
                    onClick={() => setSelectedProjectId(p.project_id)}
                    className={`w-full text-left px-3 py-2.5 rounded-xl border transition cursor-pointer ${
                      isSelected
                        ? isLight
                          ? 'bg-indigo-50 border-indigo-300 text-indigo-950 shadow-xs'
                          : 'bg-indigo-950/60 border-indigo-500/60 text-white shadow-sm'
                        : isLight
                          ? 'bg-slate-50/80 border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-100/70'
                          : 'bg-slate-900/70 border-slate-800 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold truncate">{p.title}</span>
                      <div className="flex items-center gap-1.5 flex-shrink-0">
                        {pendingAskHere && (
                          <span
                            className="px-1.5 py-0.2 rounded-full bg-purple-600 text-white sam-keep-white text-[9px] font-bold animate-pulse"
                            title="Subagent waiting for your input"
                          >
                            Input
                          </span>
                        )}
                        <span
                          className={`w-2 h-2 rounded-full flex-shrink-0 ${
                            runningHere ? 'bg-cyan-400 animate-pulse shadow-[0_0_8px_#22d3ee]' : 'bg-emerald-500/70'
                          }`}
                        />
                      </div>
                    </div>
                    <div
                      className={`text-[10px] font-mono truncate mt-0.5 ${
                        isLight ? 'text-indigo-700/80' : 'text-indigo-300/80'
                      }`}
                    >
                      {p.project_id} · {(p.members || []).length || subagents.length} specialists
                    </div>
                  </button>
                )
              })}
            </div>
          </>
        ) : (
          <>
            <div className="flex items-center gap-1.5">
              <input
                value={newAgentHandle}
                onChange={(e) => setNewAgentHandle(e.target.value)}
                placeholder="new_agent_handle..."
                className={`flex-1 min-w-0 border rounded-lg px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-cyan-500 ${
                  isLight
                    ? 'bg-slate-50 border-slate-300 text-slate-900 placeholder:text-slate-400'
                    : 'bg-slate-900 border-slate-700 text-white'
                }`}
              />
              <button
                type="button"
                onClick={handleCreateSubagent}
                className="p-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white sam-keep-white cursor-pointer"
                title="Create Template Subagent"
              >
                <Plus size={14} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
              {subagents.map((a) => {
                const isSelected = selectedHandle === a.handle
                return (
                  <button
                    key={a.handle}
                    type="button"
                    onClick={() => setSelectedHandle(a.handle)}
                    className={`w-full text-left px-3 py-2.5 rounded-xl border transition cursor-pointer ${
                      isSelected
                        ? isLight
                          ? 'bg-cyan-50 border-cyan-300 text-cyan-950 shadow-xs'
                          : 'bg-cyan-950/50 border-cyan-500/60 text-white'
                        : isLight
                          ? 'bg-slate-50/80 border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-100/70'
                          : 'bg-slate-900/70 border-slate-800 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold truncate">{a.name}</span>
                      <span
                        className={`text-[9px] px-1.5 py-0.5 rounded font-semibold uppercase ${
                          a.status === 'active' || a.status === 'validated'
                            ? isLight
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-emerald-500/20 text-emerald-300'
                            : isLight
                              ? 'bg-amber-100 text-amber-800'
                              : 'bg-amber-500/20 text-amber-300'
                        }`}
                      >
                        {a.status}
                      </span>
                    </div>
                    <div
                      className={`text-[10px] font-mono truncate ${
                        isLight ? 'text-cyan-700' : 'text-cyan-300/80'
                      }`}
                    >
                      @{a.handle} · {a.allowed_nodes.length} nodes · {a.allowed_tools.length} tools
                    </div>
                    {a.model_profile?.model && (
                      <div
                        className={`text-[9px] font-mono truncate mt-0.5 ${
                          isLight ? 'text-purple-700' : 'text-purple-300/80'
                        }`}
                      >
                        Model: {a.model_profile.model}
                      </div>
                    )}
                  </button>
                )
              })}
            </div>
          </>
        )}
      </div>
      )}

      {/* Main Content Area */}
      {effectiveSidebarTab === 'rooms' ? (
        <div className="flex-1 flex min-w-0 overflow-hidden">
          <div
            className={`flex-1 flex flex-col min-w-0 overflow-hidden transition-colors ${
              isLight
                ? 'bg-gradient-to-b from-slate-50 via-white to-slate-100/80'
                : 'bg-gradient-to-b from-[#070B12] via-[#090E1A] to-[#070B12]'
            }`}
          >
            {/* Room Header */}
            <div
              className={`relative px-4 sm:px-5 py-3 border-b backdrop-blur-sm space-y-2.5 transition-colors ${
                isLight
                  ? 'border-slate-200 bg-white/95'
                  : 'border-slate-800/90 bg-[#0F141B]/95'
              }`}
            >
              {isRoomRunning && <div className="absolute top-0 left-0 right-0 h-0.5 sam-shimmer-line" />}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0 flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowLeftRail((v) => !v)}
                    className={`p-1.5 rounded-lg border text-xs cursor-pointer transition btn-tactile flex-shrink-0 ${
                      isLight
                        ? 'bg-slate-100 hover:bg-slate-200 border-slate-300 text-slate-700'
                        : 'bg-[#181C23] hover:bg-[#262A32] border-slate-700/80 text-slate-300'
                    }`}
                    title={showLeftRail ? 'Hide Project Rooms Sidebar' : 'Show Project Rooms Sidebar'}
                  >
                    {showLeftRail ? <PanelLeftClose size={14} /> : <PanelLeftOpen size={14} />}
                  </button>
                  <div
                    className={`w-8 h-8 rounded-xl border flex items-center justify-center flex-shrink-0 ${
                      isLight
                        ? 'bg-gradient-to-br from-indigo-50 to-cyan-50 border-indigo-200'
                        : 'bg-gradient-to-br from-indigo-500/20 to-cyan-500/20 border-indigo-500/30'
                    }`}
                  >
                    <ThinkingLogo isThinking={isRoomRunning} size={20} />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h3 className={`text-sm font-bold truncate ${isLight ? 'text-slate-900' : 'text-white'}`}>
                        {activeProject?.title || 'Select a Project Room'}
                      </h3>
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded-full font-semibold border ${
                          isRoomRunning
                            ? isLight
                              ? 'bg-cyan-50 border-cyan-300 text-cyan-800 animate-pulse'
                              : 'bg-cyan-950/70 border-cyan-500/40 text-cyan-300 animate-pulse'
                            : isLight
                              ? 'bg-slate-100 border-slate-200 text-slate-600'
                              : 'bg-slate-900 border-slate-700 text-slate-400'
                        }`}
                      >
                        {isRoomRunning ? 'Working' : 'Standby · 0 tokens'}
                      </span>
                    </div>
                    {activeProject?.workspace_dir && (
                      <div
                        className={`text-[11px] font-mono flex items-center gap-1.5 mt-0.5 truncate ${
                          isLight ? 'text-slate-600' : 'text-slate-400'
                        }`}
                      >
                        <FolderOpen size={11} className={`${isLight ? 'text-cyan-700' : 'text-cyan-400'} flex-shrink-0`} />
                        <span className="truncate">{activeProject.workspace_dir}/shared/</span>
                        {window.samAPI?.openPath && (
                          <button
                            type="button"
                            onClick={() => window.samAPI?.openPath?.(`${activeProject.workspace_dir}/shared`)}
                            className={`underline cursor-pointer flex-shrink-0 ${
                              isLight ? 'text-cyan-700 hover:text-cyan-900' : 'text-cyan-300 hover:text-cyan-200'
                            }`}
                          >
                            Open
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {isRoomRunning && (
                    <button
                      type="button"
                      onClick={handleStopRoom}
                      className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white sam-keep-white text-[11px] font-bold flex items-center gap-1.5 cursor-pointer shadow-sm"
                    >
                      <Square size={10} /> Stop
                    </button>
                  )}
                  <div
                    className={`flex items-center rounded-lg border p-0.5 text-[10px] font-bold ${
                      isLight ? 'bg-slate-100 border-slate-300' : 'bg-slate-900 border-slate-700'
                    }`}
                    role="group"
                    aria-label="Room Coordination Mode"
                  >
                    <button
                      type="button"
                      onClick={() => handleToggleCoordinationMode('coordinator_sam')}
                      className={`px-2 py-1 rounded-md cursor-pointer transition ${
                        activeCoordMode === 'coordinator_sam'
                          ? 'bg-violet-600 text-white sam-keep-white shadow-xs'
                          : isLight
                            ? 'text-slate-600 hover:text-slate-900'
                            : 'text-slate-400 hover:text-white'
                      }`}
                      title="Report to @sam: all subagents report back to @sam, and @sam verifies shared/ deliverables before waking the next agent"
                    >
                      @sam Supervisor
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleCoordinationMode('direct_peer')}
                      className={`px-2 py-1 rounded-md cursor-pointer transition ${
                        activeCoordMode === 'direct_peer'
                          ? 'bg-indigo-600 text-white sam-keep-white shadow-xs'
                          : isLight
                            ? 'text-slate-600 hover:text-slate-900'
                            : 'text-slate-400 hover:text-white'
                      }`}
                      title="Direct Peer: subagents directly wake each other via @mentions"
                    >
                      Direct Peer
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowRightDrawer((v) => !v)}
                    className={`px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold flex items-center gap-1.5 cursor-pointer transition ${
                      isLight
                        ? 'bg-slate-100 hover:bg-slate-200 border-slate-300 text-slate-700'
                        : 'bg-slate-900 hover:bg-slate-800 border-slate-700 text-slate-300'
                    }`}
                    title="Toggle Team Roster & Shared Vault"
                  >
                    {showRightDrawer ? <PanelRightClose size={13} /> : <PanelRightOpen size={13} />}
                    <span>Roster &amp; Vault</span>
                  </button>
                </div>
              </div>

              {/* Interactive Team Specialist Chips */}
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => insertMentionToken('sam')}
                  className={`px-2.5 py-0.5 rounded-full border text-[10px] font-mono cursor-pointer transition ${
                    isLight
                      ? 'bg-violet-50 hover:bg-violet-100 border-violet-300 text-violet-800'
                      : 'bg-violet-950/70 hover:bg-violet-900/70 border-violet-500/40 text-violet-200'
                  }`}
                  title="Main SAM — Team Leader & Asset Provider"
                >
                  @sam
                </button>
                {subagents.map((a) => {
                  const isWorking = Boolean(liveAgents[a.handle])
                  return (
                    <button
                      key={a.handle}
                      type="button"
                      onClick={() => insertMentionToken(a.handle)}
                      className={`px-2.5 py-0.5 rounded-full border text-[10px] font-mono flex items-center gap-1 cursor-pointer transition ${
                        isWorking
                          ? isLight
                            ? 'bg-cyan-50 border-cyan-400 text-cyan-800 shadow-xs'
                            : 'bg-cyan-950/80 border-cyan-400/60 text-cyan-200 shadow-[0_0_10px_rgba(34,211,238,0.2)]'
                          : isLight
                            ? 'bg-slate-100 hover:bg-indigo-50 border-slate-300 hover:border-indigo-300 text-slate-800'
                            : 'bg-slate-900/90 hover:bg-indigo-950/80 border-slate-700 hover:border-indigo-500/50 text-cyan-200'
                      }`}
                      title={`${a.name}: ${a.role}`}
                    >
                      {isWorking && <span className="w-1.5 h-1.5 rounded-full bg-cyan-500 animate-ping" />}
                      @{a.handle}
                    </button>
                  )
                })}
              </div>
            </div>

            {/* Chat Feed */}
            <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
              {roomMessages.length === 0 && activeLiveAgentsList.length === 0 ? (
                <div
                  className={`h-full flex flex-col items-center justify-center text-xs gap-3 py-8 ${
                    isLight ? 'text-slate-600' : 'text-slate-400'
                  }`}
                >
                  <ThinkingLogo isThinking={false} size={38} />
                  <p className={`text-sm font-bold ${isLight ? 'text-slate-900' : 'text-slate-200'}`}>
                    Multi-Agent Collaboration Room
                  </p>
                  <p className={`max-w-lg text-center leading-relaxed ${isLight ? 'text-slate-600' : 'text-slate-400'}`}>
                    Every specialist knows the full team roster and stays asleep at 0 tokens until{' '}
                    <code
                      className={`px-1.5 py-0.5 rounded border ${
                        isLight
                          ? 'text-cyan-800 bg-cyan-50 border-cyan-200'
                          : 'text-cyan-300 bg-slate-900 border-slate-700'
                      }`}
                    >
                      @mentioned
                    </code>
                    . Agents hand off peer tasks automatically or escalate to{' '}
                    <code
                      className={`px-1.5 py-0.5 rounded border ${
                        isLight
                          ? 'text-violet-800 bg-violet-50 border-violet-200'
                          : 'text-violet-300 bg-slate-900 border-slate-700'
                      }`}
                    >
                      @sam
                    </code>{' '}
                    when source files are needed in{' '}
                    <code className={isLight ? 'text-cyan-800 font-semibold' : 'text-cyan-300'}>shared/</code>.
                  </p>
                  <div className="flex flex-wrap justify-center gap-2 mt-1 max-w-2xl">
                    <button
                      type="button"
                      onClick={() =>
                        setComposerText(
                          '@story_and_script_writer Write a 3-scene futuristic short film script, then hand off @google_flow_studio to generate the scene clips in shared/ before passing to @video_editor.'
                        )
                      }
                      className={`px-3 py-1.5 rounded-xl border text-[11px] cursor-pointer transition ${
                        isLight
                          ? 'bg-white hover:bg-indigo-50 border-slate-200 hover:border-indigo-300 text-slate-700 shadow-xs'
                          : 'bg-slate-900/90 hover:bg-indigo-950/60 border-slate-700/80 hover:border-indigo-500/50 text-slate-300'
                      }`}
                    >
                      ✨ Script → Flow Studio → Video Editor
                    </button>
                    <button
                      type="button"
                      onClick={() => insertMentionToken('video_editor')}
                      className={`px-3 py-1.5 rounded-xl border text-[11px] cursor-pointer transition ${
                        isLight
                          ? 'bg-white hover:bg-cyan-50 border-slate-200 hover:border-cyan-300 text-slate-700 shadow-xs'
                          : 'bg-slate-900/90 hover:bg-cyan-950/60 border-slate-700/80 hover:border-cyan-500/50 text-slate-300'
                      }`}
                    >
                      🎬 Ask @video_editor to inspect shared/
                    </button>
                  </div>
                </div>
              ) : (
                roomMessages.map((m) => {
                  const isUser = m.role === 'user'
                  const isSystem = m.role === 'system'
                  const mentions = m.mentions || []
                  const mentionsSam = mentions.includes('sam')
                  const peerMentions = mentions.filter((h) => h !== 'sam' && h !== m.sender)
                  const hasThinkingData =
                    (m.thoughts || []).length > 0 ||
                    (m.internal_steps || []).length > 0 ||
                    (m.status_logs || []).length > 0 ||
                    (typeof m.duration_sec === 'number' && m.duration_sec > 0)

                  if (isUser) {
                    return (
                      <div key={m.id} className="flex justify-end animate-classic-fade">
                        <div
                          className={`max-w-2xl rounded-2xl rounded-br-sm border px-4 py-3 shadow-sm ${
                            isLight
                              ? 'border-indigo-500 bg-gradient-to-br from-indigo-600 to-violet-600 text-white sam-keep-white'
                              : 'border-indigo-500/40 bg-gradient-to-br from-indigo-950/80 to-indigo-900/40 text-slate-100'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-3 mb-1">
                            <div className="flex items-center gap-1.5">
                              <span className="text-xs font-bold text-white sam-keep-white">
                                {m.sender_name || 'Dev'}
                              </span>
                              <span
                                className={`text-[10px] font-mono ${
                                  isLight ? 'text-indigo-100 sam-keep-white' : 'text-indigo-300'
                                }`}
                              >
                                @{m.sender}
                              </span>
                            </div>
                            <span
                              className={`text-[10px] ${
                                isLight ? 'text-indigo-100/90 sam-keep-white' : 'text-indigo-300/70'
                              }`}
                            >
                              {new Date((m.timestamp || 0) * 1000).toLocaleTimeString()}
                            </span>
                          </div>
                          <div
                            className={`text-xs whitespace-pre-wrap leading-relaxed ${
                              isLight ? 'text-white sam-keep-white' : 'text-slate-100'
                            }`}
                          >
                            {m.content}
                          </div>
                          {(m.artifacts || []).map((art) => (
                            <ArtifactPreviewCard
                              key={art.artifact_id || art.path}
                              artifact={art}
                              isLight={isLight}
                            />
                          ))}
                        </div>
                      </div>
                    )
                  }

                  if (isSystem) {
                    return (
                      <div
                        key={m.id}
                        className={`max-w-3xl mx-auto rounded-xl border px-4 py-2.5 text-xs flex items-start gap-2 animate-classic-fade ${
                          isLight
                            ? 'border-amber-300 bg-amber-50 text-amber-900'
                            : 'border-amber-500/40 bg-amber-950/30 text-amber-200'
                        }`}
                      >
                        <AlertTriangle
                          size={14}
                          className={`${isLight ? 'text-amber-600' : 'text-amber-400'} flex-shrink-0 mt-0.5`}
                        />
                        <div className="min-w-0 flex-1">
                          <MarkdownRenderer
                            variant={isLight ? 'light' : 'dark'}
                            content={m.content}
                            className="text-xs"
                          />
                        </div>
                      </div>
                    )
                  }

                  const isCoordinator = m.role === 'coordinator' || m.sender === 'sam'
                  return (
                    <div
                      key={m.id}
                      className={`max-w-4xl rounded-2xl rounded-bl-sm border p-4 space-y-2.5 animate-classic-fade transition-colors ${
                        isCoordinator
                          ? isLight
                            ? 'border-violet-300 bg-gradient-to-br from-violet-50/90 via-white to-indigo-50/50 shadow-sm'
                            : 'border-violet-500/45 bg-gradient-to-br from-violet-950/35 to-[#0E1525] shadow-md'
                          : isLight
                            ? 'border-slate-200 bg-white shadow-sm'
                            : 'border-slate-800/90 bg-[#0E1525]/95 shadow-md'
                      }`}
                    >
                      {/* Agent Message Header */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <div
                            className={`w-7 h-7 rounded-lg border flex items-center justify-center flex-shrink-0 ${
                              isCoordinator
                                ? isLight
                                  ? 'bg-violet-100 border-violet-300'
                                  : 'bg-violet-950/80 border-violet-500/40'
                                : isLight
                                  ? 'bg-cyan-50 border-cyan-200'
                                  : 'bg-cyan-950/70 border-cyan-500/30'
                            }`}
                          >
                            <ThinkingLogo isThinking={false} size={16} />
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                            <span className={`text-xs font-bold ${isLight ? 'text-slate-900' : 'text-white'}`}>
                              {m.sender_name}
                            </span>
                            <span
                              className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                                isCoordinator
                                  ? isLight
                                    ? 'bg-violet-100 border-violet-300 text-violet-800'
                                    : 'bg-violet-950/80 border-violet-500/40 text-violet-200'
                                  : isLight
                                    ? 'bg-slate-100 border-slate-200 text-cyan-800'
                                    : 'bg-slate-900 border-slate-700 text-cyan-300'
                              }`}
                            >
                              @{m.sender}
                            </span>
                            {isCoordinator && (
                              <span
                                className={`text-[9px] px-1.5 py-0.5 rounded-full font-bold uppercase tracking-wide border ${
                                  isLight
                                    ? 'bg-violet-600 border-violet-600 text-white sam-keep-white'
                                    : 'bg-violet-600/30 border-violet-400/50 text-violet-200'
                                }`}
                              >
                                Supervisor
                              </span>
                            )}
                            {m.model && (
                              <span
                                className={`text-[10px] font-mono ${
                                  isLight ? 'text-slate-500' : 'text-slate-400'
                                }`}
                              >
                                {m.model}
                              </span>
                            )}
                            {typeof m.duration_sec === 'number' && m.duration_sec > 0 && (
                              <span
                                className={`text-[10px] font-mono flex items-center gap-0.5 ${
                                  isLight ? 'text-slate-500' : 'text-slate-400'
                                }`}
                              >
                                <Clock size={10} /> {formatWorkingDuration(m.duration_sec)}
                              </span>
                            )}
                            {m.status === 'failed' && (
                              <span
                                className={`text-[10px] px-1.5 py-0.5 rounded border font-semibold ${
                                  isLight
                                    ? 'bg-rose-50 border-rose-200 text-rose-700'
                                    : 'bg-rose-950/70 border-rose-500/40 text-rose-300'
                                }`}
                              >
                                Failed
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <span className={`text-[10px] ${isLight ? 'text-slate-400' : 'text-slate-500'}`}>
                            {new Date((m.timestamp || 0) * 1000).toLocaleTimeString()}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard.writeText(m.content || '')
                              setCopiedMsgId(m.id)
                              setTimeout(() => setCopiedMsgId(null), 1800)
                            }}
                            className={`p-1 rounded cursor-pointer ${
                              isLight
                                ? 'hover:bg-slate-100 text-slate-400 hover:text-slate-700'
                                : 'hover:bg-slate-800 text-slate-400 hover:text-slate-200'
                            }`}
                            title="Copy response"
                          >
                            {copiedMsgId === m.id ? (
                              <Check size={12} className="text-emerald-500" />
                            ) : (
                              <Copy size={12} />
                            )}
                          </button>
                        </div>
                      </div>

                      {/* Collapsible SAM-style Thinking & Tool Execution Block */}
                      {hasThinkingData && (
                        <ThinkingBlock
                          variant={isLight ? 'light' : 'dark'}
                          modelThoughts={m.thoughts || []}
                          steps={m.internal_steps || []}
                          statusHistory={m.status_logs || []}
                          totalDuration={m.duration_sec}
                          isLive={false}
                        />
                      )}

                      {/* Rich Formatted Markdown Body */}
                      <div className="pt-0.5">
                        <MarkdownRenderer variant={isLight ? 'light' : 'dark'} content={m.content || ''} />
                      </div>

                      {/* Published Artifacts */}
                      {(m.artifacts || []).map((art) => (
                        <ArtifactPreviewCard
                          key={art.artifact_id || art.path}
                          artifact={art}
                          isLight={isLight}
                        />
                      ))}

                      {/* Handoff Routing Badges */}
                      {(peerMentions.length > 0 || mentionsSam) && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-1">
                          {peerMentions.map((pm) => (
                            <span
                              key={pm}
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] font-mono ${
                                isLight
                                  ? 'bg-indigo-50 border-indigo-200 text-indigo-800'
                                  : 'bg-indigo-950/70 border-indigo-500/40 text-indigo-200'
                              }`}
                            >
                              <ArrowRight size={10} /> Handed off to @{pm}
                            </span>
                          ))}
                          {mentionsSam && (
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] font-mono ${
                                isLight
                                  ? 'bg-violet-50 border-violet-300 text-violet-800'
                                  : 'bg-violet-950/80 border-violet-500/50 text-violet-200'
                              }`}
                            >
                              <Sparkles size={10} /> Escalated to @sam
                            </span>
                          )}
                        </div>
                      )}

                      {/* Interactive @sam Escalation Action Box */}
                      {mentionsSam && (
                        <div
                          className={`mt-2 rounded-xl border p-3 flex flex-wrap items-center justify-between gap-2.5 ${
                            isLight
                              ? 'border-violet-200 bg-violet-50/90'
                              : 'border-violet-500/40 bg-violet-950/30'
                          }`}
                        >
                          <div className={`text-[11px] ${isLight ? 'text-violet-900' : 'text-violet-200'}`}>
                            <span className="font-bold">Action Needed from @sam / Shared Vault:</span>{' '}
                            <span className={isLight ? 'text-violet-700' : 'text-violet-300/90'}>
                              Place or generate the requested source files in{' '}
                              <code className={`font-mono font-semibold ${isLight ? 'text-cyan-800' : 'text-cyan-300'}`}>
                                {activeProject?.workspace_dir ? `${activeProject.workspace_dir}/shared/` : 'shared/'}
                              </code>{' '}
                              then re-mention{' '}
                              <code className={`font-mono font-semibold ${isLight ? 'text-cyan-800' : 'text-cyan-300'}`}>
                                @{m.sender}
                              </code>
                              .
                            </span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <label className="px-2.5 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white sam-keep-white text-[10px] font-bold inline-flex items-center gap-1 cursor-pointer">
                              <Upload size={11} /> Upload to shared/
                              <input
                                type="file"
                                multiple
                                onChange={(ev) => handleUploadIntoSharedAndMention(m.sender, ev)}
                                className="hidden"
                              />
                            </label>
                            <button
                              type="button"
                              onClick={() => {
                                const sharedFolder = activeProject?.workspace_dir
                                  ? `${activeProject.workspace_dir}/shared/`
                                  : 'shared/'
                                const promptForSam = `@${m.sender} reported missing source files for Team Room "${
                                  activeProject?.title || selectedProjectId
                                }". Please generate/download the requested files into \`${sharedFolder}\`:\n\n${m.content}`
                                navigator.clipboard.writeText(promptForSam)
                                setCopiedSamId(m.id)
                                setTimeout(() => setCopiedSamId(null), 2000)
                              }}
                              className="px-2.5 py-1 rounded-lg bg-violet-700 hover:bg-violet-600 text-white sam-keep-white text-[10px] font-bold inline-flex items-center gap-1 cursor-pointer"
                            >
                              {copiedSamId === m.id ? <Check size={11} /> : <Copy size={11} />}
                              {copiedSamId === m.id ? 'Copied for Main SAM' : 'Copy @sam Request'}
                            </button>
                            {subagents.some((s) => s.handle === 'google_flow_studio') &&
                              m.sender !== 'google_flow_studio' && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setComposerText(
                                      `@google_flow_studio Please generate the requested media clips into shared/ for @${m.sender}, then hand back to @${m.sender}.`
                                    )
                                  }
                                  className={`px-2.5 py-1 rounded-lg border text-[10px] font-semibold cursor-pointer ${
                                    isLight
                                      ? 'bg-white hover:bg-slate-100 border-slate-300 text-cyan-800'
                                      : 'bg-slate-800 hover:bg-slate-700 border-slate-600 text-cyan-200'
                                  }`}
                                >
                                  Ask @google_flow_studio
                                </button>
                              )}
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })
              )}

              {/* Live Animated Agent Thinking Cards (Matches Main SAM ChatFeed aesthetic) */}
              {activeLiveAgentsList.map((ag, agIdx) => {
                const liveSteps: ExecutionStep[] = [
                  ...(ag.steps || []),
                  ...(ag.active_step && ag.active_step.action
                    ? [
                        {
                          step_num: ag.active_step.step_num || (ag.steps?.length || 0) + 1,
                          action: ag.active_step.action,
                          command: ag.active_step.command,
                          result: 'Running...',
                          success: true,
                        },
                      ]
                    : []),
                ]
                const liveElapsed = Math.max(ag.elapsed_sec || 0, liveTickSec)

                return (
                  <div
                    key={ag.handle}
                    className={`max-w-4xl rounded-2xl rounded-bl-sm border p-4 space-y-2.5 animate-classic-fade ${
                      isLight
                        ? 'border-cyan-300 bg-gradient-to-br from-cyan-50/90 via-white to-indigo-50/70 shadow-sm'
                        : 'border-cyan-500/45 bg-gradient-to-br from-[#0D1628] to-[#0B1220] shadow-[0_0_25px_rgba(6,182,212,0.12)]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div
                          className={`w-7 h-7 rounded-lg border flex items-center justify-center ${
                            isLight
                              ? 'bg-cyan-100 border-cyan-300'
                              : 'bg-cyan-950/80 border-cyan-400/50'
                          }`}
                        >
                          <ThinkingLogo isThinking={agIdx === 0} size={18} />
                        </div>
                        <div className="flex items-center gap-2">
                          <span className={`text-xs font-bold ${isLight ? 'text-slate-900' : 'text-white'}`}>
                            {ag.name || ag.handle}
                          </span>
                          <span
                            className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                              isLight
                                ? 'bg-cyan-100 border-cyan-300 text-cyan-800'
                                : 'bg-cyan-950/70 border-cyan-500/40 text-cyan-300'
                            }`}
                          >
                            @{ag.handle}
                          </span>
                          <span className="text-[11px] font-semibold animate-thinking-shimmer">
                            {ag.stage === 'tool_running' ? 'Running tool...' : 'Thinking...'}
                          </span>
                        </div>
                      </div>
                      <span className={`text-[10px] font-mono ${isLight ? 'text-cyan-700' : 'text-cyan-300/80'}`}>
                        {ag.model ? `${ag.model} · ` : ''}
                        {formatWorkingDuration(liveElapsed)}
                      </span>
                    </div>

                    <ThinkingBlock
                      variant={isLight ? 'light' : 'dark'}
                      isLive={true}
                      isDefaultExpanded={true}
                      modelThoughts={ag.thoughts || []}
                      steps={liveSteps}
                      statusHistory={ag.status_logs || []}
                      activeStatus={ag.message || `Working on @${ag.handle}...`}
                      totalDuration={liveElapsed}
                    />
                  </div>
                )
              })}

              <div ref={feedEndRef} />
            </div>

            {/* Live Status Strip */}
            {roomStatusText && (
              <div
                className={`px-5 py-1.5 border-t text-[11px] font-mono flex items-center gap-2 ${
                  isLight
                    ? 'bg-cyan-50 border-cyan-200 text-cyan-800'
                    : 'bg-cyan-950/40 border-cyan-500/30 text-cyan-200'
                }`}
              >
                <ThinkingLogo isThinking={false} size={13} />
                <span className="truncate">{roomStatusText}</span>
              </div>
            )}

            {/* Inline AskUser Input Card(s) for active Multi-Agent Room */}
            {roomAskPrompts.length > 0 && (
              <div
                className={`px-3 pt-2.5 pb-1 border-t space-y-2 ${
                  isLight ? 'border-purple-200/80 bg-purple-50/40' : 'border-purple-500/20 bg-purple-950/15'
                }`}
              >
                {roomAskPrompts.map((prompt) => (
                  <AskUserCard
                    key={prompt.request_id}
                    prompt={prompt}
                    dark={!isLight}
                    onResolved={(reqId) => live.resolveAskPromptLocally(reqId)}
                  />
                ))}
              </div>
            )}

            {/* Room Composer + @Mention Autocomplete */}
            <form
              onSubmit={handleSendRoomMessage}
              className={`relative p-3 border-t space-y-2 transition-colors ${
                isLight ? 'border-slate-200 bg-white' : 'border-slate-800/90 bg-[#0B0F19]'
              }`}
            >
              {mentionQuery !== null && mentionCandidates.length > 0 && (
                <div
                  className={`absolute left-4 right-4 bottom-full mb-2 max-h-64 overflow-y-auto rounded-xl border p-1.5 z-30 space-y-0.5 ${
                    isLight
                      ? 'border-slate-200 bg-white shadow-xl'
                      : 'border-slate-700 bg-[#0D1422] shadow-2xl'
                  }`}
                >
                  <div
                    className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider flex items-center gap-1 ${
                      isLight ? 'text-slate-500' : 'text-slate-400'
                    }`}
                  >
                    <AtSign size={10} /> Mention Specialist or @sam
                  </div>
                  {mentionCandidates.map((cand, idx) => (
                    <button
                      key={cand.handle}
                      type="button"
                      onClick={() => insertMentionToken(cand.handle)}
                      className={`w-full text-left px-2.5 py-1.5 rounded-lg flex items-center justify-between gap-2 text-xs cursor-pointer transition ${
                        idx === mentionActiveIdx
                          ? isLight
                            ? 'bg-indigo-50 border border-indigo-300 text-slate-900'
                            : 'bg-indigo-600/30 border border-indigo-500/50 text-white'
                          : isLight
                            ? 'hover:bg-slate-100 text-slate-800'
                            : 'hover:bg-slate-800/80 text-slate-200'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span
                            className={`font-mono font-bold ${
                              cand.isSam
                                ? isLight
                                  ? 'text-violet-700'
                                  : 'text-violet-300'
                                : isLight
                                  ? 'text-cyan-700'
                                  : 'text-cyan-300'
                            }`}
                          >
                            @{cand.handle}
                          </span>
                          <span
                            className={`text-[11px] font-medium truncate ${
                              isLight ? 'text-slate-700' : 'text-slate-300'
                            }`}
                          >
                            {cand.name}
                          </span>
                        </div>
                        <div className={`text-[10px] truncate ${isLight ? 'text-slate-500' : 'text-slate-400'}`}>
                          {cand.role}
                        </div>
                      </div>
                      {cand.nodes.length > 0 && (
                        <span
                          className={`text-[10px] font-mono flex-shrink-0 ${
                            isLight ? 'text-slate-500' : 'text-slate-400'
                          }`}
                        >
                          {cand.nodes.length} nodes
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              )}

              {attachedFiles.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {attachedFiles.map((f, idx) => (
                    <span
                      key={idx}
                      className={`px-2 py-0.5 rounded border text-[10px] font-mono flex items-center gap-1 ${
                        isLight
                          ? 'bg-slate-100 border-slate-300 text-cyan-800'
                          : 'bg-slate-800 border-slate-700 text-cyan-200'
                      }`}
                    >
                      {f.split('/').pop()}
                      <button
                        type="button"
                        onClick={() => setAttachedFiles((prev) => prev.filter((_, i) => i !== idx))}
                        className="text-rose-500 cursor-pointer"
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
              )}

              <div className="flex items-end gap-2">
                <label
                  title="Upload video, image, brief, or sheet to Team Room shared/"
                  className={`p-2.5 rounded-xl border cursor-pointer flex-shrink-0 transition ${
                    isLight
                      ? 'bg-slate-100 hover:bg-slate-200 border-slate-300 text-cyan-700'
                      : 'bg-slate-900 hover:bg-slate-800 border-slate-700 text-cyan-300'
                  }`}
                >
                  <Paperclip size={15} />
                  <input type="file" onChange={handleAttachRoomFile} className="hidden" />
                </label>
                <textarea
                  ref={composerRef}
                  rows={2}
                  value={composerText}
                  onChange={(e) => handleComposerChange(e.target.value)}
                  onKeyDown={(e) => {
                    if (mentionQuery !== null && mentionCandidates.length > 0) {
                      if (e.key === 'ArrowDown') {
                        e.preventDefault()
                        setMentionActiveIdx((i) => (i + 1) % mentionCandidates.length)
                        return
                      }
                      if (e.key === 'ArrowUp') {
                        e.preventDefault()
                        setMentionActiveIdx((i) => (i - 1 + mentionCandidates.length) % mentionCandidates.length)
                        return
                      }
                      if (e.key === 'Enter' || e.key === 'Tab') {
                        e.preventDefault()
                        insertMentionToken(mentionCandidates[mentionActiveIdx]?.handle || mentionCandidates[0].handle)
                        return
                      }
                      if (e.key === 'Escape') {
                        setMentionQuery(null)
                        return
                      }
                    }
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      handleSendRoomMessage(e as unknown as React.FormEvent)
                    }
                  }}
                  placeholder="Type @ to mention any specialist (@story_and_script_writer, @google_flow_studio, @video_editor, @sam)..."
                  className={`flex-1 border rounded-xl px-3.5 py-2 text-xs focus:outline-none focus:border-cyan-500 resize-none ${
                    isLight
                      ? 'bg-slate-50 border-slate-300 text-slate-900 placeholder:text-slate-400'
                      : 'bg-slate-900/90 border-slate-700 text-white'
                  }`}
                />
                <button
                  type="submit"
                  disabled={sendingMsg}
                  className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-cyan-600 hover:from-indigo-500 hover:to-cyan-500 text-white sam-keep-white text-xs font-bold flex items-center gap-1.5 cursor-pointer flex-shrink-0 shadow-sm disabled:opacity-50"
                >
                  <Send size={13} /> Send
                </button>
              </div>
            </form>
          </div>

          {/* Right Collapsible Drawer: Full Team Roster & Shared Project Vault */}
          {showRightDrawer && (
            <div
              className={`w-72 border-l flex flex-col overflow-hidden flex-shrink-0 transition-colors ${
                isLight
                  ? 'border-slate-200 bg-slate-50/90'
                  : 'border-slate-800/90 bg-[#0B0F19]'
              }`}
            >
              <div
                className={`px-3.5 py-2.5 border-b text-[11px] font-bold uppercase tracking-wider flex items-center justify-between ${
                  isLight ? 'border-slate-200 text-slate-700' : 'border-slate-800/90 text-slate-300'
                }`}
              >
                <span>Team Roster ({subagents.length + 1})</span>
                <span className={`text-[10px] font-mono ${isLight ? 'text-cyan-700' : 'text-cyan-300'}`}>
                  All Aware
                </span>
              </div>
              <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
                {/* Main SAM card */}
                <div
                  className={`rounded-xl border p-2.5 space-y-1 ${
                    isLight
                      ? 'border-violet-200 bg-violet-50/90'
                      : 'border-violet-500/35 bg-violet-950/25'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`text-xs font-bold ${isLight ? 'text-violet-900' : 'text-violet-200'}`}>
                      @sam
                    </span>
                    <button
                      type="button"
                      onClick={() => insertMentionToken('sam')}
                      className={`text-[10px] px-1.5 py-0.5 rounded cursor-pointer ${
                        isLight
                          ? 'bg-violet-600 hover:bg-violet-700 text-white sam-keep-white'
                          : 'bg-violet-900/70 text-violet-200 hover:bg-violet-800'
                      }`}
                    >
                      Mention
                    </button>
                  </div>
                  <p className={`text-[10px] leading-snug ${isLight ? 'text-slate-700' : 'text-slate-300'}`}>
                    Team Leader, Builder &amp; Asset Provider. Places missing source media/files into{' '}
                    <code className={isLight ? 'text-cyan-800 font-semibold' : 'text-cyan-300'}>shared/</code>.
                  </p>
                </div>

                {/* Every Specialist Subagent */}
                {subagents.map((ag) => {
                  const isWorking = Boolean(liveAgents[ag.handle])
                  return (
                    <div
                      key={ag.handle}
                      className={`rounded-xl border p-2.5 space-y-1.5 transition ${
                        isWorking
                          ? isLight
                            ? 'border-cyan-300 bg-cyan-50/90'
                            : 'border-cyan-500/50 bg-cyan-950/25'
                          : isLight
                            ? 'border-slate-200 bg-white hover:border-slate-300'
                            : 'border-slate-800 bg-slate-900/60 hover:border-slate-700'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span
                            className={`w-2 h-2 rounded-full flex-shrink-0 ${
                              isWorking
                                ? 'bg-cyan-500 animate-ping'
                                : ag.status === 'active'
                                  ? 'bg-emerald-500'
                                  : 'bg-amber-500'
                            }`}
                          />
                          <span
                            className={`text-xs font-mono font-bold truncate ${
                              isLight ? 'text-cyan-800' : 'text-cyan-200'
                            }`}
                          >
                            @{ag.handle}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => insertMentionToken(ag.handle)}
                          className={`text-[10px] px-1.5 py-0.5 rounded cursor-pointer flex-shrink-0 ${
                            isLight
                              ? 'bg-slate-100 hover:bg-indigo-600 text-slate-700 hover:text-white'
                              : 'bg-slate-800 hover:bg-indigo-600 text-slate-200'
                          }`}
                        >
                          @
                        </button>
                      </div>
                      <p className={`text-[10px] leading-snug line-clamp-2 ${isLight ? 'text-slate-600' : 'text-slate-400'}`}>
                        {ag.role}
                      </p>
                      <div
                        className={`text-[9px] font-mono truncate ${
                          ag.model_profile?.model
                            ? isLight
                              ? 'text-purple-700 font-semibold'
                              : 'text-purple-300'
                            : isLight
                              ? 'text-slate-500'
                              : 'text-slate-500'
                        }`}
                      >
                        Model: {ag.model_profile?.model || 'Global Default'}
                      </div>
                      {ag.allowed_nodes.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {ag.allowed_nodes.slice(0, 3).map((n) => (
                            <span
                              key={n}
                              className={`text-[9px] font-mono px-1.5 py-0.5 rounded border truncate max-w-[140px] ${
                                isLight
                                  ? 'bg-slate-100 border-slate-200 text-slate-700'
                                  : 'bg-slate-950 border-slate-800 text-slate-300'
                              }`}
                            >
                              {n}
                            </span>
                          ))}
                          {ag.allowed_nodes.length > 3 && (
                            <span className="text-[9px] font-mono text-slate-500">
                              +{ag.allowed_nodes.length - 3}
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}

                {/* Shared Vault Deliverables */}
                <div
                  className={`pt-2 border-t space-y-2 ${
                    isLight ? 'border-slate-200' : 'border-slate-800/90'
                  }`}
                >
                  <div
                    className={`text-[11px] font-bold uppercase tracking-wider flex items-center justify-between ${
                      isLight ? 'text-slate-700' : 'text-slate-300'
                    }`}
                  >
                    <span>Shared Vault ({roomArtifacts.length})</span>
                  </div>
                  {roomArtifacts.length === 0 ? (
                    <div className={`text-[10px] italic ${isLight ? 'text-slate-500' : 'text-slate-500'}`}>
                      No published files in this room yet.
                    </div>
                  ) : (
                    roomArtifacts.map((a) => (
                      <div
                        key={a.artifact_id || a.path}
                        className={`rounded-lg border p-2 space-y-1 text-[10px] ${
                          isLight
                            ? 'border-slate-200 bg-white'
                            : 'border-slate-800 bg-slate-900/70'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span
                            className={`font-mono font-semibold truncate ${
                              isLight ? 'text-cyan-800' : 'text-cyan-200'
                            }`}
                          >
                            {a.filename || a.path.split('/').pop()}
                          </span>
                          {window.samAPI?.openPath && (
                            <button
                              type="button"
                              onClick={() => window.samAPI?.openPath?.(a.path)}
                              className={`cursor-pointer flex-shrink-0 ${
                                isLight ? 'text-cyan-700 hover:text-cyan-900' : 'text-cyan-300 hover:text-cyan-200'
                              }`}
                              title="Open file"
                            >
                              <ExternalLink size={11} />
                            </button>
                          )}
                        </div>
                        <div className={`font-mono truncate ${isLight ? 'text-slate-500' : 'text-slate-400'}`}>
                          [{a.kind}] @{a.producer}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div
          className={`flex-1 flex flex-col p-5 gap-3 overflow-y-auto min-w-0 ${
            isLight ? 'bg-slate-50 text-slate-900' : ''
          }`}
        >
          {!editTpl ? (
            <div className="flex-1 flex flex-col items-center justify-center text-gray-500 text-xs gap-2">
              <Bot size={28} className="text-cyan-400/50" />
              <p>Select or create a specialist subagent on the left.</p>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-white flex items-center gap-2">
                    {editTpl.name}
                    <span className="font-mono text-xs text-cyan-300">@{editTpl.handle}</span>
                  </h3>
                  <div className="text-[11px] font-mono text-gray-500">
                    ~/.sam/subagents/{editTpl.handle}/agent.json + subagent.md · v{editTpl.version}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={validating}
                    onClick={handleValidate}
                    className="px-3 py-1.5 rounded-lg bg-emerald-950/60 hover:bg-emerald-900/60 border border-emerald-500/40 text-emerald-300 text-xs font-bold cursor-pointer"
                  >
                    {validating ? 'Validating...' : 'Validate'}
                  </button>
                  {!editTpl.is_builtin && (
                    <button
                      type="button"
                      onClick={handleDeleteSubagent}
                      className="px-3 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 border border-rose-500/40 text-rose-300 text-xs font-semibold flex items-center gap-1 cursor-pointer"
                    >
                      <Trash2 size={12} /> Delete
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={saving}
                    onClick={handleSaveTemplate}
                    className="px-4 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white sam-keep-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                  >
                    <Save size={13} /> {saving ? 'Saving...' : 'Save Template'}
                  </button>
                </div>
              </div>

              {statusBanner && (
                <div
                  className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 ${
                    statusBanner.ok
                      ? 'bg-emerald-950/40 border-emerald-500/40 text-emerald-300'
                      : 'bg-rose-950/40 border-rose-500/40 text-rose-300'
                  }`}
                >
                  {statusBanner.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
                  <span>{statusBanner.text}</span>
                </div>
              )}

              <div className="flex items-center gap-1.5 border-b border-gray-800 pb-2">
                {(['template', 'playbook', 'memory', 'test'] as const).map((tb) => (
                  <button
                    key={tb}
                    type="button"
                    onClick={() => setEditorTab(tb)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-bold capitalize cursor-pointer ${
                      editorTab === tb
                        ? 'bg-cyan-600 text-white sam-keep-white'
                        : isLight
                          ? 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
                          : 'bg-gray-900 text-gray-400 hover:text-white'
                    }`}
                  >
                    {tb === 'playbook'
                      ? 'subagent.md Playbook'
                      : tb === 'memory'
                      ? `HippoGraph Memory & Datasets (${memStats?.episodes ?? episodesList.length})`
                      : tb}
                  </button>
                ))}
              </div>

              {editorTab === 'template' && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="text-[11px] text-gray-400 block mb-1">Display Name</label>
                      <input
                        value={editTpl.name}
                        onChange={(e) => setEditTpl({ ...editTpl, name: e.target.value })}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-gray-400 block mb-1">Status</label>
                      <select
                        value={editTpl.status}
                        onChange={(e) => setEditTpl({ ...editTpl, status: e.target.value })}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                      >
                        <option value="active">active</option>
                        <option value="validated">validated</option>
                        <option value="draft">draft</option>
                        <option value="paused">paused</option>
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="text-[11px] text-gray-400 block mb-1">Role (Shared in Team Roster)</label>
                    <input
                      value={editTpl.role}
                      onChange={(e) => setEditTpl({ ...editTpl, role: e.target.value })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                    />
                  </div>

                  <div className="grid grid-cols-3 gap-3">
                    <div>
                      <label className="text-[11px] text-gray-400 block mb-1">Workspace Folder</label>
                      <input
                        value={editTpl.workspace_dir}
                        onChange={(e) => setEditTpl({ ...editTpl, workspace_dir: e.target.value })}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs font-mono text-cyan-200"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-gray-400 block mb-1">Isolated Tool Env (.venv)</label>
                      <input
                        value={editTpl.env_dir || ''}
                        onChange={(e) => setEditTpl({ ...editTpl, env_dir: e.target.value })}
                        placeholder="~/.sam/tool_envs/<group>"
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs font-mono text-cyan-200"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-gray-400 block mb-1">Terminal Access</label>
                      <select
                        value={editTpl.terminal.mode}
                        onChange={(e) => {
                          const m = e.target.value as 'none' | 'scoped' | 'full'
                          setEditTpl({
                            ...editTpl,
                            terminal: { ...editTpl.terminal, mode: m, enabled: m !== 'none' },
                          })
                        }}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                      >
                        <option value="scoped">scoped (Recommended)</option>
                        <option value="full">full (Unrestricted Bash)</option>
                        <option value="none">none (Disabled)</option>
                      </select>
                    </div>
                  </div>

                  {/* Per-Subagent Configured Model & Execution Tuning */}
                  {(() => {
                    const mp = editTpl.model_profile || {}
                    const rawVal = mp.model
                      ? `${mp.key_id || ''}:::${mp.provider || ''}:::${mp.model}`
                      : ''
                    const matchedOpt =
                      aiModelOptions.find((o) => o.value === rawVal) ||
                      (mp.model
                        ? aiModelOptions.find(
                            (o) =>
                              o.model === mp.model &&
                              (!mp.provider || o.provider === mp.provider)
                          )
                        : undefined)
                    const selectValue = matchedOpt ? matchedOpt.value : rawVal
                    const ep = editTpl.execution_policy || {}

                    return (
                      <div
                        className={`rounded-xl border p-3.5 space-y-3 ${
                          isLight
                            ? 'bg-purple-50/70 border-purple-200'
                            : 'bg-purple-950/20 border-purple-500/35'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span
                            className={`text-xs font-bold flex items-center gap-1.5 ${
                              isLight ? 'text-purple-900' : 'text-purple-200'
                            }`}
                          >
                            <Sparkles size={13} className={isLight ? 'text-purple-600' : 'text-purple-400'} />
                            AI Model Profile (Per-Agent Override)
                          </span>
                          <span
                            className={`text-[10px] font-mono ${
                              isLight ? 'text-purple-700' : 'text-purple-300/80'
                            }`}
                          >
                            {mp.model ? `${mp.provider || 'auto'}/${mp.model}` : 'Follows Main SAM Failover Default'}
                          </span>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
                          <div className="md:col-span-2">
                            <label
                              className={`text-[11px] block mb-1 ${
                                isLight ? 'text-slate-700' : 'text-gray-400'
                              }`}
                            >
                              Configured Model for @{editTpl.handle}
                            </label>
                            <select
                              value={selectValue}
                              onChange={(e) => {
                                const val = e.target.value
                                if (!val) {
                                  setEditTpl({
                                    ...editTpl,
                                    model_profile: {
                                      key_id: '',
                                      provider: '',
                                      model: '',
                                      fallback_to_global_sequence: mp.fallback_to_global_sequence ?? true,
                                    },
                                  })
                                  return
                                }
                                const opt = aiModelOptions.find((o) => o.value === val)
                                const parts = val.split(':::')
                                setEditTpl({
                                  ...editTpl,
                                  model_profile: {
                                    key_id: opt?.key_id ?? parts[0] ?? '',
                                    provider: opt?.provider ?? parts[1] ?? '',
                                    model: opt?.model ?? parts.slice(2).join(':::') ?? '',
                                    fallback_to_global_sequence: mp.fallback_to_global_sequence ?? true,
                                  },
                                })
                              }}
                              className={`w-full border rounded-lg px-3 py-1.5 text-xs font-mono cursor-pointer ${
                                isLight
                                  ? 'bg-white border-purple-300 text-slate-900'
                                  : 'bg-gray-900 border-gray-700 text-white'
                              }`}
                            >
                              <option value="">Follow Main SAM / Global Failover Default</option>
                              {aiModelOptions.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                              {selectValue && !aiModelOptions.some((o) => o.value === selectValue) && (
                                <option value={selectValue}>
                                  [Pinned: {mp.provider || 'auto'}] {mp.model}
                                </option>
                              )}
                            </select>
                          </div>

                          <div>
                            <label
                              className={`text-[11px] block mb-1 ${
                                isLight ? 'text-slate-700' : 'text-gray-400'
                              }`}
                            >
                              Max Turns (Steps)
                            </label>
                            <input
                              type="number"
                              min={2}
                              max={200}
                              value={ep.max_steps ?? 32}
                              onChange={(e) =>
                                setEditTpl({
                                  ...editTpl,
                                  execution_policy: {
                                    ...ep,
                                    max_steps: Math.max(2, Math.min(200, Number(e.target.value) || 32)),
                                  },
                                })
                              }
                              className={`w-full border rounded-lg px-3 py-1.5 text-xs font-mono ${
                                isLight
                                  ? 'bg-white border-slate-300 text-slate-900'
                                  : 'bg-gray-900 border-gray-700 text-white'
                              }`}
                            />
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-5 text-[11px]">
                          <label className="flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={mp.fallback_to_global_sequence ?? true}
                              onChange={(e) =>
                                setEditTpl({
                                  ...editTpl,
                                  model_profile: {
                                    ...mp,
                                    fallback_to_global_sequence: e.target.checked,
                                  },
                                })
                              }
                            />
                            <span className={isLight ? 'text-slate-700' : 'text-gray-300'}>
                              Failover to Global Sequence if pinned model is rate-limited/unavailable
                            </span>
                          </label>
                          <label className="flex items-center gap-2 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={Boolean(ep.uses_chrome)}
                              onChange={(e) =>
                                setEditTpl({
                                  ...editTpl,
                                  execution_policy: {
                                    ...ep,
                                    uses_chrome: e.target.checked,
                                  },
                                })
                              }
                            />
                            <span className={isLight ? 'text-slate-700' : 'text-gray-300'}>
                              Uses Chrome Browser Automation
                            </span>
                          </label>
                        </div>
                      </div>
                    )
                  })()}

                  <div>
                    <label className="text-[11px] text-gray-400 block mb-1">
                      <Terminal size={11} className="inline mr-1" /> Allowed Terminal Commands (comma-separated)
                    </label>
                    <input
                      value={editTpl.terminal.allowed_commands.join(', ')}
                      onChange={(e) =>
                        setEditTpl({
                          ...editTpl,
                          terminal: {
                            ...editTpl.terminal,
                            allowed_commands: e.target.value
                              .split(',')
                              .map((s) => s.trim())
                              .filter(Boolean),
                          },
                        })
                      }
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs font-mono text-emerald-200"
                    />
                  </div>

                  <div>
                    <label className="text-[11px] text-gray-400 block mb-1">System Prompt</label>
                    <textarea
                      rows={4}
                      value={editTpl.system_prompt}
                      onChange={(e) => setEditTpl({ ...editTpl, system_prompt: e.target.value })}
                      className="w-full bg-[#0B0F19] border border-gray-800 rounded-xl p-3 text-xs font-mono text-gray-100"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-4">
                    <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-3 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-cyan-300 flex items-center gap-1.5">
                          <Boxes size={13} /> Bound Nodes ({editTpl.allowed_nodes.length})
                        </span>
                        <input
                          value={nodeSearch}
                          onChange={(e) => setNodeSearch(e.target.value)}
                          placeholder="Filter nodes..."
                          className="bg-gray-900 border border-gray-700 rounded px-2 py-0.5 text-[11px] text-white"
                        />
                      </div>
                      <div className="max-h-56 overflow-y-auto space-y-2 pr-1">
                        {groupedNodes.map(([grp, list]) => (
                          <div key={grp}>
                            <div className="text-[10px] font-bold uppercase text-gray-500 mb-1">{grp}</div>
                            {list.map((n) => (
                              <label key={n.kind} className="flex items-center gap-2 text-xs py-0.5 cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={editTpl.allowed_nodes.includes(n.kind)}
                                  onChange={() => toggleAllowedNode(n.kind)}
                                />
                                <span className="truncate">{n.title}</span>
                                <span className="text-[10px] font-mono text-gray-500">({n.kind})</span>
                              </label>
                            ))}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-3 space-y-2">
                      <span className="text-xs font-bold text-violet-300 flex items-center gap-1.5">
                        <Wrench size={13} /> Allowed Built-in Tools ({editTpl.allowed_tools.length})
                      </span>
                      <div className="max-h-56 overflow-y-auto space-y-1 pr-1">
                        {allTools.map((t) => (
                          <label key={t.name} className="flex items-center gap-2 text-xs py-0.5 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={editTpl.allowed_tools.includes(t.name)}
                              onChange={() => toggleAllowedTool(t.name)}
                            />
                            <span className="font-mono text-gray-200 truncate">{t.name}</span>
                            <span className="text-[10px] text-gray-500">[{t.group}]</span>
                          </label>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {editorTab === 'playbook' && (
                <div className="flex-1 flex flex-col gap-2">
                  <div className="text-xs text-gray-400 flex items-center gap-1.5">
                    <BookOpen size={13} className="text-cyan-400" />
                    Authored by Main SAM (`~/.sam/subagents/{editTpl.handle}/subagent.md`) — loaded inside the agent's cached system prefix.
                  </div>
                  <textarea
                    rows={16}
                    value={editTpl.playbook_md}
                    onChange={(e) => setEditTpl({ ...editTpl, playbook_md: e.target.value })}
                    className={`w-full flex-1 border rounded-xl p-3.5 text-xs font-mono leading-relaxed focus:outline-none focus:border-cyan-500 ${
                      isLight
                        ? 'bg-white border-slate-300 text-slate-900'
                        : 'bg-[#0B0F19] border-gray-800 text-cyan-100'
                    }`}
                  />
                </div>
              )}

              {editorTab === 'memory' && (
                <div className="space-y-4">
                  {/* Top Bar: HippoGraph Stats & Policy Settings */}
                  <div
                    className={`rounded-xl border p-3.5 space-y-3 ${
                      isLight ? 'bg-white border-slate-200' : 'bg-[#0B0F19] border-gray-800'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className={`text-xs font-bold flex items-center gap-1.5 ${isLight ? 'text-indigo-800' : 'text-indigo-300'}`}>
                        <Database size={14} /> 2-Scope HippoGraph Memory Architecture
                      </div>
                      {memStats && (
                        <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono">
                          <span className="px-2 py-0.5 rounded bg-emerald-950/60 border border-emerald-500/40 text-emerald-300">
                            Knowledge: {memStats.knowledge_episodes}
                          </span>
                          <span className="px-2 py-0.5 rounded bg-cyan-950/60 border border-cyan-500/40 text-cyan-300">
                            External Senders: {memStats.active_senders} ({memStats.sender_episodes} facts)
                          </span>
                          <span className="px-2 py-0.5 rounded bg-indigo-950/60 border border-indigo-500/40 text-indigo-300">
                            Entities: {memStats.entities} · Edges: {memStats.edges} {memStats.fts5_enabled ? '· FTS5' : ''}
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="grid grid-cols-5 gap-3 text-xs pt-2 border-t border-gray-800/40 items-center">
                      <label className="flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={editTpl.memory_profile?.hippograph_enabled ?? true}
                          onChange={(e) =>
                            setEditTpl({
                              ...editTpl,
                              memory_profile: { ...(editTpl.memory_profile || {}), hippograph_enabled: e.target.checked },
                            })
                          }
                        />
                        <span>Enable HippoGraph</span>
                      </label>
                      <button
                        type="button"
                        onClick={handleToggleMemoryLock}
                        className={`px-2.5 py-1.5 rounded-lg border text-[11px] font-bold flex items-center justify-center gap-1.5 cursor-pointer transition ${
                          editTpl.memory_profile?.memory_locked
                            ? 'bg-amber-950/60 border-amber-500/60 text-amber-300 hover:bg-amber-900/60'
                            : 'bg-emerald-950/40 border-emerald-500/40 text-emerald-300 hover:bg-emerald-900/50'
                        }`}
                        title="When locked, external callers can read existing knowledge and use session chat memory without storing user conversations into HippoGraph."
                      >
                        {editTpl.memory_profile?.memory_locked ? <Lock size={12} /> : <Unlock size={12} />}
                        <span>{editTpl.memory_profile?.memory_locked ? 'Memory Locked' : 'Memory Unlocked'}</span>
                      </button>
                      <label className="flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={editTpl.memory_profile?.per_sender_isolation ?? true}
                          onChange={(e) =>
                            setEditTpl({
                              ...editTpl,
                              memory_profile: { ...(editTpl.memory_profile || {}), per_sender_isolation: e.target.checked },
                            })
                          }
                        />
                        <span>Per-Sender Isolation</span>
                      </label>
                      <div className="flex items-center gap-1.5">
                        <span className="text-[11px] text-gray-400">Chat Window:</span>
                        <input
                          type="number"
                          min={2}
                          max={40}
                          value={editTpl.memory_profile?.short_term_window ?? 12}
                          onChange={(e) =>
                            setEditTpl({
                              ...editTpl,
                              memory_profile: {
                                ...(editTpl.memory_profile || {}),
                                short_term_window: Number(e.target.value || 12),
                              },
                            })
                          }
                          className="w-16 bg-gray-900 border border-gray-700 rounded px-2 py-0.5 text-white font-mono"
                        />
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="text-[11px] text-gray-400">Distill Every:</span>
                        <input
                          type="number"
                          min={4}
                          max={40}
                          value={editTpl.memory_profile?.consolidation_threshold ?? 10}
                          onChange={(e) =>
                            setEditTpl({
                              ...editTpl,
                              memory_profile: {
                                ...(editTpl.memory_profile || {}),
                                consolidation_threshold: Number(e.target.value || 10),
                              },
                            })
                          }
                          className="w-16 bg-gray-900 border border-gray-700 rounded px-2 py-0.5 text-white font-mono"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Dataset Upload + HippoGraph Query Test */}
                  <div className="grid grid-cols-2 gap-4">
                    <div
                      className={`rounded-xl border p-3.5 space-y-2.5 ${
                        isLight ? 'bg-white border-slate-200' : 'bg-[#0B0F19] border-gray-800'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-emerald-400 flex items-center gap-1.5">
                          <Upload size={13} /> Large Dataset Knowledge Ingestor
                          {editTpl.memory_profile?.memory_locked && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-950/70 border border-amber-500/40 text-amber-300 font-semibold">
                              Locked (Read-Only)
                            </span>
                          )}
                        </span>
                        {memDatasets.length > 0 && !editTpl.memory_profile?.memory_locked && (
                          <button
                            type="button"
                            onClick={() => handleClearMemoryScope('knowledge')}
                            className="text-[10px] px-2 py-0.5 rounded bg-rose-950/60 border border-rose-500/40 text-rose-300 cursor-pointer"
                          >
                            Clear Knowledge
                          </button>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <input
                          value={memPasteName}
                          onChange={(e) => setMemPasteName(e.target.value)}
                          placeholder="Dataset Name (e.g. Support FAQs / Product Catalog)"
                          className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
                        />
                        <label className="px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-600 text-white text-xs font-bold cursor-pointer flex items-center gap-1">
                          <Upload size={12} />
                          <span>{memIngesting ? 'Indexing...' : 'Upload File'}</span>
                          <input
                            type="file"
                            accept=".csv,.tsv,.xlsx,.xls,.pdf,.json,.jsonl,.md,.txt"
                            onChange={handleIngestDatasetFile}
                            className="hidden"
                          />
                        </label>
                      </div>
                      <textarea
                        rows={3}
                        value={memPasteText}
                        onChange={(e) => setMemPasteText(e.target.value)}
                        placeholder="Or paste product docs / support scripts / policy text here to index into HippoGraph..."
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
                      />
                      <button
                        type="button"
                        disabled={memIngesting || !memPasteText.trim()}
                        onClick={handleIngestDatasetText}
                        className="px-3 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
                      >
                        Index Pasted Dataset
                      </button>

                      {memDatasets.length > 0 && (
                        <div className="space-y-1 max-h-28 overflow-y-auto pt-1 border-t border-gray-800/60">
                          {memDatasets.map((d) => (
                            <div key={d.dataset_id} className="text-[11px] font-mono flex items-center justify-between text-gray-300">
                              <span className="truncate">{d.name} ({d.filename})</span>
                              <span className="text-emerald-400">{d.chunks_indexed} chunks</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    <div
                      className={`rounded-xl border p-3.5 space-y-2.5 ${
                        isLight ? 'bg-white border-slate-200' : 'bg-[#0B0F19] border-gray-800'
                      }`}
                    >
                      <div className="text-xs font-bold text-cyan-400 flex items-center gap-1.5">
                        <Search size={13} /> Test 2-Stage HippoGraph Recall (FTS5 + Ego-PPR)
                      </div>
                      <div className="flex items-center gap-2">
                        <input
                          value={memQueryInput}
                          onChange={(e) => setMemQueryInput(e.target.value)}
                          placeholder="Ask a question across dataset + user memory..."
                          className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
                        />
                        <select
                          value={memQueryScope}
                          onChange={(e) => setMemQueryScope(e.target.value)}
                          className="bg-gray-900 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-white max-w-[140px]"
                        >
                          <option value="">All Scopes</option>
                          <option value="knowledge">Knowledge Only</option>
                          {memScopes
                            .filter((s) => String(s.scope).startsWith('sender:'))
                            .map((s) => (
                              <option key={s.scope} value={s.scope}>
                                {s.scope}
                              </option>
                            ))}
                        </select>
                        <button
                          type="button"
                          onClick={handleQueryHippoGraph}
                          className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-bold cursor-pointer"
                        >
                          Recall
                        </button>
                      </div>
                      <div className="space-y-1.5 max-h-44 overflow-y-auto text-xs">
                        {memQueryHits.length === 0 ? (
                          <p className="text-gray-500 text-[11px]">Run a recall query to inspect retrieved graph nodes &amp; entities.</p>
                        ) : (
                          memQueryHits.map((m, idx) => (
                            <div key={m.id || idx} className="p-2 rounded bg-gray-900 border border-gray-800 text-gray-200 space-y-0.5">
                              <div className="flex items-center justify-between text-[10px] font-mono text-cyan-300">
                                <span>{m.scope}</span>
                                <span>score={m.score}</span>
                              </div>
                              <div>{m.content}</div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Active External Senders + Private Skills + Recent Episodes */}
                  <div className="grid grid-cols-3 gap-4">
                    <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-3.5 space-y-2">
                      <div className="text-xs font-bold text-cyan-300 flex items-center gap-1.5">
                        <Users size={13} /> External Caller Scopes ({memScopes.filter((s) => String(s.scope).startsWith('sender:')).length})
                      </div>
                      <div className="space-y-1.5 max-h-56 overflow-y-auto text-xs">
                        {memScopes.filter((s) => String(s.scope).startsWith('sender:')).length === 0 ? (
                          <p className="text-gray-500">No external caller threads recorded yet.</p>
                        ) : (
                          memScopes
                            .filter((s) => String(s.scope).startsWith('sender:'))
                            .map((s) => (
                              <div key={s.scope} className="p-2 rounded bg-gray-900 border border-gray-800 flex items-center justify-between gap-2">
                                <div className="min-w-0">
                                  <div className="font-mono text-[11px] text-white truncate">{s.scope.replace('sender:', '')}</div>
                                  <div className="text-[10px] text-gray-400">
                                    {s.messages} msgs · {s.episodes} facts · {s.unread} unread
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  onClick={() => handleClearMemoryScope(s.scope)}
                                  className="p-1 rounded bg-rose-950/60 hover:bg-rose-900 text-rose-300 cursor-pointer"
                                  title="Purge this caller's memory"
                                >
                                  <Trash2 size={11} />
                                </button>
                              </div>
                            ))
                        )}
                      </div>
                    </div>

                    <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-3.5 space-y-2">
                      <div className="text-xs font-bold text-emerald-300 flex items-center gap-1.5">
                        <Brain size={13} /> Private Learned Skills ({skillsList.length})
                      </div>
                      <div className="space-y-1.5 max-h-56 overflow-y-auto text-xs">
                        {skillsList.length === 0 ? (
                          <p className="text-gray-500">No private skills recorded yet.</p>
                        ) : (
                          skillsList.map((s, idx) => (
                            <div key={s.id || idx} className="p-2 rounded bg-gray-900 border border-gray-800 text-gray-200">
                              {s.content}
                            </div>
                          ))
                        )}
                      </div>
                    </div>

                    <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-3.5 space-y-2">
                      <div className="text-xs font-bold text-indigo-300">Recent HippoGraph Episodes ({episodesList.length})</div>
                      <div className="space-y-1.5 max-h-56 overflow-y-auto text-xs">
                        {episodesList.length === 0 ? (
                          <p className="text-gray-500">No episodic memories recorded yet.</p>
                        ) : (
                          episodesList.map((e, idx) => (
                            <div key={e.id || idx} className="p-2 rounded bg-gray-900 border border-gray-800 text-gray-200 space-y-0.5">
                              {e.scope && <div className="text-[10px] font-mono text-indigo-400">{e.scope}</div>}
                              <div>{e.content}</div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {editorTab === 'test' && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <input
                      value={runTaskPrompt}
                      onChange={(e) => setRunTaskPrompt(e.target.value)}
                      placeholder={`Give @${editTpl.handle} a direct task to verify behavior...`}
                      className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                    />
                    <button
                      type="button"
                      disabled={runningDirect}
                      onClick={handleRunDirectTest}
                      className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                    >
                      <Play size={13} /> {runningDirect ? 'Running...' : 'Run Subagent'}
                    </button>
                  </div>
                  {directResult && (
                    <div
                      className={`rounded-xl border p-4 space-y-2.5 text-xs ${
                        isLight
                          ? 'border-slate-200 bg-white shadow-xs'
                          : 'border-slate-800 bg-[#0B0F19]'
                      }`}
                    >
                      <div
                        className={`font-bold flex items-center justify-between gap-2 ${
                          isLight ? 'text-cyan-800' : 'text-cyan-300'
                        }`}
                      >
                        <span>
                          Status: {directResult.status} ({directResult.provider}/{directResult.model})
                        </span>
                        {typeof directResult.duration_sec === 'number' && directResult.duration_sec > 0 && (
                          <span
                            className={`font-mono text-[10px] ${
                              isLight ? 'text-slate-500' : 'text-slate-400'
                            }`}
                          >
                            {formatWorkingDuration(directResult.duration_sec)}
                          </span>
                        )}
                      </div>
                      {((directResult.thoughts || []).length > 0 || (directResult.steps || []).length > 0) && (
                        <ThinkingBlock
                          variant={isLight ? 'light' : 'dark'}
                          modelThoughts={directResult.thoughts || []}
                          steps={directResult.steps || []}
                          statusHistory={directResult.status_logs || []}
                          totalDuration={directResult.duration_sec}
                        />
                      )}
                      <MarkdownRenderer variant={isLight ? 'light' : 'dark'} content={directResult.summary || ''} />
                      {(directResult.artifacts || []).map((a: ArtifactRecord) => (
                        <ArtifactPreviewCard
                          key={a.artifact_id || a.path}
                          artifact={a}
                          isLight={isLight}
                        />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default SubagentTeamPanel
