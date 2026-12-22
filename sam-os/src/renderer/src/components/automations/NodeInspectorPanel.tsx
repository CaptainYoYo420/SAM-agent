import React, { useEffect, useState } from 'react'
import {
  Trash2,
  Plus,
  Globe,
  Webhook,
  Database,
  Wrench,
  GitBranch,
  Lock,
  Sparkles,
} from 'lucide-react'
import {
  AUTOMATIONS_API,
  AutomationToolDef,
  MemorybaseMeta,
  NodeManifest,
  NodeManifestField,
  SamscriptType,
  SamscriptWorkflow,
  WorkflowNodeDef,
  WorkflowVariable,
} from './types'
import { TabPickerModal } from './TabPickerModal'
import { MemorybaseModal } from './MemorybaseModal'

interface NodeInspectorPanelProps {
  workflowType: SamscriptType
  node: WorkflowNodeDef | null
  manifest?: NodeManifest
  variables: WorkflowVariable[]
  onUpdateNode: (patch: Partial<WorkflowNodeDef>) => void
  onDeleteNode: (nodeId: string) => void
  embedded?: boolean
}

export const NodeInspectorPanel: React.FC<NodeInspectorPanelProps> = ({
  workflowType,
  node,
  manifest,
  variables,
  onUpdateNode,
  onDeleteNode,
  embedded = false,
}) => {
  const [tabPickerMode, setTabPickerMode] = useState<'elements' | 'apis' | null>(null)
  const [targetFieldKey, setTargetFieldKey] = useState<string>('')
  const [memorybaseOpen, setMemorybaseOpen] = useState(false)

  const [allTools, setAllTools] = useState<AutomationToolDef[]>([])
  const [memorybases, setMemorybases] = useState<MemorybaseMeta[]>([])
  const [manualScripts, setManualScripts] = useState<SamscriptWorkflow[]>([])
  const [toolSearch, setToolSearch] = useState('')
  const [varSuggest, setVarSuggest] = useState<{
    targetId: string
    query: string
    bracketIdx: number
    cursorIdx: number
  } | null>(null)
  const [aiOptions, setAiOptions] = useState<{
    aiNodesKeyId: string
    aiScrapModel: string
    aiMindModel: string
    options: Array<{ value: string; label: string; key_id: string; provider: string; model: string }>
    localDecisionModels: Array<{ id: string; label: string; model_type?: string; quant?: string; filename?: string }>
    defaultDecisionModelId: string
  }>({ aiNodesKeyId: '', aiScrapModel: '', aiMindModel: '', options: [], localDecisionModels: [], defaultDecisionModelId: '' })

  const isAiCapableNode =
    node?.kind === 'ai_scrap' ||
    node?.kind === 'ai_mind' ||
    node?.kind === 'ai_node' ||
    node?.kind === 'decision' ||
    Boolean(manifest?.fields?.some((f) => f.type === 'ai_model_picker' || f.type === 'local_decision_model_picker'))

  useEffect(() => {
    setVarSuggest(null)
    if (!node) return
    const fields = manifest?.fields || []
    if (fields.some((f) => f.type === 'tool_multi_select')) {
      fetch(`${AUTOMATIONS_API}/addons/tools`)
        .then((r) => r.json())
        .then((d) => {
          setAllTools([...(d.builtin_tools || []), ...(d.addon_tools || [])])
        })
        .catch(() => {})
    }
    if (fields.some((f) => f.type === 'memorybase_picker')) {
      fetch(`${AUTOMATIONS_API}/memorybases`)
        .then((r) => r.json())
        .then((d) => setMemorybases(d.memorybases || []))
        .catch(() => {})
    }
    if (fields.some((f) => f.type === 'subsamscript_picker')) {
      fetch(`${AUTOMATIONS_API}/workflows?type=manual`)
        .then((r) => r.json())
        .then((d) => setManualScripts(d.workflows || []))
        .catch(() => {})
    }
    if (isAiCapableNode) {
      fetch(`${AUTOMATIONS_API}/ai-options`)
        .then((r) => r.json())
        .then((d) => {
          if (d && Array.isArray(d.options)) {
            setAiOptions({
              aiNodesKeyId: String(d.aiNodesKeyId || ''),
              aiScrapModel: String(d.aiScrapModel || ''),
              aiMindModel: String(d.aiMindModel || ''),
              options: d.options,
              localDecisionModels: Array.isArray(d.localDecisionModels) ? d.localDecisionModels : [],
              defaultDecisionModelId: String(d.localModelConfig?.defaultDecisionModelId || ''),
            })
          }
        })
        .catch(() => {})
    }
  }, [node?.id, manifest?.kind, isAiCapableNode])

  if (!node) {
    return (
      <div className="w-96 border-l border-gray-800 bg-[#0F172A] p-6 flex flex-col items-center justify-center text-center text-gray-500 text-xs gap-2 flex-shrink-0">
        <Sparkles size={22} className="text-violet-500/50" />
        <p className="font-semibold text-gray-300">No Node Selected</p>
        <p>Click any node on the canvas to configure inputs, CSS selectors, Decision branches, AI prompts, or Memorybase.</p>
      </div>
    )
  }

  const config = node.config || {}
  const inputModes = node.inputModes || {}

  const handleVarInputChange = (
    targetId: string,
    nextVal: string,
    cursorPos: number | null | undefined,
    applyValue: (v: string) => void
  ) => {
    applyValue(nextVal)
    if (variables.length === 0) {
      setVarSuggest(null)
      return
    }
    const pos = typeof cursorPos === 'number' ? cursorPos : nextVal.length
    const before = nextVal.slice(0, pos)
    const openIdx = before.lastIndexOf('[')
    const closeIdx = before.lastIndexOf(']')
    if (openIdx >= 0 && openIdx > closeIdx) {
      const fragment = before.slice(openIdx + 1)
      if (!fragment.includes('\n') && fragment.length <= 40) {
        setVarSuggest({ targetId, query: fragment, bracketIdx: openIdx, cursorIdx: pos })
        return
      }
    }
    setVarSuggest(null)
  }

  const renderInlineVarSuggest = (
    targetId: string,
    currentText: string,
    applyValue: (v: string) => void
  ) => {
    if (!varSuggest || varSuggest.targetId !== targetId || variables.length === 0) return null
    const q = varSuggest.query.trim().toLowerCase()
    const matches = variables.filter((v) => !q || v.name.toLowerCase().includes(q))
    if (matches.length === 0) return null
    return (
      <div className="rounded-lg border border-cyan-500/45 bg-gray-950/95 p-1.5 shadow-lg space-y-1 z-20">
        <div className="flex items-center justify-between px-1">
          <span className="text-[10px] font-bold text-cyan-300">Insert Variable</span>
          <button
            type="button"
            onClick={() => setVarSuggest(null)}
            className="text-[10px] text-gray-500 hover:text-gray-300 cursor-pointer"
          >
            Esc
          </button>
        </div>
        <div className="flex flex-wrap gap-1 max-h-28 overflow-y-auto">
          {matches.map((v) => (
            <button
              key={v.name}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                const before = currentText.slice(0, varSuggest.bracketIdx)
                const after = currentText.slice(varSuggest.cursorIdx)
                const cleanAfter = after.startsWith(']') ? after.slice(1) : after
                applyValue(`${before}[${v.name}]${cleanAfter}`)
                setVarSuggest(null)
              }}
              className="text-[10px] font-mono px-2 py-0.5 rounded bg-cyan-950/80 hover:bg-cyan-700/60 border border-cyan-500/40 text-cyan-200 cursor-pointer"
            >
              [{v.name}]
            </button>
          ))}
        </div>
      </div>
    )
  }

  const updateConfig = (key: string, val: any) => {
    onUpdateNode({ config: { ...config, [key]: val } })
  }

  const toggleMode = (key: string) => {
    const nextMode = inputModes[key] === 'static' ? 'dynamic' : 'static'
    onUpdateNode({ inputModes: { ...inputModes, [key]: nextMode } })
  }

  const renderModeToggle = (field: NodeManifestField) => {
    if (workflowType !== 'auto' || !field.supports_mode) return null
    const isStatic = inputModes[field.key] === 'static'
    return (
      <button
        type="button"
        onClick={() => toggleMode(field.key)}
        className={`px-1.5 py-0.5 rounded text-[9px] font-bold uppercase cursor-pointer border transition ${
          isStatic
            ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
            : 'bg-cyan-500/15 border-cyan-500/40 text-cyan-300'
        }`}
        title={
          isStatic
            ? 'Static: literal one-time value (does not substitute dynamic CSV vars)'
            : 'Dynamic: resolves [variables] from CSV / row state'
        }
      >
        {isStatic ? 'Static' : 'Dynamic'}
      </button>
    )
  }

  const renderVarChipsHint = (field: NodeManifestField) => {
    if (!field.supports_vars || variables.length === 0) return null
    return (
      <div className="flex flex-wrap gap-1 mt-1">
        {variables.map((v) => (
          <button
            key={v.name}
            type="button"
            onClick={() => {
              const cur = String(config[field.key] || '')
              updateConfig(field.key, cur ? `${cur}[${v.name}]` : `[${v.name}]`)
            }}
            className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 hover:bg-cyan-900/50 text-cyan-300 cursor-pointer"
            title={`Insert [${v.name}]`}
          >
            +{v.name}
          </button>
        ))}
      </div>
    )
  }

  const rawFields: NodeManifestField[] = manifest?.fields ? [...manifest.fields] : []
  if (
    (node.kind === 'ai_scrap' || node.kind === 'ai_mind' || node.kind === 'ai_node' || node.kind === 'decision') &&
    !rawFields.some((f) => f.key === 'ai_model')
  ) {
    rawFields.unshift({
      key: 'ai_model',
      label: 'AI Model & Key (from Configurations)',
      type: 'ai_model_picker',
      default: '',
      ...(node.kind === 'decision'
        ? { show_if: { field: 'model', equals: 'gemini_decision_1' } }
        : {}),
    })
  }

  const visibleFields = rawFields.filter((f) => {
    if (!f.show_if) return true
    const targetVal = config[f.show_if.field] ?? (rawFields.find((x) => x.key === f.show_if?.field)?.default || '')
    if (Array.isArray(f.show_if.equals)) {
      return f.show_if.equals.map(String).includes(String(targetVal))
    }
    return String(targetVal) === String(f.show_if.equals)
  })

  return (
    <div
      className={
        embedded
          ? 'flex flex-col min-h-0'
          : 'w-96 border-l border-gray-800 bg-[#0F172A] flex flex-col min-h-0 flex-shrink-0'
      }
    >
      {/* Inspector Header */}
      {!embedded && (
        <div className="px-4 py-3 border-b border-gray-800 flex items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <input
              type="text"
              value={node.label}
              onChange={(e) => onUpdateNode({ label: e.target.value })}
              className="bg-transparent border-b border-transparent focus:border-cyan-500 text-sm font-bold text-white focus:outline-none w-full"
            />
            <div className="text-[10px] font-mono text-gray-400">
              Addon: {node.kind} • ID: {node.id}
            </div>
          </div>
          {!manifest?.singleton && (
            <button
              type="button"
              onClick={() => onDeleteNode(node.id)}
              className="p-1.5 rounded-lg text-gray-400 hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer"
              title="Remove Node"
            >
              <Trash2 size={14} />
            </button>
          )}
        </div>
      )}

      {/* Scrollable Fields */}
      <div className={embedded ? 'space-y-3' : 'flex-1 overflow-y-auto p-4 space-y-4'}>
        {manifest?.description && (
          <p className="text-[11px] text-gray-400 bg-gray-900/60 border border-gray-800 rounded-lg p-2.5">
            {manifest.description}
          </p>
        )}

        {visibleFields.map((field) => {
          const val = config[field.key] ?? field.default ?? ''

          if (field.type === 'string' || field.type === 'number' || field.type === 'var_output') {
            return (
              <div key={field.key} className="space-y-1">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-gray-300">{field.label}</label>
                  {renderModeToggle(field)}
                </div>
                <input
                  type="text"
                  value={String(val)}
                  onChange={(e) =>
                    field.supports_vars || field.type === 'var_output'
                      ? handleVarInputChange(
                          `field:${field.key}`,
                          e.target.value,
                          e.target.selectionStart,
                          (v) => updateConfig(field.key, v)
                        )
                      : updateConfig(field.key, e.target.value)
                  }
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') setVarSuggest(null)
                  }}
                  placeholder={field.placeholder}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
                />
                {renderInlineVarSuggest(`field:${field.key}`, String(val), (v) => updateConfig(field.key, v))}
                {field.help && <p className="text-[10px] text-gray-500">{field.help}</p>}
                {field.type === 'var_output' && variables.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {variables.map((v) => {
                      const locked = v.defaultValue.trim().length > 0
                      return (
                        <button
                          key={v.name}
                          type="button"
                          disabled={locked}
                          onClick={() => updateConfig(field.key, `[${v.name}]`)}
                          className={`text-[10px] font-mono px-1.5 py-0.5 rounded flex items-center gap-0.5 ${
                            locked
                              ? 'bg-amber-950/30 text-amber-500/60 cursor-not-allowed'
                              : 'bg-gray-800 hover:bg-emerald-900/40 text-emerald-300 cursor-pointer'
                          }`}
                          title={locked ? 'Locked constant variable' : `Write output into [${v.name}]`}
                        >
                          {locked && <Lock size={9} />}
                          <span>[{v.name}]</span>
                        </button>
                      )
                    })}
                  </div>
                )}
                {renderVarChipsHint(field)}
              </div>
            )
          }

          if (field.type === 'textarea') {
            return (
              <div key={field.key} className="space-y-1">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-gray-300">{field.label}</label>
                  {renderModeToggle(field)}
                </div>
                <textarea
                  rows={3}
                  value={String(val)}
                  onChange={(e) =>
                    field.supports_vars
                      ? handleVarInputChange(
                          `field:${field.key}`,
                          e.target.value,
                          e.target.selectionStart,
                          (v) => updateConfig(field.key, v)
                        )
                      : updateConfig(field.key, e.target.value)
                  }
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') setVarSuggest(null)
                  }}
                  placeholder={field.placeholder}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
                />
                {renderInlineVarSuggest(`field:${field.key}`, String(val), (v) => updateConfig(field.key, v))}
                {field.help && <p className="text-[10px] text-gray-400">{field.help}</p>}
                {renderVarChipsHint(field)}
              </div>
            )
          }

          if (field.type === 'checkbox') {
            const isChecked = Boolean(config[field.key] ?? field.default ?? false)
            return (
              <label
                key={field.key}
                className="flex items-start gap-2.5 rounded-xl border border-violet-500/35 bg-violet-950/20 p-2.5 cursor-pointer"
              >
                <input
                  type="checkbox"
                  checked={isChecked}
                  onChange={(e) => updateConfig(field.key, e.target.checked)}
                  className="mt-0.5 accent-violet-500 flex-shrink-0"
                />
                <div className="min-w-0">
                  <div className="text-[11px] font-bold text-violet-200">{field.label}</div>
                  {field.help && <p className="text-[10px] text-gray-400 mt-0.5">{field.help}</p>}
                </div>
              </label>
            )
          }

          if (field.type === 'select') {
            return (
              <div key={field.key} className="space-y-1">
                <label className="text-[11px] font-bold text-gray-300 block">{field.label}</label>
                <select
                  value={String(val)}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 cursor-pointer"
                >
                  {(field.options || []).map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            )
          }

          if (field.type === 'selector_with_picker') {
            return (
              <div key={field.key} className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-gray-300">{field.label}</label>
                  {renderModeToggle(field)}
                </div>
                <input
                  type="text"
                  value={String(val)}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  placeholder={field.placeholder}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
                />
                <button
                  type="button"
                  onClick={() => {
                    setTargetFieldKey(field.key)
                    setTabPickerMode('elements')
                  }}
                  className="w-full py-1.5 px-3 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/30 border border-cyan-500/40 text-cyan-300 text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <Globe size={13} />
                  <span>Select from opened tabs</span>
                </button>
                {renderVarChipsHint(field)}
              </div>
            )
          }

          if (field.type === 'api_endpoint_picker') {
            return (
              <div key={field.key} className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-gray-300">{field.label}</label>
                  {renderModeToggle(field)}
                </div>
                <input
                  type="text"
                  value={String(val)}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  placeholder={field.placeholder}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
                />
                <button
                  type="button"
                  onClick={() => {
                    setTargetFieldKey(field.key)
                    setTabPickerMode('apis')
                  }}
                  className="w-full py-1.5 px-3 rounded-lg bg-blue-600/20 hover:bg-blue-600/30 border border-blue-500/40 text-blue-300 text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <Webhook size={13} />
                  <span>Pick from tab API calls</span>
                </button>
                {renderVarChipsHint(field)}
              </div>
            )
          }

          if (field.type === 'decision_options') {
            const opts: Array<{ id: string; label: string; description?: string }> = Array.isArray(val) ? val : []
            return (
              <div key={field.key} className="space-y-2 pt-1 border-t border-gray-800">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-violet-300 flex items-center gap-1">
                    <GitBranch size={12} /> {field.label} ({opts.length})
                  </label>
                  <button
                    type="button"
                    onClick={() =>
                      updateConfig(field.key, [
                        ...opts,
                        {
                          id: `opt_${Date.now().toString(36)}`,
                          label: `Option ${opts.length + 1}`,
                          description: '',
                        },
                      ])
                    }
                    className="px-2 py-1 rounded bg-violet-600/20 hover:bg-violet-600/30 border border-violet-500/40 text-violet-300 text-[10px] font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus size={11} /> Add Option
                  </button>
                </div>

                {opts.map((opt, idx) => (
                  <div key={opt.id} className="rounded-lg border border-gray-800 bg-gray-900/70 p-2 space-y-1.5">
                    <div className="flex items-center justify-between gap-1.5">
                      <input
                        type="text"
                        value={opt.label}
                        onChange={(e) => {
                          const next = [...opts]
                          next[idx] = { ...next[idx], label: e.target.value }
                          updateConfig(field.key, next)
                        }}
                        placeholder="Branch label"
                        className="flex-1 bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-white focus:outline-none focus:border-violet-500"
                      />
                      <button
                        type="button"
                        onClick={() => updateConfig(field.key, opts.filter((_, i) => i !== idx))}
                        className="p-1 text-gray-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <input
                      type="text"
                      value={opt.description || ''}
                      onChange={(e) => {
                        const next = [...opts]
                        next[idx] = { ...next[idx], description: e.target.value }
                        updateConfig(field.key, next)
                      }}
                      placeholder="When to choose this branch..."
                      className="w-full bg-gray-950 border border-gray-800 rounded px-2 py-1 text-[11px] text-gray-300 focus:outline-none focus:border-violet-500"
                    />
                  </div>
                ))}
              </div>
            )
          }

          if (field.type === 'key_rule_pairs') {
            const pairs: Array<{ variable_name: string; where_to_get: string }> = Array.isArray(val) ? val : []
            return (
              <div key={field.key} className="space-y-2 pt-1 border-t border-gray-800">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-purple-300">{field.label}</label>
                  <button
                    type="button"
                    onClick={() =>
                      updateConfig(field.key, [...pairs, { variable_name: '', where_to_get: '' }])
                    }
                    className="px-2 py-1 rounded bg-purple-600/20 hover:bg-purple-600/30 border border-purple-500/40 text-purple-300 text-[10px] font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus size={11} /> Add Variable Rule
                  </button>
                </div>

                {pairs.map((pair, idx) => (
                  <div key={idx} className="rounded-lg border border-gray-800 bg-gray-900/70 p-2 space-y-1.5">
                    <div className="flex items-center gap-1.5">
                      <input
                        type="text"
                        value={pair.variable_name}
                        onChange={(e) =>
                          handleVarInputChange(
                            `pair_var:${field.key}:${idx}`,
                            e.target.value,
                            e.target.selectionStart,
                            (v) => {
                              const next = [...pairs]
                              next[idx] = { ...next[idx], variable_name: v }
                              updateConfig(field.key, next)
                            }
                          )
                        }
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') setVarSuggest(null)
                        }}
                        placeholder="Target variable (e.g. [mobile_number])"
                        className="flex-1 bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-cyan-300 font-mono focus:outline-none focus:border-purple-500"
                      />
                      <button
                        type="button"
                        onClick={() => updateConfig(field.key, pairs.filter((_, i) => i !== idx))}
                        className="p-1 text-gray-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    {renderInlineVarSuggest(`pair_var:${field.key}:${idx}`, pair.variable_name, (v) => {
                      const next = [...pairs]
                      next[idx] = { ...next[idx], variable_name: v }
                      updateConfig(field.key, next)
                    })}
                    {variables.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {variables.map((v) => {
                          const locked = v.defaultValue.trim().length > 0
                          return (
                            <button
                              key={v.name}
                              type="button"
                              disabled={locked}
                              onClick={() => {
                                const next = [...pairs]
                                next[idx] = { ...next[idx], variable_name: `[${v.name}]` }
                                updateConfig(field.key, next)
                              }}
                              className={`text-[10px] font-mono px-1.5 py-0.5 rounded flex items-center gap-0.5 ${
                                locked
                                  ? 'bg-amber-950/30 text-amber-500/60 cursor-not-allowed'
                                  : 'bg-gray-800 hover:bg-emerald-900/40 text-emerald-300 cursor-pointer'
                              }`}
                              title={locked ? 'Locked constant variable' : `Save extracted value into [${v.name}]`}
                            >
                              {locked && <Lock size={9} />}
                              <span>[{v.name}]</span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                    <textarea
                      rows={2}
                      value={pair.where_to_get}
                      onChange={(e) =>
                        handleVarInputChange(
                          `pair_rule:${field.key}:${idx}`,
                          e.target.value,
                          e.target.selectionStart,
                          (v) => {
                            const next = [...pairs]
                            next[idx] = { ...next[idx], where_to_get: v }
                            updateConfig(field.key, next)
                          }
                        )
                      }
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') setVarSuggest(null)
                      }}
                      placeholder="Where / how to extract or generate this variable..."
                      className="w-full bg-gray-950 border border-gray-800 rounded px-2 py-1 text-[11px] text-gray-200 focus:outline-none focus:border-purple-500"
                    />
                    {renderInlineVarSuggest(`pair_rule:${field.key}:${idx}`, pair.where_to_get, (v) => {
                      const next = [...pairs]
                      next[idx] = { ...next[idx], where_to_get: v }
                      updateConfig(field.key, next)
                    })}
                    {variables.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {variables.map((v) => (
                          <button
                            key={v.name}
                            type="button"
                            onClick={() => {
                              const next = [...pairs]
                              const cur = String(next[idx].where_to_get || '')
                              next[idx] = { ...next[idx], where_to_get: cur ? `${cur}[${v.name}]` : `[${v.name}]` }
                              updateConfig(field.key, next)
                            }}
                            className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 hover:bg-cyan-900/50 text-cyan-300 cursor-pointer"
                            title={`Insert [${v.name}] into extraction hint`}
                          >
                            +{v.name}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )
          }

          if (field.type === 'tool_multi_select') {
            const selectedTools: string[] = Array.isArray(val) ? val : []
            const filtered = allTools.filter((t) => {
              const q = toolSearch.trim().toLowerCase()
              return !q || t.name.toLowerCase().includes(q) || t.group.toLowerCase().includes(q)
            })
            return (
              <div key={field.key} className="space-y-2 pt-1 border-t border-gray-800">
                <label className="text-[11px] font-bold text-pink-300 flex items-center gap-1.5">
                  <Wrench size={12} /> {field.label} ({selectedTools.length} selected)
                </label>
                <input
                  type="text"
                  value={toolSearch}
                  onChange={(e) => setToolSearch(e.target.value)}
                  placeholder="Filter SAM & Addon tools..."
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-[11px] text-white focus:outline-none focus:border-pink-500"
                />
                <div className="max-h-44 overflow-y-auto space-y-1 border border-gray-800 rounded-lg p-2 bg-gray-950/60">
                  {filtered.map((t) => {
                    const checked = selectedTools.includes(t.name)
                    return (
                      <label
                        key={t.name}
                        className="flex items-start gap-2 p-1 rounded hover:bg-gray-900 cursor-pointer text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            const next = checked
                              ? selectedTools.filter((x) => x !== t.name)
                              : [...selectedTools, t.name]
                            updateConfig(field.key, next)
                          }}
                          className="mt-0.5 accent-pink-500"
                        />
                        <div className="min-w-0">
                          <div className="font-mono font-bold text-gray-200 flex items-center gap-1.5">
                            <span>{t.name}</span>
                            {t.is_addon && (
                              <span className="text-[9px] px-1 rounded bg-pink-500/20 text-pink-300">ADDON</span>
                            )}
                          </div>
                          <div className="text-[10px] text-gray-500 line-clamp-1">{t.description}</div>
                        </div>
                      </label>
                    )
                  })}
                </div>
              </div>
            )
          }

          if (field.type === 'memorybase_picker') {
            return (
              <div key={field.key} className="space-y-1.5 pt-1 border-t border-gray-800">
                <label className="text-[11px] font-bold text-pink-300 flex items-center gap-1.5">
                  <Database size={12} /> {field.label}
                </label>
                <select
                  value={String(val)}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono cursor-pointer"
                >
                  <option value="">(None / Use Inline Rules below)</option>
                  {memorybases.map((mb) => (
                    <option key={mb.id} value={mb.id}>
                      {mb.name} (~{mb.approx_tokens.toLocaleString()} tokens, {mb.chunk_count} chunks)
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => setMemorybaseOpen(true)}
                  className="w-full py-1.5 px-3 rounded-lg bg-pink-600/20 hover:bg-pink-600/30 border border-pink-500/40 text-pink-300 text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <Database size={12} />
                  <span>Manage / Import 200K+ Rules Memorybase</span>
                </button>
              </div>
            )
          }

          if (field.type === 'subsamscript_picker') {
            const chosenId = String(config.script_id || '')
            const chosenScript = manualScripts.find((s) => s.id === chosenId)
            const paramValues: Record<string, string> = config.param_values || {}
            const childEmptyVars = (chosenScript?.variables || []).filter(
              (v) => v.defaultValue.trim().length === 0
            )
            const displayChildVars =
              childEmptyVars.length > 0 ? childEmptyVars : chosenScript?.variables || []

            return (
              <div key={field.key} className="space-y-2.5 pt-1 border-t border-gray-800">
                <div>
                  <label className="text-[11px] font-bold text-indigo-300 block mb-1">
                    Select Saved M-samscript
                  </label>
                  <select
                    value={chosenId}
                    onChange={(e) => updateConfig('script_id', e.target.value)}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-white cursor-pointer"
                  >
                    <option value="">Choose an M-samscript...</option>
                    {manualScripts.map((ms) => (
                      <option key={ms.id} value={ms.id}>
                        {ms.name} ({ms.variables?.length || 0} vars)
                      </option>
                    ))}
                  </select>
                </div>

                {chosenScript && (
                  <div className="space-y-2 rounded-lg border border-gray-800 bg-gray-950/70 p-2.5">
                    <div className="text-[10px] font-bold text-gray-400 uppercase">
                      Mapped Parameters for &ldquo;{chosenScript.name}&rdquo;
                    </div>
                    {displayChildVars.map((cv) => (
                      <div key={cv.name} className="space-y-1">
                        <label className="text-[10px] font-mono text-indigo-300 block">
                          {cv.name}
                        </label>
                        <input
                          type="text"
                          value={paramValues[cv.name] ?? ''}
                          onChange={(e) =>
                            updateConfig('param_values', {
                              ...paramValues,
                              [cv.name]: e.target.value,
                            })
                          }
                          placeholder={`Value or [${cv.name}]`}
                          className="w-full bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-white font-mono"
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )
          }

          if (field.type === 'var_multi_select') {
            const chosen: string[] = Array.isArray(val) ? val : []
            return (
              <div key={field.key} className="space-y-1.5 pt-1 border-t border-gray-800">
                <label className="text-[11px] font-bold text-gray-300 block">{field.label}</label>
                <div className="flex flex-wrap gap-1.5">
                  {variables.map((v) => {
                    const active = chosen.includes(v.name)
                    return (
                      <button
                        key={v.name}
                        type="button"
                        onClick={() => {
                          const next = active ? chosen.filter((x) => x !== v.name) : [...chosen, v.name]
                          updateConfig(field.key, next)
                        }}
                        className={`px-2 py-1 rounded-md text-[11px] font-mono border cursor-pointer ${
                          active
                            ? 'bg-emerald-600/20 border-emerald-500/50 text-emerald-300'
                            : 'bg-gray-900 border-gray-700 text-gray-400'
                        }`}
                      >
                        [{v.name}]
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          }

          if (field.type === 'local_decision_model_picker') {
            const currentVal = String(config[field.key] || '')
            const fallbackLabel = aiOptions.defaultDecisionModelId
              ? `Config Default (${aiOptions.defaultDecisionModelId})`
              : aiOptions.localDecisionModels.length > 0
              ? `First Downloaded Decision Model (${aiOptions.localDecisionModels[0].label})`
              : 'No Local Decision GGUF Downloaded (Configure in Settings)'
            return (
              <div key={field.key} className="space-y-1 bg-cyan-950/20 border border-cyan-500/30 rounded-xl p-2.5">
                <label className="text-[11px] font-bold text-cyan-200 flex items-center gap-1.5">
                  <Sparkles size={12} className="text-cyan-400" />
                  <span>{field.label}</span>
                </label>
                <select
                  value={currentVal}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-400 cursor-pointer"
                >
                  <option value="">{fallbackLabel}</option>
                  {aiOptions.localDecisionModels.map((dm) => (
                    <option key={dm.id} value={dm.id}>
                      [{dm.model_type === 'llm' ? 'LLM' : 'Decision'}] {dm.label} ({dm.quant || 'GGUF'})
                    </option>
                  ))}
                  {currentVal && !aiOptions.localDecisionModels.some((dm) => dm.id === currentVal) && (
                    <option value={currentVal}>{currentVal}</option>
                  )}
                </select>
                {field.help && <p className="text-[10px] text-gray-400">{field.help}</p>}
              </div>
            )
          }

          if (field.type === 'ai_model_picker') {
            const currentVal = String(config[field.key] || '')
            const fallbackLabel =
              node.kind === 'ai_scrap' && aiOptions.aiScrapModel
                ? `Config Default (${aiOptions.aiScrapModel.split(':::').pop()})`
                : node.kind === 'ai_mind' && aiOptions.aiMindModel
                ? `Config Default (${aiOptions.aiMindModel.split(':::').pop()})`
                : aiOptions.aiNodesKeyId
                ? `Config AI Nodes Key (${aiOptions.aiNodesKeyId})`
                : 'Follow Global Configurations Default'
            return (
              <div key={field.key} className="space-y-1 bg-purple-950/20 border border-purple-500/30 rounded-xl p-2.5">
                <label className="text-[11px] font-bold text-purple-200 flex items-center gap-1.5">
                  <Sparkles size={12} className="text-purple-400" />
                  <span>{field.label}</span>
                </label>
                <select
                  value={currentVal}
                  onChange={(e) => updateConfig(field.key, e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-purple-400 cursor-pointer"
                >
                  <option value="">{fallbackLabel}</option>
                  {aiOptions.options
                    .filter((opt) => node.kind === 'ai_scrap' || opt.provider !== 'local_gliner')
                    .map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  {currentVal && !aiOptions.options.some((o) => o.value === currentVal) && (
                    <option value={currentVal}>{currentVal}</option>
                  )}
                </select>
                {field.help && <p className="text-[10px] text-gray-400">{field.help}</p>}
              </div>
            )
          }

          return null
        })}
      </div>

      {/* Live Chrome Element / API Picker Modal */}
      <TabPickerModal
        mode={tabPickerMode || 'elements'}
        isOpen={tabPickerMode !== null}
        onClose={() => setTabPickerMode(null)}
        onSelectElement={(selector, tabId) => {
          const patchCfg = { ...config, [targetFieldKey]: selector }
          if (!String(patchCfg.tab_id || '').trim()) {
            patchCfg.tab_id = String(tabId)
          }
          onUpdateNode({ config: patchCfg })
        }}
        onSelectApi={(endpoint, tabId) => {
          const patchCfg = { ...config, [targetFieldKey]: endpoint }
          if (!String(patchCfg.tab_id || '').trim()) {
            patchCfg.tab_id = String(tabId)
          }
          onUpdateNode({ config: patchCfg })
        }}
      />

      {/* Memorybase 200K+ Token Manager Modal */}
      <MemorybaseModal
        isOpen={memorybaseOpen}
        selectedId={String(config.memorybase_id || '')}
        onClose={() => setMemorybaseOpen(false)}
        onSelect={(mbId) => {
          updateConfig('memorybase_id', mbId)
          fetch(`${AUTOMATIONS_API}/memorybases`)
            .then((r) => r.json())
            .then((d) => setMemorybases(d.memorybases || []))
            .catch(() => {})
        }}
      />
    </div>
  )
}
