import React, { useState } from 'react'
import {
  ChevronDown,
  Terminal,
  Copy,
  Check,
  Clock,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
  Monitor,
  Bot
} from 'lucide-react'
import { ThinkingLogo } from './ThinkingLogo'
import { ExecutionStep, SubagentLiveTrace } from '../types'
import { formatWorkingDuration } from '../utils/formatDuration'
import { formatThoughtText } from '../utils/formatThoughtText'

export interface ThinkingBlockProps {
  steps?: ExecutionStep[]
  statusHistory?: string[]
  modelThoughts?: string[]
  subagentTraces?: SubagentLiveTrace[]
  activeStatus?: string | null
  totalDuration?: number
  isLive?: boolean
  isDefaultExpanded?: boolean
  variant?: 'light' | 'dark'
}

export const ThinkingBlock: React.FC<ThinkingBlockProps> = ({
  steps = [],
  statusHistory = [],
  modelThoughts = [],
  subagentTraces = [],
  activeStatus,
  totalDuration,
  isLive = false,
  isDefaultExpanded = false,
  variant = 'light',
}) => {
  const isDark = variant === 'dark'
  const [isExpanded, setIsExpanded] = useState<boolean>(isDefaultExpanded)
  const [showToolDetails, setShowToolDetails] = useState<boolean>(false)
  const [copiedStepIndex, setCopiedStepIndex] = useState<number | null>(null)
  const [expandedCodeMap, setExpandedCodeMap] = useState<Record<number, boolean>>({})

  // Assemble sanitized human-readable thoughts (stripping raw slashes, underscores, quotes & brackets)
  const thoughts: string[] = []
  const seenThoughts = new Set<string>()
  const pushThought = (rawTxt: string | null | undefined) => {
    const clean = formatThoughtText(rawTxt)
    if (clean && !seenThoughts.has(clean)) {
      seenThoughts.add(clean)
      thoughts.push(clean)
    }
  }

  for (const mt of modelThoughts) {
    pushThought(mt)
  }

  for (const s of statusHistory) {
    const raw = String(s || '').trim()
    if (raw && !raw.startsWith('■ Execution stopped')) {
      pushThought(raw)
    }
  }

  for (const st of steps) {
    if (st.action) {
      pushThought(st.action)
    }
    if (st.ai_response && st.ai_response.length < 200) {
      pushThought(st.ai_response)
    }
  }

  if (isLive && activeStatus) {
    pushThought(activeStatus)
  }

  if (thoughts.length === 0) {
    thoughts.push(isLive ? 'Analyzing query and planning approach...' : 'Evaluated context and synthesized response.')
  }

  // Merge top-level subagentTraces with any persisted subagent_trace inside steps
  const mergedSubagentsMap = new Map<string, SubagentLiveTrace>()
  for (const st of steps) {
    if (st.subagent_trace?.handle) {
      mergedSubagentsMap.set(st.subagent_trace.handle, st.subagent_trace)
    }
  }
  for (const tr of subagentTraces) {
    if (tr?.handle) {
      mergedSubagentsMap.set(tr.handle, tr)
    }
  }
  const effectiveSubagents = Array.from(mergedSubagentsMap.values())

  // Calculate duration
  const computedDuration =
    totalDuration && totalDuration > 0
      ? totalDuration
      : steps.reduce((acc, s) => acc + (s.duration || 0) + (s.ai_duration || 0), 0)

  // Header display text (sanitized)
  const cleanActiveHeader = formatThoughtText(activeStatus)
  const headerSummaryText = isLive
    ? cleanActiveHeader || thoughts[thoughts.length - 1] || 'Working...'
    : thoughts[thoughts.length - 1] || `Worked for ${formatWorkingDuration(computedDuration)}`

  const handleCopyCode = (code: string, idx: number, e: React.MouseEvent) => {
    e.stopPropagation()
    navigator.clipboard.writeText(code)
    setCopiedStepIndex(idx)
    setTimeout(() => setCopiedStepIndex(null), 2000)
  }

  const toggleCodeExpand = (idx: number, e: React.MouseEvent) => {
    e.stopPropagation()
    setExpandedCodeMap((prev) => ({ ...prev, [idx]: !prev[idx] }))
  }

  return (
    <div className="my-1.5 font-sans select-none">
      {/* 1. Sleek Minimalist Trigger Header */}
      <button
        type="button"
        onClick={() => setIsExpanded(!isExpanded)}
        className={`group flex items-center gap-1.5 text-xs sm:text-[13px] font-medium transition-colors cursor-pointer text-left py-0.5 ${
          isDark
            ? 'text-slate-400 hover:text-cyan-300'
            : 'text-slate-500 hover:text-[#0e7490]'
        }`}
        aria-expanded={isExpanded}
      >
        <ThinkingLogo
          isThinking={false}
          size={14}
          className={`mr-0.5 flex-shrink-0 ${
            isLive
              ? isDark ? 'text-cyan-300' : 'text-[#0e7490]'
              : isDark ? 'text-slate-400 group-hover:text-cyan-300' : 'text-slate-400 group-hover:text-[#0e7490]'
          }`}
        />

        <span
          className={`truncate max-w-[420px] sm:max-w-[540px] ${
            isLive ? 'animate-thinking-shimmer font-semibold' : ''
          }`}
        >
          {headerSummaryText}
        </span>

        {isLive && computedDuration > 0 && (
          <span className={`text-[11px] font-mono ${isDark ? 'text-slate-400' : 'text-slate-400'}`}>
            ({formatWorkingDuration(computedDuration)})
          </span>
        )}

        <ChevronDown
          size={14}
          className={`transition-transform duration-200 flex-shrink-0 ${
            isDark ? 'text-slate-500 group-hover:text-cyan-300' : 'text-slate-400 group-hover:text-[#0e7490]'
          } ${isExpanded ? 'rotate-180' : ''}`}
        />
      </button>

      {/* 2. Expandable Inspect View Box */}
      {isExpanded && (
        <div
          className={`mt-2 border rounded-xl p-3.5 space-y-2.5 shadow-2xs transition-all animate-classic-fade ${
            isDark
              ? 'border-slate-700/80 bg-[#0A101D]/95'
              : 'border-slate-200 bg-slate-50/90'
          }`}
        >
          {/* Header Line: Working for / Worked for */}
          <div
            className={`text-xs font-medium flex items-center justify-between ${
              isDark ? 'text-slate-400' : 'text-slate-500'
            }`}
          >
            <div className="flex items-center gap-1.5">
              <ThinkingLogo isThinking={false} size={14} className={isLive ? 'text-[#0e7490]' : 'text-slate-400'} />
              <span className={isLive ? 'animate-thinking-shimmer font-semibold' : ''}>
                {isLive
                  ? `Working for ${formatWorkingDuration(computedDuration)}`
                  : `Worked for ${formatWorkingDuration(computedDuration)}`}
              </span>
            </div>
            {steps.length > 0 && (
              <span
                className={`text-[0.6875rem] font-mono font-semibold ${
                  isDark ? 'text-cyan-300' : 'text-[#0e7490]'
                }`}
              >
                {steps.length} {steps.length === 1 ? 'action' : 'actions'}
              </span>
            )}
          </div>

          {/* Reasoning thoughts list */}
          <div className="space-y-1.5 pt-0.5">
            {thoughts.map((thought, idx) => (
              <div
                key={idx}
                className={`text-xs sm:text-[0.8125rem] leading-relaxed font-sans whitespace-pre-wrap ${
                  isDark ? 'text-slate-300' : 'text-slate-700'
                }`}
              >
                {thought}
              </div>
            ))}
          </div>

          {/* Live / Persisted Subagent Activity & Thoughts */}
          {effectiveSubagents.length > 0 && (
            <div className={`pt-2 border-t space-y-2 ${isDark ? 'border-slate-800' : 'border-slate-200'}`}>
              {effectiveSubagents.map((sub) => (
                <div
                  key={sub.handle}
                  className={`rounded-xl border p-2.5 space-y-1.5 ${
                    isDark
                      ? 'border-cyan-500/30 bg-slate-900/75'
                      : 'border-cyan-200/80 bg-white'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <div className="flex items-center gap-1.5 font-semibold">
                      <Bot size={13} className="text-[#0e7490]" />
                      <span className={isDark ? 'text-cyan-300' : 'text-[#0e7490]'}>
                        {sub.name || sub.handle}
                      </span>
                      {sub.model && (
                        <span className={`font-mono text-[10px] ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>
                          {sub.model}
                        </span>
                      )}
                    </div>
                    {sub.message && (
                      <span className={`truncate max-w-[260px] text-[10.5px] font-medium ${isLive ? 'animate-thinking-shimmer' : isDark ? 'text-slate-400' : 'text-slate-500'}`}>
                        {formatThoughtText(sub.message)}
                      </span>
                    )}
                  </div>

                  {sub.thoughts && sub.thoughts.length > 0 && (
                    <div className="space-y-1 pl-4">
                      {sub.thoughts.slice(-5).map((th, ti) => (
                        <div
                          key={ti}
                          className={`text-[11.5px] leading-relaxed whitespace-pre-wrap ${
                            isDark ? 'text-slate-300' : 'text-slate-600'
                          }`}
                        >
                          {formatThoughtText(th)}
                        </div>
                      ))}
                    </div>
                  )}

                  {sub.steps && sub.steps.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pl-4 pt-0.5">
                      {sub.steps.slice(-8).map((st, si) => (
                        <span
                          key={si}
                          className={`text-[10px] font-mono ${
                            st.success === false
                              ? 'text-rose-600'
                              : isDark
                              ? 'text-emerald-300'
                              : 'text-emerald-700'
                          }`}
                        >
                          {st.status === 'running' ? '⏳' : st.success === false ? '⚠️' : '✓'}{' '}
                          {formatThoughtText(st.action || st.command || 'step')}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* 3. Optional Tool & Command Inspection */}
          {steps.length > 0 && (
            <div className={`pt-2 border-t ${isDark ? 'border-slate-800' : 'border-slate-200'}`}>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  setShowToolDetails(!showToolDetails)
                }}
                className={`flex items-center gap-1.5 text-[11px] font-mono font-semibold cursor-pointer ${
                  isDark
                    ? 'text-cyan-300 hover:text-cyan-200'
                    : 'text-[#0e7490] hover:text-[#155e75]'
                }`}
              >
                <Terminal size={12} />
                <span>
                  {showToolDetails
                    ? 'Hide tool execution details'
                    : `Inspect action details & terminal output (${steps.length})`}
                </span>
                <ChevronDown
                  size={12}
                  className={`transition-transform duration-200 ${
                    showToolDetails ? 'rotate-180' : ''
                  }`}
                />
              </button>

              {showToolDetails && (
                <div className="mt-3 space-y-3">
                  {steps.map((step, sIdx) => {
                    const hasCode = !!step.code
                    const isCodeExpanded = !!expandedCodeMap[sIdx]
                    const codeLines = (step.code || '').split('\n')
                    const isLongCode = codeLines.length > 8
                    const displayedCode =
                      isLongCode && !isCodeExpanded
                        ? codeLines.slice(0, 6).join('\n') + `\n# ... (+${codeLines.length - 6} more lines)`
                        : step.code

                    const scriptOutput = step.script_response || step.result

                    return (
                      <div
                        key={sIdx}
                        className={`rounded-xl border p-3 space-y-2 text-xs shadow-2xs ${
                          isDark
                            ? 'border-slate-800 bg-slate-900/90'
                            : 'border-slate-200 bg-white'
                        }`}
                      >
                        <div className="flex items-center justify-between flex-wrap gap-1">
                          <div
                            className={`flex items-center gap-1.5 font-bold text-[11px] ${
                              isDark ? 'text-slate-100' : 'text-slate-900'
                            }`}
                          >
                            <span
                              className={`w-5 h-5 rounded-md border flex items-center justify-center text-[10px] font-mono font-bold ${
                                isDark
                                  ? 'bg-cyan-950/70 text-cyan-300 border-cyan-500/40'
                                  : 'bg-cyan-50 text-[#0e7490] border-cyan-200'
                              }`}
                            >
                              {step.step_num || sIdx + 1}
                            </span>
                            <span className={`font-sans ${isDark ? 'text-slate-200' : 'text-slate-800'}`}>
                              {formatThoughtText(step.action)}
                            </span>
                          </div>

                          <div className="flex items-center gap-2 text-[10px] font-mono">
                            {step.duration !== undefined && step.duration > 0 && (
                              <span
                                className={`border px-1.5 py-0.2 rounded font-medium ${
                                  isDark
                                    ? 'bg-slate-800 text-slate-300 border-slate-700'
                                    : 'bg-slate-100 text-slate-600 border-slate-200'
                                }`}
                              >
                                ⚡ {step.duration.toFixed(1)}s
                              </span>
                            )}
                            <span
                              className={`px-1.5 py-0.2 rounded font-semibold border ${
                                step.success !== false
                                  ? isDark
                                    ? 'bg-emerald-950/60 text-emerald-300 border-emerald-500/40'
                                    : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                  : isDark
                                    ? 'bg-amber-950/60 text-amber-300 border-amber-500/40'
                                    : 'bg-amber-50 text-amber-700 border-amber-200'
                              }`}
                            >
                              {step.success !== false ? 'COMPLETED' : 'WARNING'}
                            </span>
                          </div>
                        </div>

                        {/* Command Code Box */}
                        {hasCode && (
                          <div className="rounded-lg overflow-hidden border border-slate-800 bg-[#0F172A] text-slate-200 shadow-xs font-mono text-[11px]">
                            <div className="flex items-center justify-between px-3 py-1.5 bg-slate-800/80 border-b border-slate-700 text-[10px] text-slate-400">
                              <div className="flex items-center gap-1.5">
                                <Terminal size={11} className="text-[#0e7490]" />
                                <span className="font-bold text-slate-300">
                                  {step.command || 'terminal_command'}
                                </span>
                              </div>

                              <div className="flex items-center gap-2">
                                {isLongCode && (
                                  <button
                                    type="button"
                                    onClick={(e) => toggleCodeExpand(sIdx, e)}
                                    className="hover:text-white transition cursor-pointer text-cyan-300 text-[10px]"
                                  >
                                    {isCodeExpanded ? 'Show less' : 'Expand full'}
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={(e) => handleCopyCode(step.code!, sIdx, e)}
                                  className="flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-700 hover:bg-slate-600 transition cursor-pointer text-slate-200"
                                  title="Copy command"
                                >
                                  {copiedStepIndex === sIdx ? (
                                    <>
                                      <Check size={10} className="text-emerald-400" />
                                      <span className="text-emerald-400">Copied</span>
                                    </>
                                  ) : (
                                    <>
                                      <Copy size={10} />
                                      <span>Copy</span>
                                    </>
                                  )}
                                </button>
                              </div>
                            </div>

                            <pre className="p-2.5 overflow-x-auto text-[10.5px] leading-relaxed text-slate-200 max-h-48">
                              <code>{displayedCode}</code>
                            </pre>
                          </div>
                        )}

                        {/* Subprocess Output */}
                        {scriptOutput && (
                          <div
                            className={`p-2.5 rounded-lg border text-[11px] font-mono whitespace-pre-wrap break-words ${
                              isDark
                                ? 'bg-slate-950/90 border-slate-800 text-slate-300'
                                : 'bg-slate-50 border-slate-200 text-slate-800'
                            }`}
                          >
                            <div
                              className={`text-[10px] font-bold uppercase tracking-wider mb-1 flex items-center justify-between ${
                                isDark ? 'text-slate-400' : 'text-slate-500'
                              }`}
                            >
                              <span className="flex items-center gap-1.5">
                                <Monitor size={11} className="text-emerald-500" />
                                <span>Output</span>
                              </span>
                            </div>
                            <div>{scriptOutput}</div>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default ThinkingBlock
