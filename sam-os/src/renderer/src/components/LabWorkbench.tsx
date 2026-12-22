import React, { useState, useEffect } from 'react'
import {
  Brain,
  BookOpen,
  Play,
  Search,
  PlusCircle,
  Activity,
  GitFork,
  Trash2,
  CheckCircle2,
  AlertTriangle,
  Sliders,
  Sparkles,
  Star,
} from 'lucide-react'
import { useSamTheme } from '../utils/samTheme'
import { AppearancePopover } from './AppearancePopover'
import ConfigurationSection from './ConfigurationSection'
import UniversalToolsTester from './UniversalToolsTester'
import SkillsManagerPanel from './SkillsManagerPanel'
import FavoritesManagerPanel from './FavoritesManagerPanel'

type TabType =
  | 'configuration'
  | 'skills'
  | 'favorites'
  | 'universal_tools'
  | 'hippograph'
  | 'laya'

export default function LabWorkbench() {
  const getInitialTab = (): TabType => {
    try {
      const hash = window.location.hash
      const params = new URLSearchParams(hash.includes('?') ? hash.split('?')[1] : '')
      const t = params.get('tab')
      if (
        t &&
        [
          'configuration',
          'skills',
          'favorites',
          'universal_tools',
          'hippograph',
          'laya',
        ].includes(t)
      ) {
        return t as TabType
      }
    } catch {}
    return 'configuration'
  }

  const [activeTab, setActiveTab] = useState<TabType>(getInitialTab())
  const { theme } = useSamTheme()
  const [loading, setLoading] = useState(false)
  const [output, setOutput] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)

  // Listen for tab switch from main window
  useEffect(() => {
    if (window.samAPI?.onSwitchLabTab) {
      const unsub = window.samAPI.onSwitchLabTab((tab: string) => {
        if (
          [
            'configuration',
            'skills',
            'universal_tools',
            'hippograph',
            'laya',
          ].includes(tab)
        ) {
          setActiveTab(tab as TabType)
        }
      })
      return () => unsub?.()
    }
  }, [])

  // Hippograph state
  const [hippoQuery, setHippoQuery] = useState('project status report')
  const [hippoTopK, setHippoTopK] = useState(5)
  const [hippoStats, setHippoStats] = useState<any>(null)
  const [newContent, setNewContent] = useState('')
  const [newEntities, setNewEntities] = useState('')

  // Laya Decision Node state
  const [layaSubTab, setLayaSubTab] = useState<'choose' | 'decide' | 'evaluate'>('choose')
  const [layaChooseGoal, setLayaChooseGoal] = useState('Select the best CLI tool to install')
  const [layaChooseOptions, setLayaChooseOptions] = useState('[\n  "gh-cli",\n  "ripgrep",\n  "jq",\n  "fzf"\n]')
  const [layaChooseContext, setLayaChooseContext] = useState('User prompt: find and install tool to parse json')

  const [layaDecidePrompt, setLayaDecidePrompt] = useState('The app displays: "Install tool globally or in local venv?". Which branch should be taken?')
  const [layaDecideChoices, setLayaDecideChoices] = useState('["global", "venv", "cancel"]')
  const [layaDecideGoal, setLayaDecideGoal] = useState('Install tool cleanly without polluting host environment')
  const [layaDecideContext, setLayaDecideContext] = useState('User setting up node/python environment')

  const [layaEvalCondition, setLayaEvalCondition] = useState('Verify that the CLI command executed with exit code 0')
  const [layaEvalData, setLayaEvalData] = useState('{\n  "status": "success",\n  "exit_code": 0,\n  "output": "v1.2.3"\n}')
  const [layaEvalContext, setLayaEvalContext] = useState('Terminal execution verification')

  const [showRawJson, setShowRawJson] = useState(false)
  const [clearStatus, setClearStatus] = useState<string | null>(null)
  const [clearingMemory, setClearingMemory] = useState(false)

  // Helper to call backend lab API
  const apiCall = async (endpoint: string, method: string = 'GET', data?: any) => {
    setLoading(true)
    setError(null)
    try {
      const res = await window.samAPI.callLabApi(endpoint, method, data)
      if (res.success) {
        setOutput(res.data)
        return res.data
      } else {
        setError(res.error || 'Request failed')
        return null
      }
    } catch (err: any) {
      setError(err?.message || String(err))
      return null
    } finally {
      setLoading(false)
    }
  }

  const handleClearMemory = async (type: 'all' | 'episodic' | 'chat_and_memory' = 'all') => {
    let endpoint = '/lab/memory/clear'
    let label = 'All Memories'
    if (type === 'chat_and_memory') {
      endpoint = '/memory/clear-all'
      label = 'Entire Chat History & HippoGraph Memory'
    } else if (type === 'episodic') {
      endpoint = '/lab/episodic/clear'
      label = 'Episodic Memory (Brain 1: Hippograph)'
    }

    if (!confirm(`Are you sure you want to clear ${label}? This action cannot be undone.`)) {
      return
    }

    setClearingMemory(true)
    try {
      const res = await apiCall(endpoint, 'POST', {})
      if (res?.status === 'ok' || res?.message) {
        setClearStatus(res.message || `${label} cleared successfully.`)
        setTimeout(() => setClearStatus(null), 4000)
      }
      if (type === 'all' || type === 'episodic') {
        loadHippoStats()
      }
    } catch (err: any) {
      setError(`Failed to clear memory: ${err?.message || String(err)}`)
    } finally {
      setClearingMemory(false)
    }
  }

  // Load stats on mount
  useEffect(() => {
    loadHippoStats()
  }, [])

  const loadHippoStats = async () => {
    const data = await apiCall('/lab/episodic/stats')
    if (data) setHippoStats(data)
  }

  const handleHippoQuery = async () => {
    await apiCall('/lab/episodic/query', 'POST', { query: hippoQuery, top_k: hippoTopK })
  }

  const handleHippoStore = async () => {
    if (!newContent) return
    const entities = newEntities ? newEntities.split(',').map((e) => e.trim()) : []
    await apiCall('/lab/episodic/store', 'POST', { content: newContent, entities })
    setNewContent('')
    setNewEntities('')
    loadHippoStats()
  }

  const handleLayaChoose = async () => {
    try {
      const parsedOptions = JSON.parse(layaChooseOptions)
      await apiCall('/lab/laya/choose', 'POST', {
        goal: layaChooseGoal,
        options: parsedOptions,
        context: layaChooseContext,
      })
    } catch {
      setError('Invalid JSON in Choose Options.')
    }
  }

  const handleLayaDecide = async () => {
    try {
      const parsedChoices = JSON.parse(layaDecideChoices)
      await apiCall('/lab/laya/decide', 'POST', {
        prompt: layaDecidePrompt,
        choices: parsedChoices,
        goal: layaDecideGoal,
        context: layaDecideContext,
      })
    } catch {
      setError('Invalid JSON in Decide Choices.')
    }
  }

  const handleLayaEvaluate = async () => {
    try {
      const parsedData = JSON.parse(layaEvalData)
      await apiCall('/lab/laya/evaluate', 'POST', {
        condition: layaEvalCondition,
        data: parsedData,
        context: layaEvalContext,
      })
    } catch {
      setError('Invalid JSON in Evaluation Data.')
    }
  }

  const isFullWorkspaceTab =
    activeTab === 'configuration' ||
    activeTab === 'skills' ||
    activeTab === 'favorites' ||
    activeTab === 'universal_tools'

  return (
    <div
      data-sam-theme={theme}
      className="sam-themed-root h-screen w-screen flex flex-col bg-[#0B0F19] text-gray-200 font-sans overflow-hidden"
    >
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 bg-[#0F172A] border-b border-gray-800 flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-violet-600 via-indigo-600 to-cyan-500 flex items-center justify-center font-bold text-white shadow-md shadow-violet-500/20 text-sm">
            <Sparkles size={16} />
          </div>
          <div>
            <h1 className="text-sm font-bold text-white tracking-wide flex items-center gap-2">
              SAM Developer Laboratory & Tool Workbench
            </h1>
            <p className="text-[0.6875rem] text-gray-400">
              Autonomous Core Systems, Connected Tools, Hippograph & Configuration
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {clearStatus && (
            <div className="px-3 py-1 bg-emerald-950/80 border border-emerald-500/40 rounded-full text-[0.6875rem] text-emerald-300 flex items-center gap-1.5 animate-pulse">
              <CheckCircle2 size={13} className="text-emerald-400" />
              <span>{clearStatus}</span>
            </div>
          )}

          {/* Unified Global Appearance (Theme + Text Size synced across whole app) */}
          <AppearancePopover compact />

          <button
            type="button"
            onClick={() => window.samAPI?.openAutomationsWindow?.()}
            className="px-3 py-1.5 rounded-full bg-cyan-600/20 hover:bg-cyan-600/35 border border-cyan-500/40 text-cyan-300 text-[11px] font-bold flex items-center gap-1.5 cursor-pointer transition"
          >
            <GitFork size={12} /> SAM Automations ↗
          </button>

          <div className="flex items-center gap-2 text-xs bg-gray-900/80 px-3 py-1.5 rounded-full border border-gray-800">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span className="text-gray-300 font-mono text-[11px]">SIDECAR :8765 ONLINE</span>
          </div>
        </div>
      </div>

      {/* Navigation Tabs */}
      <div className="flex items-center gap-1 px-4 py-2 bg-[#0F172A]/90 border-b border-gray-800 flex-shrink-0 overflow-x-auto text-[11px]">
        <button
          onClick={() => {
            setActiveTab('configuration')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold transition cursor-pointer whitespace-nowrap ${
            activeTab === 'configuration'
              ? 'bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-md shadow-violet-500/30'
              : 'text-violet-400 hover:text-white hover:bg-violet-950/40 border border-violet-500/30'
          }`}
        >
          <Sliders size={13} className="text-violet-300" /> Configuration ⚙️
        </button>

        <button
          onClick={() => {
            setActiveTab('skills')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold transition cursor-pointer whitespace-nowrap ${
            activeTab === 'skills'
              ? 'bg-gradient-to-r from-emerald-600 to-teal-600 text-white shadow-md shadow-emerald-500/30'
              : 'text-emerald-400 hover:text-white hover:bg-emerald-950/40 border border-emerald-500/30'
          }`}
        >
          <BookOpen size={13} className="text-emerald-300" /> Skills 🧠
        </button>

        <button
          onClick={() => {
            setActiveTab('favorites')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold transition cursor-pointer whitespace-nowrap ${
            activeTab === 'favorites'
              ? 'bg-gradient-to-r from-amber-600 to-orange-600 text-white shadow-md shadow-amber-500/30'
              : 'text-amber-400 hover:text-white hover:bg-amber-950/40 border border-amber-500/30'
          }`}
        >
          <Star size={13} className="text-amber-300" /> Favorites ⭐
        </button>

        <button
          onClick={() => {
            setActiveTab('universal_tools')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold transition cursor-pointer whitespace-nowrap ${
            activeTab === 'universal_tools'
              ? 'bg-gradient-to-r from-cyan-600 via-blue-600 to-indigo-600 text-white shadow-md shadow-cyan-500/30'
              : 'text-cyan-400 hover:text-white hover:bg-cyan-950/40 border border-cyan-500/30'
          }`}
        >
          <Sparkles size={13} className="text-cyan-300" /> Connected Tools & Extension 🛠️
        </button>

        <button
          onClick={() => {
            setActiveTab('hippograph')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-medium transition cursor-pointer whitespace-nowrap ${
            activeTab === 'hippograph'
              ? 'bg-purple-600 text-white shadow-md shadow-purple-600/30'
              : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
          }`}
        >
          <Brain size={13} /> Brain 1: Hippograph 🧠
        </button>

        <button
          onClick={() => {
            setActiveTab('laya')
            setOutput(null)
          }}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-medium transition cursor-pointer whitespace-nowrap ${
            activeTab === 'laya'
              ? 'bg-gradient-to-r from-purple-600 to-pink-600 text-white shadow-md shadow-purple-600/30'
              : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
          }`}
        >
          <GitFork size={13} /> Laya Decision Node 🔀
        </button>
      </div>

      {/* Main Workspace Body */}
      {isFullWorkspaceTab ? (
        <div className="flex-1 overflow-hidden">
          {activeTab === 'configuration' && <ConfigurationSection />}
          {activeTab === 'skills' && <SkillsManagerPanel />}
          {activeTab === 'favorites' && <FavoritesManagerPanel />}
          {activeTab === 'universal_tools' && <UniversalToolsTester />}
        </div>
      ) : (
        <div className="flex-1 flex overflow-hidden">
          {/* Left Controls Column */}
          <div className="w-[420px] border-r border-gray-800/80 p-5 overflow-y-auto space-y-5 bg-[#0F172A]/50 flex-shrink-0 text-xs">
            {/* TAB: HIPPOGRAPH */}
            {activeTab === 'hippograph' && (
              <div className="space-y-4">
                <div className="bg-gray-900/80 p-3 rounded-xl border border-gray-800">
                  <div className="font-bold text-purple-400 uppercase tracking-wide mb-2 flex items-center gap-1.5">
                    <Activity size={14} /> Graph Statistics
                  </div>
                  {hippoStats ? (
                    <>
                      <div className="grid grid-cols-3 gap-2 text-center">
                        <div className="bg-gray-800/70 p-2 rounded-lg">
                          <div className="text-base font-bold text-white">{hippoStats.total_episodes}</div>
                          <div className="text-[10px] text-gray-400">Episodes</div>
                        </div>
                        <div className="bg-gray-800/70 p-2 rounded-lg">
                          <div className="text-base font-bold text-white">{hippoStats.total_edges}</div>
                          <div className="text-[10px] text-gray-400">Edges</div>
                        </div>
                        <div className="bg-gray-800/70 p-2 rounded-lg">
                          <div className="text-base font-bold text-white">{hippoStats.in_memory_nodes}</div>
                          <div className="text-[10px] text-gray-400">Nodes</div>
                        </div>
                      </div>
                      <div className="flex items-center justify-between mt-2.5 pt-2 border-t border-gray-800 flex-wrap gap-2">
                        <span className="text-[10px] text-gray-400">Database resets:</span>
                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() => handleClearMemory('episodic')}
                            disabled={clearingMemory}
                            className="bg-red-500/20 hover:bg-red-500/30 text-red-300 border border-red-500/30 px-2.5 py-1 rounded text-[11px] font-medium flex items-center gap-1 cursor-pointer transition"
                            title="Clear only episodic graph"
                          >
                            <Trash2 size={12} /> Clear Episodic
                          </button>
                          <button
                            onClick={() => handleClearMemory('chat_and_memory')}
                            disabled={clearingMemory}
                            className="bg-red-600 hover:bg-red-500 text-white px-2.5 py-1 rounded text-[11px] font-bold flex items-center gap-1 cursor-pointer transition shadow-xs"
                            title="Clear all chat history, context.md, and HippoGraph memory completely"
                          >
                            <Trash2 size={12} /> Wipe All Chat & HippoGraph
                          </button>
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="text-gray-500">Loading graph stats...</div>
                  )}
                </div>

                <div>
                  <label className="font-semibold text-gray-300 block mb-1">
                    Query Recall (PageRank + Decay)
                  </label>
                  <input
                    type="text"
                    value={hippoQuery}
                    onChange={(e) => setHippoQuery(e.target.value)}
                    placeholder="e.g. project deployment instructions"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-white outline-none focus:border-purple-500 font-mono text-xs"
                  />
                </div>

                <div className="flex items-center justify-between text-gray-400">
                  <span>Top K Results:</span>
                  <input
                    type="number"
                    min="1"
                    max="20"
                    value={hippoTopK}
                    onChange={(e) => setHippoTopK(Number(e.target.value))}
                    className="w-16 bg-gray-900 border border-gray-700 rounded px-2 py-1 text-center text-white"
                  />
                </div>

                <button
                  onClick={handleHippoQuery}
                  disabled={loading}
                  className="w-full bg-purple-600 hover:bg-purple-500 text-white font-bold py-2.5 rounded-lg flex items-center justify-center gap-2 cursor-pointer shadow-lg shadow-purple-600/20"
                >
                  <Search size={14} /> Run PageRank Recall
                </button>

                <hr className="border-gray-800" />

                <div className="space-y-2">
                  <div className="font-bold text-gray-300">Add Test Memory Episode</div>
                  <textarea
                    rows={2}
                    value={newContent}
                    onChange={(e) => setNewContent(e.target.value)}
                    placeholder="e.g. Node.js backend port is 8765"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                  />
                  <input
                    type="text"
                    value={newEntities}
                    onChange={(e) => setNewEntities(e.target.value)}
                    placeholder="Entities: nodejs, port, backend"
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white outline-none text-xs"
                  />
                  <button
                    onClick={handleHippoStore}
                    disabled={loading || !newContent}
                    className="w-full bg-gray-800 hover:bg-gray-700 text-gray-200 py-1.5 rounded-lg flex items-center justify-center gap-1.5 cursor-pointer text-xs"
                  >
                    <PlusCircle size={14} /> Store to Knowledge Graph
                  </button>
                </div>
              </div>
            )}

            {/* TAB: LAYA NODE */}
            {activeTab === 'laya' && (
              <div className="space-y-4">
                <div className="grid grid-cols-3 gap-1 bg-gray-900 p-1 rounded-lg border border-gray-800 text-[11px]">
                  <button
                    onClick={() => setLayaSubTab('choose')}
                    className={`py-1.5 rounded-md font-medium transition cursor-pointer ${
                      layaSubTab === 'choose'
                        ? 'bg-purple-600 text-white font-bold'
                        : 'text-gray-400 hover:text-white'
                    }`}
                  >
                    laya_choose
                  </button>
                  <button
                    onClick={() => setLayaSubTab('decide')}
                    className={`py-1.5 rounded-md font-medium transition cursor-pointer ${
                      layaSubTab === 'decide'
                        ? 'bg-purple-600 text-white font-bold'
                        : 'text-gray-400 hover:text-white'
                    }`}
                  >
                    laya_decide
                  </button>
                  <button
                    onClick={() => setLayaSubTab('evaluate')}
                    className={`py-1.5 rounded-md font-medium transition cursor-pointer ${
                      layaSubTab === 'evaluate'
                        ? 'bg-purple-600 text-white font-bold'
                        : 'text-gray-400 hover:text-white'
                    }`}
                  >
                    laya_evaluate
                  </button>
                </div>

                {layaSubTab === 'choose' && (
                  <div className="space-y-3">
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Goal</label>
                      <input
                        type="text"
                        value={layaChooseGoal}
                        onChange={(e) => setLayaChooseGoal(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">
                        Options (JSON Array)
                      </label>
                      <textarea
                        rows={3}
                        value={layaChooseOptions}
                        onChange={(e) => setLayaChooseOptions(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 font-mono text-purple-300 outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Context</label>
                      <input
                        type="text"
                        value={layaChooseContext}
                        onChange={(e) => setLayaChooseContext(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <button
                      onClick={handleLayaChoose}
                      disabled={loading}
                      className="w-full bg-gradient-to-r from-purple-600 to-pink-600 hover:from-purple-500 hover:to-pink-500 text-white font-bold py-2.5 rounded-lg flex items-center justify-center gap-2 cursor-pointer"
                    >
                      <Play size={14} /> Execute laya_choose
                    </button>
                  </div>
                )}

                {layaSubTab === 'decide' && (
                  <div className="space-y-3">
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Prompt / Question</label>
                      <textarea
                        rows={2}
                        value={layaDecidePrompt}
                        onChange={(e) => setLayaDecidePrompt(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Choices (JSON Array)</label>
                      <input
                        type="text"
                        value={layaDecideChoices}
                        onChange={(e) => setLayaDecideChoices(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 font-mono text-purple-300 outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Goal</label>
                      <input
                        type="text"
                        value={layaDecideGoal}
                        onChange={(e) => setLayaDecideGoal(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <button
                      onClick={handleLayaDecide}
                      disabled={loading}
                      className="w-full bg-gradient-to-r from-purple-600 to-pink-600 hover:from-purple-500 hover:to-pink-500 text-white font-bold py-2.5 rounded-lg flex items-center justify-center gap-2 cursor-pointer"
                    >
                      <Play size={14} /> Execute laya_decide
                    </button>
                  </div>
                )}

                {layaSubTab === 'evaluate' && (
                  <div className="space-y-3">
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Condition</label>
                      <input
                        type="text"
                        value={layaEvalCondition}
                        onChange={(e) => setLayaEvalCondition(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-white outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-gray-300 block mb-1">Data (JSON)</label>
                      <textarea
                        rows={3}
                        value={layaEvalData}
                        onChange={(e) => setLayaEvalData(e.target.value)}
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 font-mono text-purple-300 outline-none focus:border-purple-500 text-xs"
                      />
                    </div>
                    <button
                      onClick={handleLayaEvaluate}
                      disabled={loading}
                      className="w-full bg-gradient-to-r from-purple-600 to-pink-600 hover:from-purple-500 hover:to-pink-500 text-white font-bold py-2.5 rounded-lg flex items-center justify-center gap-2 cursor-pointer"
                    >
                      <Play size={14} /> Execute laya_evaluate
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Right Output Panel */}
          <div className="flex-1 p-5 overflow-y-auto flex flex-col bg-[#080C14]">
            <div className="flex items-center justify-between pb-3 border-b border-gray-800 mb-4">
              <div className="flex items-center gap-2">
                <span className="font-bold text-gray-300 text-xs">Response & Telemetry Log</span>
                {loading && (
                  <span className="text-[11px] text-purple-400 animate-pulse font-mono">
                    Executing...
                  </span>
                )}
              </div>

              {output && (
                <button
                  onClick={() => setShowRawJson(!showRawJson)}
                  className="text-[11px] text-gray-400 hover:text-white px-2 py-1 rounded bg-gray-800"
                >
                  {showRawJson ? 'Pretty View' : 'Raw JSON'}
                </button>
              )}
            </div>

            {error && (
              <div className="p-3 bg-rose-950/60 border border-rose-500/40 rounded-xl flex items-center gap-2 text-xs text-rose-300 mb-4">
                <AlertTriangle size={15} className="text-rose-400 flex-shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {output ? (
              <div className="flex-1 bg-gray-950 border border-gray-800/80 rounded-xl p-4 font-mono text-xs overflow-auto text-emerald-400">
                <pre className="whitespace-pre-wrap">{JSON.stringify(output, null, 2)}</pre>
              </div>
            ) : (
              <div className="flex-1 flex flex-col items-center justify-center text-gray-600 text-xs">
                <Activity size={32} className="opacity-30 mb-2" />
                <span>Select a laboratory tool on the left and execute to inspect results.</span>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
