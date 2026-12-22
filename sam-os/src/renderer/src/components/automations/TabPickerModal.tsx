import React, { useEffect, useState } from 'react'
import {
  X,
  RefreshCw,
  Globe,
  Search,
  Sparkles,
  Check,
  AlertCircle,
  Webhook,
  Play,
} from 'lucide-react'
import { AUTOMATIONS_API } from './types'

interface ChromeTabInfo {
  id: number
  title: string
  url: string
  active?: boolean
}

interface SnapshotElement {
  id?: number | string
  type: string
  label: string
  selector: string
  value?: string
  description?: string
}

interface CapturedApiItem {
  endpoint: string
  method: string
  status?: number
  type?: string
}

interface TabPickerModalProps {
  mode: 'elements' | 'apis'
  isOpen: boolean
  onClose: () => void
  onSelectElement?: (selector: string, tabId: number) => void
  onSelectApi?: (endpoint: string, tabId: number) => void
}

export const TabPickerModal: React.FC<TabPickerModalProps> = ({
  mode,
  isOpen,
  onClose,
  onSelectElement,
  onSelectApi,
}) => {
  const [tabs, setTabs] = useState<ChromeTabInfo[]>([])
  const [selectedTab, setSelectedTab] = useState<ChromeTabInfo | null>(null)
  const [loadingTabs, setLoadingTabs] = useState(false)
  const [loadingSnapshot, setLoadingSnapshot] = useState(false)
  const [elements, setElements] = useState<SnapshotElement[]>([])
  const [apis, setApis] = useState<CapturedApiItem[]>([])
  const [search, setSearch] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [testResult, setTestResult] = useState<string | null>(null)

  const loadTabs = async () => {
    setLoadingTabs(true)
    setError(null)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/tabs`)
      const data = await res.json()
      if (data.status === 'ok') {
        setTabs(data.tabs || [])
      } else {
        setError(data.error || 'Could not load Chrome tabs. Ensure SamTools extension is connected.')
      }
    } catch (e: any) {
      setError(e?.message || 'Failed reaching backend.')
    } finally {
      setLoadingTabs(false)
    }
  }

  useEffect(() => {
    if (isOpen) {
      loadTabs()
      setSelectedTab(null)
      setElements([])
      setApis([])
      setTestResult(null)
    }
  }, [isOpen])

  const inspectTab = async (tab: ChromeTabInfo) => {
    setSelectedTab(tab)
    setLoadingSnapshot(true)
    setError(null)
    setTestResult(null)
    try {
      if (mode === 'elements') {
        const res = await fetch(`${AUTOMATIONS_API}/tabs/${tab.id}/snapshot`)
        const data = await res.json()
        if (data.elements) {
          setElements(data.elements)
        }
        if (data.status !== 'ok' && data.error) {
          setError(data.error)
        }
      } else {
        const res = await fetch(`${AUTOMATIONS_API}/tabs/${tab.id}/apis`)
        const data = await res.json()
        setApis(data.endpoints || [])
        if (data.status !== 'ok' && data.error) {
          setError(data.error)
        }
      }
    } catch (e: any) {
      setError(e?.message || 'Snapshot inspection failed.')
    } finally {
      setLoadingSnapshot(false)
    }
  }

  const handleTestSelector = async (selector: string) => {
    if (!selectedTab || !selector) return
    setTestResult(`Testing ${selector}...`)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/tabs/${selectedTab.id}/test-element`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ selector }),
      })
      const data = await res.json()
      if (data.status === 'ok') {
        setTestResult(`✅ Found & highlighted "${selector}" on Tab ${selectedTab.id}`)
      } else {
        setTestResult(`⚠️ ${data.error || 'Element did not match.'}`)
      }
    } catch (e: any) {
      setTestResult(`⚠️ ${e?.message || 'Test request failed'}`)
    }
  }

  if (!isOpen) return null

  const filteredElements = elements.filter((el) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (
      String(el.label || '').toLowerCase().includes(q) ||
      String(el.selector || '').toLowerCase().includes(q) ||
      String(el.type || '').toLowerCase().includes(q)
    )
  })

  const filteredApis = apis.filter((ap) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (
      String(ap.endpoint || '').toLowerCase().includes(q) ||
      String(ap.method || '').toLowerCase().includes(q)
    )
  })

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[85vh] bg-[#0F172A] border border-gray-700 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        {/* Modal Header */}
        <div className="px-5 py-3.5 border-b border-gray-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            {mode === 'elements' ? (
              <Globe size={17} className="text-cyan-400" />
            ) : (
              <Webhook size={17} className="text-blue-400" />
            )}
            <div>
              <h3 className="text-sm font-bold text-white">
                {mode === 'elements'
                  ? 'Select Element from Opened Chrome Tabs'
                  : 'Select Captured API Request from Opened Chrome Tabs'}
              </h3>
              <p className="text-[11px] text-gray-400">
                Choose a live Chrome tab via SamTools, test selectors live, and insert directly into the node.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadTabs}
              className="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs text-gray-200 flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw size={12} className={loadingTabs ? 'animate-spin' : ''} />
              <span>Refresh Tabs</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-gray-800 cursor-pointer"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 flex min-h-0">
          {/* Left: Opened Tabs List */}
          <div className="w-72 border-r border-gray-800 overflow-y-auto p-3 space-y-1.5 bg-[#0B0F19]">
            <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider px-1 mb-1">
              Opened Browser Tabs ({tabs.length})
            </div>
            {tabs.map((tab) => {
              const isSel = selectedTab?.id === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => inspectTab(tab)}
                  className={`w-full text-left p-2.5 rounded-xl border transition cursor-pointer ${
                    isSel
                      ? 'bg-cyan-950/50 border-cyan-500/60 text-white'
                      : 'bg-gray-900/70 border-gray-800 text-gray-300 hover:border-gray-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 text-cyan-300">
                      Tab {tab.id}
                    </span>
                    {tab.active && (
                      <span className="text-[9px] font-bold text-emerald-400">ACTIVE</span>
                    )}
                  </div>
                  <div className="text-xs font-semibold truncate mt-1">{tab.title || 'Untitled'}</div>
                  <div className="text-[10px] text-gray-500 truncate font-mono">{tab.url}</div>
                </button>
              )
            })}
            {!loadingTabs && tabs.length === 0 && (
              <p className="text-xs text-gray-500 px-1 py-4">
                No tabs detected. Ensure Chrome with SamTools extension is running on port 7331.
              </p>
            )}
          </div>

          {/* Right: Snapshot Elements or APIs */}
          <div className="flex-1 flex flex-col min-w-0 p-4 space-y-3 overflow-hidden">
            {error && (
              <div className="px-3 py-2 rounded-lg bg-rose-950/60 border border-rose-500/40 text-xs text-rose-200 flex items-center gap-2">
                <AlertCircle size={14} className="text-rose-400 flex-shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {testResult && (
              <div className="px-3 py-2 rounded-lg bg-cyan-950/50 border border-cyan-500/40 text-xs text-cyan-200">
                {testResult}
              </div>
            )}

            {selectedTab && (
              <div className="relative">
                <Search size={13} className="absolute left-3 top-2.5 text-gray-500" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder={
                    mode === 'elements'
                      ? 'Search elements by label, tag type, or CSS selector...'
                      : 'Search captured API endpoints...'
                  }
                  className="w-full pl-8 pr-3 py-2 bg-gray-900 border border-gray-700 rounded-lg text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>
            )}

            <div className="flex-1 overflow-y-auto space-y-2 pr-1">
              {!selectedTab && (
                <div className="h-full flex flex-col items-center justify-center text-gray-500 text-xs gap-2">
                  <Sparkles size={20} className="text-cyan-500/50" />
                  <span>Select a tab on the left to inspect its live DOM elements / API calls.</span>
                </div>
              )}

              {loadingSnapshot && (
                <div className="py-8 text-center text-xs text-cyan-300 animate-pulse">
                  Scanning Tab {selectedTab?.id}...
                </div>
              )}

              {!loadingSnapshot && selectedTab && mode === 'elements' && (
                <>
                  {filteredElements.map((el, idx) => {
                    const selValue = el.selector || el.label
                    return (
                      <div
                        key={`${el.id || idx}_${selValue}`}
                        className="rounded-xl border border-gray-800 bg-gray-900/70 p-3 flex items-center justify-between gap-3 hover:border-gray-700 transition"
                      >
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <div className="flex items-center gap-2">
                            <span className="px-1.5 py-0.5 rounded bg-violet-500/15 border border-violet-500/30 text-violet-300 text-[10px] font-mono">
                              {el.type}
                            </span>
                            <span className="text-xs font-bold text-white truncate">
                              {el.label || el.description || '(unlabeled element)'}
                            </span>
                          </div>
                          <div className="text-[11px] font-mono text-cyan-300 truncate">
                            {el.selector || '(no css selector reported — uses label)'}
                          </div>
                          {el.value && (
                            <div className="text-[10px] text-gray-400 truncate">
                              Current value: {el.value}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5 flex-shrink-0">
                          <button
                            type="button"
                            onClick={() => handleTestSelector(selValue)}
                            className="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-[11px] font-semibold text-gray-200 flex items-center gap-1 cursor-pointer"
                            title="Highlight and verify element in Chrome"
                          >
                            <Play size={11} className="text-emerald-400" />
                            <span>Live Test</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              onSelectElement?.(selValue, selectedTab.id)
                              onClose()
                            }}
                            className="px-2.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-[11px] font-bold text-white flex items-center gap-1 cursor-pointer"
                          >
                            <Check size={11} />
                            <span>Select</span>
                          </button>
                        </div>
                      </div>
                    )
                  })}
                  {filteredElements.length === 0 && (
                    <p className="text-xs text-gray-500 text-center py-6">
                      No matching interactive elements found.
                    </p>
                  )}
                </>
              )}

              {!loadingSnapshot && selectedTab && mode === 'apis' && (
                <>
                  {filteredApis.map((ap, idx) => (
                    <div
                      key={`${ap.endpoint}_${idx}`}
                      className="rounded-xl border border-gray-800 bg-gray-900/70 p-3 flex items-center justify-between gap-3"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-300 text-[10px] font-mono font-bold">
                            {ap.method || 'GET'}
                          </span>
                          <span className="text-[10px] text-gray-400 font-mono">
                            status {ap.status || '-'}
                          </span>
                        </div>
                        <div className="text-xs font-mono text-white truncate mt-1">
                          {ap.endpoint}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          onSelectApi?.(ap.endpoint, selectedTab.id)
                          onClose()
                        }}
                        className="px-2.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-bold text-white cursor-pointer"
                      >
                        Use API
                      </button>
                    </div>
                  ))}
                  {filteredApis.length === 0 && (
                    <p className="text-xs text-gray-500 text-center py-6">
                      No captured fetch/XHR requests on this tab yet.
                    </p>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
