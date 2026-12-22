import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Bot,
  ChevronDown,
  ChevronRight,
  Clock,
  Globe,
  MessageSquare,
  RefreshCw,
  Search,
  Trash2,
  Workflow,
} from 'lucide-react'
import { formatThoughtText } from '../../utils/formatThoughtText'
import { useSamTheme } from '../../utils/samTheme'

interface SystemLogEntry {
  id: string
  timestamp: number
  iso_time?: string
  category: 'api_request' | 'chat' | 'subagent' | 'workflow' | 'error' | string
  level: 'info' | 'success' | 'warning' | 'error' | string
  source: string
  title: string
  status?: string
  duration_ms?: number | null
  details?: Record<string, any>
}

interface SystemLogCounts {
  all: number
  api_request: number
  chat: number
  subagent: number
  workflow: number
  error: number
}

const API_BASE = 'http://127.0.0.1:8765'

function formatTimestamp(ts: number): string {
  try {
    const d = new Date(ts * 1000)
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
  } catch {
    return ''
  }
}

export const SystemLogsPanel: React.FC = () => {
  const { isLight } = useSamTheme()
  const [logs, setLogs] = useState<SystemLogEntry[]>([])
  const [counts, setCounts] = useState<SystemLogCounts>({
    all: 0,
    api_request: 0,
    chat: 0,
    subagent: 0,
    workflow: 0,
    error: 0,
  })
  const [category, setCategory] = useState<string>('all')
  const [search, setSearch] = useState<string>('')
  const [loading, setLoading] = useState<boolean>(false)
  const [liveTail, setLiveTail] = useState<boolean>(true)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const fetchLogs = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const res = await fetch(`${API_BASE}/api/system-logs?limit=100&category=all`)
      const data = await res.json()
      setLogs(Array.isArray(data?.logs) ? data.logs : [])
      if (data?.counts) {
        setCounts(data.counts)
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Unable to load system logs')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchLogs()
  }, [fetchLogs])

  // Subscribe to real-time log updates pushed over LiveEventHub SSE
  useEffect(() => {
    if (!liveTail) return
    let es: EventSource | null = null
    try {
      es = new EventSource(`${API_BASE}/live/events`)
      es.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg?.type === 'system_log_added' && msg?.log) {
            const incoming = msg.log as SystemLogEntry
            setLogs((prev) => {
              if (prev.some((x) => x.id === incoming.id)) return prev
              return [incoming, ...prev].slice(0, 100)
            })
            setCounts((prev) => {
              const cat = incoming.category as keyof SystemLogCounts
              const isErr = incoming.level === 'error' || incoming.category === 'error'
              return {
                ...prev,
                all: Math.min(100, (prev.all || 0) + 1),
                ...(cat in prev && cat !== 'all' ? { [cat]: (prev[cat] || 0) + 1 } : {}),
                error: isErr ? (prev.error || 0) + 1 : prev.error,
              }
            })
          } else if (msg?.type === 'system_logs_cleared') {
            setLogs([])
            setCounts({ all: 0, api_request: 0, chat: 0, subagent: 0, workflow: 0, error: 0 })
          }
        } catch {}
      }
    } catch {}
    return () => {
      try {
        es?.close()
      } catch {}
    }
  }, [liveTail])

  const handleClearLogs = async () => {
    try {
      await fetch(`${API_BASE}/api/system-logs`, { method: 'DELETE' })
      setLogs([])
      setCounts({ all: 0, api_request: 0, chat: 0, subagent: 0, workflow: 0, error: 0 })
      setExpandedId(null)
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to clear logs')
    }
  }

  const filteredLogs = useMemo(() => {
    const q = search.trim().toLowerCase()
    return logs.filter((row) => {
      if (category !== 'all') {
        if (category === 'error') {
          if (row.level !== 'error' && row.category !== 'error') return false
        } else if (row.category !== category) {
          return false
        }
      }
      if (q) {
        const hay = `${row.source} ${row.title} ${row.status || ''} ${JSON.stringify(row.details || {})}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [logs, category, search])

  const categoryIcon = (cat: string) => {
    if (cat === 'api_request') return <Globe size={13} className="text-sky-500" />
    if (cat === 'chat') return <MessageSquare size={13} className="text-emerald-500" />
    if (cat === 'subagent') return <Bot size={13} className="text-violet-500" />
    if (cat === 'workflow') return <Workflow size={13} className="text-cyan-500" />
    return <AlertTriangle size={13} className="text-rose-500" />
  }

  const levelBadge = (level: string) => {
    if (level === 'error') {
      return isLight
        ? 'bg-rose-50 text-rose-700 border-rose-200'
        : 'bg-rose-950/60 text-rose-300 border-rose-500/40'
    }
    if (level === 'warning') {
      return isLight
        ? 'bg-amber-50 text-amber-700 border-amber-200'
        : 'bg-amber-950/60 text-amber-300 border-amber-500/40'
    }
    if (level === 'success') {
      return isLight
        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
        : 'bg-emerald-950/60 text-emerald-300 border-emerald-500/40'
    }
    return isLight
      ? 'bg-sky-50 text-sky-700 border-sky-200'
      : 'bg-sky-950/60 text-sky-300 border-sky-500/40'
  }

  const tabs: Array<{ id: keyof SystemLogCounts; label: string }> = [
    { id: 'all', label: 'All Logs' },
    { id: 'api_request', label: 'API Requests' },
    { id: 'chat', label: 'Chats' },
    { id: 'subagent', label: 'Subagents' },
    { id: 'error', label: 'Errors' },
  ]

  return (
    <div
      className={`flex-1 flex flex-col overflow-hidden ${
        isLight ? 'bg-slate-50 text-slate-900' : 'bg-[#080C14] text-slate-100'
      }`}
    >
      {/* Top Header & Controls */}
      <div
        className={`px-5 py-3.5 border-b flex flex-wrap items-center justify-between gap-3 ${
          isLight ? 'bg-white border-slate-200' : 'bg-[#0D1322] border-gray-800'
        }`}
      >
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-sky-500 to-indigo-600 flex items-center justify-center text-white shadow-sm">
            <Activity size={16} />
          </div>
          <div>
            <h2 className="text-sm font-bold flex items-center gap-2">
              <span>System Activity Logs</span>
              <span
                className={`text-[10px] font-mono px-2 py-0.5 rounded-full border ${
                  isLight
                    ? 'bg-slate-100 border-slate-200 text-slate-600'
                    : 'bg-gray-900 border-gray-700 text-gray-300'
                }`}
              >
                Last {logs.length} / 100
              </span>
            </h2>
            <p className={`text-[11px] ${isLight ? 'text-slate-500' : 'text-gray-400'}`}>
              Live API requests, Main SAM &amp; Channel chats, subagent work logs, and SAM-inspectable telemetry
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="relative">
            <Search
              size={13}
              className={`absolute left-2.5 top-1/2 -translate-y-1/2 ${
                isLight ? 'text-slate-400' : 'text-gray-500'
              }`}
            />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search URL, subagent, chat, error..."
              className={`pl-8 pr-3 py-1.5 rounded-lg border text-xs outline-none w-60 ${
                isLight
                  ? 'bg-slate-50 border-slate-200 text-slate-800 focus:border-cyan-500'
                  : 'bg-gray-900 border-gray-700 text-white focus:border-cyan-500'
              }`}
            />
          </div>

          <button
            type="button"
            onClick={() => setLiveTail((v) => !v)}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition ${
              liveTail
                ? isLight
                  ? 'bg-emerald-50 border-emerald-300 text-emerald-700'
                  : 'bg-emerald-950/60 border-emerald-500/40 text-emerald-300'
                : isLight
                ? 'bg-slate-100 border-slate-200 text-slate-600'
                : 'bg-gray-900 border-gray-700 text-gray-400'
            }`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${liveTail ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400'}`} />
            <span>{liveTail ? 'Live' : 'Paused'}</span>
          </button>

          <button
            type="button"
            onClick={fetchLogs}
            disabled={loading}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition ${
              isLight
                ? 'bg-white border-slate-200 hover:bg-slate-50 text-slate-700'
                : 'bg-gray-900 border-gray-700 hover:bg-gray-800 text-gray-200'
            }`}
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            <span>Refresh</span>
          </button>

          <button
            type="button"
            onClick={handleClearLogs}
            className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition ${
              isLight
                ? 'bg-rose-50 border-rose-200 hover:bg-rose-100 text-rose-700'
                : 'bg-rose-950/40 border-rose-500/30 hover:bg-rose-900/50 text-rose-300'
            }`}
          >
            <Trash2 size={12} />
            <span>Clear</span>
          </button>
        </div>
      </div>

      {/* Category Filter Strip */}
      <div
        className={`px-5 py-2 border-b flex items-center gap-1.5 overflow-x-auto ${
          isLight ? 'bg-slate-100/70 border-slate-200' : 'bg-[#0B101D] border-gray-800/80'
        }`}
      >
        {tabs.map((t) => {
          const active = category === t.id
          const count = counts[t.id] ?? 0
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setCategory(t.id)}
              className={`px-3 py-1 rounded-lg text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition whitespace-nowrap ${
                active
                  ? 'bg-[#0e7490] text-white shadow-xs sam-keep-white'
                  : isLight
                  ? 'text-slate-600 hover:bg-white'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/70'
              }`}
            >
              <span>{t.label}</span>
              <span
                className={`text-[10px] font-mono px-1.5 py-0.2 rounded-full ${
                  active
                    ? 'bg-white/20 text-white'
                    : isLight
                    ? 'bg-slate-200 text-slate-700'
                    : 'bg-gray-800 text-gray-300'
                }`}
              >
                {count}
              </span>
            </button>
          )
        })}
      </div>

      {/* Log Stream Table / List */}
      <div className="flex-1 overflow-y-auto p-4 space-y-2">
        {errorMsg && (
          <div className="p-3 rounded-xl border border-rose-400/50 bg-rose-950/40 text-xs text-rose-300 flex items-center gap-2">
            <AlertTriangle size={14} />
            <span>{errorMsg}</span>
          </div>
        )}

        {filteredLogs.length === 0 ? (
          <div
            className={`h-full min-h-[260px] flex flex-col items-center justify-center text-xs ${
              isLight ? 'text-slate-400' : 'text-gray-500'
            }`}
          >
            <Activity size={28} className="opacity-40 mb-2" />
            <span>No matching entries yet in SAM&apos;s rolling 100-entry System Logs.</span>
          </div>
        ) : (
          filteredLogs.map((row) => {
            const isOpen = expandedId === row.id
            return (
              <div
                key={row.id}
                className={`rounded-xl border transition ${
                  isLight
                    ? 'bg-white border-slate-200 hover:border-cyan-300'
                    : 'bg-[#0D1322] border-gray-800 hover:border-cyan-500/40'
                }`}
              >
                <button
                  type="button"
                  onClick={() => setExpandedId(isOpen ? null : row.id)}
                  className="w-full px-3.5 py-2.5 flex items-center justify-between gap-3 text-left cursor-pointer"
                >
                  <div className="min-w-0 flex items-center gap-2.5 flex-1">
                    {isOpen ? (
                      <ChevronDown size={14} className="text-slate-400 flex-shrink-0" />
                    ) : (
                      <ChevronRight size={14} className="text-slate-400 flex-shrink-0" />
                    )}
                    {categoryIcon(row.category)}
                    <span
                      className={`text-[10px] font-mono px-1.5 py-0.5 rounded border uppercase font-semibold flex-shrink-0 ${levelBadge(
                        row.level
                      )}`}
                    >
                      {row.status || row.level}
                    </span>
                    <span
                      className={`text-[11px] font-mono flex-shrink-0 ${
                        isLight ? 'text-slate-500' : 'text-gray-400'
                      }`}
                    >
                      {formatThoughtText(row.source)}
                    </span>
                    <span className="text-xs font-medium truncate">
                      {row.title}
                    </span>
                  </div>

                  <div className="flex items-center gap-3 flex-shrink-0 text-[10px] font-mono">
                    {row.duration_ms != null && (
                      <span className={isLight ? 'text-slate-500' : 'text-gray-400'}>
                        {row.duration_ms >= 1000
                          ? `${(row.duration_ms / 1000).toFixed(2)}s`
                          : `${Math.round(row.duration_ms)}ms`}
                      </span>
                    )}
                    <span className={`flex items-center gap-1 ${isLight ? 'text-slate-400' : 'text-gray-500'}`}>
                      <Clock size={10} />
                      {formatTimestamp(row.timestamp)}
                    </span>
                  </div>
                </button>

                {isOpen && row.details && (
                  <div
                    className={`px-4 pb-3 pt-2 border-t text-[11px] font-mono overflow-x-auto ${
                      isLight
                        ? 'border-slate-100 bg-slate-50/70 text-slate-700'
                        : 'border-gray-800/80 bg-[#080C14] text-gray-300'
                    }`}
                  >
                    <pre className="whitespace-pre-wrap break-words leading-relaxed">
                      {JSON.stringify(row.details, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}

export default SystemLogsPanel
