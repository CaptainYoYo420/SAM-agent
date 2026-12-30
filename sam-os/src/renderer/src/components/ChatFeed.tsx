import React, { useRef, useEffect, useState } from 'react'
import {
  Play,
  AlertTriangle,
  RotateCcw,
  RotateCw,
  Pencil,
  Trash2,
  Check,
  X,
  Copy,
  Eye,
  FileCode,
} from 'lucide-react'
import { ChatMessage, ExecutionStep, SubagentLiveTrace } from '../types'
import ThinkingBlock from './ThinkingBlock'
import ThinkingLogo from './ThinkingLogo'
import MarkdownRenderer from './MarkdownRenderer'
import PdfReportCard from './PdfReportCard'
import { cleanMessageText } from '../utils/cleanMessage'
import { formatWorkingDuration } from '../utils/formatDuration'
import { useSamTheme } from '../utils/samTheme'

interface ChatFeedProps {
  messages: ChatMessage[]
  isLoading: boolean
  currentStatus?: string | null
  liveSteps?: ExecutionStep[]
  liveStatusHistory?: string[]
  liveModelThoughts?: string[]
  liveSubagentTraces?: SubagentLiveTrace[]
  onSendMessage: (text: string) => void
  onRetryMessage?: (msg: ChatMessage, mode: 'retry' | 'continue') => void
  onEditMessage?: (msgId: string, newText: string, resendAfterEdit?: boolean) => void
  onDeleteMessage?: (msgId: string) => void
  onResendMessage?: (msg: ChatMessage) => void
}

function formatTime(date: Date): string {
  const hours = date.getHours()
  const minutes = date.getMinutes()
  const ampm = hours >= 12 ? 'PM' : 'AM'
  const h = hours % 12 || 12
  const m = minutes.toString().padStart(2, '0')
  return `${h}:${m} ${ampm}`
}

const ARTIFACT_EXT_RE =
  /\.(?:pdf|xlsx|xlsm|csv|docx|pptx|mp4|webm|mov|mp3|wav|ogg|png|jpe?g|webp|svg|html?|py|tsx?|jsx?|json|md)$/i

function extractArtifactPaths(text: string, steps?: ExecutionStep[]): string[] {
  const found = new Set<string>()
  const addIfArtifact = (raw: string) => {
    let clean = (raw || '').trim()
    if (/^file:\/\/\/[A-Za-z]:/i.test(clean)) {
      clean = clean.slice(8)
    } else if (clean.startsWith('file://localhost/')) {
      clean = clean.slice(16)
    } else if (/^file:\/\//i.test(clean)) {
      clean = clean.slice(7)
    }
    try {
      clean = decodeURIComponent(clean)
    } catch {}
    clean = clean.replace(/[),.;:`'"]+$/, '')
    if ((clean.startsWith('/') || /^[A-Za-z]:[\\/]/.test(clean)) && ARTIFACT_EXT_RE.test(clean)) {
      found.add(clean)
    }
  }

  const mdLinkRegex = /\[[^\]]+\]\((?:file:\/\/)?([^)]+)\)/gi
  let m: RegExpExecArray | null
  while ((m = mdLinkRegex.exec(text || '')) !== null) {
    if (m[1]) addIfArtifact(m[1])
  }

  const barePattern = /(?:^|[\s"'(`])((?:file:\/\/)?(?:\/|[A-Za-z]:[\\/])[^\s"'`),;:`]+\.[a-zA-Z0-9]{2,5})/gi
  while ((m = barePattern.exec(text || '')) !== null) {
    if (m[1]) addIfArtifact(m[1])
  }

  if (steps) {
    for (const s of steps) {
      const stepAny = s as any
      const txtBlob = `${stepAny.result || ''} ${stepAny.remarks || ''} ${stepAny.output || ''} ${stepAny.command || ''}`
      const stepRe = /(?:^|[\s"'(`])((?:file:\/\/)?(?:\/|[A-Za-z]:[\\/])[^\s"'`),;:`]+\.[a-zA-Z0-9]{2,5})/gi
      let sm: RegExpExecArray | null
      while ((sm = stepRe.exec(txtBlob)) !== null) {
        if (sm[1]) addIfArtifact(sm[1])
      }
    }
  }

  return Array.from(found)
}

function extractPdfPaths(text: string, steps?: ExecutionStep[]): string[] {
  return extractArtifactPaths(text, steps).filter((p) => p.toLowerCase().endsWith('.pdf'))
}

const ChatFeed: React.FC<ChatFeedProps> = ({
  messages,
  isLoading,
  currentStatus,
  liveSteps = [],
  liveStatusHistory = [],
  liveModelThoughts = [],
  liveSubagentTraces = [],
  onSendMessage,
  onRetryMessage,
  onEditMessage,
  onDeleteMessage,
  onResendMessage,
}) => {
  const { isLight } = useSamTheme()
  const isDark = !isLight
  const bottomRef = useRef<HTMLDivElement>(null)
  const [elapsedTime, setElapsedTime] = useState<number>(0)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editDraft, setEditDraft] = useState<string>('')
  const [copiedId, setCopiedId] = useState<string | null>(null)

  useEffect(() => {
    if (!isLoading) {
      setElapsedTime(0)
      return
    }
    const start = Date.now()
    const timer = setInterval(() => {
      setElapsedTime(Math.floor((Date.now() - start) / 1000))
    }, 1000)
    return () => clearInterval(timer)
  }, [isLoading])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isLoading, currentStatus, liveSteps])

  const handleStartEdit = (msg: ChatMessage) => {
    if (isLoading) return
    setEditingId(msg.id)
    setEditDraft(cleanMessageText(msg.text))
  }

  const handleCancelEdit = () => {
    setEditingId(null)
    setEditDraft('')
  }

  const handleSaveEdit = (msg: ChatMessage, resend: boolean) => {
    const trimmed = editDraft.trim()
    if (!trimmed) return
    onEditMessage?.(msg.id, trimmed, resend)
    setEditingId(null)
    setEditDraft('')
  }

  const handleCopy = async (msg: ChatMessage) => {
    try {
      await navigator.clipboard.writeText(cleanMessageText(msg.text))
      setCopiedId(msg.id)
      setTimeout(() => setCopiedId((prev) => (prev === msg.id ? null : prev)), 1500)
    } catch {}
  }

  return (
    <div className={`flex-1 overflow-y-auto px-4 sm:px-6 py-4 transition-colors ${isDark ? 'bg-[#070B12]' : 'bg-slate-50'}`}>
      <div className="max-w-4xl mx-auto space-y-4">
        {(() => {
          const seenKeys = new Set<string>()
          return messages.map((msg, index) => {
            const hasSteps = Boolean(msg.steps && msg.steps.length > 0)
            const cleanText = cleanMessageText(msg.text)
            const isGreeting = msg.id === 'greeting-1'
            const isErrorMsg = Boolean(
              msg.isError || (msg.role === 'sam' && cleanText.trim().startsWith('⚠️'))
            )
            const isEditing = editingId === msg.id
            const rawKey = msg.id || `msg-${index}`
            const uniqueKey = seenKeys.has(rawKey) ? `${rawKey}__${index}` : rawKey
            seenKeys.add(uniqueKey)

            return (
              <React.Fragment key={uniqueKey}>
              {msg.role === 'sam' ? (
                <div className="group flex flex-col items-start animate-classic-fade">
                  <div
                    className={`rounded-2xl shadow-2xs max-w-[92%] sm:max-w-[88%] p-4 space-y-2.5 border transition-colors ${
                      isErrorMsg
                        ? isDark
                          ? 'bg-[#0F141B] border-rose-500/45 ring-1 ring-rose-500/15'
                          : 'bg-white border-rose-300/90 ring-1 ring-rose-500/10'
                        : isGreeting
                          ? isDark
                            ? 'bg-gradient-to-br from-[#0F141B] via-[#0F141B] to-cyan-950/35 border-cyan-500/35'
                            : 'bg-gradient-to-br from-white via-white to-cyan-50/40 border-cyan-200/80'
                          : isDark
                            ? 'bg-[#0F141B] border-slate-800'
                            : 'bg-white border-slate-200/80'
                    }`}
                  >
                    <div className={`font-bold text-sm flex items-center justify-between gap-2 ${isDark ? 'text-cyan-300' : 'text-[#0e7490]'}`}>
                      <div className="flex items-center gap-2 min-w-0">
                        <ThinkingLogo isThinking={Boolean(msg.isDelegatedRunning)} size={18} />
                        <span>SAM</span>
                        {msg.isDelegatedRunning && (
                          <span className="text-[0.625rem] font-mono font-semibold px-1.5 py-0.5 rounded border bg-cyan-500/15 border-cyan-400/40 text-cyan-300 animate-pulse">
                            Running (Live handoff)
                          </span>
                        )}
                        {msg.activeModelUsed && (
                          <span
                            className={`text-[0.625rem] font-mono font-normal px-1.5 py-0.5 rounded border truncate ${
                              isDark
                                ? 'bg-[#181C23] border-slate-700/80 text-slate-300'
                                : 'bg-slate-50 border-slate-200 text-slate-400'
                            }`}
                          >
                            {msg.activeModelUsed}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2.5 flex-shrink-0">
                        {!isGreeting && (() => {
                          const finalDuration =
                            msg.thinkingDuration && msg.thinkingDuration > 0
                              ? msg.thinkingDuration
                              : (msg.steps || []).reduce(
                                  (acc, s) => acc + (s.duration || 0) + (s.ai_duration || 0),
                                  0
                                )
                          if (finalDuration <= 0) return null
                          return (
                            <span className={`text-[0.6875rem] font-mono font-semibold ${isDark ? 'text-cyan-200' : 'text-[#164e63]'}`}>
                              Worked for {formatWorkingDuration(finalDuration)}
                            </span>
                          )
                        })()}
                        {hasSteps && (
                          <span className={`text-[0.6875rem] font-mono font-semibold ${isDark ? 'text-cyan-300' : 'text-[#0e7490]'}`}>
                            {msg.steps?.length} {msg.steps?.length === 1 ? 'action' : 'actions'}
                          </span>
                        )}
                      </div>
                    </div>

                    {(hasSteps ||
                      msg.isDelegatedRunning ||
                      (msg.statusHistory && msg.statusHistory.length > 0) ||
                      (msg.modelThoughts && msg.modelThoughts.length > 0) ||
                      (msg.subagentTraces && msg.subagentTraces.length > 0) ||
                      (msg.thinkingDuration && msg.thinkingDuration > 0)) && (
                      <ThinkingBlock
                        steps={msg.steps || []}
                        statusHistory={msg.statusHistory || []}
                        modelThoughts={msg.modelThoughts || []}
                        subagentTraces={msg.subagentTraces || []}
                        totalDuration={msg.thinkingDuration}
                        isDefaultExpanded={Boolean(msg.isDelegatedRunning)}
                        variant={isDark ? 'dark' : 'light'}
                      />
                    )}

                    <MarkdownRenderer content={cleanText} variant={isDark ? 'dark' : 'light'} />

                    {isErrorMsg && onRetryMessage && (
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 mt-1 border-t border-rose-100">
                        <div className="flex items-center gap-1.5 text-[11px] text-rose-700 font-medium">
                          <AlertTriangle size={13} className="text-rose-500 flex-shrink-0" />
                          <span>
                            {msg.failedAttempts && msg.failedAttempts.length > 1
                              ? `All ${msg.failedAttempts.length} models in sequence failed.`
                              : 'Model request failed. You can retry or continue.'}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {hasSteps && (
                            <button
                              type="button"
                              disabled={isLoading}
                              onClick={() => onRetryMessage(msg, 'continue')}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0e7490] hover:bg-[#155e75] disabled:opacity-45 text-white text-xs font-semibold transition cursor-pointer shadow-2xs btn-tactile"
                            >
                              <Play size={11} />
                              <span>Continue</span>
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={isLoading}
                            onClick={() => onRetryMessage(msg, 'retry')}
                            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition cursor-pointer btn-tactile disabled:opacity-45 ${
                              hasSteps
                                ? 'bg-white hover:bg-slate-50 text-slate-700 border border-slate-200'
                                : 'bg-rose-600 hover:bg-rose-700 text-white shadow-2xs'
                            }`}
                          >
                            <RotateCcw size={11} />
                            <span>Retry</span>
                          </button>
                        </div>
                      </div>
                    )}

                    {extractPdfPaths(msg.text, msg.steps).map((pdfPath) => (
                      <PdfReportCard key={pdfPath} filePath={pdfPath} />
                    ))}

                    {(() => {
                      const otherArtifacts = extractArtifactPaths(msg.text, msg.steps).filter(
                        (p) => !p.toLowerCase().endsWith('.pdf')
                      )
                      if (otherArtifacts.length === 0) return null
                      return (
                        <div className="flex flex-wrap items-center gap-1.5 pt-1.5">
                          {otherArtifacts.map((artPath) => {
                            const fname = artPath.split('/').pop() || artPath
                            return (
                              <button
                                key={artPath}
                                type="button"
                                onClick={() =>
                                  window.dispatchEvent(
                                    new CustomEvent('sam:open-artifact', { detail: { path: artPath } })
                                  )
                                }
                                title={`Preview ${artPath} in panel`}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition cursor-pointer btn-tactile ${
                                  isDark
                                    ? 'bg-slate-900/90 border-cyan-500/40 text-cyan-200 hover:bg-cyan-950/60'
                                    : 'bg-cyan-50/80 border-cyan-200 text-[#0e7490] hover:bg-cyan-100'
                                }`}
                              >
                                <FileCode size={12} />
                                <span className="truncate max-w-[200px]">{fname}</span>
                                <Eye size={11} className="opacity-75" />
                              </button>
                            )
                          })}
                        </div>
                      )
                    })()}

                    <div className="text-[0.625rem] text-slate-400 text-right mt-1 font-mono">
                      {formatTime(msg.timestamp)}
                    </div>
                  </div>

                  {/* Gemini-style Action Toolbar below SAM reply */}
                  {!isGreeting && (
                    <div className="flex items-center gap-1 mt-1 px-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity duration-150">
                      <button
                        type="button"
                        onClick={() => handleCopy(msg)}
                        title="Copy response"
                        className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent transition cursor-pointer ${
                          isDark
                            ? 'text-slate-400 hover:text-slate-100 hover:bg-[#181C23] hover:border-slate-700/80'
                            : 'text-slate-500 hover:text-slate-800 hover:bg-white hover:border-slate-200'
                        }`}
                      >
                        {copiedId === msg.id ? (
                          <Check size={12} className="text-emerald-500" />
                        ) : (
                          <Copy size={12} />
                        )}
                        <span>{copiedId === msg.id ? 'Copied' : 'Copy'}</span>
                      </button>

                      {onResendMessage && (
                        <button
                          type="button"
                          disabled={isLoading}
                          onClick={() => onResendMessage(msg)}
                          title="Regenerate / Resend this turn"
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent disabled:opacity-40 transition cursor-pointer ${
                            isDark
                              ? 'text-slate-400 hover:text-cyan-300 hover:bg-[#181C23] hover:border-slate-700/80'
                              : 'text-slate-500 hover:text-[#0e7490] hover:bg-white hover:border-slate-200'
                          }`}
                        >
                          <RotateCw size={12} />
                          <span>Resend</span>
                        </button>
                      )}

                      {onDeleteMessage && (
                        <button
                          type="button"
                          disabled={isLoading}
                          onClick={() => onDeleteMessage(msg.id)}
                          title="Delete this message"
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent disabled:opacity-40 transition cursor-pointer ${
                            isDark
                              ? 'text-slate-400 hover:text-rose-300 hover:bg-rose-950/40 hover:border-rose-500/30'
                              : 'text-slate-500 hover:text-rose-600 hover:bg-rose-50 hover:border-rose-200'
                          }`}
                        >
                          <Trash2 size={12} />
                          <span>Delete</span>
                        </button>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="group flex flex-col items-end animate-classic-fade">
                  {isEditing ? (
                    <div className="w-full max-w-[82%] bg-white border-2 border-[#0e7490] rounded-2xl p-3 shadow-sm space-y-2.5">
                      <textarea
                        value={editDraft}
                        onChange={(e) => setEditDraft(e.target.value)}
                        rows={3}
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') {
                            e.preventDefault()
                            handleCancelEdit()
                          } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                            e.preventDefault()
                            handleSaveEdit(msg, true)
                          }
                        }}
                        className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm text-slate-800 outline-none focus:bg-white focus:border-[#0e7490] resize-y"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[10px] text-slate-400">
                          Editing updates history &amp; resends from here
                        </span>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={handleCancelEdit}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium cursor-pointer transition"
                          >
                            <X size={12} />
                            <span>Cancel</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleSaveEdit(msg, false)}
                            disabled={!editDraft.trim()}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 text-xs font-medium cursor-pointer transition disabled:opacity-40"
                          >
                            <Check size={12} />
                            <span>Save</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleSaveEdit(msg, true)}
                            disabled={!editDraft.trim() || isLoading}
                            className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-xs font-semibold cursor-pointer transition shadow-2xs disabled:opacity-40"
                          >
                            <RotateCw size={12} />
                            <span>Update &amp; Resend</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      <div className="bg-[#0e7490] text-white sam-keep-white rounded-2xl rounded-tr-xs p-3.5 max-w-[82%] shadow-xs">
                        <div className="text-white sam-keep-white text-sm leading-relaxed whitespace-pre-wrap">
                          {cleanText}
                        </div>
                        <div className="text-[0.625rem] text-cyan-100/85 sam-keep-white text-right mt-1 font-mono">
                          {formatTime(msg.timestamp)}
                        </div>
                      </div>

                      {/* Gemini-style Action Toolbar below User message */}
                      <div className="flex items-center gap-1 mt-1 px-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity duration-150">
                        {onEditMessage && (
                          <button
                            type="button"
                            disabled={isLoading}
                            onClick={() => handleStartEdit(msg)}
                            title="Edit message"
                            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent disabled:opacity-40 transition cursor-pointer ${
                              isDark
                                ? 'text-slate-400 hover:text-cyan-300 hover:bg-[#181C23] hover:border-slate-700/80'
                                : 'text-slate-500 hover:text-[#0e7490] hover:bg-white hover:border-slate-200'
                            }`}
                          >
                            <Pencil size={12} />
                            <span>Edit</span>
                          </button>
                        )}

                        {onResendMessage && (
                          <button
                            type="button"
                            disabled={isLoading}
                            onClick={() => onResendMessage(msg)}
                            title="Resend message"
                            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent disabled:opacity-40 transition cursor-pointer ${
                              isDark
                                ? 'text-slate-400 hover:text-cyan-300 hover:bg-[#181C23] hover:border-slate-700/80'
                                : 'text-slate-500 hover:text-[#0e7490] hover:bg-white hover:border-slate-200'
                            }`}
                          >
                            <RotateCw size={12} />
                            <span>Resend</span>
                          </button>
                        )}

                        {onDeleteMessage && (
                          <button
                            type="button"
                            disabled={isLoading}
                            onClick={() => onDeleteMessage(msg.id)}
                            title="Delete message"
                            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[0.6875rem] border border-transparent disabled:opacity-40 transition cursor-pointer ${
                              isDark
                                ? 'text-slate-400 hover:text-rose-300 hover:bg-rose-950/40 hover:border-rose-500/30'
                                : 'text-slate-500 hover:text-rose-600 hover:bg-rose-50 hover:border-rose-200'
                            }`}
                          >
                            <Trash2 size={12} />
                            <span>Delete</span>
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </div>
              )}

              </React.Fragment>
            )
          })
        })()}

        {isLoading && (
          <div className="flex justify-start sam-card-enter">
            <div
              className={`rounded-2xl shadow-sm border max-w-[92%] sm:max-w-[88%] overflow-hidden ring-1 transition-colors ${
                isDark
                  ? 'bg-[#0F141B] border-cyan-500/35 ring-cyan-500/15'
                  : 'bg-white border-cyan-200/90 ring-cyan-500/10'
              }`}
            >
              <div className="h-0.5 w-full sam-shimmer-line" />
              <div className="p-4 space-y-2.5">
                <div className={`font-bold text-sm flex items-center justify-between gap-3 ${isDark ? 'text-cyan-300' : 'text-[#0e7490]'}`}>
                  <div className="flex items-center gap-2">
                    <ThinkingLogo isThinking={true} size={18} />
                    <span>SAM</span>
                  </div>
                  <span className="animate-thinking-shimmer font-mono text-[0.6875rem] font-bold">
                    Working for {formatWorkingDuration(elapsedTime)}
                  </span>
                </div>
                <ThinkingBlock
                  isLive={true}
                  activeStatus={currentStatus}
                  statusHistory={liveStatusHistory}
                  modelThoughts={liveModelThoughts}
                  subagentTraces={liveSubagentTraces}
                  steps={liveSteps}
                  totalDuration={elapsedTime}
                  isDefaultExpanded={liveSubagentTraces.length > 0}
                  variant={isDark ? 'dark' : 'light'}
                />
              </div>
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  )
}

export default ChatFeed
