import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  NotebookPen,
  Plus,
  Pin,
  PinOff,
  FolderOpen,
  Table,
  BarChart3,
  Trash2,
  CheckCircle2,
  Mic,
  Copy,
  Check,
  Columns2,
  Eye,
  Code2,
} from 'lucide-react'
import MarkdownRenderer from './MarkdownRenderer'
import { LiveNotepadSnapshot } from '../types'

const API_BASE = 'http://127.0.0.1:8765'

interface SamChartSpec {
  kind?: 'bar' | 'line' | 'pie' | 'area'
  title?: string
  labels?: string[]
  values?: number[]
  series?: Array<{ name?: string; values: number[]; color?: string }>
}

const PALETTE = ['#22d3ee', '#a78bfa', '#34d399', '#f472b6', '#fbbf24', '#60a5fa']

const SamSvgChart: React.FC<{ spec: SamChartSpec }> = ({ spec }) => {
  const kind = (spec.kind || 'bar').toLowerCase()
  const labels = Array.isArray(spec.labels) ? spec.labels : []
  const values = Array.isArray(spec.values) ? spec.values.map((n) => Number(n) || 0) : []
  const width = 460
  const height = 210
  const pad = { top: 24, right: 20, bottom: 36, left: 44 }
  const innerW = width - pad.left - pad.right
  const innerH = height - pad.top - pad.bottom

  if (kind === 'pie' && values.length > 0) {
    const total = values.reduce((a, b) => a + Math.max(0, b), 0) || 1
    let startAngle = -Math.PI / 2
    const cx = 110
    const cy = 100
    const r = 74

    const slices = values.map((v, i) => {
      const frac = Math.max(0, v) / total
      const angle = frac * Math.PI * 2
      const endAngle = startAngle + angle
      const x1 = cx + r * Math.cos(startAngle)
      const y1 = cy + r * Math.sin(startAngle)
      const x2 = cx + r * Math.cos(endAngle)
      const y2 = cy + r * Math.sin(endAngle)
      const largeArc = angle > Math.PI ? 1 : 0
      const d =
        frac >= 0.999
          ? `M ${cx} ${cy - r} A ${r} ${r} 0 1 1 ${cx - 0.01} ${cy - r} Z`
          : `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`
      startAngle = endAngle
      return {
        d,
        color: PALETTE[i % PALETTE.length],
        label: labels[i] || `Item ${i + 1}`,
        val: v,
        pct: Math.round(frac * 100),
      }
    })

    return (
      <div className="my-3 rounded-xl border border-slate-700/80 bg-[#0B1220] p-3">
        {spec.title && <div className="text-xs font-bold text-cyan-200 mb-2">{spec.title}</div>}
        <div className="flex flex-wrap items-center gap-4">
          <svg width={220} height={200} viewBox="0 0 220 200" className="flex-shrink-0">
            {slices.map((s, i) => (
              <path key={i} d={s.d} fill={s.color} stroke="#0B1220" strokeWidth={2}>
                <title>{`${s.label}: ${s.val} (${s.pct}%)`}</title>
              </path>
            ))}
          </svg>
          <div className="space-y-1.5 text-xs">
            {slices.map((s, i) => (
              <div key={i} className="flex items-center gap-2 text-slate-200">
                <span className="w-2.5 h-2.5 rounded-sm flex-shrink-0" style={{ backgroundColor: s.color }} />
                <span className="font-medium">{s.label}:</span>
                <span className="font-mono text-cyan-300">
                  {s.val} ({s.pct}%)
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  const maxVal = Math.max(1, ...values, ...(spec.series || []).flatMap((s) => s.values || [0]))

  if (kind === 'line' || kind === 'area') {
    const pts = values.map((v, i) => {
      const x = pad.left + (values.length <= 1 ? innerW / 2 : (i / (values.length - 1)) * innerW)
      const y = pad.top + innerH - (v / maxVal) * innerH
      return { x, y, v, label: labels[i] || String(i + 1) }
    })
    const linePath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ')
    const areaPath =
      pts.length > 0
        ? `${linePath} L ${pts[pts.length - 1].x} ${pad.top + innerH} L ${pts[0].x} ${pad.top + innerH} Z`
        : ''

    return (
      <div className="my-3 rounded-xl border border-slate-700/80 bg-[#0B1220] p-3 overflow-x-auto">
        {spec.title && <div className="text-xs font-bold text-cyan-200 mb-2">{spec.title}</div>}
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
          <line x1={pad.left} y1={pad.top + innerH} x2={pad.left + innerW} y2={pad.top + innerH} stroke="#334155" />
          <line x1={pad.left} y1={pad.top} x2={pad.left} y2={pad.top + innerH} stroke="#334155" />
          {kind === 'area' && areaPath && <path d={areaPath} fill="rgba(34,211,238,0.18)" />}
          {linePath && <path d={linePath} fill="none" stroke="#22d3ee" strokeWidth={2.5} strokeLinejoin="round" />}
          {pts.map((p, idx) => (
            <g key={idx}>
              <circle cx={p.x} cy={p.y} r={4} fill="#a78bfa" stroke="#0B1220" strokeWidth={1.5}>
                <title>{`${p.label}: ${p.v}`}</title>
              </circle>
              <text x={p.x} y={p.y - 8} textAnchor="middle" fill="#cbd5e1" fontSize="10">
                {p.v}
              </text>
              <text x={p.x} y={pad.top + innerH + 16} textAnchor="middle" fill="#94a3b8" fontSize="10">
                {p.label.slice(0, 10)}
              </text>
            </g>
          ))}
        </svg>
      </div>
    )
  }

  // Default: Bar Chart
  const count = Math.max(1, values.length)
  const slotW = innerW / count
  const barW = Math.min(46, Math.max(14, slotW * 0.62))

  return (
    <div className="my-3 rounded-xl border border-slate-700/80 bg-[#0B1220] p-3 overflow-x-auto">
      {spec.title && <div className="text-xs font-bold text-cyan-200 mb-2">{spec.title}</div>}
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <line x1={pad.left} y1={pad.top + innerH} x2={pad.left + innerW} y2={pad.top + innerH} stroke="#334155" />
        <line x1={pad.left} y1={pad.top} x2={pad.left} y2={pad.top + innerH} stroke="#334155" />
        <text x={pad.left - 6} y={pad.top + 8} textAnchor="end" fill="#64748b" fontSize="9">
          {maxVal}
        </text>
        <text x={pad.left - 6} y={pad.top + innerH} textAnchor="end" fill="#64748b" fontSize="9">
          0
        </text>
        {values.map((v, i) => {
          const barH = Math.max(2, (Math.max(0, v) / maxVal) * innerH)
          const x = pad.left + i * slotW + (slotW - barW) / 2
          const y = pad.top + innerH - barH
          const lbl = labels[i] || `Item ${i + 1}`
          return (
            <g key={i}>
              <rect x={x} y={y} width={barW} height={barH} rx={4} fill={PALETTE[i % PALETTE.length]}>
                <title>{`${lbl}: ${v}`}</title>
              </rect>
              <text x={x + barW / 2} y={y - 5} textAnchor="middle" fill="#e2e8f0" fontSize="10" fontWeight="bold">
                {v}
              </text>
              <text x={x + barW / 2} y={pad.top + innerH + 16} textAnchor="middle" fill="#94a3b8" fontSize="10">
                {lbl.slice(0, 12)}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

/** Lightweight local flowchart diagram renderer for `flowchart` / `graph` Mermaid fences without external CDN calls. */
const MermaidDiagramBlock: React.FC<{ code: string }> = ({ code }) => {
  const { nodes, edges } = useMemo(() => {
    const nodeMap = new Map<string, string>()
    const edgeList: Array<{ from: string; to: string; label?: string }> = []
    const lines = code.split('\n').map((l) => l.trim()).filter(Boolean)

    const extractLabel = (rawToken: string): { id: string; label: string } => {
      const m = /^([A-Za-z0-9_]+)(?:\s*[\[\(\{]+["']?(.+?)["']?[\]\)\}]+)?/.exec(rawToken.trim())
      if (!m) {
        const id = rawToken.trim().replace(/[^A-Za-z0-9_]/g, '_') || 'N'
        return { id, label: rawToken.trim() }
      }
      return { id: m[1], label: (m[2] || m[1]).trim() }
    }

    for (const ln of lines) {
      if (/^(flowchart|graph|sequenceDiagram|stateDiagram|classDiagram|erDiagram)\b/i.test(ln)) continue
      const arrowMatch = /^(.+?)\s*--(?:>|[^>]*-->|\|([^|]+)\|)\s*(.+)$/.exec(ln)
      const simpleMatch = /^(.+?)\s*(?:-->|->)\s*(?:\|([^|]+)\|\s*)?(.+)$/.exec(ln)
      const m = simpleMatch || arrowMatch
      if (m) {
        const left = extractLabel(m[1])
        const lbl = m[2]?.trim()
        const right = extractLabel(m[3])
        if (!nodeMap.has(left.id) || left.label !== left.id) nodeMap.set(left.id, left.label)
        if (!nodeMap.has(right.id) || right.label !== right.id) nodeMap.set(right.id, right.label)
        edgeList.push({ from: left.id, to: right.id, label: lbl })
      }
    }

    return {
      nodes: Array.from(nodeMap.entries()).map(([id, label]) => ({ id, label })),
      edges: edgeList,
    }
  }, [code])

  if (nodes.length === 0) {
    return (
      <pre className="my-2 rounded-xl border border-slate-700 bg-slate-900 p-3 text-xs font-mono text-cyan-200 overflow-x-auto">
        {code}
      </pre>
    )
  }

  return (
    <div className="my-3 rounded-xl border border-violet-500/40 bg-[#0B1220] p-3 space-y-2">
      <div className="text-[10px] font-mono uppercase tracking-wider text-violet-300 font-bold">
        Diagram Graph
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {edges.length > 0
          ? edges.map((e, i) => {
              const fromLbl = nodes.find((n) => n.id === e.from)?.label || e.from
              const toLbl = nodes.find((n) => n.id === e.to)?.label || e.to
              return (
                <div
                  key={i}
                  className="flex items-center gap-1.5 rounded-lg bg-slate-900/90 border border-slate-700/80 px-2.5 py-1.5 text-xs"
                >
                  <span className="px-2 py-0.5 rounded bg-cyan-500/20 border border-cyan-400/40 text-cyan-200 font-semibold">
                    {fromLbl}
                  </span>
                  <span className="text-violet-300 font-mono text-[11px]">
                    {e.label ? `--(${e.label})-->` : '──▶'}
                  </span>
                  <span className="px-2 py-0.5 rounded bg-violet-500/20 border border-violet-400/40 text-violet-200 font-semibold">
                    {toLbl}
                  </span>
                </div>
              )
            })
          : nodes.map((n) => (
              <span
                key={n.id}
                className="px-2.5 py-1 rounded-lg bg-cyan-500/20 border border-cyan-400/40 text-cyan-200 text-xs font-semibold"
              >
                {n.label}
              </span>
            ))}
      </div>
    </div>
  )
}

function splitMarkdownBlocks(md: string): Array<{ type: 'md' | 'chart' | 'mermaid' | 'html'; content: string }> {
  const blocks: Array<{ type: 'md' | 'chart' | 'mermaid' | 'html'; content: string }> = []
  const regex = /```(sam-chart|mermaid|html)\n([\s\S]*?)```/gi
  let lastIndex = 0
  let m: RegExpExecArray | null

  while ((m = regex.exec(md)) !== null) {
    if (m.index > lastIndex) {
      blocks.push({ type: 'md', content: md.slice(lastIndex, m.index) })
    }
    const lang = m[1].toLowerCase()
    const kind: 'chart' | 'mermaid' | 'html' =
      lang === 'mermaid' ? 'mermaid' : lang === 'html' ? 'html' : 'chart'
    blocks.push({ type: kind, content: m[2].trim() })
    lastIndex = m.index + m[0].length
  }

  if (lastIndex < md.length) {
    blocks.push({ type: 'md', content: md.slice(lastIndex) })
  }
  return blocks
}

export const LiveNotepadWindow: React.FC = () => {
  const [snap, setSnap] = useState<LiveNotepadSnapshot | null>(null)
  const [editorText, setEditorText] = useState('')
  const [viewMode, setViewMode] = useState<'split' | 'preview' | 'editor'>('split')
  const [pinnedOnTop, setPinnedOnTop] = useState(false)
  const [savingState, setSavingState] = useState<'saved' | 'saving'>('saved')
  const [lastSavedClock, setLastSavedClock] = useState<string>('')
  const [copied, setCopied] = useState(false)
  const [newNoteModalOpen, setNewNoteModalOpen] = useState(false)
  const [newNoteTitle, setNewNoteTitle] = useState('')
  const [chartModalOpen, setChartModalOpen] = useState(false)
  const [chartKind, setChartKind] = useState<'bar' | 'line' | 'pie' | 'mermaid'>('bar')
  const [chartTitle, setChartTitle] = useState('Summary Chart')
  const [chartLabels, setChartLabels] = useState('Q1, Q2, Q3, Q4')
  const [chartValues, setChartValues] = useState('12, 19, 15, 26')
  const [mermaidCode, setMermaidCode] = useState('flowchart LR\n  Discuss[Voice Discussion] --> Note[Live Notepad]\n  Note --> Plan[Editable Plan]')

  const saveDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const dirtyLocalRef = useRef(false)

  const applySnapshot = useCallback((next: LiveNotepadSnapshot) => {
    setSnap(next)
    if (!dirtyLocalRef.current) {
      setEditorText(next.content || '')
    }
    setLastSavedClock(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }))
  }, [])

  const callNotepadApi = useCallback(async (action: string, payload: Record<string, any> = {}) => {
    const res = await fetch(`${API_BASE}/notepad/action`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, ...payload }),
    })
    if (res.ok) {
      const data = await res.json()
      dirtyLocalRef.current = false
      applySnapshot(data)
      setSavingState('saved')
    }
  }, [applySnapshot])

  useEffect(() => {
    fetch(`${API_BASE}/notepad/state`)
      .then((r) => r.json())
      .then((d) => {
        if (d?.active_file) applySnapshot(d)
      })
      .catch(() => {})

    const es = new EventSource(`${API_BASE}/live/events`)
    const onNotepadEvt = (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data)
        if (data?.notepad) {
          if (!dirtyLocalRef.current) {
            applySnapshot(data.notepad)
          } else {
            setSnap(data.notepad)
          }
        }
      } catch {}
    }
    es.addEventListener('notepad_updated', onNotepadEvt)
    es.addEventListener('open_notepad_window', onNotepadEvt)
    return () => {
      es.close()
    }
  }, [applySnapshot])

  const handleEditorChange = (val: string) => {
    setEditorText(val)
    dirtyLocalRef.current = true
    setSavingState('saving')
    if (saveDebounceRef.current) clearTimeout(saveDebounceRef.current)
    saveDebounceRef.current = setTimeout(() => {
      callNotepadApi('set_content', { content: val, file_name: snap?.active_file })
    }, 350)
  }

  const handleToggleAlwaysOnTop = async () => {
    const next = !pinnedOnTop
    setPinnedOnTop(next)
    await window.samAPI?.setNotepadAlwaysOnTop?.(next)
  }

  const handleInsertQuickTable = async () => {
    await callNotepadApi('insert_table', {
      title: 'Notes Table',
      headers: ['Topic', 'Key Point', 'Action'],
      rows: [
        ['Item 1', 'Details here', 'Next step'],
        ['Item 2', 'Details here', 'Owner'],
      ],
      file_name: snap?.active_file,
    })
  }

  const handleCreateChart = async () => {
    if (chartKind === 'mermaid') {
      await callNotepadApi('insert_graph', {
        graph_kind: 'mermaid',
        title: chartTitle,
        mermaid_code: mermaidCode,
        file_name: snap?.active_file,
      })
    } else {
      const labels = chartLabels.split(',').map((s) => s.trim()).filter(Boolean)
      const values = chartValues.split(',').map((s) => parseFloat(s.trim()) || 0)
      await callNotepadApi('insert_graph', {
        graph_kind: chartKind,
        title: chartTitle,
        labels,
        values,
        file_name: snap?.active_file,
      })
    }
    setChartModalOpen(false)
  }

  const handleCreateNewNote = async () => {
    const title = newNoteTitle.trim() || `Session Note`
    await callNotepadApi('open', { title, file_name: `${title.toLowerCase().replace(/\s+/g, '_')}.md` })
    setNewNoteTitle('')
    setNewNoteModalOpen(false)
  }

  const editedLineSet = useMemo(() => new Set<number>(snap?.last_edited_lines || []), [snap?.last_edited_lines])
  const editorLines = useMemo(() => editorText.split('\n'), [editorText])
  const previewBlocks = useMemo(() => splitMarkdownBlocks(editorText), [editorText])
  const isHtmlDocument = useMemo(() => {
    const fn = String(snap?.active_file || '').toLowerCase()
    if (fn.endsWith('.html') || fn.endsWith('.htm')) return true
    const trimmed = editorText.trim().toLowerCase()
    return trimmed.startsWith('<!doctype html') || trimmed.startsWith('<html')
  }, [editorText, snap?.active_file])

  return (
    <div className="h-screen w-screen flex flex-col bg-[#080E1A] text-slate-100 font-sans overflow-hidden">
      {/* Top Bar */}
      <div className="px-4 py-2.5 bg-[#0F172A] border-b border-slate-800 flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-emerald-500 to-cyan-500 flex items-center justify-center text-white shadow">
            <NotebookPen size={16} />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-bold text-sm text-white">SAM Live Notepad</span>
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full font-mono flex items-center gap-1 ${
                  savingState === 'saving'
                    ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                    : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                }`}
              >
                <CheckCircle2 size={10} />
                <span>{savingState === 'saving' ? 'Saving...' : `Auto-saved ${lastSavedClock || ''}`}</span>
              </span>
            </div>
            <button
              type="button"
              onClick={() => snap?.active_path && window.samAPI?.openPath?.(snap.notes_dir || snap.active_path)}
              className="text-[10px] font-mono text-cyan-300/80 hover:text-cyan-200 flex items-center gap-1 truncate max-w-[340px] cursor-pointer"
              title="Open default SAM notes folder (~/sam_workspace/notes/)"
            >
              <FolderOpen size={10} />
              <span className="truncate">{snap?.active_path || '~/sam_workspace/notes/'}</span>
            </button>
          </div>
        </div>

        {/* File Switcher + Actions */}
        <div className="flex flex-wrap items-center gap-1.5">
          <select
            value={snap?.active_file || ''}
            onChange={(e) => e.target.value && callNotepadApi('load_note', { file_name: e.target.value })}
            className="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-xs text-slate-200 font-mono max-w-[190px]"
          >
            {(snap?.notes || []).map((n) => (
              <option key={n.file_name} value={n.file_name}>
                {n.file_name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setNewNoteModalOpen(true)}
            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-cyan-200 flex items-center gap-1 cursor-pointer"
            title="Create new note file"
          >
            <Plus size={12} />
            <span>New</span>
          </button>

          <button
            type="button"
            onClick={() => callNotepadApi('set_listen_and_note', { listen_and_note: !snap?.listen_and_note })}
            className={`px-2.5 py-1 rounded-lg text-xs font-bold flex items-center gap-1 cursor-pointer border transition ${
              snap?.listen_and_note
                ? 'bg-emerald-500/25 border-emerald-400 text-emerald-200 animate-pulse'
                : 'bg-slate-800 border-slate-700 text-slate-300 hover:text-white'
            }`}
            title="Toggle SAM Listen & Note mode"
          >
            <Mic size={12} />
            <span>{snap?.listen_and_note ? 'Listening & Noting' : 'Listen & Note'}</span>
          </button>

          <button
            type="button"
            onClick={handleInsertQuickTable}
            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200 flex items-center gap-1 cursor-pointer"
            title="Insert Markdown Table"
          >
            <Table size={12} className="text-violet-300" />
            <span>Table</span>
          </button>

          <button
            type="button"
            onClick={() => setChartModalOpen(true)}
            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200 flex items-center gap-1 cursor-pointer"
            title="Insert Graph / Diagram"
          >
            <BarChart3 size={12} className="text-cyan-300" />
            <span>Graph</span>
          </button>

          <div className="flex rounded-lg border border-slate-700 bg-slate-900 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('split')}
              className={`px-2 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                viewMode === 'split' ? 'bg-cyan-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
              title="Split Editor + Preview"
            >
              <Columns2 size={11} />
            </button>
            <button
              type="button"
              onClick={() => setViewMode('preview')}
              className={`px-2 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                viewMode === 'preview' ? 'bg-cyan-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
              title="Rendered Preview (Tables & Graphs)"
            >
              <Eye size={11} />
            </button>
            <button
              type="button"
              onClick={() => setViewMode('editor')}
              className={`px-2 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                viewMode === 'editor' ? 'bg-cyan-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
              title="Line Editor"
            >
              <Code2 size={11} />
            </button>
          </div>

          <button
            type="button"
            onClick={async () => {
              await navigator.clipboard.writeText(editorText)
              setCopied(true)
              setTimeout(() => setCopied(false), 1600)
            }}
            className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200 cursor-pointer"
            title="Copy Markdown"
          >
            {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
          </button>

          <button
            type="button"
            onClick={handleToggleAlwaysOnTop}
            className={`px-2 py-1 rounded-lg border text-xs cursor-pointer ${
              pinnedOnTop
                ? 'bg-amber-500/25 border-amber-400 text-amber-200'
                : 'bg-slate-800 border-slate-700 text-slate-400 hover:text-white'
            }`}
            title={pinnedOnTop ? 'Unpin Always on Top' : 'Pin Always on Top'}
          >
            {pinnedOnTop ? <Pin size={12} /> : <PinOff size={12} />}
          </button>

          {snap?.active_file && (
            <button
              type="button"
              onClick={() => callNotepadApi('clear', { file_name: snap.active_file })}
              className="px-2 py-1 rounded-lg bg-slate-800 hover:bg-rose-900/60 border border-slate-700 text-xs text-slate-400 hover:text-rose-200 cursor-pointer"
              title="Clear Current Note"
            >
              <Trash2 size={12} />
            </button>
          )}
        </div>
      </div>

      {/* Main Split Workspace */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {(viewMode === 'split' || viewMode === 'editor') && (
          <div
            className={`${
              viewMode === 'split' ? 'w-1/2 border-r border-slate-800' : 'w-full'
            } flex flex-col min-h-0 bg-[#070B14]`}
          >
            <div className="px-3 py-1 bg-slate-900/70 border-b border-slate-800/80 text-[10px] font-mono text-slate-400 flex items-center justify-between">
              <span>MARKDOWN / LINE EDITOR ({editorLines.length} lines)</span>
              {snap?.last_edited_lines && snap.last_edited_lines.length > 0 && (
                <span className="text-emerald-300">
                  SAM edited line{snap.last_edited_lines.length > 1 ? 's' : ''}{' '}
                  {snap.last_edited_lines.join(', ')}
                </span>
              )}
            </div>
            <div className="flex-1 flex overflow-auto font-mono text-xs leading-6">
              {/* Line Number Gutter */}
              <div className="py-3 px-2 bg-[#05080F] border-r border-slate-800/60 text-right select-none flex-shrink-0">
                {editorLines.map((_, idx) => {
                  const ln = idx + 1
                  const isHighlighted = editedLineSet.has(ln)
                  return (
                    <div
                      key={ln}
                      className={`px-1 rounded text-[11px] leading-6 ${
                        isHighlighted
                          ? 'bg-emerald-500/25 text-emerald-300 font-bold'
                          : 'text-slate-600'
                      }`}
                    >
                      {ln}
                    </div>
                  )
                })}
              </div>

              <textarea
                value={editorText}
                onChange={(e) => handleEditorChange(e.target.value)}
                spellCheck={false}
                placeholder="Tell SAM 'listen and note' or type Markdown, tables, and charts here..."
                className="flex-1 w-full h-full bg-transparent text-slate-100 p-3 outline-none resize-none leading-6 font-mono text-xs"
              />
            </div>
          </div>
        )}

        {(viewMode === 'split' || viewMode === 'preview') && (
          <div
            className={`${
              viewMode === 'split' ? 'w-1/2' : 'w-full'
            } flex flex-col min-h-0 bg-slate-950 overflow-y-auto p-4`}
          >
            {isHtmlDocument ? (
              <div className="flex-1 flex flex-col min-h-[420px] rounded-2xl overflow-hidden border border-cyan-500/30 bg-white shadow-xl">
                <div className="px-3 py-1.5 bg-slate-900 text-cyan-300 text-[10px] font-mono font-bold border-b border-slate-800 flex items-center justify-between">
                  <span>LIVE RENDERED HTML DESIGN ({snap?.active_file || 'preview.html'})</span>
                </div>
                <iframe
                  sandbox="allow-scripts"
                  srcDoc={editorText}
                  title={snap?.active_file || 'Live HTML Preview'}
                  className="w-full flex-1 bg-white min-h-[420px]"
                />
              </div>
            ) : (
              <div className="max-w-3xl w-full mx-auto bg-white text-slate-900 rounded-2xl p-5 shadow-xl border border-slate-200/80 space-y-2">
                {previewBlocks.map((blk, i) => {
                  if (blk.type === 'chart') {
                    try {
                      const spec = JSON.parse(blk.content) as SamChartSpec
                      return <SamSvgChart key={i} spec={spec} />
                    } catch {
                      return (
                        <pre key={i} className="text-xs bg-slate-900 text-rose-200 p-2 rounded">
                          {blk.content}
                        </pre>
                      )
                    }
                  }
                  if (blk.type === 'mermaid') {
                    return <MermaidDiagramBlock key={i} code={blk.content} />
                  }
                  if (blk.type === 'html') {
                    return (
                      <div key={i} className="my-3 rounded-xl overflow-hidden border border-cyan-500/40 shadow">
                        <div className="px-2.5 py-1 bg-slate-900 text-cyan-300 text-[10px] font-mono font-bold">
                          HTML DESIGN PREVIEW
                        </div>
                        <iframe
                          sandbox="allow-scripts"
                          srcDoc={blk.content}
                          title={`HTML Block ${i}`}
                          className="w-full h-72 bg-white border-0"
                        />
                      </div>
                    )
                  }
                  if (!blk.content.trim()) return null
                  return <MarkdownRenderer key={i} content={blk.content} />
                })}
                {!editorText.trim() && (
                  <div className="text-sm text-slate-400 italic py-8 text-center">
                    Start speaking with &quot;Listen &amp; Note&quot; or ask SAM to draft tables, HTML designs, and charts here. Every change auto-saves to ~/sam_workspace/notes/.
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* New Note Modal */}
      {newNoteModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-slate-900 border border-slate-700 rounded-2xl p-4 space-y-3 shadow-2xl">
            <div className="text-sm font-bold text-white">Create New Auto-Saved Note</div>
            <input
              type="text"
              value={newNoteTitle}
              onChange={(e) => setNewNoteTitle(e.target.value)}
              placeholder="e.g. Architecture Brainstorm"
              autoFocus
              className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white outline-none focus:border-cyan-500"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setNewNoteModalOpen(false)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleCreateNewNote}
                className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-bold text-white cursor-pointer"
              >
                Create Note
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Insert Chart / Graph Modal */}
      {chartModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-slate-900 border border-slate-700 rounded-2xl p-4 space-y-3 shadow-2xl">
            <div className="text-sm font-bold text-white">Insert Chart or Diagram</div>
            <div className="grid grid-cols-4 gap-1.5">
              {(['bar', 'line', 'pie', 'mermaid'] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setChartKind(k)}
                  className={`py-1.5 rounded-lg text-xs font-bold uppercase cursor-pointer border ${
                    chartKind === k
                      ? 'bg-cyan-600/30 border-cyan-400 text-white'
                      : 'bg-slate-800 border-slate-700 text-slate-400'
                  }`}
                >
                  {k}
                </button>
              ))}
            </div>
            <input
              type="text"
              value={chartTitle}
              onChange={(e) => setChartTitle(e.target.value)}
              placeholder="Chart Title"
              className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white"
            />
            {chartKind === 'mermaid' ? (
              <textarea
                rows={4}
                value={mermaidCode}
                onChange={(e) => setMermaidCode(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg p-2.5 text-xs font-mono text-cyan-200"
              />
            ) : (
              <div className="space-y-2">
                <input
                  type="text"
                  value={chartLabels}
                  onChange={(e) => setChartLabels(e.target.value)}
                  placeholder="Labels (comma-separated: Q1, Q2, Q3)"
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white"
                />
                <input
                  type="text"
                  value={chartValues}
                  onChange={(e) => setChartValues(e.target.value)}
                  placeholder="Values (comma-separated: 12, 19, 15)"
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white"
                />
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setChartModalOpen(false)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleCreateChart}
                className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-bold text-white cursor-pointer"
              >
                Insert into Note
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default LiveNotepadWindow
