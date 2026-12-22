import React, { useState, useEffect, useRef } from 'react'
import {
  MessageSquare,
  Sparkles,
  Play,
  RotateCcw,
  Minimize2,
  Copy,
  Check,
  FileText,
  Clock,
  Terminal,
  Layers,
  Send,
  User,
  Bot,
  Wrench,
  CheckCircle2,
  XCircle,
  FileCode,
  Eye,
  RefreshCw,
  FolderOpen,
  ArrowRight,
  Zap,
  Info
} from 'lucide-react'

interface FeedEvent {
  id: string
  type: 'user' | 'ai' | 'tool_call' | 'tool_output' | 'system' | 'compact'
  sender: string
  title: string
  content: string
  timestamp: number
  metadata?: any
}

interface ContextFileOverview {
  name: string
  path: string
  size_bytes: number
  lines: number
  content: string
  modified: number
}

export function ContextControls() {
  const [feed, setFeed] = useState<FeedEvent[]>([])
  const [files, setFiles] = useState<ContextFileOverview[]>([])
  const [selectedFileIndex, setSelectedFileIndex] = useState(0)
  const [loading, setLoading] = useState(false)
  const [copied, setCopied] = useState(false)
  const [timestamp, setTimestamp] = useState<string>('')
  const [activeWorkingStatus, setActiveWorkingStatus] = useState<string | null>(null)

  // User input state
  const [userMessage, setUserMessage] = useState('')

  // AI input state (manual mimic)
  const [aiMessage, setAiMessage] = useState('')

  const chatEndRef = useRef<HTMLDivElement>(null)

  const fetchStatus = async () => {
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/status')
      if (res.ok) {
        const data = await res.json()
        if (data.feed) setFeed(data.feed)
        if (data.files) setFiles(data.files)
        if (data.timestamp) setTimestamp(data.timestamp)
        if (data.active_working_status !== undefined) setActiveWorkingStatus(data.active_working_status)
      }
    } catch (e) {
      console.error('Error fetching context status:', e)
    }
  }

  useEffect(() => {
    fetchStatus()
    const interval = setInterval(fetchStatus, 4000)
    return () => clearInterval(interval)
  }, [])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [feed])

  const handleSendUserMessage = async () => {
    if (!userMessage.trim() || loading) return
    const msg = userMessage.trim()
    setUserMessage('')
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/user_chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: msg })
      })
      if (res.ok) {
        await fetchStatus()
      }
    } catch (e) {
      console.error('Error sending user message:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleSendAiResponse = async (manualText?: string) => {
    const textToSend = manualText !== undefined ? manualText : aiMessage
    if (!textToSend.trim() || loading) return
    if (manualText === undefined) setAiMessage('')
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/ai_chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ response: textToSend.trim(), is_manual: true })
      })
      if (res.ok) {
        await fetchStatus()
      }
    } catch (e) {
      console.error('Error sending AI response:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleAutoGenerateAi = async () => {
    if (loading) return
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/ai_generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ system_instruction: '' })
      })
      if (res.ok) {
        await fetchStatus()
      }
    } catch (e) {
      console.error('Error auto-generating AI turn:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleCompactNow = async () => {
    if (loading) return
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/compact', {
        method: 'POST'
      })
      if (res.ok) {
        await fetchStatus()
      }
    } catch (e) {
      console.error('Error compacting context:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleReset = async () => {
    if (!window.confirm('Reset all 3 context.md files and clear chat session?')) return
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/context/reset', {
        method: 'POST'
      })
      if (res.ok) {
        await fetchStatus()
      }
    } catch (e) {
      console.error('Error resetting context:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleCopyContext = () => {
    const activeContent = files[selectedFileIndex]?.content || ''
    navigator.clipboard.writeText(activeContent)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const activeContent = files[selectedFileIndex]?.content || 'Loading context.md...'

  return (
    <div className="flex-1 flex flex-col h-full bg-[#0B141A] text-gray-200 overflow-hidden font-sans">
      {/* Top Header: WhatsApp Style */}
      <div className="bg-[#1F2C34] px-4 py-2.5 border-b border-[#2A3942] flex items-center justify-between flex-shrink-0 shadow-md">
        <div className="flex items-center gap-3">
          {/* Group Avatar */}
          <div className="w-9 h-9 rounded-full bg-gradient-to-tr from-emerald-600 via-teal-500 to-cyan-500 flex items-center justify-center text-white shadow-sm font-bold">
            <Layers size={18} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-white tracking-wide">
                SAM Multi-Turn Context Hub
              </h2>
              <span className="text-[10px] bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 px-2 py-0.5 rounded-full font-mono font-semibold">
                3 Rolling Files Active
              </span>
            </div>
            <p className="text-[11px] text-gray-400 flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block animate-pulse" />
              <span>Participants: Dev (User), SAM (AI), Tool Engine, Context Ledger</span>
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {timestamp && (
            <div className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#111B21] border border-[#2A3942] text-xs font-mono text-cyan-300 shadow-xs">
              <Clock size={12} className="text-cyan-400" />
              <span>{timestamp}</span>
            </div>
          )}
          <button
            onClick={handleCompactNow}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#2A3942] hover:bg-[#374248] text-xs font-semibold text-amber-300 border border-amber-500/30 transition cursor-pointer"
            title="Collapse all Read tools to [readed] and Grep/DOM tools to [viewed]"
          >
            <Minimize2 size={13} />
            <span>Compact Context</span>
          </button>
          <button
            onClick={handleReset}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-950/60 hover:bg-red-900/80 text-xs font-semibold text-red-300 border border-red-800/40 transition cursor-pointer"
            title="Reset Context and 3 History Files"
          >
            <RotateCcw size={13} />
            <span>Reset</span>
          </button>
        </div>
      </div>

      {/* Main 3-Column Studio Workspace */}
      <div className="flex-1 flex overflow-hidden">
        {/* ============================================================== */}
        {/* COLUMN 1: MANUAL CONTROL & INPUT (Dev + AI Mimic Box) (340px) */}
        {/* ============================================================== */}
        <div className="w-[340px] bg-[#111B21] border-r border-[#222E35] flex flex-col p-3 overflow-y-auto space-y-3.5 flex-shrink-0 text-xs">
          {/* User Input Card */}
          <div className="bg-[#1F2C34] p-3 rounded-xl border border-[#2A3942] space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-bold text-emerald-400 flex items-center gap-1.5">
                <User size={13} /> Dev (User) Message Input
              </span>
              <span className="text-[10px] text-gray-400">Updates context.md</span>
            </div>
            <p className="text-[11px] text-gray-400 leading-snug">
              Send a prompt as the user. This rotates prior context, fetches memories, tools, and regenerates <code className="text-emerald-300 font-mono">context.md</code>.
            </p>
            <textarea
              rows={3}
              value={userMessage}
              onChange={(e) => setUserMessage(e.target.value)}
              placeholder="e.g. Hii can you see the lead in my browser?"
              className="w-full bg-[#111B21] border border-[#2A3942] rounded-lg p-2.5 text-white outline-none focus:border-emerald-500 font-sans text-xs resize-none"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  handleSendUserMessage()
                }
              }}
            />
            <div className="flex gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setUserMessage('Hii can you see the lead in my browser?')}
                className="text-[10px] px-2 py-0.5 rounded bg-[#2A3942] hover:bg-[#374248] text-gray-300 cursor-pointer"
              >
                Lead in browser
              </button>
              <button
                type="button"
                onClick={() => setUserMessage('Extract data from open window and save to excel')}
                className="text-[10px] px-2 py-0.5 rounded bg-[#2A3942] hover:bg-[#374248] text-gray-300 cursor-pointer"
              >
                Extract to Excel
              </button>
            </div>
            <button
              onClick={handleSendUserMessage}
              disabled={loading || !userMessage.trim()}
              className="w-full bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-bold py-2 rounded-lg flex items-center justify-center gap-1.5 cursor-pointer transition shadow-sm"
            >
              <Send size={13} />
              <span>Send as Dev (User)</span>
            </button>
          </div>

          {/* AI Response Box (Manual Mimic + Auto LLM) */}
          <div className="bg-[#1F2C34] p-3 rounded-xl border border-purple-900/40 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="font-bold text-purple-400 flex items-center gap-1.5">
                <Bot size={14} /> AI Response / Tool Call Box
              </span>
              <span className="text-[10px] text-purple-300 bg-purple-950 px-2 py-0.5 rounded-full border border-purple-800">
                Mimic Mode
              </span>
            </div>
            <p className="text-[11px] text-gray-400 leading-snug">
              Write a response or tool call on behalf of the AI. Tools execute immediately and output appends to <code className="text-purple-300 font-mono">context.md</code>.
            </p>
            <textarea
              rows={3}
              value={aiMessage}
              onChange={(e) => setAiMessage(e.target.value)}
              placeholder="e.g. get_page_context[] or Write_f2 [wps office, text] or final reply"
              className="w-full bg-[#111B21] border border-[#2A3942] rounded-lg p-2.5 text-white outline-none focus:border-purple-500 font-mono text-xs resize-none"
            />

            {/* Quick Tool Call Chips */}
            <div>
              <span className="text-[10px] font-bold text-gray-400 block mb-1">
                ⚡ Quick Tool Call Chips (Click to Insert):
              </span>
              <div className="flex flex-wrap gap-1">
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Checking directory contents"} terminal_cmd ["ls -la"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-cyan-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + terminal_cmd
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Marking previous output read"} output [mark_readed]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-purple-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  output [mark_readed]
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Researching CLI tools and best practices"} research ["playwright python cli automation"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-amber-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + research
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Asking for user confirmation"} ask_user ["Should I install this CLI tool?", ["Yes, install it", "No, skip"]]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-teal-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + ask_user
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Synthesizing reusable tool skill"} create_tool_skill ["playwright-browser", "playwright"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-blue-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + create_tool_skill
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Recalling past user preferences"} get_memories ["preferred programming languages"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-pink-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + get_memories
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Saving durable preference"} save_memory ["Devash prefers Python and TypeScript"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-emerald-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + save_memory
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"Inspecting image"} view_image ["sample.png", "Describe this image"]')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-yellow-300 hover:bg-[#374248] cursor-pointer font-mono"
                >
                  msg + view_image
                </button>
                <button
                  type="button"
                  onClick={() => setAiMessage('user_message {"All steps completed successfully! Devash, here is the final report."}')}
                  className="text-[10px] px-2 py-1 rounded bg-[#2A3942] text-emerald-400 hover:bg-[#374248] cursor-pointer font-semibold"
                >
                  Final Message (Done, No Tool)
                </button>
              </div>
            </div>

            <div className="space-y-1.5 pt-1">
              <button
                onClick={() => handleSendAiResponse()}
                disabled={loading || !aiMessage.trim()}
                className="w-full bg-purple-600 hover:bg-purple-500 disabled:opacity-40 text-white font-bold py-2 rounded-lg flex items-center justify-center gap-1.5 cursor-pointer transition shadow-sm"
              >
                <Play size={13} />
                <span>Submit as AI Response (Manual)</span>
              </button>
              <button
                onClick={handleAutoGenerateAi}
                disabled={loading}
                className="w-full bg-gradient-to-r from-purple-700 via-indigo-600 to-cyan-600 hover:opacity-95 disabled:opacity-40 text-white font-bold py-2 rounded-lg flex items-center justify-center gap-1.5 cursor-pointer transition shadow-sm"
              >
                <Sparkles size={13} />
                <span>Auto-Generate with Active AI Model</span>
              </button>
            </div>
          </div>
        </div>

        {/* ============================================================== */}
        {/* COLUMN 2: WHATSAPP GROUP CHAT CONTEXT STREAM (Center)          */}
        {/* ============================================================== */}
        <div className="flex-1 flex flex-col bg-[#0B141A] border-r border-[#222E35] overflow-hidden">
          {/* Feed Toolbar */}
          <div className="bg-[#182229] px-4 py-2 border-b border-[#222E35] flex items-center justify-between text-xs flex-shrink-0">
            <span className="font-semibold text-gray-300 flex items-center gap-1.5">
              <MessageSquare size={13} className="text-emerald-400" />
              <span>Context Group Chat Feed ({feed.length} items)</span>
            </span>
            <button
              onClick={fetchStatus}
              className="text-gray-400 hover:text-white p-1 cursor-pointer transition"
              title="Refresh"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            </button>
          </div>

          {/* WhatsApp Message Feed */}
          <div
            className="flex-1 p-4 overflow-y-auto space-y-3"
            style={{
              backgroundImage:
                'radial-gradient(circle at 50% 50%, rgba(18, 140, 126, 0.04) 0%, transparent 60%)'
            }}
          >
            {feed.map((evt) => {
              const timeStr = new Date(evt.timestamp * 1000).toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit'
              })

              // 1. User Message (WhatsApp Green Bubble on Right)
              if (evt.type === 'user') {
                return (
                  <div key={evt.id} className="flex justify-end">
                    <div className="max-w-[78%] bg-[#005C4B] text-white p-3 rounded-2xl rounded-tr-xs shadow-md space-y-1">
                      <div className="flex items-center justify-between gap-4 text-[11px] text-emerald-200">
                        <span className="font-bold flex items-center gap-1">
                          <User size={12} /> {evt.sender}
                        </span>
                        <span className="text-[10px] font-mono text-emerald-200/80">{evt.metadata?.formatted_time || timeStr}</span>
                      </div>
                      <p className="text-xs whitespace-pre-wrap leading-relaxed">{evt.content}</p>
                    </div>
                  </div>
                )
              }

              // 2. AI Message (Left Purple Bubble)
              if (evt.type === 'ai') {
                return (
                  <div key={evt.id} className="flex justify-start">
                    <div className="max-w-[78%] bg-[#202C33] text-gray-100 p-3 rounded-2xl rounded-tl-xs shadow-md border border-purple-500/20 space-y-1">
                      <div className="flex items-center justify-between gap-4 text-[11px] text-purple-300">
                        <span className="font-bold flex items-center gap-1">
                          <Bot size={12} /> {evt.sender}
                        </span>
                        <span className="text-[10px] font-mono text-purple-300/80">{evt.metadata?.formatted_time || timeStr}</span>
                      </div>
                      <p className="text-xs whitespace-pre-wrap leading-relaxed text-gray-200">
                        {evt.content}
                      </p>
                    </div>
                  </div>
                )
              }

              // 3. Tool Call Bubble (Amber / Cyan Card with Animated Status)
              if (evt.type === 'tool_call') {
                const userMsg = evt.metadata?.user_message
                return (
                  <div key={evt.id} className="flex justify-start">
                    <div className="max-w-[85%] space-y-1.5 w-full">
                      {/* Animated Live Working Message (Transient Status) */}
                      {userMsg && (
                        <div className="bg-gradient-to-r from-purple-950/80 via-[#162026] to-cyan-950/80 border border-cyan-500/40 rounded-2xl rounded-tl-xs p-3 shadow-md space-y-1">
                          <div className="flex items-center justify-between text-[11px] text-cyan-300">
                            <span className="font-bold flex items-center gap-1.5">
                              <span className="relative flex h-2 w-2">
                                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-cyan-400 opacity-75"></span>
                                <span className="relative inline-flex rounded-full h-2 w-2 bg-cyan-500"></span>
                              </span>
                              <span className="tracking-wide uppercase text-[9px] font-mono text-cyan-400">
                                SAM Live Status (Transient)
                              </span>
                            </span>
                            <span className="text-[10px] font-mono text-cyan-200/70">
                              {evt.metadata?.formatted_time || timeStr}
                            </span>
                          </div>
                          <p className="text-xs text-white font-medium italic flex items-center gap-1.5 animate-pulse">
                            <span>"{userMsg}"</span>
                          </p>
                        </div>
                      )}

                      {/* Tool Execution Card */}
                      <div className="bg-[#182229] border border-amber-500/40 p-3 rounded-xl shadow-md space-y-1.5">
                        <div className="flex items-center justify-between gap-3 text-[11px] text-amber-400">
                          <span className="font-bold flex items-center gap-1.5">
                            <Zap size={13} className="text-amber-400 animate-pulse" />
                            <span>{evt.title}</span>
                          </span>
                          <span className="text-[10px] font-mono text-amber-200/80">{evt.metadata?.formatted_time || timeStr}</span>
                        </div>
                        <div className="bg-[#0B141A] p-2 rounded border border-[#222E35] font-mono text-[11px] text-cyan-300 whitespace-pre-wrap">
                          {evt.content}
                        </div>
                      </div>
                    </div>
                  </div>
                )
              }

              // 4. Tool Output Bubble (System Result Card)
              if (evt.type === 'tool_output') {
                const isSuccess = evt.metadata?.status === 'success'
                return (
                  <div key={evt.id} className="flex justify-start">
                    <div
                      className={`max-w-[85%] bg-[#111B21] border ${
                        isSuccess ? 'border-emerald-600/40' : 'border-red-600/40'
                      } p-3 rounded-xl shadow-md space-y-1`}
                    >
                      <div className="flex items-center justify-between gap-3 text-[11px]">
                        <span
                          className={`font-bold flex items-center gap-1.5 ${
                            isSuccess ? 'text-emerald-400' : 'text-red-400'
                          }`}
                        >
                          {isSuccess ? <CheckCircle2 size={13} /> : <XCircle size={13} />}
                          <span>{evt.title}</span>
                        </span>
                        <span className="text-gray-400 text-[10px] font-mono">
                          {evt.metadata?.duration_sec ? `${evt.metadata.duration_sec}s • ` : ''}
                          {evt.metadata?.formatted_time || timeStr}
                        </span>
                      </div>
                      <div className="bg-[#0B141A] p-2 rounded text-[11px] font-mono text-gray-300 max-h-36 overflow-y-auto whitespace-pre-wrap">
                        {evt.content}
                      </div>
                    </div>
                  </div>
                )
              }

              // 5. Context Compacted Pill
              if (evt.type === 'compact') {
                return (
                  <div key={evt.id} className="flex justify-center my-1.5">
                    <div className="bg-amber-950/40 border border-amber-600/30 text-amber-300 px-3 py-1 rounded-full text-[11px] flex items-center gap-2 shadow-xs">
                      <Minimize2 size={12} className="text-amber-400" />
                      <span className="font-semibold">{evt.content}</span>
                      <span className="text-[10px] text-gray-400 font-mono">
                        ({evt.metadata?.formatted_time || timeStr})
                      </span>
                    </div>
                  </div>
                )
              }

              // Default System Info
              return (
                <div key={evt.id} className="flex justify-center my-1">
                  <div className="bg-[#1F2C34] text-gray-400 px-3 py-0.5 rounded-full text-[10px] border border-[#2A3942]">
                    {evt.content} • {evt.metadata?.formatted_time || timeStr}
                  </div>
                </div>
              )
            })}
            {/* Live Active Working Status Indicator */}
            {activeWorkingStatus && (
              <div className="flex justify-start my-2">
                <div className="bg-gradient-to-r from-purple-950/90 via-[#182229] to-cyan-950/90 border border-cyan-400/60 rounded-2xl rounded-tl-xs p-3 shadow-lg max-w-[85%] space-y-1">
                  <div className="flex items-center gap-2 text-cyan-300 text-xs font-semibold">
                    <Sparkles size={13} className="animate-spin text-cyan-400" />
                    <span className="animate-pulse uppercase text-[10px] tracking-wider font-mono">
                      SAM Live Working Status
                    </span>
                  </div>
                  <p className="text-xs text-cyan-100 font-medium italic animate-pulse">
                    "{activeWorkingStatus}"
                  </p>
                </div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>
        </div>

        {/* ============================================================== */}
        {/* COLUMN 3: LIVE context.md INSPECTOR (440px - 500px)             */}
        {/* ============================================================== */}
        <div className="w-[440px] xl:w-[500px] bg-[#111B21] flex flex-col overflow-hidden flex-shrink-0 text-xs">
          {/* File Tab Switcher */}
          <div className="bg-[#182229] border-b border-[#222E35] flex items-center overflow-x-auto p-1 gap-1 flex-shrink-0">
            {files.map((f, idx) => (
              <button
                key={f.name}
                onClick={() => setSelectedFileIndex(idx)}
                className={`px-2.5 py-1.5 rounded-md text-[11px] font-mono font-semibold transition cursor-pointer whitespace-nowrap ${
                  selectedFileIndex === idx
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-gray-400 hover:text-gray-200 hover:bg-[#202C33]'
                }`}
              >
                {f.name.toLowerCase().includes('context.md')
                  ? '★ context.md'
                  : f.name.toLowerCase().includes('system_instructions')
                    ? '⚙️ system_instructions.md'
                    : f.name.split(' ')[0]}
              </button>
            ))}
          </div>

          {/* File Metadata Bar */}
          <div className="px-3 py-1.5 bg-[#0F171E] border-b border-[#222E35] flex items-center justify-between text-[11px] text-gray-400">
            <div className="flex items-center gap-1.5 truncate max-w-[240px]">
              <span className="font-mono text-emerald-400 font-semibold truncate">
                {files[selectedFileIndex]?.name || 'context.md'}
              </span>
              <span className="text-[9px] bg-emerald-950 text-emerald-300 border border-emerald-800 px-1 rounded font-mono">
                {files[selectedFileIndex]?.name.includes('.json') ? 'JSON' : 'MARKDOWN'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span>{files[selectedFileIndex]?.lines || 0} lines</span>
              <span>•</span>
              <span>{Math.round((files[selectedFileIndex]?.size_bytes || 0) / 1024)} KB</span>
              <button
                onClick={handleCopyContext}
                className="text-gray-300 hover:text-white p-1 cursor-pointer transition"
                title="Copy content"
              >
                {copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
              </button>
            </div>
          </div>

          {/* Active Markdown / Code Viewer */}
          <div className="flex-1 p-3 overflow-y-auto bg-[#0B141A] font-mono text-[11px] text-gray-300 whitespace-pre-wrap leading-relaxed select-text">
            {activeContent}
          </div>
        </div>
      </div>
    </div>
  )
}
export default ContextControls
