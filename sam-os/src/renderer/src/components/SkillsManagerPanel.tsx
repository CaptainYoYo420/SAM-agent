import React, { useCallback, useEffect, useState } from 'react'
import {
  BookOpen,
  Brain,
  ChevronDown,
  ChevronUp,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react'

interface LearnedSkillItem {
  id: string
  timestamp: number
  content: string
  decay_weight?: number
  metadata?: Record<string, any>
  entities?: string[]
}

interface WorkspaceSkillItem {
  name: string
  description?: string
  path?: string
  content?: string
}

export default function SkillsManagerPanel() {
  const [learnedSkills, setLearnedSkills] = useState<LearnedSkillItem[]>([])
  const [workspaceSkills, setWorkspaceSkills] = useState<WorkspaceSkillItem[]>([])
  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Learned Skill (HippoGraph SkillMemory) states
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState<LearnedSkillItem[] | null>(null)
  const [newLearnedText, setNewLearnedText] = useState('')
  const [savingLearned, setSavingLearned] = useState(false)

  // Named / Workspace Skill (.md + connectedSkills) states
  const [showAddNamed, setShowAddNamed] = useState(false)
  const [namedName, setNamedName] = useState('')
  const [namedDesc, setNamedDesc] = useState('')
  const [namedContent, setNamedContent] = useState('')
  const [savingNamed, setSavingNamed] = useState(false)
  const [expandedNamed, setExpandedNamed] = useState<Record<string, boolean>>({})

  const callApi = useCallback(async (endpoint: string, method = 'GET', body?: any) => {
    if (window.samAPI?.callLabApi) {
      const res = await window.samAPI.callLabApi(endpoint, method, body)
      if (!res?.success) throw new Error(res?.error || 'Request failed')
      return res.data
    }
    const resp = await fetch(`http://127.0.0.1:8765${endpoint}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    return await resp.json()
  }, [])

  const loadAllSkills = useCallback(async () => {
    setLoading(true)
    setErrorMsg(null)
    try {
      const [learnedRes, wsRes] = await Promise.all([
        callApi('/lab/skills/list?limit=200'),
        callApi('/lab/tools/skills'),
      ])
      setLearnedSkills(Array.isArray(learnedRes?.skills) ? learnedRes.skills : [])
      setWorkspaceSkills(Array.isArray(wsRes?.skills) ? wsRes.skills : [])
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to load skills')
    } finally {
      setLoading(false)
    }
  }, [callApi])

  useEffect(() => {
    loadAllSkills()
  }, [loadAllSkills])

  const flashStatus = (msg: string) => {
    setStatusMsg(msg)
    setTimeout(() => setStatusMsg(null), 3500)
  }

  const handleSearchLearned = async () => {
    const q = searchQuery.trim()
    if (!q) {
      setSearchResults(null)
      return
    }
    setErrorMsg(null)
    try {
      const res = await callApi('/lab/skills/query', 'POST', { query: q, top_k: 12 })
      setSearchResults(Array.isArray(res?.results) ? res.results : [])
    } catch (err: any) {
      setErrorMsg(err?.message || 'Skill query failed')
    }
  }

  const handleAddLearnedSkill = async (e: React.FormEvent) => {
    e.preventDefault()
    const content = newLearnedText.trim()
    if (!content) return
    setSavingLearned(true)
    setErrorMsg(null)
    try {
      await callApi('/lab/skills/store', 'POST', {
        content,
        metadata: { source: 'manual_lab' },
      })
      setNewLearnedText('')
      setSearchResults(null)
      await loadAllSkills()
      flashStatus('Saved skill into SAM Skill Memory!')
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to save learned skill')
    } finally {
      setSavingLearned(false)
    }
  }

  const handleDeleteLearnedSkill = async (id: string) => {
    setErrorMsg(null)
    try {
      await callApi(`/lab/skills/${encodeURIComponent(id)}`, 'DELETE')
      setLearnedSkills((prev) => prev.filter((s) => s.id !== id))
      if (searchResults) {
        setSearchResults((prev) => (prev ? prev.filter((s) => s.id !== id) : null))
      }
      flashStatus('Deleted skill from Skill Memory.')
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to delete learned skill')
    }
  }

  const handleClearLearnedSkills = async () => {
    if (!confirm('Clear all SAM-learned skills from HippoGraph Skill Memory?')) return
    setErrorMsg(null)
    try {
      await callApi('/lab/skills/clear', 'POST', {})
      setLearnedSkills([])
      setSearchResults(null)
      flashStatus('Cleared Skill Memory.')
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to clear Skill Memory')
    }
  }

  const handleAddNamedSkill = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!namedName.trim() || !namedContent.trim()) return
    setSavingNamed(true)
    setErrorMsg(null)
    try {
      await callApi('/lab/tools/skills', 'POST', {
        name: namedName.trim(),
        description: namedDesc.trim(),
        content: namedContent.trim(),
        save_to_graph: true,
      })
      setNamedName('')
      setNamedDesc('')
      setNamedContent('')
      setShowAddNamed(false)
      await loadAllSkills()
      flashStatus('Saved named skill to ~/.sam/skills & config!')
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to save named skill')
    } finally {
      setSavingNamed(false)
    }
  }

  const handleDeleteNamedSkill = async (name: string) => {
    if (!confirm(`Delete skill "${name}"?`)) return
    setErrorMsg(null)
    try {
      await callApi(`/lab/tools/skills/${encodeURIComponent(name)}`, 'DELETE')
      setWorkspaceSkills((prev) => prev.filter((s) => s.name !== name))
      flashStatus(`Removed skill "${name}".`)
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to delete skill')
    }
  }

  const displayedLearned = searchResults ?? learnedSkills

  return (
    <div className="h-full overflow-y-auto bg-[#080C14] p-5 space-y-4 text-xs text-gray-200">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0F172A] border border-gray-800 rounded-xl px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-emerald-500 to-cyan-600 flex items-center justify-center text-white shadow">
            <BookOpen size={16} />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white">SAM Skills &amp; Learned Procedures</h2>
            <p className="text-[11px] text-gray-400">
              Inspect skills automatically learned by SAM (<code>save_skill</code>) and manage reusable workspace skills (<code>~/.sam/skills</code>).
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {statusMsg && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[11px] font-medium">
              {statusMsg}
            </span>
          )}
          {errorMsg && (
            <span className="px-2.5 py-1 rounded-full bg-rose-500/15 border border-rose-500/40 text-rose-300 text-[11px] font-medium">
              {errorMsg}
            </span>
          )}
          <button
            type="button"
            onClick={loadAllSkills}
            disabled={loading}
            className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-gray-200 text-[11px] font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Two-Column Skills Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Column 1: Learned Skills (HippoGraph SkillMemory) */}
        <div className="bg-[#0F172A]/90 border border-gray-800 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between border-b border-gray-800 pb-2.5">
            <div className="flex items-center gap-2">
              <Brain size={15} className="text-emerald-400" />
              <span className="font-bold text-white text-xs">
                SAM Learned Skills ({learnedSkills.length})
              </span>
            </div>
            {learnedSkills.length > 0 && (
              <button
                type="button"
                onClick={handleClearLearnedSkills}
                className="text-[11px] text-rose-400 hover:text-rose-300 flex items-center gap-1 cursor-pointer"
              >
                <Trash2 size={12} /> Clear All
              </button>
            )}
          </div>

          {/* Search Recall */}
          <div className="flex items-center gap-1.5">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value)
                if (!e.target.value.trim()) setSearchResults(null)
              }}
              onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), handleSearchLearned())}
              placeholder="Search learned skills via PageRank..."
              className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-emerald-500"
            />
            <button
              type="button"
              onClick={handleSearchLearned}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold flex items-center gap-1 cursor-pointer"
            >
              <Search size={12} /> Recall
            </button>
            {searchResults !== null && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('')
                  setSearchResults(null)
                }}
                className="px-2 py-1.5 rounded-lg bg-gray-800 text-gray-300 hover:text-white cursor-pointer"
              >
                All
              </button>
            )}
          </div>

          {/* Add Learned Skill Form */}
          <form onSubmit={handleAddLearnedSkill} className="bg-gray-900/70 border border-gray-800 rounded-lg p-3 space-y-2">
            <label className="text-[10px] font-bold uppercase tracking-wider text-gray-400 block">
              Add Learned Procedure / Fix to Skill Memory
            </label>
            <textarea
              rows={2}
              value={newLearnedText}
              onChange={(e) => setNewLearnedText(e.target.value)}
              placeholder="e.g. Always run ffmpeg with -y and libx264 before uploading MP4 to Instagram Reels."
              className="w-full bg-gray-950 border border-gray-800 rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-emerald-500"
            />
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingLearned || !newLearnedText.trim()}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-bold text-[11px] flex items-center gap-1 cursor-pointer"
              >
                <Plus size={12} />
                <span>{savingLearned ? 'Saving...' : 'Add Learned Skill'}</span>
              </button>
            </div>
          </form>

          {/* List */}
          <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
            {displayedLearned.length === 0 ? (
              <div className="text-center text-gray-500 py-8 border border-dashed border-gray-800 rounded-lg">
                {searchResults !== null
                  ? 'No matching learned skills found.'
                  : 'No skills saved by SAM yet. SAM records them via save_skill or you can add one above.'}
              </div>
            ) : (
              displayedLearned.map((sk) => (
                <div
                  key={sk.id}
                  className="bg-gray-900/90 border border-gray-800 rounded-lg p-3 space-y-1.5 hover:border-emerald-500/40 transition"
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-gray-100 leading-relaxed whitespace-pre-wrap break-words flex-1">
                      {sk.content}
                    </p>
                    <button
                      type="button"
                      onClick={() => handleDeleteLearnedSkill(sk.id)}
                      className="text-gray-500 hover:text-rose-400 p-1 flex-shrink-0 cursor-pointer"
                      title="Delete learned skill"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                  <div className="flex items-center justify-between flex-wrap gap-1.5 text-[10px] text-gray-500">
                    <div className="flex flex-wrap gap-1">
                      {(sk.entities || []).slice(0, 5).map((ent) => (
                        <span
                          key={ent}
                          className="px-1.5 py-0.5 rounded bg-emerald-950/60 border border-emerald-800/50 text-emerald-300 font-mono"
                        >
                          {ent}
                        </span>
                      ))}
                    </div>
                    {sk.timestamp ? (
                      <span>{new Date(sk.timestamp * 1000).toLocaleString()}</span>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Column 2: Named / Workspace Skills (~/.sam/skills & connectedSkills) */}
        <div className="bg-[#0F172A]/90 border border-gray-800 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between border-b border-gray-800 pb-2.5">
            <div className="flex items-center gap-2">
              <Sparkles size={15} className="text-cyan-400" />
              <span className="font-bold text-white text-xs">
                Workspace &amp; Named Skills ({workspaceSkills.length})
              </span>
            </div>
            <button
              type="button"
              onClick={() => setShowAddNamed((v) => !v)}
              className="px-2.5 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer"
            >
              <Plus size={12} />
              <span>{showAddNamed ? 'Close Form' : 'New Named Skill'}</span>
            </button>
          </div>

          {showAddNamed && (
            <form onSubmit={handleAddNamedSkill} className="bg-gray-900 border border-cyan-800/50 rounded-lg p-3 space-y-2.5">
              <input
                type="text"
                value={namedName}
                onChange={(e) => setNamedName(e.target.value)}
                placeholder="Skill Name (e.g. deploy_nextjs, excel_cleanup)"
                className="w-full bg-gray-950 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono outline-none focus:border-cyan-500"
              />
              <input
                type="text"
                value={namedDesc}
                onChange={(e) => setNamedDesc(e.target.value)}
                placeholder="Short description of when SAM should use this skill..."
                className="w-full bg-gray-950 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white outline-none focus:border-cyan-500"
              />
              <textarea
                rows={5}
                value={namedContent}
                onChange={(e) => setNamedContent(e.target.value)}
                placeholder="Step-by-step instructions, commands, or Markdown playbook..."
                className="w-full bg-gray-950 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono outline-none focus:border-cyan-500"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowAddNamed(false)}
                  className="px-2.5 py-1 text-gray-400 hover:text-white cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingNamed || !namedName.trim() || !namedContent.trim()}
                  className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-white font-bold cursor-pointer"
                >
                  {savingNamed ? 'Saving...' : 'Save Skill'}
                </button>
              </div>
            </form>
          )}

          <div className="space-y-2 max-h-[520px] overflow-y-auto pr-1">
            {workspaceSkills.length === 0 ? (
              <div className="text-center text-gray-500 py-8 border border-dashed border-gray-800 rounded-lg">
                No named workspace skills saved yet. Click &quot;New Named Skill&quot; to add one.
              </div>
            ) : (
              workspaceSkills.map((sk) => {
                const isExp = Boolean(expandedNamed[sk.name])
                return (
                  <div
                    key={sk.name}
                    className="bg-gray-900/90 border border-gray-800 rounded-lg p-3 space-y-2 hover:border-cyan-500/40 transition"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="font-bold text-cyan-300 font-mono truncate">{sk.name}</div>
                        <div className="text-[11px] text-gray-400 truncate">
                          {sk.description || 'Workspace skill'}
                        </div>
                        {sk.path && (
                          <div className="text-[10px] text-gray-500 font-mono truncate mt-0.5">
                            {sk.path}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1 flex-shrink-0">
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedNamed((prev) => ({ ...prev, [sk.name]: !prev[sk.name] }))
                          }
                          className="p-1 text-gray-400 hover:text-cyan-300 cursor-pointer"
                          title={isExp ? 'Collapse' : 'View instructions'}
                        >
                          {isExp ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteNamedSkill(sk.name)}
                          className="p-1 text-gray-500 hover:text-rose-400 cursor-pointer"
                          title="Delete skill"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </div>

                    {isExp && sk.content && (
                      <pre className="bg-gray-950 border border-gray-800 rounded-lg p-2.5 text-[11px] font-mono text-gray-200 whitespace-pre-wrap max-h-56 overflow-y-auto">
                        {sk.content}
                      </pre>
                    )}
                  </div>
                )
              })
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
