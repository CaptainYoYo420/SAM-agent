import React, { useEffect, useMemo, useState } from 'react'
import {
  Plus,
  Save,
  Trash2,
  RotateCcw,
  FileCode2,
  Wrench,
  Boxes,
  CheckCircle2,
  AlertTriangle,
  Play,
  Loader2,
  FlaskConical,
  X,
  Download,
  Upload,
  ChevronDown,
  ChevronRight,
  Lock,
} from 'lucide-react'
import {
  AUTOMATIONS_API,
  AutomationToolDef,
  NodeManifest,
  WorkflowNodeDef,
} from './types'
import { NodeInspectorPanel } from './NodeInspectorPanel'

interface AutomationLabsPanelProps {
  onRegistryUpdated: () => void
}

const NODE_TEMPLATE = (kind: string) => `import asyncio

NODE_MANIFEST = {
    "kind": "${kind}",
    "title": "${kind.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())}",
    "category": "Custom",
    "color": "#14b8a6",
    "icon": "Sparkles",
    "description": "Custom pluggable automation node addon.",
    "script_types": ["manual", "auto"],
    "order": 80,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "input_text",
            "label": "Input Value",
            "type": "string",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "Text or [variable]",
        },
        {
            "key": "output_var",
            "label": "Output Variable",
            "type": "var_output",
            "placeholder": "[custom_output]",
        },
    ],
}


async def execute(ctx):
    val = str(ctx.get("input_text", "")).strip()
    out_var = str(ctx.get_raw("output_var", "")).strip()
    result_str = f"Processed: {val}"
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, result_str)
        if k:
            outputs[k] = ctx.variables.get(k, "")
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": result_str,
        "outputs": outputs,
    }
`

const TOOL_TEMPLATE = (name: string) => `TOOL_MANIFEST = {
    "name": "${name}",
    "description": "Custom Automation Lab tool usable by AI_Mind agents.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Input text query."},
        },
        "required": ["query"],
    },
}


async def run(args, ctx):
    q = str((args or {}).get("query") or "")
    return {
        "status": "success",
        "remarks": f"Tool ${name} processed: {q}",
    }
`

function buildDefaultConfig(manifest?: NodeManifest): Record<string, any> {
  const cfg: Record<string, any> = {}
  for (const f of manifest?.fields || []) {
    if (f.default !== undefined) {
      cfg[f.key] = JSON.parse(JSON.stringify(f.default))
    }
  }
  return cfg
}

function buildDefaultToolArgs(tool?: AutomationToolDef): Record<string, any> {
  const props = tool?.parameters?.properties || {}
  const args: Record<string, any> = {}
  for (const [key, schema] of Object.entries<any>(props)) {
    if (schema?.default !== undefined) args[key] = schema.default
    else if (schema?.enum?.length) args[key] = schema.enum[0]
    else if (schema?.type === 'object') args[key] = {}
    else if (schema?.type === 'array') args[key] = []
    else args[key] = ''
  }
  return args
}

export const AutomationLabsPanel: React.FC<AutomationLabsPanelProps> = ({
  onRegistryUpdated,
}) => {
  const [kindTab, setKindTab] = useState<'nodes' | 'tools'>('nodes')
  const [nodes, setNodes] = useState<NodeManifest[]>([])
  const [tools, setTools] = useState<AutomationToolDef[]>([])
  const [builtinTools, setBuiltinTools] = useState<AutomationToolDef[]>([])
  const [searchFilter, setSearchFilter] = useState('')
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})
  const [selectedBuiltinTool, setSelectedBuiltinTool] = useState<AutomationToolDef | null>(null)
  const [selectedId, setSelectedId] = useState<string>('')
  const [code, setCode] = useState('')
  const [filePath, setFilePath] = useState('')
  const [newName, setNewName] = useState('')
  const [isBuiltin, setIsBuiltin] = useState(false)
  const [statusMsg, setStatusMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [saving, setSaving] = useState(false)

  // Live Test Runner state
  const [isTestOpen, setIsTestOpen] = useState(false)
  const [useEditorCode, setUseEditorCode] = useState(true)
  const [testConfig, setTestConfig] = useState<Record<string, any>>({})
  const [testModes, setTestModes] = useState<Record<string, 'dynamic' | 'static'>>({})
  const [testVarsJson, setTestVarsJson] = useState('{}')
  const [testToolArgs, setTestToolArgs] = useState<Record<string, any>>({})
  const [testToolJsonMode, setTestToolJsonMode] = useState(false)
  const [testToolArgsRaw, setTestToolArgsRaw] = useState('{}')
  const [testRunning, setTestRunning] = useState(false)
  const [testResult, setTestResult] = useState<any | null>(null)
  const [liveManifestOverride, setLiveManifestOverride] = useState<NodeManifest | null>(null)

  const currentSavedNodeManifest = useMemo(
    () => nodes.find((n) => n.kind === selectedId),
    [nodes, selectedId]
  )
  const activeNodeManifest = useMemo(
    () => liveManifestOverride || currentSavedNodeManifest,
    [liveManifestOverride, currentSavedNodeManifest]
  )
  const currentToolManifest = useMemo(
    () => tools.find((t) => t.name === selectedId),
    [tools, selectedId]
  )

  const groupedNodes = useMemo(() => {
    const q = searchFilter.trim().toLowerCase()
    const map: Record<string, NodeManifest[]> = {}
    for (const n of nodes) {
      const grp = n.group || n.category || 'Custom'
      const hay = `${n.kind} ${n.title} ${grp} ${n.description || ''}`.toLowerCase()
      if (q && !hay.includes(q)) continue
      if (!map[grp]) map[grp] = []
      map[grp].push(n)
    }
    return Object.entries(map).sort(([a], [b]) => a.localeCompare(b))
  }, [nodes, searchFilter])

  const groupedBuiltinTools = useMemo(() => {
    const q = searchFilter.trim().toLowerCase()
    const map: Record<string, AutomationToolDef[]> = {}
    for (const t of builtinTools) {
      const grp = t.group || 'core'
      const hay = `${t.name} ${grp} ${t.description || ''}`.toLowerCase()
      if (q && !hay.includes(q)) continue
      if (!map[grp]) map[grp] = []
      map[grp].push(t)
    }
    return Object.entries(map).sort(([a], [b]) => a.localeCompare(b))
  }, [builtinTools, searchFilter])

  const filteredAddonTools = useMemo(() => {
    const q = searchFilter.trim().toLowerCase()
    return tools.filter((t) =>
      !q || `${t.name} ${t.group || ''} ${t.description || ''}`.toLowerCase().includes(q)
    )
  }, [tools, searchFilter])

  const parsedTestVars = useMemo(() => {
    try {
      const obj = JSON.parse(testVarsJson || '{}')
      if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
        return Object.entries(obj).map(([name, val]) => ({
          name,
          defaultValue: String(val ?? ''),
        }))
      }
    } catch {}
    return []
  }, [testVarsJson])

  const loadLists = async () => {
    try {
      const [nRes, tRes] = await Promise.all([
        fetch(`${AUTOMATIONS_API}/addons/nodes`).then((r) => r.json()),
        fetch(`${AUTOMATIONS_API}/addons/tools`).then((r) => r.json()),
      ])
      setNodes(nRes.nodes || [])
      setTools(tRes.addon_tools || [])
      setBuiltinTools(tRes.builtin_tools || [])
    } catch {}
  }

  useEffect(() => {
    loadLists()
    const onFocus = () => loadLists()
    const onVis = () => {
      if (document.visibilityState === 'visible') {
        loadLists()
      }
    }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVis)
    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [])

  const resetTestStateForNode = (manifest?: NodeManifest) => {
    setTestConfig(buildDefaultConfig(manifest))
    setTestModes({})
    setTestResult(null)
    setLiveManifestOverride(null)
  }

  const resetTestStateForTool = (tool?: AutomationToolDef) => {
    const defArgs = buildDefaultToolArgs(tool)
    setTestToolArgs(defArgs)
    setTestToolArgsRaw(JSON.stringify(defArgs, null, 2))
    setTestResult(null)
  }

  const openNodeSource = async (kind: string) => {
    setKindTab('nodes')
    setSelectedId(kind)
    setStatusMsg(null)
    const res = await fetch(`${AUTOMATIONS_API}/addons/nodes/${kind}/source`)
    if (res.ok) {
      const data = await res.json()
      setCode(data.code || '')
      setFilePath(data.file_path || '')
      setIsBuiltin(Boolean(data.manifest?.has_builtin_default))
      resetTestStateForNode(data.manifest || nodes.find((n) => n.kind === kind))
    }
  }

  const openToolSource = async (name: string) => {
    setKindTab('tools')
    setSelectedId(name)
    setStatusMsg(null)
    const res = await fetch(`${AUTOMATIONS_API}/addons/tools/${name}/source`)
    if (res.ok) {
      const data = await res.json()
      setCode(data.code || '')
      setFilePath(data.file_path || '')
      setIsBuiltin(Boolean(data.manifest?.has_builtin_default))
      resetTestStateForTool(data.manifest || tools.find((t) => t.name === name))
    }
  }

  const handleCreateNew = () => {
    const clean = newName.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_')
    if (!clean) return
    setSelectedBuiltinTool(null)
    setSelectedId(clean)
    setStatusMsg(null)
    setIsBuiltin(false)
    setFilePath(`~/.sam/automations/${kindTab}/${clean}.py`)
    setCode(kindTab === 'nodes' ? NODE_TEMPLATE(clean) : TOOL_TEMPLATE(clean))
    setNewName('')
    setTestResult(null)
    setLiveManifestOverride(null)
    if (kindTab === 'nodes') {
      setTestConfig({ input_text: 'Hello SAM', output_var: '[custom_output]' })
      setTestModes({})
    } else {
      setTestToolArgs({ query: 'sample query' })
      setTestToolArgsRaw('{\n  "query": "sample query"\n}')
    }
  }

  const handleSave = async () => {
    if (!selectedId) return
    setSaving(true)
    setStatusMsg(null)
    try {
      const url =
        kindTab === 'nodes'
          ? `${AUTOMATIONS_API}/addons/nodes/${selectedId}/source`
          : `${AUTOMATIONS_API}/addons/tools/${selectedId}/source`
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code }),
      })
      const data = await res.json()
      if (!res.ok) {
        setStatusMsg({ ok: false, text: data.detail || 'Validation error' })
      } else {
        setStatusMsg({ ok: true, text: `Saved & hot-reloaded '${selectedId}' cleanly.` })
        setLiveManifestOverride(null)
        await loadLists()
        onRegistryUpdated()
      }
    } catch (e: any) {
      setStatusMsg({ ok: false, text: e?.message || 'Save failed' })
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (!selectedId) return
    const url =
      kindTab === 'nodes'
        ? `${AUTOMATIONS_API}/addons/nodes/${selectedId}`
        : `${AUTOMATIONS_API}/addons/tools/${selectedId}`
    await fetch(url, { method: 'DELETE' })
    setSelectedId('')
    setCode('')
    setTestResult(null)
    setStatusMsg({ ok: true, text: `Deleted addon '${selectedId}'.` })
    await loadLists()
    onRegistryUpdated()
  }

  const handleExportAddon = async () => {
    if (!selectedId) return
    setStatusMsg(null)
    try {
      const endpoint =
        kindTab === 'nodes'
          ? `${AUTOMATIONS_API}/addons/nodes/${selectedId}/export`
          : `${AUTOMATIONS_API}/addons/tools/${selectedId}/export`
      const res = await fetch(endpoint)
      const data = await res.json()
      if (!res.ok) {
        setStatusMsg({ ok: false, text: data.detail || 'Export failed.' })
        return
      }
      const ext = kindTab === 'nodes' ? 'samnode.json' : 'samtool.json'
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `${selectedId}.${ext}`
      a.click()
      setStatusMsg({ ok: true, text: `Exported '${selectedId}.${ext}' cleanly.` })
    } catch (e: any) {
      setStatusMsg({ ok: false, text: e?.message || 'Export error' })
    }
  }

  const handleImportAddonFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f) return
    setStatusMsg(null)
    try {
      const raw = await f.text()
      let payload: Record<string, any>
      if (f.name.endsWith('.py')) {
        payload = { file_name: f.name, code: raw, overwrite: true }
      } else {
        payload = { payload: JSON.parse(raw), overwrite: true }
      }
      const endpoint =
        kindTab === 'nodes'
          ? `${AUTOMATIONS_API}/addons/nodes/import`
          : `${AUTOMATIONS_API}/addons/tools/import`
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const data = await res.json()
      if (!res.ok) {
        setStatusMsg({ ok: false, text: data.detail || 'Import failed.' })
        return
      }
      await loadLists()
      onRegistryUpdated()
      const importedId = data.kind || data.name || ''
      if (importedId) {
        if (kindTab === 'nodes') openNodeSource(importedId)
        else openToolSource(importedId)
      }
      setStatusMsg({ ok: true, text: `Imported & loaded '${importedId}' cleanly.` })
    } catch (err: any) {
      setStatusMsg({ ok: false, text: err?.message || 'Invalid import file.' })
    }
  }

  const handleResetBuiltin = async () => {
    if (!selectedId || kindTab !== 'nodes') return
    const res = await fetch(`${AUTOMATIONS_API}/addons/nodes/${selectedId}/reset`, {
      method: 'POST',
    })
    if (res.ok) {
      await openNodeSource(selectedId)
      setStatusMsg({ ok: true, text: `Restored built-in default code for '${selectedId}'.` })
      await loadLists()
      onRegistryUpdated()
    }
  }

  const handleRunLiveTest = async () => {
    if (!selectedId) return
    let parsedVars: Record<string, any> = {}
    try {
      const parsed = JSON.parse(testVarsJson || '{}')
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        setTestResult({ status: 'failed', remarks: 'Variables JSON must be an object map.' })
        return
      }
      parsedVars = parsed
    } catch (err: any) {
      setTestResult({ status: 'failed', remarks: `Invalid Variables JSON: ${err?.message}` })
      return
    }

    setTestRunning(true)
    setTestResult(null)
    try {
      if (kindTab === 'nodes') {
        const res = await fetch(`${AUTOMATIONS_API}/addons/nodes/${selectedId}/test`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            config: testConfig,
            variables: parsedVars,
            input_modes: testModes,
            code: useEditorCode ? code : undefined,
          }),
        })
        const data = await res.json()
        setTestResult(data)
        if (data?.manifest && data.manifest.kind) {
          setLiveManifestOverride(data.manifest)
        }
      } else {
        let argsPayload: Record<string, any> = testToolArgs
        if (testToolJsonMode) {
          try {
            argsPayload = JSON.parse(testToolArgsRaw || '{}')
          } catch (err: any) {
            setTestResult({ status: 'failed', remarks: `Invalid Tool Args JSON: ${err?.message}` })
            setTestRunning(false)
            return
          }
        }
        const res = await fetch(`${AUTOMATIONS_API}/addons/tools/${selectedId}/test`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            args: argsPayload,
            variables: parsedVars,
            code: useEditorCode ? code : undefined,
          }),
        })
        const data = await res.json()
        setTestResult(data)
      }
    } catch (err: any) {
      setTestResult({
        status: 'failed',
        remarks: err?.message || 'Live test request failed.',
      })
    } finally {
      setTestRunning(false)
    }
  }

  const testNodeDef: WorkflowNodeDef | null = selectedId
    ? {
        id: 'live_test_node',
        kind: activeNodeManifest?.kind || selectedId,
        label: activeNodeManifest?.title || selectedId,
        position: { x: 0, y: 0 },
        config: testConfig,
        inputModes: testModes,
      }
    : null

  const toolProperties: Record<string, any> = currentToolManifest?.parameters?.properties || {}

  return (
    <div className="flex-1 flex min-h-0 overflow-hidden bg-[#080C14]">
      {/* Left Sidebar: Node & Tool Addon Library */}
      <div className="w-72 border-r border-gray-800 bg-[#0B0F19] flex flex-col p-3 gap-3 flex-shrink-0">
        <div className="grid grid-cols-2 gap-1.5 bg-gray-900 p-1 rounded-xl border border-gray-800">
          <button
            type="button"
            onClick={() => {
              setKindTab('nodes')
              setSelectedBuiltinTool(null)
              setSelectedId('')
              setCode('')
              setTestResult(null)
            }}
            className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer ${
              kindTab === 'nodes' ? 'bg-violet-600 text-white' : 'text-gray-400 hover:text-white'
            }`}
          >
            <Boxes size={13} /> Nodes ({nodes.length})
          </button>
          <button
            type="button"
            onClick={() => {
              setKindTab('tools')
              setSelectedBuiltinTool(null)
              setSelectedId('')
              setCode('')
              setTestResult(null)
            }}
            className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer ${
              kindTab === 'tools' ? 'bg-pink-600 text-white' : 'text-gray-400 hover:text-white'
            }`}
          >
            <Wrench size={13} /> Tools ({tools.length + builtinTools.length})
          </button>
        </div>

        {/* Filter by name or group */}
        <input
          type="text"
          value={searchFilter}
          onChange={(e) => setSearchFilter(e.target.value)}
          placeholder="Filter by group or name..."
          className="w-full bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 text-[11px] text-white focus:outline-none focus:border-cyan-500"
        />

        {/* Create New Addon & Import */}
        <div className="flex items-center gap-1.5">
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder={`New ${kindTab === 'nodes' ? 'node_kind' : 'tool_name'}...`}
            className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-violet-500"
          />
          <button
            type="button"
            onClick={handleCreateNew}
            className="p-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white cursor-pointer"
            title="Scaffold new editable addon file"
          >
            <Plus size={14} />
          </button>
          <label
            title={`Import ${kindTab === 'nodes' ? 'Node (.samnode.json or .py)' : 'Tool (.samtool.json or .py)'}`}
            className="p-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-cyan-300 cursor-pointer flex items-center justify-center"
          >
            <Upload size={14} />
            <input
              type="file"
              accept=".json,.py"
              onChange={handleImportAddonFile}
              className="hidden"
            />
          </label>
        </div>

        {/* Existing Grouped Files List */}
        <div className="flex-1 overflow-y-auto space-y-2 pr-1">
          {kindTab === 'nodes' &&
            groupedNodes.map(([grp, list]) => {
              const isCol = Boolean(collapsedGroups[`node:${grp}`])
              return (
                <div key={grp} className="space-y-1">
                  <button
                    type="button"
                    onClick={() =>
                      setCollapsedGroups((p) => ({ ...p, [`node:${grp}`]: !p[`node:${grp}`] }))
                    }
                    className="w-full flex items-center justify-between px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-gray-400 hover:text-white cursor-pointer"
                  >
                    <span className="flex items-center gap-1 truncate">
                      {isCol ? <ChevronRight size={11} /> : <ChevronDown size={11} />}
                      {grp}
                    </span>
                    <span className="text-gray-500">{list.length}</span>
                  </button>
                  {!isCol &&
                    list.map((n) => (
                      <button
                        key={n.kind}
                        type="button"
                        onClick={() => {
                          setSelectedBuiltinTool(null)
                          openNodeSource(n.kind)
                        }}
                        className={`w-full text-left px-3 py-2 rounded-xl border transition cursor-pointer ${
                          selectedId === n.kind
                            ? 'bg-violet-950/50 border-violet-500/60 text-white'
                            : 'bg-gray-900/70 border-gray-800 text-gray-300 hover:border-gray-700'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold truncate">{n.title}</span>
                        </div>
                        <div className="text-[10px] font-mono text-violet-300/80">{n.file_name}</div>
                      </button>
                    ))}
                </div>
              )
            })}

          {kindTab === 'tools' && (
            <>
              {filteredAddonTools.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-pink-300">
                    Custom Tool Addons ({filteredAddonTools.length})
                  </div>
                  {filteredAddonTools.map((t) => (
                    <button
                      key={t.name}
                      type="button"
                      onClick={() => {
                        setSelectedBuiltinTool(null)
                        openToolSource(t.name)
                      }}
                      className={`w-full text-left px-3 py-2 rounded-xl border transition cursor-pointer ${
                        selectedId === t.name
                          ? 'bg-pink-950/50 border-pink-500/60 text-white'
                          : 'bg-gray-900/70 border-gray-800 text-gray-300 hover:border-gray-700'
                      }`}
                    >
                      <div className="text-xs font-bold font-mono truncate">{t.name}</div>
                      <div className="text-[10px] text-gray-400 truncate">{t.description}</div>
                    </button>
                  ))}
                </div>
              )}

              {groupedBuiltinTools.map(([grp, list]) => {
                const key = `builtin:${grp}`
                const isCol = Boolean(collapsedGroups[key])
                return (
                  <div key={grp} className="space-y-1 pt-1">
                    <button
                      type="button"
                      onClick={() => setCollapsedGroups((p) => ({ ...p, [key]: !p[key] }))}
                      className="w-full flex items-center justify-between px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-cyan-300/90 hover:text-white cursor-pointer"
                    >
                      <span className="flex items-center gap-1 truncate">
                        {isCol ? <ChevronRight size={11} /> : <ChevronDown size={11} />}
                        Built-in · {grp}
                      </span>
                      <span className="text-gray-500">{list.length}</span>
                    </button>
                    {!isCol &&
                      list.map((t) => (
                        <button
                          key={t.name}
                          type="button"
                          onClick={() => {
                            setSelectedId('')
                            setSelectedBuiltinTool(t)
                          }}
                          className={`w-full text-left px-3 py-2 rounded-xl border transition cursor-pointer ${
                            selectedBuiltinTool?.name === t.name
                              ? 'bg-cyan-950/50 border-cyan-500/60 text-white'
                              : 'bg-gray-900/60 border-gray-800 text-gray-300 hover:border-gray-700'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1.5">
                            <span className="text-xs font-bold font-mono truncate">{t.name}</span>
                            <Lock size={10} className="text-gray-500 flex-shrink-0" />
                          </div>
                          <div className="text-[10px] text-gray-400 truncate">{t.description}</div>
                        </button>
                      ))}
                  </div>
                )
              })}
            </>
          )}
        </div>
      </div>

      {/* Center Code Studio */}
      <div className="flex-1 flex flex-col p-5 gap-3 overflow-hidden min-w-0">
        {selectedBuiltinTool ? (
          <div className="flex-1 flex flex-col gap-3 overflow-y-auto">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-white font-mono flex items-center gap-2">
                  {selectedBuiltinTool.name}
                  <span className="px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-300 text-[10px]">
                    Built-in System Tool · {selectedBuiltinTool.group}
                  </span>
                </h3>
                <p className="text-xs text-gray-400 mt-1">{selectedBuiltinTool.description}</p>
              </div>
              <span className="text-[11px] text-gray-500 flex items-center gap-1">
                <Lock size={12} /> Read-only core schema
              </span>
            </div>
            <div className="rounded-xl border border-gray-800 bg-[#0B0F19] p-4">
              <div className="text-[11px] font-bold text-gray-400 mb-2">JSON Parameter Schema</div>
              <pre className="text-xs font-mono text-cyan-200 whitespace-pre-wrap">
                {JSON.stringify(selectedBuiltinTool.parameters || {}, null, 2)}
              </pre>
            </div>
          </div>
        ) : !selectedId ? (
          <div className="flex-1 flex flex-col items-center justify-center text-gray-500 text-xs gap-2">
            <FileCode2 size={26} className="text-violet-400/50" />
            <p className="font-semibold text-gray-300">Automation Labs — Pluggable Nodes &amp; Tools</p>
            <p className="max-w-md text-center">
              Every node and custom automation tool is stored as an editable Python addon under{' '}
              <code className="text-cyan-300">~/.sam/automations/</code>. Select an addon on the left or create a new one to inspect, edit, test live, reload, or delete it.
            </p>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <h3 className="text-sm font-bold text-white font-mono truncate">
                  {selectedId}.py ({kindTab === 'nodes' ? 'Node Addon' : 'Tool Addon'})
                </h3>
                <div className="text-[11px] font-mono text-gray-500 truncate">{filePath}</div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setIsTestOpen((v) => !v)}
                  className={`px-3.5 py-1.5 rounded-lg border text-xs font-bold flex items-center gap-1.5 cursor-pointer transition ${
                    isTestOpen
                      ? 'bg-emerald-600 border-emerald-400 text-white shadow'
                      : 'bg-emerald-950/60 hover:bg-emerald-900/70 border-emerald-500/40 text-emerald-300'
                  }`}
                >
                  <FlaskConical size={13} /> {isTestOpen ? 'Hide Live Tester' : 'Test Live'}
                </button>
                {kindTab === 'nodes' && isBuiltin && (
                  <button
                    type="button"
                    onClick={handleResetBuiltin}
                    className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-semibold text-gray-300 flex items-center gap-1 cursor-pointer"
                  >
                    <RotateCcw size={12} /> Reset Built-in
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleExportAddon}
                  className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-semibold text-cyan-300 flex items-center gap-1.5 cursor-pointer"
                  title="Export addon as portable JSON package"
                >
                  <Download size={12} /> Export
                </button>
                <button
                  type="button"
                  onClick={handleDelete}
                  className="px-3 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 border border-rose-500/40 text-xs font-semibold text-rose-300 flex items-center gap-1 cursor-pointer"
                >
                  <Trash2 size={12} /> Delete
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleSave}
                  className="px-4 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <Save size={13} /> {saving ? 'Reloading...' : 'Save & Hot-Reload'}
                </button>
              </div>
            </div>

            {statusMsg && (
              <div
                className={`px-3 py-2 rounded-lg border text-xs flex items-center gap-2 ${
                  statusMsg.ok
                    ? 'bg-emerald-950/40 border-emerald-500/40 text-emerald-300'
                    : 'bg-rose-950/40 border-rose-500/40 text-rose-300'
                }`}
              >
                {statusMsg.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
                <span>{statusMsg.text}</span>
              </div>
            )}

            <textarea
              value={code}
              onChange={(e) => setCode(e.target.value)}
              spellCheck={false}
              className="flex-1 w-full bg-[#0B0F19] border border-gray-800 rounded-xl p-4 text-xs font-mono text-cyan-100 leading-relaxed focus:outline-none focus:border-violet-500 resize-none"
            />
          </>
        )}
      </div>

      {/* Right Slide-in Live Test Sandbox */}
      {selectedId && isTestOpen && (
        <div className="w-[430px] border-l border-gray-800 bg-[#0F172A] flex flex-col min-h-0 flex-shrink-0">
          <div className="px-4 py-3 border-b border-gray-800 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <FlaskConical size={15} className="text-emerald-400 flex-shrink-0" />
              <div className="min-w-0">
                <div className="text-xs font-bold text-white truncate">
                  Live Test: {selectedId}
                </div>
                <div className="text-[10px] text-gray-400">
                  Executes against live Chrome/SamTools, HTTP, AI &amp; Memorybase
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setIsTestOpen(false)}
              className="p-1 text-gray-400 hover:text-white cursor-pointer"
            >
              <X size={14} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {/* Option: run unsaved editor code */}
            <label className="flex items-center gap-2 text-[11px] text-gray-300 bg-gray-900/70 border border-gray-800 rounded-lg px-2.5 py-2 cursor-pointer">
              <input
                type="checkbox"
                checked={useEditorCode}
                onChange={(e) => setUseEditorCode(e.target.checked)}
                className="accent-emerald-500"
              />
              <span>Test current editor code (even before saving)</span>
            </label>

            {/* Inputs Section */}
            {kindTab === 'nodes' && testNodeDef && (
              <div className="space-y-2">
                <div className="text-[10px] font-bold uppercase tracking-wider text-gray-400">
                  Node Configuration Inputs
                </div>
                {activeNodeManifest ? (
                  <NodeInspectorPanel
                    embedded
                    workflowType="manual"
                    node={testNodeDef}
                    manifest={activeNodeManifest}
                    variables={parsedTestVars}
                    onUpdateNode={(patch) => {
                      if (patch.config) setTestConfig(patch.config)
                      if (patch.inputModes) setTestModes(patch.inputModes)
                    }}
                    onDeleteNode={() => {}}
                  />
                ) : (
                  <p className="text-[11px] text-gray-500">
                    Run test once or Save to load newly added NODE_MANIFEST fields.
                  </p>
                )}
              </div>
            )}

            {kindTab === 'tools' && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-gray-400">
                    Tool Arguments
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      if (!testToolJsonMode) {
                        setTestToolArgsRaw(JSON.stringify(testToolArgs, null, 2))
                      } else {
                        try {
                          setTestToolArgs(JSON.parse(testToolArgsRaw || '{}'))
                        } catch {}
                      }
                      setTestToolJsonMode((v) => !v)
                    }}
                    className="text-[10px] text-cyan-400 hover:underline cursor-pointer"
                  >
                    {testToolJsonMode ? 'Form Inputs' : 'Raw JSON'}
                  </button>
                </div>

                {testToolJsonMode || Object.keys(toolProperties).length === 0 ? (
                  <textarea
                    rows={5}
                    value={testToolArgsRaw}
                    onChange={(e) => setTestToolArgsRaw(e.target.value)}
                    spellCheck={false}
                    placeholder='{"query": "..."}'
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-cyan-100 font-mono focus:outline-none focus:border-emerald-500"
                  />
                ) : (
                  <div className="space-y-2.5">
                    {Object.entries<any>(toolProperties).map(([pKey, schema]) => {
                      const val = testToolArgs[pKey]
                      const isObj = schema?.type === 'object' || schema?.type === 'array'
                      return (
                        <div key={pKey} className="space-y-1">
                          <label className="text-[11px] font-bold text-gray-300 font-mono">
                            {pKey}
                            {schema?.description ? (
                              <span className="font-sans font-normal text-gray-500 ml-1">
                                — {schema.description}
                              </span>
                            ) : null}
                          </label>
                          {Array.isArray(schema?.enum) ? (
                            <select
                              value={String(val ?? schema.enum[0] ?? '')}
                              onChange={(e) =>
                                setTestToolArgs((p) => ({ ...p, [pKey]: e.target.value }))
                              }
                              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
                            >
                              {schema.enum.map((opt: string) => (
                                <option key={opt} value={opt}>
                                  {opt}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <input
                              type="text"
                              value={
                                isObj
                                  ? typeof val === 'string'
                                    ? val
                                    : JSON.stringify(val ?? (schema?.type === 'array' ? [] : {}))
                                  : String(val ?? '')
                              }
                              onChange={(e) => {
                                const raw = e.target.value
                                if (isObj) {
                                  try {
                                    setTestToolArgs((p) => ({ ...p, [pKey]: JSON.parse(raw) }))
                                  } catch {
                                    setTestToolArgs((p) => ({ ...p, [pKey]: raw }))
                                  }
                                } else {
                                  setTestToolArgs((p) => ({ ...p, [pKey]: raw }))
                                }
                              }}
                              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                            />
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {/* Mock Workflow Variables JSON */}
            <div className="space-y-1">
              <div className="text-[10px] font-bold uppercase tracking-wider text-gray-400">
                Mock Variables JSON (for [var] interpolation)
              </div>
              <textarea
                rows={3}
                value={testVarsJson}
                onChange={(e) => setTestVarsJson(e.target.value)}
                spellCheck={false}
                placeholder='{"lead_id": "123", "url": "https://example.com"}'
                className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-cyan-200 font-mono focus:outline-none focus:border-emerald-500"
              />
            </div>

            {/* Run Button */}
            <button
              type="button"
              disabled={testRunning}
              onClick={handleRunLiveTest}
              className="w-full py-2 rounded-xl bg-gradient-to-r from-emerald-600 to-cyan-600 hover:from-emerald-500 hover:to-cyan-500 disabled:opacity-50 text-white text-xs font-bold flex items-center justify-center gap-2 cursor-pointer shadow"
            >
              {testRunning ? (
                <>
                  <Loader2 size={14} className="animate-spin" /> Running {selectedId}...
                </>
              ) : (
                <>
                  <Play size={14} /> Run {kindTab === 'nodes' ? 'Node' : 'Tool'} Live
                </>
              )}
            </button>

            {/* Live Output Result */}
            {testResult && (
              <div className="rounded-xl border border-gray-800 bg-[#080C14] p-3 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`px-2 py-0.5 rounded font-bold uppercase text-[10px] ${
                      testResult.status === 'success'
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                        : 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
                    }`}
                  >
                    {testResult.status || 'unknown'}
                  </span>
                  <div className="flex items-center gap-2 text-[10px] font-mono text-gray-400">
                    {testResult.next_handle && (
                      <span className="px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                        next_handle: {testResult.next_handle}
                      </span>
                    )}
                    {testResult.duration_sec !== undefined && (
                      <span>{testResult.duration_sec}s</span>
                    )}
                  </div>
                </div>

                {testResult.remarks && (
                  <div className="space-y-1">
                    <div className="text-[10px] font-bold uppercase text-gray-500">Remarks</div>
                    <div className="bg-gray-900/90 border border-gray-800 rounded-lg p-2 text-[11px] text-gray-200 whitespace-pre-wrap break-words max-h-36 overflow-y-auto">
                      {testResult.remarks}
                    </div>
                  </div>
                )}

                {testResult.error && (
                  <div className="space-y-1">
                    <div className="text-[10px] font-bold uppercase text-rose-400">Error</div>
                    <pre className="bg-rose-950/30 border border-rose-500/30 rounded-lg p-2 text-[10px] text-rose-200 whitespace-pre-wrap break-words max-h-36 overflow-y-auto font-mono">
                      {testResult.error}
                    </pre>
                  </div>
                )}

                {testResult.outputs && Object.keys(testResult.outputs).length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[10px] font-bold uppercase text-gray-500">Outputs</div>
                    <pre className="bg-gray-900 border border-gray-800 rounded-lg p-2 text-[10px] text-emerald-300 font-mono overflow-x-auto">
                      {JSON.stringify(testResult.outputs, null, 2)}
                    </pre>
                  </div>
                )}

                {testResult.variables && Object.keys(testResult.variables).length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[10px] font-bold uppercase text-gray-500">
                      Result Variables State
                    </div>
                    <pre className="bg-gray-900 border border-gray-800 rounded-lg p-2 text-[10px] text-cyan-200 font-mono overflow-x-auto max-h-32 overflow-y-auto">
                      {JSON.stringify(testResult.variables, null, 2)}
                    </pre>
                  </div>
                )}

                {Array.isArray(testResult.logs) && testResult.logs.length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[10px] font-bold uppercase text-gray-500">Execution Logs</div>
                    <pre className="bg-gray-900 border border-gray-800 rounded-lg p-2 text-[10px] text-amber-200 font-mono whitespace-pre-wrap max-h-28 overflow-y-auto">
                      {testResult.logs.join('\n')}
                    </pre>
                  </div>
                )}

                {testResult.raw_result && (
                  <details className="text-[10px] text-gray-400">
                    <summary className="cursor-pointer hover:text-gray-200 font-semibold">
                      Raw Return Payload JSON
                    </summary>
                    <pre className="mt-1 bg-gray-950 border border-gray-800 rounded-lg p-2 text-[10px] text-gray-300 font-mono overflow-x-auto max-h-40 overflow-y-auto">
                      {JSON.stringify(testResult.raw_result, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
