import React, { useState, useEffect } from 'react'
import {
  X,
  Clock,
  ChevronDown,
  ChevronRight,
  Play,
  RefreshCw,
  Trash2,
  CheckCircle2,
  MessageSquare,
  MessageSquarePlus,
} from 'lucide-react'
import { cleanMessageText } from '../utils/cleanMessage'

export interface ChatSessionMeta {
  id: string
  title: string
  created_at: number
  updated_at: number
  message_count: number
  preview?: string
  active?: boolean
}

interface HistoryDrawerProps {
  isOpen: boolean
  onClose: () => void
  onSelectPrompt: (prompt: string) => void
  activeChatId?: string
  onNewChat?: () => void
  onSelectChatSession?: (chatId: string) => void
  onDeleteChatSession?: (chatId: string) => void
}

export const HistoryDrawer: React.FC<HistoryDrawerProps> = ({
  isOpen,
  onClose,
  onSelectPrompt,
  activeChatId = '',
  onNewChat,
  onSelectChatSession,
  onDeleteChatSession,
}) => {
  const [activeTab, setActiveTab] = useState<'chats' | 'episodes'>('chats')
  const [sessions, setSessions] = useState<ChatSessionMeta[]>([])
  const [history, setHistory] = useState<any[]>([])
  const [loading, setLoading] = useState<boolean>(false)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [clearing, setClearing] = useState<boolean>(false)
  const [msg, setMsg] = useState<string | null>(null)

  const loadData = async () => {
    if (!window.samAPI?.callLabApi) return
    setLoading(true)
    try {
      const [sessRes, histRes] = await Promise.all([
        window.samAPI.callLabApi('/chats/sessions', 'GET').catch(() => null),
        window.samAPI.callLabApi('/history', 'GET').catch(() => null),
      ])
      const sessList = sessRes?.data?.sessions || sessRes?.sessions || []
      if (Array.isArray(sessList)) {
        setSessions(sessList)
      }
      const items = histRes?.data?.history || histRes?.data?.sessions || histRes?.history || []
      if (Array.isArray(items)) {
        setHistory(items)
      }
    } catch (e: any) {
      console.error('Failed to load chat history:', e)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (isOpen) {
      loadData()
    }
  }, [isOpen, activeChatId])

  const handleClear = async () => {
    if (!confirm('Are you sure you want to clear all memory & execution history?')) return
    setClearing(true)
    try {
      if (window.samAPI?.callLabApi) {
        await window.samAPI.callLabApi('/lab/memory/clear', 'POST')
        setHistory([])
        setMsg('Episodic history cleared cleanly!')
        setTimeout(() => setMsg(null), 3000)
      }
    } catch (e: any) {
      setMsg(`Error clearing: ${e?.message || String(e)}`)
    } finally {
      setClearing(false)
    }
  }

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/30 backdrop-blur-xs transition-opacity animate-classic-fade">
      <div className="w-full max-w-md h-full bg-slate-50 border-l border-slate-200 shadow-2xl flex flex-col">
        {/* Header */}
        <div className="px-5 py-4 bg-white border-b border-slate-200 text-slate-900 flex items-center justify-between shadow-2xs">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-cyan-50 border border-cyan-200 text-[#0e7490] flex items-center justify-center flex-shrink-0">
              {activeTab === 'chats' ? <MessageSquare size={16} /> : <Clock size={16} />}
            </div>
            <div>
              <div className="font-bold text-sm text-slate-900 tracking-tight">Chats &amp; History</div>
              <div className="text-[10px] text-slate-400 font-mono">
                {sessions.length} chat(s) • {history.length} memory episode(s)
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            {onNewChat && (
              <button
                onClick={() => {
                  onNewChat()
                  onClose()
                }}
                title="Start Fresh Chat Thread"
                className="px-2.5 py-1.5 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer transition btn-tactile"
              >
                <MessageSquarePlus size={12} /> New Chat
              </button>
            )}
            <button
              onClick={loadData}
              disabled={loading}
              title="Refresh"
              className="p-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-600 transition cursor-pointer btn-tactile"
            >
              <RefreshCw size={13} className={loading ? 'animate-classic-spin' : ''} />
            </button>
            {activeTab === 'episodes' && (
              <button
                onClick={handleClear}
                disabled={clearing || history.length === 0}
                title="Clear Episodes"
                className="p-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-600 transition cursor-pointer btn-tactile"
              >
                <Trash2 size={13} />
              </button>
            )}
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-600 transition cursor-pointer btn-tactile"
            >
              <X size={15} />
            </button>
          </div>
        </div>

        {/* Sub-Tabs: Chats | Episodes */}
        <div className="px-4 pt-3 pb-2 bg-white border-b border-slate-200 grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={() => setActiveTab('chats')}
            className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer transition ${
              activeTab === 'chats'
                ? 'bg-[#0e7490] text-white shadow-2xs'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            <MessageSquare size={12} /> Saved Chats ({sessions.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('episodes')}
            className={`py-1.5 rounded-lg text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer transition ${
              activeTab === 'episodes'
                ? 'bg-[#0e7490] text-white shadow-2xs'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            <Clock size={12} /> Execution Log ({history.length})
          </button>
        </div>

        {/* Feedback message banner */}
        {msg && (
          <div className="bg-cyan-50 text-[#0e7490] px-4 py-2 text-xs border-b border-cyan-200 flex items-center gap-1.5 font-medium">
            <CheckCircle2 size={13} className="text-[#0e7490]" /> {msg}
          </div>
        )}

        {/* Tab 1: Switchable Chat Threads */}
        {activeTab === 'chats' && (
          <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
            {sessions.length === 0 ? (
              <div className="text-center py-16 text-slate-400 text-xs space-y-2">
                <div className="text-2xl">💬</div>
                <div className="font-semibold text-slate-600">No saved chats yet</div>
                <div className="text-[11px] max-w-[240px] mx-auto text-slate-400">
                  Start chatting or click New Chat — each conversation keeps its own clean context window while sharing HippoGraph memory.
                </div>
              </div>
            ) : (
              sessions.map((sess) => {
                const isActive = sess.id === activeChatId || Boolean(sess.active)
                return (
                  <div
                    key={sess.id}
                    onClick={() => {
                      onSelectChatSession?.(sess.id)
                      onClose()
                    }}
                    className={`rounded-xl border p-3.5 cursor-pointer transition flex items-start justify-between gap-2 ${
                      isActive
                        ? 'bg-cyan-50/90 border-[#0e7490] shadow-xs'
                        : 'bg-white border-slate-200 hover:border-slate-300 hover:bg-slate-50 shadow-2xs'
                    }`}
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-center gap-2">
                        <span
                          className={`text-xs font-bold truncate ${
                            isActive ? 'text-[#0e7490]' : 'text-slate-900'
                          }`}
                        >
                          {sess.title || 'New Chat'}
                        </span>
                        {isActive && (
                          <span className="text-[9px] font-bold uppercase px-1.5 py-0.2 rounded bg-[#0e7490] text-white">
                            Active
                          </span>
                        )}
                      </div>
                      {sess.preview && (
                        <p className="text-[11px] text-slate-500 truncate">{sess.preview}</p>
                      )}
                      <div className="text-[10px] text-slate-400 font-mono flex items-center gap-2">
                        <span>{sess.message_count || 0} msgs</span>
                        <span>•</span>
                        <span>
                          {new Date((sess.updated_at || sess.created_at || Date.now() / 1000) * 1000).toLocaleString([], {
                            month: 'short',
                            day: 'numeric',
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                      </div>
                    </div>

                    {onDeleteChatSession && (
                      <button
                        type="button"
                        onClick={async (e) => {
                          e.stopPropagation()
                          await onDeleteChatSession(sess.id)
                          await loadData()
                        }}
                        title="Delete chat thread"
                        className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition cursor-pointer flex-shrink-0"
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                )
              })
            )}
          </div>
        )}

        {/* Tab 2: Execution History Episodes */}
        {activeTab === 'episodes' && (
          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {loading && history.length === 0 ? (
              <div className="text-center py-12 text-slate-500 text-xs">
                <RefreshCw size={20} className="animate-classic-spin mx-auto text-[#0e7490] mb-2" />
                Loading execution history from memory...
              </div>
            ) : history.length === 0 ? (
              <div className="text-center py-16 text-slate-400 text-xs space-y-2">
                <div className="text-2xl">📜</div>
                <div className="font-semibold text-slate-600">No previous episodes yet</div>
                <div className="text-[11px] max-w-[240px] mx-auto text-slate-400">
                  Whenever you assign a task to SAM, ReAct execution episodes and scratchpads are persisted here.
                </div>
              </div>
            ) : (
              history.map((ep, idx) => {
                const isExpanded = expandedId === ep.id
                const meta = ep.metadata || {}
                const rawTitle = meta.task || ep.content?.split('->')[0]?.replace('Task:', '').trim() || ep.content || 'Session Task'
                const taskTitle = cleanMessageText(rawTitle)
                const scratchpad = cleanMessageText(meta.scratchpad || '')
                const turns = meta.turns || 1

                return (
                  <div
                    key={ep.id || idx}
                    className="bg-white rounded-xl border border-slate-200 shadow-2xs hover:shadow-xs transition overflow-hidden"
                  >
                    <div
                      onClick={() => setExpandedId(isExpanded ? null : ep.id)}
                      className="p-3.5 cursor-pointer hover:bg-slate-50 transition flex items-start gap-2.5"
                    >
                      <div className="mt-0.5 text-[#0e7490]">
                        {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-xs font-semibold text-slate-900 leading-snug">
                          {taskTitle}
                        </div>
                        <div className="flex items-center gap-2 mt-1.5 text-[10px] text-slate-400 font-mono">
                          <span>{new Date(ep.timestamp * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                          <span>•</span>
                          <span className="text-[#0e7490] bg-cyan-50 px-1.5 py-0.2 rounded border border-cyan-200 font-medium">
                            {turns} {turns === 1 ? 'turn' : 'turns'}
                          </span>
                        </div>
                      </div>
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          onSelectPrompt(taskTitle)
                          onClose()
                        }}
                        title="Re-run this task"
                        className="p-1.5 rounded-lg bg-cyan-50 hover:bg-cyan-100 text-[#0e7490] transition cursor-pointer flex-shrink-0 btn-tactile"
                      >
                        <Play size={11} />
                      </button>
                    </div>

                    {/* Expanded ReAct Trace & Scratchpad */}
                    {isExpanded && (
                      <div className="border-t border-slate-100 bg-slate-50/80 p-3 text-xs space-y-2">
                        <div className="font-semibold text-slate-700 text-[11px] uppercase tracking-wide">
                          🔍 ReAct Scratchpad & Verification
                        </div>
                        {scratchpad ? (
                          <div className="bg-[#0F172A] text-slate-200 p-3 rounded-lg font-mono text-[10px] whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto border border-slate-800">
                            {scratchpad}
                          </div>
                        ) : (
                          <div className="bg-white text-slate-700 p-2.5 rounded-lg text-[11px] leading-relaxed border border-slate-200">
                            {ep.content}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )
              })
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default HistoryDrawer
