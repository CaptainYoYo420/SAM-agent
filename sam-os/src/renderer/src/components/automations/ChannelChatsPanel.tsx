import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Bot,
  Crown,
  Eraser,
  Loader2,
  MessageCircle,
  MessageSquare,
  Paperclip,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  User,
  Webhook,
} from 'lucide-react'
import { useSamTheme } from '../../utils/samTheme'
import MarkdownRenderer from '../MarkdownRenderer'
import ThinkingBlock from '../ThinkingBlock'
import { ExecutionStep } from '../../types'

const API_BASE = 'http://127.0.0.1:8765'

interface ChannelThreadMeta {
  thread_id: string
  trigger_id: string
  trigger_name: string
  channel: 'whatsapp_qr' | 'whatsapp_cloud' | 'telegram' | 'instagram' | 'webhook' | string
  sender_id: string
  raw_sender_id: string
  reply_to_id: string
  sender_name: string
  is_owner: boolean
  role_mode: 'owner_main_sam' | 'chatbot_subagent' | 'chatbot' | 'workflow' | string
  subagent_handle?: string
  message_count: number
  last_message_preview: string
  last_sender_role?: string
  created_at: number
  updated_at: number
}

interface ChannelChatMessage {
  id: string
  thread_id: string
  role: 'user' | 'assistant' | 'system'
  sender_id: string
  sender_name: string
  text: string
  attachments?: string[]
  timestamp: number
  steps?: ExecutionStep[]
  statusHistory?: string[]
  modelThoughts?: string[]
  provider?: string
  model?: string
  duration_sec?: number | null
  delivery_ok?: boolean | null
  delivery_error?: string
}

interface ChannelCounts {
  all: number
  whatsapp: number
  telegram: number
  webhook: number
}

function formatShortTime(ts?: number): string {
  if (!ts) return ''
  try {
    return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  } catch {
    return ''
  }
}

export const ChannelChatsPanel: React.FC = () => {
  const { isLight } = useSamTheme()
  const [threads, setThreads] = useState<ChannelThreadMeta[]>([])
  const [counts, setCounts] = useState<ChannelCounts>({ all: 0, whatsapp: 0, telegram: 0, webhook: 0 })
  const [channelFilter, setChannelFilter] = useState<'all' | 'whatsapp' | 'telegram' | 'webhook'>('all')
  const [search, setSearch] = useState('')
  const [selectedThreadId, setSelectedThreadId] = useState<string>('')
  const [activeThread, setActiveThread] = useState<(ChannelThreadMeta & { messages: ChannelChatMessage[] }) | null>(null)
  const [loadingThreads, setLoadingThreads] = useState(false)
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [composerText, setComposerText] = useState('')
  const [sendMode, setSendMode] = useState<'manual_reply' | 'simulate_inbound'>('manual_reply')
  const [sending, setSending] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const loadThreads = useCallback(async () => {
    setLoadingThreads(true)
    try {
      const res = await fetch(`${API_BASE}/api/channel-chats?channel=all`)
      const data = await res.json()
      const list = Array.isArray(data?.threads) ? (data.threads as ChannelThreadMeta[]) : []
      setThreads(list)
      if (data?.counts) setCounts(data.counts)
      if (!selectedThreadId && list.length > 0) {
        setSelectedThreadId(list[0].thread_id)
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Unable to load channel chats')
    } finally {
      setLoadingThreads(false)
    }
  }, [selectedThreadId])

  const loadThreadDetail = useCallback(async (tid: string) => {
    if (!tid) {
      setActiveThread(null)
      return
    }
    setLoadingMessages(true)
    try {
      const res = await fetch(`${API_BASE}/api/channel-chats/${encodeURIComponent(tid)}`)
      if (!res.ok) {
        setActiveThread(null)
        return
      }
      const data = await res.json()
      if (data?.thread) {
        setActiveThread(data.thread)
      }
    } catch {
      // ignore transient poll error
    } finally {
      setLoadingMessages(false)
    }
  }, [])

  useEffect(() => {
    loadThreads()
  }, [loadThreads])

  useEffect(() => {
    if (selectedThreadId) {
      loadThreadDetail(selectedThreadId)
    } else {
      setActiveThread(null)
    }
  }, [selectedThreadId, loadThreadDetail])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [activeThread?.messages?.length])

  // Real-time live updates over LiveEventHub SSE
  useEffect(() => {
    let es: EventSource | null = null
    try {
      es = new EventSource(`${API_BASE}/live/events`)
      es.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg?.type === 'channel_chat_updated') {
            loadThreads()
            if (msg.thread_id && msg.thread_id === selectedThreadId) {
              if (msg.deleted) {
                setSelectedThreadId('')
                setActiveThread(null)
              } else {
                loadThreadDetail(msg.thread_id)
              }
            }
          }
        } catch {}
      }
    } catch {}
    return () => {
      try {
        es?.close()
      } catch {}
    }
  }, [loadThreads, loadThreadDetail, selectedThreadId])

  const filteredThreads = useMemo(() => {
    const q = search.trim().toLowerCase()
    return threads.filter((t) => {
      const ch = (t.channel || '').toLowerCase()
      if (channelFilter === 'whatsapp' && ch !== 'whatsapp_qr' && ch !== 'whatsapp_cloud') return false
      if (channelFilter === 'telegram' && ch !== 'telegram') return false
      if (channelFilter === 'webhook' && ch !== 'webhook' && ch !== 'instagram') return false
      if (q) {
        const hay = `${t.sender_name} ${t.sender_id} ${t.trigger_name} ${t.last_message_preview} ${ch}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [threads, channelFilter, search])

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeThread || !composerText.trim() || sending) return
    setSending(true)
    setErrorMsg(null)
    try {
      const res = await fetch(`${API_BASE}/api/channel-chats/${encodeURIComponent(activeThread.thread_id)}/send`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: composerText.trim(), mode: sendMode }),
      })
      const data = await res.json()
      if (!res.ok) {
        setErrorMsg(data?.detail || 'Send failed')
      } else {
        setComposerText('')
        await Promise.all([loadThreads(), loadThreadDetail(activeThread.thread_id)])
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to send')
    } finally {
      setSending(false)
    }
  }

  const handleClearThread = async () => {
    if (!activeThread) return
    await fetch(`${API_BASE}/api/channel-chats/${encodeURIComponent(activeThread.thread_id)}/clear`, {
      method: 'POST',
    })
    await Promise.all([loadThreads(), loadThreadDetail(activeThread.thread_id)])
  }

  const handleDeleteThread = async () => {
    if (!activeThread) return
    const tid = activeThread.thread_id
    await fetch(`${API_BASE}/api/channel-chats/${encodeURIComponent(tid)}`, { method: 'DELETE' })
    setSelectedThreadId('')
    setActiveThread(null)
    await loadThreads()
  }

  const channelPill = (ch: string) => {
    const low = ch.toLowerCase()
    if (low === 'whatsapp_qr' || low === 'whatsapp_cloud') {
      return (
        <span
          className={`text-[10px] px-1.5 py-0.5 rounded font-semibold border ${
            isLight
              ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
              : 'bg-emerald-950/70 border-emerald-500/40 text-emerald-300'
          }`}
        >
          WhatsApp
        </span>
      )
    }
    if (low === 'telegram') {
      return (
        <span
          className={`text-[10px] px-1.5 py-0.5 rounded font-semibold border ${
            isLight
              ? 'bg-sky-50 border-sky-200 text-sky-700'
              : 'bg-sky-950/70 border-sky-500/40 text-sky-300'
          }`}
        >
          Telegram
        </span>
      )
    }
    return (
      <span
        className={`text-[10px] px-1.5 py-0.5 rounded font-semibold border ${
          isLight
            ? 'bg-amber-50 border-amber-200 text-amber-700'
            : 'bg-amber-950/70 border-amber-500/40 text-amber-300'
        }`}
      >
        {low}
      </span>
    )
  }

  const modeBadge = (t: ChannelThreadMeta) => {
    if (t.is_owner || t.role_mode === 'owner_main_sam') {
      return (
        <span
          className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-bold border ${
            isLight
              ? 'bg-cyan-50 border-cyan-300 text-[#0e7490]'
              : 'bg-cyan-950/70 border-cyan-500/40 text-cyan-300'
          }`}
        >
          <Crown size={10} /> Owner · Main SAM
        </span>
      )
    }
    if (t.role_mode === 'chatbot_subagent' && t.subagent_handle) {
      return (
        <span
          className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-semibold border ${
            isLight
              ? 'bg-violet-50 border-violet-200 text-violet-700'
              : 'bg-violet-950/70 border-violet-500/40 text-violet-300'
          }`}
        >
          <Bot size={10} /> Chatbot · @{t.subagent_handle}
        </span>
      )
    }
    return (
      <span
        className={`inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-semibold border ${
          isLight
            ? 'bg-slate-100 border-slate-200 text-slate-700'
            : 'bg-gray-800 border-gray-700 text-gray-300'
        }`}
      >
        <Bot size={10} /> Chatbot
      </span>
    )
  }

  return (
    <div
      className={`flex-1 flex overflow-hidden ${
        isLight ? 'bg-slate-50 text-slate-900' : 'bg-[#080C14] text-slate-100'
      }`}
    >
      {/* Left Column: WhatsApp & Telegram Conversations */}
      <div
        className={`w-80 border-r flex flex-col flex-shrink-0 ${
          isLight ? 'bg-white border-slate-200' : 'bg-[#0D1322] border-gray-800'
        }`}
      >
        <div className={`p-3 border-b space-y-2.5 ${isLight ? 'border-slate-200' : 'border-gray-800'}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <MessageCircle size={16} className="text-emerald-500" />
              <span className="text-xs font-bold">WhatsApp &amp; Telegram Chats</span>
            </div>
            <button
              type="button"
              onClick={loadThreads}
              className={`p-1.5 rounded-lg border cursor-pointer transition ${
                isLight ? 'border-slate-200 hover:bg-slate-50 text-slate-600' : 'border-gray-700 hover:bg-gray-800 text-gray-300'
              }`}
              title="Refresh conversations"
            >
              <RefreshCw size={12} className={loadingThreads ? 'animate-spin' : ''} />
            </button>
          </div>

          <div className="relative">
            <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search contact, phone or text..."
              className={`w-full pl-7 pr-2.5 py-1.5 rounded-lg border text-xs outline-none ${
                isLight
                  ? 'bg-slate-50 border-slate-200 text-slate-800 focus:border-emerald-500'
                  : 'bg-gray-900 border-gray-700 text-white focus:border-emerald-500'
              }`}
            />
          </div>

          <div className="flex items-center gap-1 overflow-x-auto text-[11px]">
            {(
              [
                ['all', `All (${counts.all})`],
                ['whatsapp', `WhatsApp (${counts.whatsapp})`],
                ['telegram', `Telegram (${counts.telegram})`],
                ['webhook', `Web (${counts.webhook})`],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setChannelFilter(id)}
                className={`px-2 py-1 rounded-md font-semibold cursor-pointer whitespace-nowrap transition ${
                  channelFilter === id
                    ? 'bg-emerald-600 text-white sam-keep-white'
                    : isLight
                    ? 'text-slate-600 hover:bg-slate-100'
                    : 'text-gray-400 hover:bg-gray-800 hover:text-white'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {filteredThreads.length === 0 ? (
            <div className={`p-5 text-center text-xs ${isLight ? 'text-slate-400' : 'text-gray-500'}`}>
              No WhatsApp, Telegram, or Webhook chats recorded yet. Send a message on WhatsApp/Telegram or use Test Simulator in Channels &amp; Webhooks.
            </div>
          ) : (
            filteredThreads.map((t) => {
              const active = t.thread_id === selectedThreadId
              return (
                <button
                  key={t.thread_id}
                  type="button"
                  onClick={() => setSelectedThreadId(t.thread_id)}
                  className={`w-full text-left p-2.5 rounded-xl border transition cursor-pointer space-y-1 ${
                    active
                      ? isLight
                        ? 'bg-emerald-50/80 border-emerald-400 shadow-2xs'
                        : 'bg-emerald-950/40 border-emerald-500/60'
                      : isLight
                      ? 'bg-white border-slate-200 hover:border-slate-300'
                      : 'bg-gray-900/50 border-gray-800 hover:border-gray-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold truncate flex items-center gap-1.5">
                      {t.is_owner ? <Crown size={12} className="text-cyan-500 flex-shrink-0" /> : <User size={12} className="text-slate-400 flex-shrink-0" />}
                      <span className="truncate">{t.sender_name || t.sender_id}</span>
                    </span>
                    <span className={`text-[10px] font-mono flex-shrink-0 ${isLight ? 'text-slate-400' : 'text-gray-500'}`}>
                      {formatShortTime(t.updated_at)}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1.5">
                    <span className={`text-[10px] font-mono truncate ${isLight ? 'text-slate-500' : 'text-gray-400'}`}>
                      {t.sender_id}
                    </span>
                    {channelPill(t.channel)}
                  </div>
                  <div className="flex items-center justify-between gap-1.5 pt-0.5">
                    <span className={`text-[11px] truncate ${isLight ? 'text-slate-600' : 'text-gray-300'}`}>
                      {t.last_message_preview || '(No messages yet)'}
                    </span>
                    <span className={`text-[10px] font-mono flex-shrink-0 ${isLight ? 'text-slate-400' : 'text-gray-500'}`}>
                      {t.message_count}
                    </span>
                  </div>
                </button>
              )
            })
          )}
        </div>
      </div>

      {/* Right Column: Active WhatsApp / Telegram Conversation */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {!activeThread ? (
          <div className={`flex-1 flex flex-col items-center justify-center p-6 text-center space-y-2 ${isLight ? 'text-slate-500' : 'text-gray-400'}`}>
            <MessageSquare size={34} className="opacity-35" />
            <p className="text-sm font-semibold">Select a WhatsApp or Telegram conversation</p>
            <p className="text-xs max-w-md">
              Verified <strong>Owner</strong> numbers run full Main SAM inside an isolated thread separate from the desktop chat panel. Other numbers automatically run in isolated Chatbot / Subagent mode with per-sender conversation memory.
            </p>
          </div>
        ) : (
          <>
            {/* Thread Header */}
            <div
              className={`px-5 py-3 border-b flex flex-wrap items-center justify-between gap-3 ${
                isLight ? 'bg-white border-slate-200' : 'bg-[#0D1322] border-gray-800'
              }`}
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm font-bold truncate">
                    {activeThread.sender_name || activeThread.sender_id}
                  </span>
                  {channelPill(activeThread.channel)}
                  {modeBadge(activeThread)}
                </div>
                <div className={`text-[11px] font-mono flex items-center gap-2 ${isLight ? 'text-slate-500' : 'text-gray-400'}`}>
                  <span>ID: {activeThread.sender_id}</span>
                  <span>·</span>
                  <span>Trigger: {activeThread.trigger_name}</span>
                  {activeThread.is_owner && (
                    <>
                      <span>·</span>
                      <span className="text-[#0e7490] font-semibold">Isolated Full Main SAM Session</span>
                    </>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleClearThread}
                  className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1 cursor-pointer transition ${
                    isLight
                      ? 'bg-white border-slate-200 hover:bg-slate-50 text-slate-700'
                      : 'bg-gray-900 border-gray-700 hover:bg-gray-800 text-gray-200'
                  }`}
                >
                  <Eraser size={12} /> Clear History
                </button>
                <button
                  type="button"
                  onClick={handleDeleteThread}
                  className={`px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1 cursor-pointer transition ${
                    isLight
                      ? 'bg-rose-50 border-rose-200 hover:bg-rose-100 text-rose-700'
                      : 'bg-rose-950/40 border-rose-500/30 hover:bg-rose-900/50 text-rose-300'
                  }`}
                >
                  <Trash2 size={12} /> Delete
                </button>
              </div>
            </div>

            {errorMsg && (
              <div className="mx-4 mt-3 px-3 py-2 rounded-lg border border-rose-400/50 bg-rose-950/40 text-xs text-rose-300">
                {errorMsg}
              </div>
            )}

            {/* Message Feed */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-3">
              {loadingMessages && activeThread.messages.length === 0 ? (
                <div className="flex items-center justify-center h-full text-xs text-slate-400 gap-2">
                  <Loader2 size={14} className="animate-spin" /> Loading messages...
                </div>
              ) : activeThread.messages.length === 0 ? (
                <div className={`text-center py-12 text-xs ${isLight ? 'text-slate-400' : 'text-gray-500'}`}>
                  Conversation history cleared. Send a message below to test or reply.
                </div>
              ) : (
                activeThread.messages.map((m) => {
                  const isCaller = m.role === 'user'
                  return (
                    <div
                      key={m.id}
                      className={`flex flex-col ${isCaller ? 'items-start' : 'items-end'}`}
                    >
                      <div
                        className={`max-w-[82%] rounded-2xl px-4 py-3 border space-y-2 shadow-2xs ${
                          isCaller
                            ? isLight
                              ? 'bg-white border-slate-200 text-slate-900 rounded-tl-sm'
                              : 'bg-[#11192C] border-gray-800 text-slate-100 rounded-tl-sm'
                            : activeThread.is_owner
                            ? isLight
                              ? 'bg-cyan-50/75 border-cyan-200 text-slate-900 rounded-tr-sm'
                              : 'bg-cyan-950/45 border-cyan-500/35 text-slate-100 rounded-tr-sm'
                            : isLight
                            ? 'bg-emerald-50/80 border-emerald-200 text-slate-900 rounded-tr-sm'
                            : 'bg-emerald-950/40 border-emerald-500/35 text-slate-100 rounded-tr-sm'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-3 text-[11px]">
                          <span className="font-bold flex items-center gap-1.5">
                            {isCaller ? (
                              <User size={11} className="text-emerald-500" />
                            ) : activeThread.is_owner ? (
                              <Sparkles size={11} className="text-cyan-500" />
                            ) : (
                              <Bot size={11} className="text-emerald-500" />
                            )}
                            <span>{m.sender_name || (isCaller ? activeThread.sender_name : 'SAM')}</span>
                            {m.model && (
                              <span className="font-mono font-normal text-[10px] opacity-65">
                                {m.model}
                              </span>
                            )}
                          </span>
                          <span className="font-mono text-[10px] opacity-60">
                            {formatShortTime(m.timestamp)}
                            {m.duration_sec ? ` · ${m.duration_sec}s` : ''}
                          </span>
                        </div>

                        {!isCaller &&
                          ((m.steps && m.steps.length > 0) ||
                            (m.modelThoughts && m.modelThoughts.length > 0) ||
                            (m.statusHistory && m.statusHistory.length > 0)) && (
                            <ThinkingBlock
                              variant={isLight ? 'light' : 'dark'}
                              steps={m.steps || []}
                              statusHistory={m.statusHistory || []}
                              modelThoughts={m.modelThoughts || []}
                              totalDuration={m.duration_sec || undefined}
                              isDefaultExpanded={false}
                            />
                          )}

                        <div className="text-xs leading-relaxed">
                          <MarkdownRenderer content={m.text || ''} />
                        </div>

                        {m.attachments && m.attachments.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {m.attachments.map((att, idx) => (
                              <span
                                key={idx}
                                className="inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded bg-black/10 border border-white/10"
                              >
                                <Paperclip size={10} /> {att.split('/').pop()}
                              </span>
                            ))}
                          </div>
                        )}

                        {!isCaller && m.delivery_ok === false && (
                          <div className="text-[10px] text-rose-500 font-mono">
                            Delivery error: {m.delivery_error || 'Bridge failed to deliver reply'}
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })
              )}
              <div ref={endRef} />
            </div>

            {/* Bottom Composer */}
            <form
              onSubmit={handleSend}
              className={`p-3 border-t flex flex-col gap-2 ${
                isLight ? 'bg-white border-slate-200' : 'bg-[#0D1322] border-gray-800'
              }`}
            >
              <div className="flex items-center gap-2 text-[11px]">
                <span className={isLight ? 'text-slate-500' : 'text-gray-400'}>Action:</span>
                <button
                  type="button"
                  onClick={() => setSendMode('manual_reply')}
                  className={`px-2 py-0.5 rounded-md font-semibold cursor-pointer ${
                    sendMode === 'manual_reply'
                      ? 'bg-emerald-600 text-white sam-keep-white'
                      : isLight
                      ? 'bg-slate-100 text-slate-600'
                      : 'bg-gray-800 text-gray-300'
                  }`}
                >
                  Send Direct Reply to {activeThread.channel === 'telegram' ? 'Telegram' : 'WhatsApp'}
                </button>
                <button
                  type="button"
                  onClick={() => setSendMode('simulate_inbound')}
                  className={`px-2 py-0.5 rounded-md font-semibold cursor-pointer ${
                    sendMode === 'simulate_inbound'
                      ? 'bg-[#0e7490] text-white sam-keep-white'
                      : isLight
                      ? 'bg-slate-100 text-slate-600'
                      : 'bg-gray-800 text-gray-300'
                  }`}
                >
                  Test AI Turn as {activeThread.sender_name || activeThread.sender_id}
                </button>
              </div>

              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={composerText}
                  onChange={(e) => setComposerText(e.target.value)}
                  disabled={sending}
                  placeholder={
                    sendMode === 'manual_reply'
                      ? `Type direct reply to ${activeThread.sender_name || activeThread.sender_id}...`
                      : `Simulate inbound message from ${activeThread.sender_name || activeThread.sender_id}...`
                  }
                  className={`flex-1 rounded-xl border px-3.5 py-2 text-xs outline-none ${
                    isLight
                      ? 'bg-slate-50 border-slate-200 text-slate-900 focus:border-emerald-500'
                      : 'bg-gray-900 border-gray-700 text-white focus:border-emerald-500'
                  }`}
                />
                <button
                  type="submit"
                  disabled={sending || !composerText.trim()}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-45 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer sam-keep-white"
                >
                  {sending ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />}
                  <span>{sendMode === 'manual_reply' ? 'Send' : 'Run AI'}</span>
                </button>
              </div>
            </form>
          </>
        )}
      </div>
    </div>
  )
}

export default ChannelChatsPanel
