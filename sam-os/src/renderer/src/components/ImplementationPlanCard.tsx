import React, { useEffect, useState } from 'react'
import {
  FileCode2,
  Pencil,
  Check,
  X,
  Plus,
  Trash2,
  ChevronDown,
  ChevronUp,
  CheckCircle2,
  Circle,
  Loader2,
  AlertCircle,
  MinusCircle,
  Play,
  ArrowUp,
  ArrowDown,
  Sparkles,
} from 'lucide-react'
import { ImplementationPlan, ImplementationPlanStep } from '../types'

const API_BASE = 'http://127.0.0.1:8765'

interface ImplementationPlanCardProps {
  plan: ImplementationPlan
  isLiveOpen?: boolean
  onPlanUpdated: (updated: ImplementationPlan, editedByUser?: boolean) => void
  onSendVoiceEdit?: (instruction: string) => void
  onApproveAndBuild?: (plan: ImplementationPlan, resumedInTurn?: boolean) => void
  onDismiss?: () => void
  dark?: boolean
}

export const ImplementationPlanCard: React.FC<ImplementationPlanCardProps> = ({
  plan,
  isLiveOpen = false,
  onPlanUpdated,
  onSendVoiceEdit,
  onApproveAndBuild,
  onDismiss,
  dark = false,
}) => {
  const [collapsed, setCollapsed] = useState(false)
  const [isEditing, setIsEditing] = useState(false)
  const [draftTitle, setDraftTitle] = useState(plan.title)
  const [draftSteps, setDraftSteps] = useState<ImplementationPlanStep[]>(plan.steps || [])
  const [draftTargets, setDraftTargets] = useState<string[]>(plan.target_files || [])
  const [newStepText, setNewStepText] = useState('')
  const [newTargetText, setNewTargetText] = useState('')
  const [editInstruction, setEditInstruction] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!isEditing) {
      setDraftTitle(plan.title)
      setDraftSteps(plan.steps || [])
      setDraftTargets(plan.target_files || [])
    }
  }, [plan, isEditing])

  const handleSaveManualEdit = async () => {
    setSaving(true)
    try {
      const normalizedSteps = draftSteps
        .filter((s) => s.title.trim())
        .map((s, idx) => ({ ...s, index: idx + 1, title: s.title.trim() }))
      const cleanTargets = draftTargets.map((t) => t.trim()).filter(Boolean)

      const res = await fetch(`${API_BASE}/plans/${encodeURIComponent(plan.plan_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: draftTitle.trim() || plan.title,
          steps_json: normalizedSteps,
          target_files: cleanTargets,
          source: 'ui',
        }),
      })
      if (res.ok) {
        const data = await res.json()
        if (data.plan) {
          onPlanUpdated(data.plan, true)
        }
        setIsEditing(false)
      }
    } finally {
      setSaving(false)
    }
  }

  const handleToggleStep = async (stepIndex: number) => {
    try {
      const res = await fetch(`${API_BASE}/plans/${encodeURIComponent(plan.plan_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          operation: 'toggle_step',
          step_index: stepIndex,
          source: 'ui',
        }),
      })
      if (res.ok) {
        const data = await res.json()
        if (data.plan) onPlanUpdated(data.plan, true)
      }
    } catch {}
  }

  const handleApprove = async () => {
    try {
      const res = await fetch(`${API_BASE}/plans/${encodeURIComponent(plan.plan_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ operation: 'approve', status: 'approved', source: 'ui' }),
      })
      if (res.ok) {
        const data = await res.json()
        const approvedPlan = data.plan || { ...plan, status: 'approved', awaiting_approval: false }
        onPlanUpdated(approvedPlan, true)
        onApproveAndBuild?.(approvedPlan, Boolean(data.resumed_in_turn))
      }
    } catch {}
  }

  const handleDismissPersisted = async () => {
    try {
      await fetch(`${API_BASE}/plans/${encodeURIComponent(plan.plan_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ operation: 'dismiss', dismissed: true, source: 'ui' }),
      })
    } catch {}
    onDismiss?.()
  }

  const handleMoveStep = (idx: number, dir: -1 | 1) => {
    const nextIdx = idx + dir
    if (nextIdx < 0 || nextIdx >= draftSteps.length) return
    const copy = [...draftSteps]
    const tmp = copy[idx]
    copy[idx] = copy[nextIdx]
    copy[nextIdx] = tmp
    setDraftSteps(copy.map((s, i) => ({ ...s, index: i + 1 })))
  }

  const handleAddStep = () => {
    const txt = newStepText.trim()
    if (!txt) return
    setDraftSteps((prev) => [
      ...prev,
      {
        id: `step_${Date.now()}`,
        index: prev.length + 1,
        title: txt,
        description: '',
        done: false,
      },
    ])
    setNewStepText('')
  }

  const handleAddTarget = () => {
    const tf = newTargetText.trim()
    if (!tf || draftTargets.includes(tf)) return
    setDraftTargets((prev) => [...prev, tf])
    setNewTargetText('')
  }

  const handleSendRevision = async () => {
    const txt = editInstruction.trim()
    if (!txt) return
    if (plan.awaiting_approval || plan.status === 'pending_approval') {
      try {
        const res = await fetch(`${API_BASE}/plans/${encodeURIComponent(plan.plan_id)}/respond`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approved: false, feedback: txt, source: 'ui' }),
        })
        if (res.ok) {
          const data = await res.json()
          if (data.plan) onPlanUpdated(data.plan, true)
          setEditInstruction('')
          if (data.resumed_in_turn) return
        }
      } catch {}
    }
    if (onSendVoiceEdit) {
      onSendVoiceEdit(
        `Edit implementation plan '${plan.title}' (plan_id=${plan.plan_id}) using update_implementation_plan: ${txt}`
      )
      setEditInstruction('')
    }
  }

  const totalSteps = plan.steps?.length || 0
  const doneSteps = (plan.steps || []).filter(
    (s) => s.status === 'done' || s.done
  ).length
  const activeStep = (plan.steps || []).find((s) => s.status === 'in_progress')
  const isWaitingApproval =
    plan.status === 'pending_approval' || plan.status === 'draft' || Boolean(plan.awaiting_approval)
  const progressPct = totalSteps > 0 ? Math.round((doneSteps / totalSteps) * 100) : 0

  const cardBg = dark
    ? 'bg-[#0F172A]/95 border-violet-500/40 text-slate-100'
    : 'bg-white border-violet-200 text-slate-800 shadow-md'

  const mutedText = dark ? 'text-slate-400' : 'text-slate-500'

  return (
    <div className={`rounded-2xl border overflow-hidden transition-all animate-classic-fade ${cardBg}`}>
      {/* Header */}
      <div
        className={`px-3.5 py-2.5 flex items-center justify-between gap-2 border-b ${
          dark ? 'bg-slate-900/80 border-slate-800' : 'bg-gradient-to-r from-violet-50 to-cyan-50 border-violet-100'
        }`}
      >
        <div className="flex items-center gap-2 min-w-0">
          <Sparkles size={14} className="text-violet-500 flex-shrink-0" />
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-bold truncate">{plan.title}</span>
              <span
                className={`text-[9px] font-mono px-1.5 py-0.5 rounded border font-bold uppercase ${
                  isWaitingApproval
                    ? 'bg-amber-500/15 text-amber-500 border-amber-400/40'
                    : plan.status === 'completed'
                    ? 'bg-emerald-500/15 text-emerald-500 border-emerald-400/40'
                    : 'bg-violet-500/15 text-violet-500 border-violet-400/30'
                }`}
              >
                v{plan.version || 1} · {isWaitingApproval ? 'Awaiting Approval' : plan.status}
              </span>
            </div>
            <div className={`text-[10px] font-mono flex items-center gap-2 flex-wrap ${mutedText}`}>
              <span>
                {doneSteps}/{totalSteps} steps · {plan.target_files?.length || 0} target files
              </span>
              {activeStep && (
                <span className="text-cyan-500 font-semibold truncate max-w-[240px]">
                  Running #{activeStep.index}: {activeStep.title}
                </span>
              )}
              {plan.markdown_path && (
                <span className="opacity-75 truncate max-w-[200px]" title={plan.markdown_path}>
                  {plan.markdown_path.split(/[\\/]/).pop()}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5 flex-shrink-0">
          {!isEditing ? (
            <button
              type="button"
              onClick={() => {
                setCollapsed(false)
                setIsEditing(true)
              }}
              className={`px-2 py-1 rounded-lg text-[11px] font-semibold flex items-center gap-1 cursor-pointer border transition ${
                dark
                  ? 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-cyan-300'
                  : 'bg-white hover:bg-violet-50 border-violet-200 text-violet-700'
              }`}
              title="Edit Implementation Plan Steps & Target Files"
            >
              <Pencil size={11} />
              <span>Edit</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={() => setIsEditing(false)}
                className="px-2 py-1 rounded-lg bg-slate-200/80 hover:bg-slate-300/80 text-slate-700 text-[11px] font-medium flex items-center gap-1 cursor-pointer"
              >
                <X size={11} />
                <span>Cancel</span>
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={handleSaveManualEdit}
                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
              >
                <Check size={11} />
                <span>{saving ? 'Saving...' : 'Save'}</span>
              </button>
            </>
          )}

          {isWaitingApproval && !isEditing && (
            <button
              type="button"
              onClick={handleApprove}
              className="px-2.5 py-1 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer shadow-xs"
              title="Approve plan and proceed with execution"
            >
              <Play size={11} />
              <span>Approve &amp; Start</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className={`p-1 rounded-lg cursor-pointer ${mutedText} hover:text-cyan-500`}
            title={collapsed ? 'Expand plan' : 'Collapse plan'}
          >
            {collapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
          </button>

          {onDismiss && (
            <button
              type="button"
              onClick={handleDismissPersisted}
              className={`p-1 rounded-lg cursor-pointer ${mutedText} hover:text-rose-500`}
              title="Dismiss plan"
            >
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      {/* Live Progress Bar */}
      {totalSteps > 0 && (
        <div className={`h-1 w-full ${dark ? 'bg-slate-800' : 'bg-slate-100'}`}>
          <div
            className={`h-full transition-all duration-300 ${
              plan.status === 'completed'
                ? 'bg-emerald-500'
                : activeStep
                ? 'bg-cyan-500'
                : 'bg-violet-500'
            }`}
            style={{ width: `${progressPct}%` }}
          />
        </div>
      )}

      {/* Body */}
      {!collapsed && (
        <div className="p-3.5 space-y-3 text-xs">
          {isEditing ? (
            <>
              <div>
                <label className={`text-[10px] font-bold uppercase tracking-wider block mb-1 ${mutedText}`}>
                  Plan Title
                </label>
                <input
                  type="text"
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  className={`w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none ${
                    dark
                      ? 'bg-slate-900 border-slate-700 text-white focus:border-cyan-500'
                      : 'bg-slate-50 border-slate-200 text-slate-900 focus:border-violet-500'
                  }`}
                />
              </div>

              <div className="space-y-1.5">
                <div className={`text-[10px] font-bold uppercase tracking-wider ${mutedText}`}>
                  Steps ({draftSteps.length})
                </div>
                {draftSteps.map((st, idx) => (
                  <div key={st.id} className="flex items-center gap-1.5">
                    <span className="text-[10px] font-mono text-violet-500 font-bold w-5 text-right">
                      {idx + 1}.
                    </span>
                    <input
                      type="text"
                      value={st.title}
                      onChange={(e) => {
                        const val = e.target.value
                        setDraftSteps((prev) =>
                          prev.map((item, i) => (i === idx ? { ...item, title: val } : item))
                        )
                      }}
                      className={`flex-1 rounded-lg border px-2.5 py-1 text-xs outline-none ${
                        dark
                          ? 'bg-slate-900 border-slate-700 text-white'
                          : 'bg-slate-50 border-slate-200 text-slate-800'
                      }`}
                    />
                    <button
                      type="button"
                      onClick={() => handleMoveStep(idx, -1)}
                      disabled={idx === 0}
                      className="p-1 text-slate-400 hover:text-cyan-500 disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowUp size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleMoveStep(idx, 1)}
                      disabled={idx === draftSteps.length - 1}
                      className="p-1 text-slate-400 hover:text-cyan-500 disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowDown size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setDraftSteps((prev) =>
                          prev.filter((_, i) => i !== idx).map((s, i) => ({ ...s, index: i + 1 }))
                        )
                      }
                      className="p-1 text-slate-400 hover:text-rose-500 cursor-pointer"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}

                <div className="flex items-center gap-1.5 pt-1">
                  <input
                    type="text"
                    value={newStepText}
                    onChange={(e) => setNewStepText(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), handleAddStep())}
                    placeholder="Add new step..."
                    className={`flex-1 rounded-lg border px-2.5 py-1 text-xs outline-none ${
                      dark
                        ? 'bg-slate-900 border-slate-700 text-white'
                        : 'bg-white border-slate-200 text-slate-800'
                    }`}
                  />
                  <button
                    type="button"
                    onClick={handleAddStep}
                    className="px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus size={11} /> Add
                  </button>
                </div>
              </div>

              <div className="space-y-1.5">
                <div className={`text-[10px] font-bold uppercase tracking-wider ${mutedText}`}>
                  Target Files ({draftTargets.length})
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {draftTargets.map((tf) => (
                    <span
                      key={tf}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-cyan-500/15 border border-cyan-500/30 text-cyan-600 dark:text-cyan-300 font-mono text-[10px]"
                    >
                      {tf}
                      <button
                        type="button"
                        onClick={() => setDraftTargets((prev) => prev.filter((x) => x !== tf))}
                        className="hover:text-rose-500 cursor-pointer"
                      >
                        <X size={10} />
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={newTargetText}
                    onChange={(e) => setNewTargetText(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), handleAddTarget())}
                    placeholder="Add target file path (e.g. sam-os/backend/server.py)"
                    className={`flex-1 rounded-lg border px-2.5 py-1 text-xs font-mono outline-none ${
                      dark
                        ? 'bg-slate-900 border-slate-700 text-white'
                        : 'bg-white border-slate-200 text-slate-800'
                    }`}
                  />
                  <button
                    type="button"
                    onClick={handleAddTarget}
                    className="px-2.5 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus size={11} /> Add File
                  </button>
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="space-y-1 max-h-48 overflow-y-auto pr-1">
                {(plan.steps || []).map((st) => {
                  const stStatus = st.status || (st.done ? 'done' : 'pending')
                  const isDone = stStatus === 'done' || st.done
                  const isActive = stStatus === 'in_progress'
                  const isFailed = stStatus === 'failed'
                  const isSkipped = stStatus === 'skipped'
                  return (
                    <div
                      key={st.id}
                      onClick={() => handleToggleStep(st.index)}
                      className={`flex items-start gap-2 rounded-lg px-2 py-1.5 cursor-pointer transition border ${
                        isActive
                          ? dark
                            ? 'bg-cyan-950/50 border-cyan-500/40'
                            : 'bg-cyan-50 border-cyan-200'
                          : isFailed
                          ? dark
                            ? 'bg-rose-950/40 border-rose-500/30'
                            : 'bg-rose-50 border-rose-200'
                          : dark
                          ? 'border-transparent hover:bg-slate-800/70'
                          : 'border-transparent hover:bg-slate-50'
                      }`}
                    >
                      {isActive ? (
                        <Loader2 size={14} className="text-cyan-500 animate-spin mt-0.5 flex-shrink-0" />
                      ) : isDone ? (
                        <CheckCircle2 size={14} className="text-emerald-500 mt-0.5 flex-shrink-0" />
                      ) : isFailed ? (
                        <AlertCircle size={14} className="text-rose-500 mt-0.5 flex-shrink-0" />
                      ) : isSkipped ? (
                        <MinusCircle size={14} className="text-slate-400 mt-0.5 flex-shrink-0" />
                      ) : (
                        <Circle size={14} className="text-violet-400 mt-0.5 flex-shrink-0" />
                      )}
                      <div className={`flex-1 min-w-0 ${isDone || isSkipped ? 'line-through opacity-60' : ''}`}>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-semibold">
                            {st.index}. {st.title}
                          </span>
                          {isActive && (
                            <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-400">
                              In Progress
                            </span>
                          )}
                          {isFailed && (
                            <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-400">
                              Failed
                            </span>
                          )}
                          {isSkipped && (
                            <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-slate-500/20 text-slate-400">
                              Skipped
                            </span>
                          )}
                        </div>
                        {st.description && (
                          <p className={`text-[11px] ${mutedText}`}>{st.description}</p>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>

              {(plan.target_files || []).length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-200/30">
                  <FileCode2 size={12} className="text-cyan-500" />
                  {plan.target_files.map((tf) => (
                    <span
                      key={tf}
                      className={`px-2 py-0.5 rounded font-mono text-[10px] border ${
                        dark
                          ? 'bg-slate-900 border-slate-700 text-cyan-300'
                          : 'bg-slate-50 border-slate-200 text-slate-700'
                      }`}
                    >
                      {tf}
                    </span>
                  ))}
                </div>
              )}

              {/* Quick Voice / Text Edit Ask Bar ("is it ok?" revision helper) */}
              {(onSendVoiceEdit || isWaitingApproval) && (
                <div className="flex items-center gap-1.5 pt-1">
                  <input
                    type="text"
                    value={editInstruction}
                    onChange={(e) => setEditInstruction(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), handleSendRevision())}
                    placeholder={
                      isLiveOpen
                        ? 'Speak changes to SAM or type an edit request here...'
                        : 'Request changes to this plan before approving (e.g. "Change step 2...")...'
                    }
                    className={`flex-1 rounded-lg border px-2.5 py-1 text-[11px] outline-none ${
                      dark
                        ? 'bg-slate-900 border-slate-700 text-white focus:border-cyan-500'
                        : 'bg-slate-50 border-slate-200 text-slate-800 focus:border-violet-500'
                    }`}
                  />
                  <button
                    type="button"
                    disabled={!editInstruction.trim()}
                    onClick={handleSendRevision}
                    className="px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-40 text-white text-[11px] font-semibold cursor-pointer"
                  >
                    {isWaitingApproval ? 'Request Changes' : 'Ask SAM to Edit'}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default ImplementationPlanCard
