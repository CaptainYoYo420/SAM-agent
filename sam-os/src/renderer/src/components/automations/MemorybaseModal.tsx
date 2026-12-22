import React, { useEffect, useState } from 'react'
import { X, Database, Upload, Search, Trash2, Check, Sparkles } from 'lucide-react'
import { AUTOMATIONS_API, MemorybaseMeta } from './types'

interface MemorybaseModalProps {
  isOpen: boolean
  selectedId: string
  onClose: () => void
  onSelect: (id: string) => void
}

export const MemorybaseModal: React.FC<MemorybaseModalProps> = ({
  isOpen,
  selectedId,
  onClose,
  onSelect,
}) => {
  const [list, setList] = useState<MemorybaseMeta[]>([])
  const [activeId, setActiveId] = useState('')
  const [name, setName] = useState('CRM Business Rules')
  const [description, setDescription] = useState('')
  const [rawText, setRawText] = useState('')
  const [saving, setSaving] = useState(false)
  const [testQuery, setTestQuery] = useState('')
  const [matches, setMatches] = useState<Array<{ id: string; text: string; score: number }>>([])

  const loadList = async () => {
    try {
      const res = await fetch(`${AUTOMATIONS_API}/memorybases`)
      const data = await res.json()
      setList(data.memorybases || [])
    } catch {}
  }

  useEffect(() => {
    if (isOpen) {
      loadList()
      if (selectedId) {
        loadOne(selectedId)
      }
    }
  }, [isOpen, selectedId])

  const loadOne = async (mbId: string) => {
    setActiveId(mbId)
    setMatches([])
    try {
      const res = await fetch(`${AUTOMATIONS_API}/memorybases/${mbId}`)
      const data = await res.json()
      if (data.memorybase) {
        setName(data.memorybase.name || mbId)
        setDescription(data.memorybase.description || '')
      }
      if (typeof data.raw_preview === 'string') {
        setRawText(data.raw_preview)
      }
    } catch {}
  }

  const handleIngest = async (append = false) => {
    if (!rawText.trim()) return
    setSaving(true)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/memorybases`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: activeId || undefined,
          name: name.trim() || 'Ruleset',
          description,
          raw_text: rawText,
          append,
        }),
      })
      const data = await res.json()
      if (data.memorybase) {
        setActiveId(data.memorybase.id)
        onSelect(data.memorybase.id)
        await loadList()
      }
    } finally {
      setSaving(false)
    }
  }

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setRawText(reader.result)
        if (!activeId) {
          setName(file.name.replace(/\.[^.]+$/, ''))
        }
      }
    }
    reader.readAsText(file)
  }

  const handleTestQuery = async () => {
    if (!activeId || !testQuery.trim()) return
    const res = await fetch(`${AUTOMATIONS_API}/memorybases/${activeId}/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: testQuery, top_k: 3 }),
    })
    const data = await res.json()
    setMatches(data.matches || [])
  }

  const handleDelete = async (mbId: string) => {
    await fetch(`${AUTOMATIONS_API}/memorybases/${mbId}`, { method: 'DELETE' })
    if (activeId === mbId) {
      setActiveId('')
      setRawText('')
    }
    loadList()
  }

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-5xl max-h-[88vh] bg-[#0F172A] border border-gray-700 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        <div className="px-5 py-3.5 border-b border-gray-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Database size={17} className="text-pink-400" />
            <div>
              <h3 className="text-sm font-bold text-white">
                AI Mind Memorybase Manager (200K+ Token Vector Rules DB)
              </h3>
              <p className="text-[11px] text-gray-400">
                Chunked by lines and indexed in persistent ChromaDB vector storage. Top-3 matching rules inject automatically at runtime.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-gray-800 cursor-pointer"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 flex min-h-0">
          {/* Left: Existing Memorybases */}
          <div className="w-64 border-r border-gray-800 p-3 bg-[#0B0F19] overflow-y-auto space-y-2">
            <button
              type="button"
              onClick={() => {
                setActiveId('')
                setName('New Ruleset')
                setDescription('')
                setRawText('')
                setMatches([])
              }}
              className="w-full py-2 px-3 rounded-xl bg-pink-600/20 hover:bg-pink-600/30 border border-pink-500/40 text-pink-300 text-xs font-bold cursor-pointer"
            >
              + New Memorybase
            </button>

            {list.map((mb) => (
              <div
                key={mb.id}
                className={`rounded-xl border p-2.5 cursor-pointer transition ${
                  activeId === mb.id
                    ? 'bg-pink-950/40 border-pink-500/60'
                    : 'bg-gray-900/70 border-gray-800 hover:border-gray-700'
                }`}
                onClick={() => loadOne(mb.id)}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-xs font-bold text-white truncate">{mb.name}</span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleDelete(mb.id)
                    }}
                    className="p-0.5 text-gray-500 hover:text-rose-400"
                  >
                    <Trash2 size={11} />
                  </button>
                </div>
                <div className="text-[10px] text-gray-400 font-mono mt-1">
                  {mb.line_count.toLocaleString()} lines • ~{mb.approx_tokens.toLocaleString()} tokens
                </div>
                <div className="text-[10px] text-pink-300/80 font-mono">
                  {mb.chunk_count} vector chunks
                </div>
              </div>
            ))}
          </div>

          {/* Right: Editor & Vector Search Tester */}
          <div className="flex-1 p-4 flex flex-col gap-3 overflow-y-auto">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">
                  Memorybase Name
                </label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500"
                />
              </div>
              <div className="flex items-end gap-2">
                <label className="flex-1 inline-flex items-center justify-center gap-2 px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-semibold text-gray-200 cursor-pointer">
                  <Upload size={13} />
                  <span>Import .txt / .md / .csv Rules File</span>
                  <input type="file" accept=".txt,.md,.csv,.log,.json" onChange={handleFileUpload} className="hidden" />
                </label>
                {activeId && (
                  <button
                    type="button"
                    onClick={() => {
                      onSelect(activeId)
                      onClose()
                    }}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Check size={13} />
                    <span>Attach to Node</span>
                  </button>
                )}
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-[10px] font-bold text-gray-400 uppercase">
                  Rule Lines (200K+ Tokens Supported)
                </label>
                <span className="text-[10px] font-mono text-gray-400">
                  ~{Math.round(rawText.length / 4).toLocaleString()} tokens in buffer
                </span>
              </div>
              <textarea
                rows={9}
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                placeholder="Paste huge rule sheets line-by-line (e.g. 'Rule #104: If lead status is HOLD and state=Maharashtra...')"
                className="w-full bg-gray-950 border border-gray-800 rounded-xl p-3 text-xs text-gray-200 font-mono focus:outline-none focus:border-pink-500"
              />
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={saving || !rawText.trim()}
                onClick={() => handleIngest(false)}
                className="px-4 py-2 rounded-xl bg-pink-600 hover:bg-pink-500 disabled:opacity-40 text-white text-xs font-bold cursor-pointer flex items-center gap-1.5"
              >
                <Sparkles size={13} />
                <span>{saving ? 'Indexing into Vector DB...' : activeId ? 'Re-Index & Save Memorybase' : 'Create & Index Memorybase'}</span>
              </button>
              {activeId && (
                <button
                  type="button"
                  disabled={saving || !rawText.trim()}
                  onClick={() => handleIngest(true)}
                  className="px-3 py-2 rounded-xl bg-gray-800 hover:bg-gray-700 border border-gray-700 text-gray-200 text-xs font-semibold cursor-pointer"
                >
                  Append Rules
                </button>
              )}
            </div>

            {/* Live Top-3 Query Tester */}
            {activeId && (
              <div className="pt-3 border-t border-gray-800 space-y-2">
                <label className="text-[10px] font-bold text-pink-300 uppercase tracking-wider block">
                  Test Top-3 Vector Retrieval
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={testQuery}
                    onChange={(e) => setTestQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleTestQuery()
                    }}
                    placeholder="Sample row data query to retrieve Top 3 rules..."
                    className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-pink-500"
                  />
                  <button
                    type="button"
                    onClick={handleTestQuery}
                    className="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Search size={12} />
                    <span>Query Top 3</span>
                  </button>
                </div>

                {matches.length > 0 && (
                  <div className="space-y-1.5">
                    {matches.map((m, i) => (
                      <div key={m.id} className="rounded-lg bg-gray-950 border border-gray-800 p-2.5 text-[11px]">
                        <div className="flex items-center justify-between text-[10px] text-pink-300 font-mono mb-1">
                          <span>Match #{i + 1} ({m.id})</span>
                          <span>Score: {m.score}</span>
                        </div>
                        <pre className="whitespace-pre-wrap text-gray-300 font-mono">{m.text}</pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
