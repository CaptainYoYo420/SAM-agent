import React, { useMemo, useState } from 'react'
import { Bot, Check, CheckSquare, MessageCircleQuestion, Send, Square, X } from 'lucide-react'
import { AskUserPromptRequest } from '../types'

const API_BASE = 'http://127.0.0.1:8765'

interface AskUserCardProps {
  prompt: AskUserPromptRequest
  dark?: boolean
  onResolved?: (requestId: string) => void
}

export const AskUserCard: React.FC<AskUserCardProps> = ({
  prompt,
  dark = false,
  onResolved,
}) => {
  const [selectedOptions, setSelectedOptions] = useState<Record<string, string[]>>({})
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const questions = prompt.questions || []
  const isMultiQuestion = questions.length > 1

  const composedAnswers = useMemo(() => {
    const out: Record<string, string | string[]> = {}
    for (const q of questions) {
      const picks = selectedOptions[q.id] || []
      const note = (customInputs[q.id] || '').trim()
      if (q.multi_select) {
        const combined = [...picks]
        if (note && !combined.includes(note)) combined.push(note)
        if (combined.length > 0) out[q.id] = combined
      } else {
        if (picks.length > 0 && note) {
          out[q.id] = `${picks[0]} — ${note}`
        } else if (picks.length > 0) {
          out[q.id] = picks[0]
        } else if (note) {
          out[q.id] = note
        }
      }
    }
    return out
  }, [questions, selectedOptions, customInputs])

  const answeredCount = Object.keys(composedAnswers).length
  const canSubmit = answeredCount > 0 && !submitting

  const toggleOption = (qId: string, option: string, multiSelect?: boolean) => {
    setErrorMsg(null)
    setSelectedOptions((prev) => {
      const cur = prev[qId] || []
      if (multiSelect) {
        return {
          ...prev,
          [qId]: cur.includes(option) ? cur.filter((x) => x !== option) : [...cur, option],
        }
      }
      return {
        ...prev,
        [qId]: cur.includes(option) ? [] : [option],
      }
    })
  }

  const handleSubmit = async () => {
    if (!canSubmit) return
    setSubmitting(true)
    setErrorMsg(null)
    try {
      const res = await fetch(`${API_BASE}/api/ask-user/${encodeURIComponent(prompt.request_id)}/respond`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          answers: composedAnswers,
          cancelled: false,
        }),
      })
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}))
        throw new Error(errData?.detail || `HTTP ${res.status}`)
      }
      onResolved?.(prompt.request_id)
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to send response to SAM backend.')
    } finally {
      setSubmitting(false)
    }
  }

  const handleCancel = async () => {
    if (submitting) return
    setSubmitting(true)
    setErrorMsg(null)
    try {
      await fetch(`${API_BASE}/api/ask-user/${encodeURIComponent(prompt.request_id)}/respond`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers: {}, cancelled: true }),
      })
      onResolved?.(prompt.request_id)
    } catch {
      onResolved?.(prompt.request_id)
    } finally {
      setSubmitting(false)
    }
  }

  const senderBadge = prompt.agent_handle
    ? `${prompt.agent_name || `@${prompt.agent_handle}`} (@${prompt.agent_handle})`
    : 'SAM'

  return (
    <div
      className={`sam-card-enter w-full rounded-2xl border shadow-lg transition-all ${
        dark
          ? 'border-indigo-500/40 bg-[#0F141B]/95 text-slate-100 shadow-black/45'
          : 'border-purple-300/80 bg-white text-stone-900 shadow-purple-500/10'
      }`}
    >
      {/* Card Header */}
      <div
        className={`flex items-center justify-between gap-2 px-4 py-2.5 border-b ${
          dark ? 'border-zinc-800 bg-purple-950/30' : 'border-purple-100 bg-purple-50/70'
        } rounded-t-2xl`}
      >
        <div className="flex items-center gap-2 min-w-0">
          <div
            className={`w-6 h-6 rounded-lg flex items-center justify-center shrink-0 ${
              dark ? 'bg-purple-500/20 text-purple-300' : 'bg-purple-100 text-purple-700'
            }`}
          >
            {prompt.agent_handle ? <Bot className="w-3.5 h-3.5" /> : <MessageCircleQuestion className="w-3.5 h-3.5" />}
          </div>
          <span className="text-[12px] font-semibold truncate">
            {senderBadge} needs your input
          </span>
          {isMultiQuestion && (
            <span
              className={`text-[10px] font-medium px-2 py-0.5 rounded-full shrink-0 ${
                dark ? 'bg-zinc-800 text-purple-300' : 'bg-purple-100 text-purple-700'
              }`}
            >
              {answeredCount}/{questions.length} answered
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={handleCancel}
          disabled={submitting}
          title="Skip / Cancel question"
          className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium transition-colors cursor-pointer ${
            dark
              ? 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800'
              : 'text-stone-500 hover:text-stone-900 hover:bg-stone-100'
          }`}
        >
          <X className="w-3.5 h-3.5" />
          Skip
        </button>
      </div>

      {/* Questions Body */}
      <div className="max-h-[340px] overflow-y-auto px-4 py-3 space-y-3.5">
        {questions.map((q, idx) => {
          const picked = selectedOptions[q.id] || []
          const typed = customInputs[q.id] || ''
          return (
            <div
              key={q.id || `q_${idx}`}
              className={`space-y-2 ${
                idx > 0
                  ? `pt-3 border-t ${dark ? 'border-zinc-800/80' : 'border-stone-200/80'}`
                  : ''
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <p className={`text-[13px] font-medium leading-snug ${dark ? 'text-zinc-100' : 'text-stone-900'}`}>
                  {isMultiQuestion && (
                    <span className={`mr-1.5 font-bold ${dark ? 'text-purple-400' : 'text-purple-600'}`}>
                      Q{idx + 1}.
                    </span>
                  )}
                  {q.question}
                </p>
                {q.multi_select && (
                  <span
                    className={`text-[10px] font-medium px-1.5 py-0.5 rounded shrink-0 ${
                      dark ? 'bg-zinc-800 text-zinc-400' : 'bg-stone-100 text-stone-500'
                    }`}
                  >
                    Multi-select
                  </span>
                )}
              </div>

              {q.options && q.options.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {q.options.map((opt) => {
                    const isSelected = picked.includes(opt)
                    return (
                      <button
                        key={opt}
                        type="button"
                        disabled={submitting}
                        onClick={() => toggleOption(q.id, opt, q.multi_select)}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-[12px] font-medium transition-all cursor-pointer ${
                          isSelected
                            ? dark
                              ? 'border-purple-400 bg-purple-500/25 text-purple-100 shadow-sm'
                              : 'border-purple-600 bg-purple-600 text-white sam-keep-white shadow-sm'
                            : dark
                              ? 'border-zinc-700 bg-zinc-800/80 text-zinc-200 hover:border-purple-400/60 hover:bg-zinc-800'
                              : 'border-stone-200 bg-stone-50 text-stone-800 hover:border-purple-400 hover:bg-purple-50/50'
                        }`}
                      >
                        {q.multi_select ? (
                          isSelected ? (
                            <CheckSquare className="w-3.5 h-3.5 shrink-0" />
                          ) : (
                            <Square className="w-3.5 h-3.5 shrink-0 opacity-60" />
                          )
                        ) : (
                          isSelected && <Check className="w-3.5 h-3.5 shrink-0" />
                        )}
                        <span>{opt}</span>
                      </button>
                    )
                  })}
                </div>
              )}

              <input
                type="text"
                value={typed}
                disabled={submitting}
                onChange={(e) => {
                  setErrorMsg(null)
                  setCustomInputs((prev) => ({ ...prev, [q.id]: e.target.value }))
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    if (!isMultiQuestion || e.metaKey || e.ctrlKey) {
                      e.preventDefault()
                      handleSubmit()
                    }
                  }
                }}
                placeholder={
                  q.options && q.options.length > 0
                    ? 'Or type a custom answer / extra note...'
                    : 'Type your answer...'
                }
                className={`w-full rounded-xl border px-3 py-1.5 text-[12.5px] outline-none transition-colors ${
                  dark
                    ? 'border-zinc-700 bg-zinc-950/70 text-zinc-100 placeholder-zinc-500 focus:border-purple-500'
                    : 'border-stone-200 bg-stone-50/70 text-stone-900 placeholder-stone-400 focus:border-purple-500 focus:bg-white'
                }`}
              />
            </div>
          )
        })}

        {errorMsg && (
          <div
            className={`text-[11.5px] px-3 py-1.5 rounded-lg border ${
              dark
                ? 'border-red-500/40 bg-red-950/40 text-red-300'
                : 'border-red-200 bg-red-50 text-red-700'
            }`}
          >
            {errorMsg}
          </div>
        )}
      </div>

      {/* Footer Actions */}
      <div
        className={`flex items-center justify-between gap-2 px-4 py-2.5 border-t ${
          dark ? 'border-zinc-800 bg-zinc-900/80' : 'border-stone-100 bg-stone-50/80'
        } rounded-b-2xl`}
      >
        <span className={`text-[11px] ${dark ? 'text-zinc-500' : 'text-stone-400'}`}>
          {isMultiQuestion ? 'Ctrl+Enter to submit all answers' : 'Select an option or press Enter to send'}
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCancel}
            disabled={submitting}
            className={`px-3 py-1.5 rounded-xl text-[12px] font-medium border transition-colors cursor-pointer ${
              dark
                ? 'border-zinc-700 text-zinc-300 hover:bg-zinc-800'
                : 'border-stone-200 text-stone-600 hover:bg-stone-100'
            }`}
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleSubmit}
            disabled={!canSubmit}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[12px] font-semibold transition-all cursor-pointer ${
              canSubmit
                ? 'bg-purple-600 text-white sam-keep-white hover:bg-purple-700 shadow-sm'
                : dark
                  ? 'bg-zinc-800 text-zinc-500 cursor-not-allowed'
                  : 'bg-stone-200 text-stone-400 cursor-not-allowed'
            }`}
          >
            <Send className="w-3.5 h-3.5" />
            {submitting
              ? 'Sending...'
              : isMultiQuestion
                ? `Submit Answers (${answeredCount}/${questions.length})`
                : 'Send Answer'}
          </button>
        </div>
      </div>
    </div>
  )
}
