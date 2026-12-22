import React, { useEffect, useMemo, useState } from 'react'
import { Star, Plus, X, Search, Save, CheckCircle2, AlertTriangle, RefreshCw, Layers, Wrench } from 'lucide-react'

interface CatalogItem {
  name: string
  title?: string
  kind: 'tool' | 'node'
  group: string
  description: string
}

interface GroupItem {
  name: string
  source: string
}

export default function FavoritesManagerPanel() {
  const [tools, setTools] = useState<CatalogItem[]>([])
  const [nodes, setNodes] = useState<CatalogItem[]>([])
  const [groups, setGroups] = useState<GroupItem[]>([])
  const [favNodesTools, setFavNodesTools] = useState<string[]>([])
  const [favGroups, setFavGroups] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [kindFilter, setKindFilter] = useState<'all' | 'tool' | 'node'>('all')
  const [customNodeToolInput, setCustomNodeToolInput] = useState('')
  const [customGroupInput, setCustomGroupInput] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [banner, setBanner] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  const loadCatalogAndConfig = async () => {
    setLoading(true)
    try {
      let data: any = null
      if (window.samAPI?.callLabApi) {
        const res = await window.samAPI.callLabApi('/lab/favorites/catalog', 'GET')
        data = res?.data ?? res
      } else {
        const r = await fetch('http://127.0.0.1:8765/lab/favorites/catalog')
        data = await r.json()
      }
      if (data) {
        setTools(Array.isArray(data.tools) ? data.tools : [])
        setNodes(Array.isArray(data.nodes) ? data.nodes : [])
        setGroups(Array.isArray(data.groups) ? data.groups : [])
        setFavNodesTools(Array.isArray(data.favoriteNodesTools) ? data.favoriteNodesTools.slice(0, 15) : [])
        setFavGroups(Array.isArray(data.favoriteToolGroups) ? data.favoriteToolGroups.slice(0, 5) : [])
      }
    } catch (e: any) {
      setBanner({ type: 'err', text: `Failed to load catalog: ${e?.message || String(e)}` })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadCatalogAndConfig()
  }, [])

  const saveFavorites = async (nextNodesTools = favNodesTools, nextGroups = favGroups) => {
    setSaving(true)
    setBanner(null)
    try {
      const payload = {
        favoriteNodesTools: nextNodesTools.slice(0, 15),
        favoriteToolGroups: nextGroups.slice(0, 5),
      }
      if (window.samAPI?.updateConfig) {
        await window.samAPI.updateConfig(payload)
      } else {
        await fetch('http://127.0.0.1:8765/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        })
      }
      setBanner({
        type: 'ok',
        text: `Saved ${payload.favoriteNodesTools.length}/15 pinned nodes/tools and ${payload.favoriteToolGroups.length}/5 pinned groups into SAM's stable context.`,
      })
      setTimeout(() => setBanner(null), 4000)
    } catch (e: any) {
      setBanner({ type: 'err', text: `Save failed: ${e?.message || String(e)}` })
    } finally {
      setSaving(false)
    }
  }

  const toggleNodeTool = (name: string) => {
    const clean = name.trim()
    if (!clean) return
    if (favNodesTools.includes(clean)) {
      setFavNodesTools(favNodesTools.filter((x) => x !== clean))
      return
    }
    if (favNodesTools.length >= 15) {
      setBanner({ type: 'err', text: 'Limit reached: maximum 15 favorite nodes/tools can be pinned.' })
      return
    }
    setBanner(null)
    setFavNodesTools([...favNodesTools, clean])
  }

  const toggleGroup = (name: string) => {
    const clean = name.trim()
    if (!clean) return
    if (favGroups.includes(clean)) {
      setFavGroups(favGroups.filter((x) => x !== clean))
      return
    }
    if (favGroups.length >= 5) {
      setBanner({ type: 'err', text: 'Limit reached: maximum 5 favorite tool groups can be pinned.' })
      return
    }
    setBanner(null)
    setFavGroups([...favGroups, clean])
  }

  const addCustomNodeTool = () => {
    const clean = customNodeToolInput.trim()
    if (!clean) return
    if (!favNodesTools.includes(clean)) {
      if (favNodesTools.length >= 15) {
        setBanner({ type: 'err', text: 'Maximum 15 favorite nodes/tools reached.' })
        return
      }
      setFavNodesTools([...favNodesTools, clean])
    }
    setCustomNodeToolInput('')
  }

  const addCustomGroup = () => {
    const clean = customGroupInput.trim()
    if (!clean) return
    if (!favGroups.includes(clean)) {
      if (favGroups.length >= 5) {
        setBanner({ type: 'err', text: 'Maximum 5 favorite tool groups reached.' })
        return
      }
      setFavGroups([...favGroups, clean])
    }
    setCustomGroupInput('')
  }

  const filteredCatalog = useMemo(() => {
    const q = search.trim().toLowerCase()
    const combined =
      kindFilter === 'tool' ? tools : kindFilter === 'node' ? nodes : [...tools, ...nodes]
    if (!q) return combined
    return combined.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        (item.title || '').toLowerCase().includes(q) ||
        item.group.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q)
    )
  }, [tools, nodes, search, kindFilter])

  return (
    <div className="h-full overflow-y-auto p-6 bg-[#0B1120] text-gray-200 space-y-6">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-gray-800 pb-4">
          <div>
            <h1 className="text-lg font-bold text-white flex items-center gap-2">
              <Star size={18} className="text-amber-400 fill-amber-400" />
              Daily Favorites (Names Only in Stable Context)
            </h1>
            <p className="text-xs text-gray-400 mt-1">
              Pin up to <strong className="text-amber-300">15 nodes/tools</strong> and <strong className="text-amber-300">5 tool groups</strong> so SAM always remembers what you use daily. Only names are added to <code className="text-amber-300">stable_prefix</code> — SAM dynamically calls <code className="text-cyan-300">search_automations</code> or <code className="text-cyan-300">activate_toolset</code> to load full schemas on demand.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadCatalogAndConfig}
              disabled={loading}
              className="px-3 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs text-gray-200 flex items-center gap-1.5 cursor-pointer transition border border-gray-700"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} /> Refresh
            </button>
            <button
              type="button"
              onClick={() => saveFavorites()}
              disabled={saving}
              className="px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-xs font-bold text-white flex items-center gap-1.5 cursor-pointer transition shadow-md shadow-amber-600/20 disabled:opacity-50"
            >
              <Save size={13} /> {saving ? 'Saving...' : 'Save Favorites'}
            </button>
          </div>
        </div>

        {banner && (
          <div
            className={`px-4 py-2.5 rounded-xl border text-xs flex items-center gap-2 ${
              banner.type === 'ok'
                ? 'bg-emerald-950/50 border-emerald-700/60 text-emerald-300'
                : 'bg-red-950/50 border-red-700/60 text-red-300'
            }`}
          >
            {banner.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
            <span>{banner.text}</span>
          </div>
        )}

        {/* Active Pinned Buckets */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Pinned Nodes & Tools (max 15) */}
          <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider">
                <Wrench size={14} className="text-amber-400" />
                <span>Pinned Nodes &amp; Tools</span>
              </div>
              <span className="text-[11px] font-mono font-bold px-2 py-0.5 rounded bg-amber-950/60 border border-amber-800/50 text-amber-300">
                {favNodesTools.length} / 15
              </span>
            </div>

            <div className="flex flex-wrap gap-1.5 min-h-[42px] p-2 bg-gray-950/70 border border-gray-800/80 rounded-lg">
              {favNodesTools.length === 0 ? (
                <span className="text-[11px] text-gray-500 italic">
                  No nodes or tools pinned yet. Click items below or add by name.
                </span>
              ) : (
                favNodesTools.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() => toggleNodeTool(item)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-amber-500/15 border border-amber-500/40 text-amber-200 text-[11px] font-mono hover:bg-red-500/20 hover:border-red-500/40 hover:text-red-200 cursor-pointer transition"
                    title="Click to remove"
                  >
                    <span>{item}</span>
                    <X size={11} />
                  </button>
                ))
              )}
            </div>

            <div className="flex gap-2">
              <input
                type="text"
                value={customNodeToolInput}
                onChange={(e) => setCustomNodeToolInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && addCustomNodeTool()}
                placeholder="Add custom node/tool name (e.g. macro_login_crm)..."
                className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-amber-500"
              />
              <button
                type="button"
                onClick={addCustomNodeTool}
                className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs text-amber-300 border border-gray-700 flex items-center gap-1 cursor-pointer"
              >
                <Plus size={13} /> Add
              </button>
            </div>
          </div>

          {/* Pinned Tool Groups (max 5) */}
          <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider">
                <Layers size={14} className="text-cyan-400" />
                <span>Pinned Tool Groups</span>
              </div>
              <span className="text-[11px] font-mono font-bold px-2 py-0.5 rounded bg-cyan-950/60 border border-cyan-800/50 text-cyan-300">
                {favGroups.length} / 5
              </span>
            </div>

            <div className="flex flex-wrap gap-1.5 min-h-[42px] p-2 bg-gray-950/70 border border-gray-800/80 rounded-lg">
              {favGroups.length === 0 ? (
                <span className="text-[11px] text-gray-500 italic">
                  No tool groups pinned yet. Select from groups below.
                </span>
              ) : (
                favGroups.map((g) => (
                  <button
                    key={g}
                    type="button"
                    onClick={() => toggleGroup(g)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-cyan-500/15 border border-cyan-500/40 text-cyan-200 text-[11px] font-mono hover:bg-red-500/20 hover:border-red-500/40 hover:text-red-200 cursor-pointer transition"
                    title="Click to remove"
                  >
                    <span>{g}</span>
                    <X size={11} />
                  </button>
                ))
              )}
            </div>

            <div className="flex gap-2">
              <input
                type="text"
                value={customGroupInput}
                onChange={(e) => setCustomGroupInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && addCustomGroup()}
                placeholder="Add group name (e.g. browser, media, desktop)..."
                className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
              />
              <button
                type="button"
                onClick={addCustomGroup}
                className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs text-cyan-300 border border-gray-700 flex items-center gap-1 cursor-pointer"
              >
                <Plus size={13} /> Add
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5 pt-1">
              {groups.map((g) => {
                const pinned = favGroups.includes(g.name)
                return (
                  <button
                    key={g.name}
                    type="button"
                    onClick={() => toggleGroup(g.name)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-mono border cursor-pointer transition ${
                      pinned
                        ? 'bg-cyan-600/30 border-cyan-400 text-white font-bold'
                        : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-white hover:border-gray-700'
                    }`}
                  >
                    {pinned ? '★ ' : '+ '}
                    {g.name}
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        {/* Catalog Browser */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 min-w-[240px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter available tools & automation nodes..."
                className="w-full bg-gray-950 border border-gray-700 rounded-lg pl-9 pr-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500"
              />
            </div>
            <div className="flex items-center gap-1 bg-gray-950 p-1 rounded-lg border border-gray-800 text-[11px]">
              {(['all', 'tool', 'node'] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setKindFilter(k)}
                  className={`px-3 py-1 rounded-md font-bold capitalize cursor-pointer transition ${
                    kindFilter === k
                      ? 'bg-amber-600 text-white'
                      : 'text-gray-400 hover:text-white'
                  }`}
                >
                  {k === 'all' ? `All (${tools.length + nodes.length})` : k === 'tool' ? `Tools (${tools.length})` : `Nodes (${nodes.length})`}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-[380px] overflow-y-auto pr-1">
            {filteredCatalog.map((item) => {
              const pinned = favNodesTools.includes(item.name)
              return (
                <button
                  key={`${item.kind}:${item.name}`}
                  type="button"
                  onClick={() => toggleNodeTool(item.name)}
                  className={`text-left p-3 rounded-xl border transition cursor-pointer flex flex-col gap-1 ${
                    pinned
                      ? 'bg-amber-500/15 border-amber-500/60 text-white'
                      : 'bg-gray-950/60 border-gray-800 hover:border-gray-700 text-gray-300'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold truncate text-amber-200">
                      {item.name}
                    </span>
                    <span className="flex items-center gap-1 flex-shrink-0">
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-gray-800 text-gray-300 font-mono">
                        {item.kind}:{item.group}
                      </span>
                      <Star
                        size={13}
                        className={pinned ? 'text-amber-400 fill-amber-400' : 'text-gray-600'}
                      />
                    </span>
                  </div>
                  <p className="text-[11px] text-gray-400 line-clamp-2">{item.description || item.title}</p>
                </button>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}
