import React, { useEffect, useState } from 'react'
import {
  Bot,
  Pencil,
  Check,
  X,
  ChevronDown,
  ChevronUp,
  Play,
  Terminal,
  Boxes,
  Wrench,
  BookOpen,
} from 'lucide-react'
import { SubagentPreviewDraft, SubagentTemplate } from '../types'

const API_BASE = 'http://127.0.0.1:8765'

interface SubagentPreviewCardProps {
  draft: SubagentPreviewDraft
  onDraftUpdated: (draft: SubagentPreviewDraft) => void
  onApproved: (subagent: SubagentTemplate) => void
  onAskSamEdit?: (instruction: string) => void
  onDismiss?: () => void
}

export const SubagentPreviewCard: React.FC<SubagentPreviewCardProps> = ({
  draft,
  onDraftUpdated,
  onApproved,
  onAskSamEdit,
  onDismiss,
}) => {
  const tpl = draft.template
  const [collapsed, setCollapsed] = useState(false)
  const [isEditing, setIsEditing] = useState(false)
  const [activeTab, setActiveTab] = useState<'overview' | 'playbook'>('overview')
  const [name, setName] = useState(tpl.name)
  const [role, setRole] = useState(tpl.role)
  const [terminalMode, setTerminalMode] = useState<'scoped' | 'full' | 'none'>(
    (tpl.terminal?.mode as any) || 'scoped'
  )
  const [allowedCmdsText, setAllowedCmdsText] = useState((tpl.terminal?.allowed_commands || []).join(', '))
  const [allowedNodesText, setAllowedNodesText] = useState((tpl.allowed_nodes || []).join(', '))
  const [allowedToolsText, setAllowedToolsText] = useState((tpl.allowed_tools || []).join(', '))
  const [systemPrompt, setSystemPrompt] = useState(tpl.system_prompt || '')
  const [playbookMd, setPlaybookMd] = useState(tpl.playbook_md || '')
  const [editInstruction, setEditInstruction] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!isEditing) {
      setName(tpl.name)
      setRole(tpl.role)
      setTerminalMode((tpl.terminal?.mode as any) || 'scoped')
      setAllowedCmdsText((tpl.terminal?.allowed_commands || []).join(', '))
      setAllowedNodesText((tpl.allowed_nodes || []).join(', '))
      setAllowedToolsText((tpl.allowed_tools || []).join(', '))
      setSystemPrompt(tpl.system_prompt || '')
      setPlaybookMd(tpl.playbook_md || '')
    }
  }, [draft, tpl, isEditing])

  const buildEditedTemplate = (): SubagentTemplate => ({
    ...tpl,
    name: name.trim() || tpl.name,
    role: role.trim(),
    system_prompt: systemPrompt,
    playbook_md: playbookMd,
    allowed_nodes: allowedNodesText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
    allowed_tools: allowedToolsText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
    terminal: {
      ...(tpl.terminal || { cwd: tpl.workspace_dir || '' }),
      enabled: terminalMode !== 'none',
      mode: terminalMode,
      allowed_commands: allowedCmdsText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    },
  })

  const handleSaveDraft = async () => {
    setSaving(true)
    try {
      const updatedTpl = buildEditedTemplate()
      const res = await fetch(`${API_BASE}/api/subagents/preview/${encodeURIComponent(draft.draft_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template: updatedTpl, approve: false }),
      })
      if (res.ok) {
        const data = await res.json()
        if (data.draft) onDraftUpdated(data.draft)
        setIsEditing(false)
      }
    } finally {
      setSaving(false)
    }
  }

  const handleApproveAndActivate = async () => {
    setSaving(true)
    try {
      const updatedTpl = buildEditedTemplate()
      const res = await fetch(`${API_BASE}/api/subagents/preview/${encodeURIComponent(draft.draft_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template: updatedTpl, approve: true }),
      })
      if (res.ok) {
        const data = await res.json()
        if (data.subagent) onApproved(data.subagent)
      }
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="rounded-xl border border-indigo-400/50 bg-slate-900 text-slate-100 shadow-xl overflow-hidden text-xs">
      <div className="flex items-center justify-between px-3.5 py-2.5 bg-indigo-950/60 border-b border-indigo-500/30">
        <div className="flex items-center gap-2 min-w-0">
          <Bot size={15} className="text-indigo-300 flex-shrink-0" />
          <span className="font-bold text-white truncate">Subagent Draft: {tpl.name}</span>
          <span className="px-1.5 py-0.5 rounded bg-indigo-500/20 border border-indigo-400/40 font-mono text-[10px] text-indigo-200">
            @{tpl.handle}
          </span>
          <span className="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[10px] font-semibold">
            v{draft.version} · {draft.status}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {!isEditing ? (
            <button
              type="button"
              onClick={() => setIsEditing(true)}
              className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 flex items-center gap-1 cursor-pointer"
            >
              <Pencil size={11} /> Edit
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={saving}
                onClick={handleSaveDraft}
                className="px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-semibold flex items-center gap-1 cursor-pointer"
              >
                <Check size={11} /> Save Edits
              </button>
              <button
                type="button"
                onClick={() => setIsEditing(false)}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
              >
                Cancel
              </button>
            </>
          )}
          <button
            type="button"
            disabled={saving}
            onClick={handleApproveAndActivate}
            className="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-bold flex items-center gap-1 cursor-pointer"
          >
            <Play size={11} /> Approve &amp; Activate
          </button>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="p-1 text-slate-400 hover:text-white cursor-pointer"
          >
            {collapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
          </button>
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="p-1 text-slate-400 hover:text-rose-300 cursor-pointer"
            >
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      {!collapsed && (
        <div className="p-3.5 space-y-3">
          <div className="flex items-center gap-2 border-b border-slate-800 pb-2">
            <button
              type="button"
              onClick={() => setActiveTab('overview')}
              className={`px-2.5 py-1 rounded font-semibold cursor-pointer ${
                activeTab === 'overview' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              agent.json Template
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('playbook')}
              className={`px-2.5 py-1 rounded font-semibold flex items-center gap-1 cursor-pointer ${
                activeTab === 'playbook' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              <BookOpen size={11} /> subagent.md Playbook
            </button>
          </div>

          {activeTab === 'overview' ? (
            <div className="space-y-2.5">
              {isEditing ? (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="text-[10px] text-slate-400 block mb-0.5">Name</label>
                      <input
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-white"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] text-slate-400 block mb-0.5">Terminal Mode</label>
                      <select
                        value={terminalMode}
                        onChange={(e) => setTerminalMode(e.target.value as any)}
                        className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-white"
                      >
                        <option value="scoped">scoped (Recommended)</option>
                        <option value="full">full</option>
                        <option value="none">none</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="text-[10px] text-slate-400 block mb-0.5">Role</label>
                    <input
                      value={role}
                      onChange={(e) => setRole(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-white"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="text-[10px] text-slate-400 block mb-0.5">Allowed Nodes (comma-separated)</label>
                      <input
                        value={allowedNodesText}
                        onChange={(e) => setAllowedNodesText(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-cyan-200 font-mono"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] text-slate-400 block mb-0.5">Allowed CLI Commands</label>
                      <input
                        value={allowedCmdsText}
                        onChange={(e) => setAllowedCmdsText(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-emerald-200 font-mono"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="text-[10px] text-slate-400 block mb-0.5">Allowed Built-in Tools</label>
                    <input
                      value={allowedToolsText}
                      onChange={(e) => setAllowedToolsText(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-slate-200 font-mono"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] text-slate-400 block mb-0.5">System Prompt</label>
                    <textarea
                      rows={3}
                      value={systemPrompt}
                      onChange={(e) => setSystemPrompt(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-slate-100 font-mono"
                    />
                  </div>
                </>
              ) : (
                <>
                  <p className="text-slate-200 leading-relaxed">{tpl.role || '(No role specified)'}</p>
                  <div className="flex flex-wrap gap-3 text-[11px]">
                    <div className="flex items-center gap-1.5 text-cyan-300">
                      <Boxes size={12} /> Nodes: <span className="font-mono">{tpl.allowed_nodes?.join(', ') || 'none'}</span>
                    </div>
                    <div className="flex items-center gap-1.5 text-emerald-300">
                      <Terminal size={12} /> Terminal ({tpl.terminal?.mode || 'scoped'}):{' '}
                      <span className="font-mono">{tpl.terminal?.allowed_commands?.join(', ') || 'none'}</span>
                    </div>
                    <div className="flex items-center gap-1.5 text-violet-300">
                      <Wrench size={12} /> Tools ({tpl.allowed_tools?.length || 0})
                    </div>
                  </div>
                  {tpl.system_prompt && (
                    <pre className="p-2.5 rounded bg-slate-950 border border-slate-800 text-[11px] text-slate-300 whitespace-pre-wrap max-h-28 overflow-y-auto font-mono">
                      {tpl.system_prompt}
                    </pre>
                  )}
                </>
              )}
            </div>
          ) : isEditing ? (
            <textarea
              rows={7}
              value={playbookMd}
              onChange={(e) => setPlaybookMd(e.target.value)}
              className="w-full bg-slate-950 border border-slate-700 rounded p-2.5 text-cyan-100 font-mono text-[11px]"
            />
          ) : (
            <pre className="p-2.5 rounded bg-slate-950 border border-slate-800 text-[11px] text-cyan-100 whitespace-pre-wrap max-h-40 overflow-y-auto font-mono">
              {tpl.playbook_md || '(No subagent.md playbook written yet)'}
            </pre>
          )}

          {onAskSamEdit && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (!editInstruction.trim()) return
                onAskSamEdit(
                  `Update staged subagent draft '${tpl.handle}' (draft_id=${draft.draft_id}) using update_subagent / create_subagent: ${editInstruction.trim()}`
                )
                setEditInstruction('')
              }}
              className="flex items-center gap-2 pt-1"
            >
              <input
                value={editInstruction}
                onChange={(e) => setEditInstruction(e.target.value)}
                placeholder="Ask SAM to tweak tools, prompt, or playbook before activating..."
                className="flex-1 bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-400"
              />
              <button
                type="submit"
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-indigo-200 font-semibold cursor-pointer"
              >
                Ask SAM to Edit
              </button>
            </form>
          )}
        </div>
      )}
    </div>
  )
}

export default SubagentPreviewCard
