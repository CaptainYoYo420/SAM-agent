import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  X,
  ExternalLink,
  Copy,
  Check,
  FileCode,
  FileSpreadsheet,
  FileText,
  Film,
  Music,
  Image as ImageIcon,
  Globe,
  MessageSquarePlus,
  Loader2,
  Eye,
  Code2,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react'
import MarkdownRenderer from './MarkdownRenderer'
import PdfCanvasViewer from './PdfCanvasViewer'
import { useSamTheme } from '../utils/samTheme'

const API_BASE = 'http://127.0.0.1:8765'

export interface ArtifactSelectionQuote {
  filePath: string
  fileName: string
  contextLabel: string
  excerpt: string
}

interface PreviewPayload {
  status: string
  path: string
  name: string
  ext: string
  size_bytes: number
  file_url: string
  preview_url?: string
  kind: 'spreadsheet' | 'docx' | 'pptx' | 'pdf' | 'image' | 'video' | 'audio' | 'html' | 'markdown' | 'code'
  content?: string
  offset?: number
  limit?: number
  total_pages?: number
  sheets?: Array<{ name: string; headers: string[]; rows: string[][]; total_rows: number; has_more?: boolean }>
  blocks?: Array<{ type: string; style?: string; text: string }>
  tables?: string[][][]
  slides?: Array<{ slide_num: number; texts: string[]; notes?: string }>
  pages?: Array<{ page: number; text: string }>
}

interface ArtifactViewerPanelProps {
  artifactPath: string
  recentArtifacts?: string[]
  onSelectArtifact: (path: string) => void
  onClose: () => void
  onAskAboutSelection: (quote: ArtifactSelectionQuote) => void
}

function getKindIcon(kind?: string) {
  switch (kind) {
    case 'spreadsheet':
      return <FileSpreadsheet size={15} className="text-emerald-400" />
    case 'video':
      return <Film size={15} className="text-pink-400" />
    case 'audio':
      return <Music size={15} className="text-amber-400" />
    case 'image':
      return <ImageIcon size={15} className="text-cyan-400" />
    case 'html':
      return <Globe size={15} className="text-indigo-400" />
    case 'pdf':
    case 'docx':
    case 'pptx':
      return <FileText size={15} className="text-rose-400" />
    default:
      return <FileCode size={15} className="text-cyan-400" />
  }
}

export const ArtifactViewerPanel: React.FC<ArtifactViewerPanelProps> = ({
  artifactPath,
  recentArtifacts = [],
  onSelectArtifact,
  onClose,
  onAskAboutSelection,
}) => {
  const { isLight } = useSamTheme()
  const isDark = !isLight

  const [data, setData] = useState<PreviewPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [activeSheetIdx, setActiveSheetIdx] = useState(0)
  const [sheetOffset, setSheetOffset] = useState(0)
  const [subView, setSubView] = useState<'preview' | 'source'>('preview')
  const [selectionQuote, setSelectionQuote] = useState<ArtifactSelectionQuote | null>(null)
  const [panelWidth, setPanelWidth] = useState<number>(() => {
    try {
      const saved = Number(localStorage.getItem('sam_artifact_viewer_width') || 520)
      if (!Number.isNaN(saved) && saved >= 300) return saved
    } catch {}
    return 520
  })
  const [isDraggingResize, setIsDraggingResize] = useState(false)

  const bodyRef = useRef<HTMLDivElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const audioRef = useRef<HTMLAudioElement>(null)
  const panelWidthRef = useRef(panelWidth)
  panelWidthRef.current = panelWidth

  useEffect(() => {
    try {
      localStorage.setItem('sam_artifact_viewer_width', String(panelWidth))
    } catch {}
  }, [panelWidth])

  useEffect(() => {
    const onWindowResize = () => {
      const maxW = Math.max(420, window.innerWidth - 320)
      setPanelWidth((prev) => Math.max(300, Math.min(maxW, prev)))
    }
    window.addEventListener('resize', onWindowResize)
    return () => window.removeEventListener('resize', onWindowResize)
  }, [])

  const startResizeDrag = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault()
    const startX = e.clientX
    const startW = panelWidthRef.current
    setIsDraggingResize(true)
    const prevCursor = document.body.style.cursor
    const prevSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'

    const handleMove = (ev: MouseEvent) => {
      const delta = startX - ev.clientX
      const maxW = Math.max(420, window.innerWidth - 320)
      const next = Math.max(300, Math.min(maxW, Math.round(startW + delta)))
      setPanelWidth(next)
    }

    const handleUp = () => {
      setIsDraggingResize(false)
      document.body.style.cursor = prevCursor
      document.body.style.userSelect = prevSelect
      window.removeEventListener('mousemove', handleMove)
      window.removeEventListener('mouseup', handleUp)
    }

    window.addEventListener('mousemove', handleMove)
    window.addEventListener('mouseup', handleUp)
  }, [])

  const loadPreview = useCallback(async (targetPath: string, nextOffset: number = 0) => {
    if (!targetPath) return
    setLoading(true)
    setError(null)
    setSelectionQuote(null)
    if (nextOffset === 0) setActiveSheetIdx(0)
    try {
      const resp = await fetch(
        `${API_BASE}/workspace/preview?path=${encodeURIComponent(targetPath)}&offset=${nextOffset}&limit=200`
      )
      const json = await resp.json()
      if (!resp.ok) {
        throw new Error(json?.detail || `HTTP ${resp.status}`)
      }
      setData(json as PreviewPayload)
      setSheetOffset(nextOffset)
      setSubView(json?.kind === 'code' ? 'source' : 'preview')
    } catch (err: any) {
      setData(null)
      setError(err?.message || 'Unable to preview file')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    setSheetOffset(0)
    loadPreview(artifactPath, 0)
  }, [artifactPath, loadPreview])

  // Listen to text selection anywhere inside panel body (or iframe selection postMessage)
  const handleMouseUpSelection = useCallback(() => {
    if (!data) return
    const sel = window.getSelection()?.toString().trim() || ''
    if (sel.length >= 2) {
      setSelectionQuote({
        filePath: data.path,
        fileName: data.name,
        contextLabel: `Selected text in ${data.name}`,
        excerpt: sel.slice(0, 1200),
      })
    }
  }, [data])

  useEffect(() => {
    const onMsg = (ev: MessageEvent) => {
      if (ev.data?.type === 'sam-artifact-selection' && typeof ev.data.text === 'string' && data) {
        const txt = ev.data.text.trim()
        if (txt.length >= 2) {
          setSelectionQuote({
            filePath: data.path,
            fileName: data.name,
            contextLabel: `Selected in ${data.name}`,
            excerpt: txt.slice(0, 1200),
          })
        }
      }
    }
    window.addEventListener('message', onMsg)
    return () => window.removeEventListener('message', onMsg)
  }, [data])

  const htmlWithSelectionBridge = useMemo(() => {
    if (!data?.content) return ''
    const bridgeScript = `<script>document.addEventListener('mouseup',()=>{try{const t=window.getSelection().toString().trim();if(t.length>=2)parent.postMessage({type:'sam-artifact-selection',text:t},'*');}catch{}});</script>`
    if (/<\/body\s*>/i.test(data.content)) {
      return data.content.replace(/<\/body\s*>/i, `${bridgeScript}</body>`)
    }
    return `${data.content}${bridgeScript}`
  }, [data?.content])

  const handleHtmlIframeLoad = useCallback(
    (e: React.SyntheticEvent<HTMLIFrameElement>) => {
      if (!data) return
      try {
        const doc = e.currentTarget.contentDocument
        if (!doc) return
        doc.addEventListener('mouseup', () => {
          try {
            const sel = doc.getSelection()?.toString().trim() || ''
            if (sel.length >= 2) {
              setSelectionQuote({
                filePath: data.path,
                fileName: data.name,
                contextLabel: `Selected in ${data.name}`,
                excerpt: sel.slice(0, 1200),
              })
            }
          } catch {}
        })
      } catch {}
    },
    [data]
  )

  const handleCopyContent = async () => {
    const txt = data?.content || data?.path || artifactPath
    await navigator.clipboard.writeText(txt)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  const handleAskMediaTimestamp = (mediaEl: HTMLMediaElement | null) => {
    if (!data || !mediaEl) return
    const sec = Math.floor(mediaEl.currentTime || 0)
    const mm = String(Math.floor(sec / 60)).padStart(2, '0')
    const ss = String(sec % 60).padStart(2, '0')
    onAskAboutSelection({
      filePath: data.path,
      fileName: data.name,
      contextLabel: `Timestamp ${mm}:${ss} in ${data.name}`,
      excerpt: `At ${mm}:${ss} in ${data.name}`,
    })
  }

  const curIdx = recentArtifacts.indexOf(artifactPath)
  const activeSheet = data?.sheets?.[activeSheetIdx] || data?.sheets?.[0]

  return (
    <aside
      style={{ width: `${panelWidth}px` }}
      className={`relative h-full flex flex-col border-l transition-colors flex-shrink-0 ${
        isDark
          ? 'bg-[#0B1019] border-slate-800 text-slate-100'
          : 'bg-white border-slate-200 text-slate-900'
      }`}
    >
      {/* Interactive Drag Resize Handle */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize Artifact Viewer Panel"
        onMouseDown={startResizeDrag}
        onDoubleClick={() => setPanelWidth(520)}
        title="Drag to resize panel width (double-click to reset)"
        className={`absolute top-0 left-0 bottom-0 w-2 -ml-1 z-30 cursor-col-resize flex items-center justify-center group select-none ${
          isDraggingResize ? 'bg-cyan-500/25' : 'hover:bg-cyan-500/15'
        }`}
      >
        <div
          className={`w-1 h-10 rounded-full transition-colors ${
            isDraggingResize
              ? 'bg-cyan-400'
              : 'bg-slate-500/40 group-hover:bg-cyan-400/90'
          }`}
        />
      </div>
      {/* Header Bar */}
      <div
        className={`px-3.5 py-2.5 border-b flex items-center justify-between gap-2 flex-shrink-0 ${
          isDark ? 'bg-[#0F1522] border-slate-800' : 'bg-slate-50 border-slate-200'
        }`}
      >
        <div className="flex items-center gap-2 min-w-0">
          <div
            className={`w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0 border ${
              isDark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200'
            }`}
          >
            {getKindIcon(data?.kind)}
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-bold truncate" title={data?.path || artifactPath}>
                {data?.name || artifactPath.split('/').pop() || 'Artifact'}
              </span>
              {data?.kind && (
                <span
                  className={`text-[9px] uppercase font-mono font-bold px-1.5 py-0.5 rounded border ${
                    isDark
                      ? 'bg-cyan-950/60 border-cyan-500/40 text-cyan-300'
                      : 'bg-cyan-50 border-cyan-200 text-cyan-800'
                  }`}
                >
                  {data.kind}
                </span>
              )}
            </div>
            <div className="text-[10px] font-mono opacity-60 truncate" title={artifactPath}>
              {artifactPath}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1 flex-shrink-0">
          {recentArtifacts.length > 1 && (
            <div className="flex items-center gap-0.5 mr-1">
              <button
                type="button"
                disabled={curIdx <= 0}
                onClick={() => curIdx > 0 && onSelectArtifact(recentArtifacts[curIdx - 1])}
                className="p-1 rounded hover:bg-slate-700/30 disabled:opacity-30 cursor-pointer"
                title="Previous artifact"
              >
                <ChevronLeft size={13} />
              </button>
              <span className="text-[10px] font-mono opacity-70">
                {curIdx >= 0 ? curIdx + 1 : 1}/{recentArtifacts.length}
              </span>
              <button
                type="button"
                disabled={curIdx < 0 || curIdx >= recentArtifacts.length - 1}
                onClick={() =>
                  curIdx >= 0 && curIdx < recentArtifacts.length - 1 && onSelectArtifact(recentArtifacts[curIdx + 1])
                }
                className="p-1 rounded hover:bg-slate-700/30 disabled:opacity-30 cursor-pointer"
                title="Next artifact"
              >
                <ChevronRight size={13} />
              </button>
            </div>
          )}

          {(data?.kind === 'html' || data?.kind === 'pdf' || data?.kind === 'markdown') && (
            <div
              className={`flex items-center rounded-lg p-0.5 border text-[10px] mr-1 ${
                isDark ? 'bg-slate-900 border-slate-700' : 'bg-white border-slate-200'
              }`}
            >
              <button
                type="button"
                onClick={() => setSubView('preview')}
                className={`px-1.5 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                  subView === 'preview' ? 'bg-cyan-600 text-white' : 'opacity-70 hover:opacity-100'
                }`}
              >
                <Eye size={10} />
                <span>View</span>
              </button>
              <button
                type="button"
                onClick={() => setSubView('source')}
                className={`px-1.5 py-0.5 rounded flex items-center gap-1 cursor-pointer ${
                  subView === 'source' ? 'bg-cyan-600 text-white' : 'opacity-70 hover:opacity-100'
                }`}
              >
                <Code2 size={10} />
                <span>{data.kind === 'pdf' ? 'Text' : 'Source'}</span>
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={handleCopyContent}
            className="p-1.5 rounded-lg hover:bg-slate-700/30 cursor-pointer"
            title={data?.content ? 'Copy file contents' : 'Copy path'}
          >
            {copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
          </button>

          <button
            type="button"
            onClick={() => window.samAPI?.openPath?.(data?.path || artifactPath)}
            className="p-1.5 rounded-lg hover:bg-slate-700/30 cursor-pointer"
            title="Open in default OS app"
          >
            <ExternalLink size={13} />
          </button>

          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-400 cursor-pointer"
            title="Close Artifact Panel"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {/* Floating Selection Bar */}
      {selectionQuote && (
        <div
          className={`px-3 py-2 border-b flex items-center justify-between gap-2 text-xs ${
            isDark
              ? 'bg-cyan-950/50 border-cyan-500/40 text-cyan-100'
              : 'bg-cyan-50 border-cyan-200 text-cyan-950'
          }`}
        >
          <div className="min-w-0">
            <div className="text-[10px] font-bold uppercase tracking-wider text-cyan-500">
              {selectionQuote.contextLabel}
            </div>
            <div className="text-[11px] truncate opacity-85">&ldquo;{selectionQuote.excerpt}&rdquo;</div>
          </div>
          <div className="flex items-center gap-1.5 flex-shrink-0">
            <button
              type="button"
              onClick={() => {
                onAskAboutSelection(selectionQuote)
                setSelectionQuote(null)
              }}
              className="px-2.5 py-1 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer"
            >
              <MessageSquarePlus size={12} />
              <span>Ask SAM</span>
            </button>
            <button
              type="button"
              onClick={() => setSelectionQuote(null)}
              className="p-1 rounded hover:bg-slate-500/20 cursor-pointer"
            >
              <X size={12} />
            </button>
          </div>
        </div>
      )}

      {/* Body Viewer */}
      <div
        ref={bodyRef}
        onMouseUp={handleMouseUpSelection}
        className="flex-1 min-h-0 overflow-auto p-3.5 relative select-text"
      >
        {loading && (
          <div className="h-full flex items-center justify-center gap-2 text-xs opacity-70">
            <Loader2 size={16} className="animate-spin text-cyan-400" />
            <span>Loading artifact preview...</span>
          </div>
        )}

        {error && !loading && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/20 p-4 text-xs text-rose-400 space-y-2">
            <div className="font-bold">Could not load inline preview</div>
            <div className="font-mono">{error}</div>
            <button
              type="button"
              onClick={() => window.samAPI?.openPath?.(artifactPath)}
              className="px-3 py-1.5 rounded-lg bg-slate-800 text-white text-xs cursor-pointer"
            >
              Open Externally
            </button>
          </div>
        )}

        {!loading && !error && data && (
          <>
            {/* PDF Viewer (PDF.js canvas + selectable text layer across Linux/Windows/macOS) */}
            {data.kind === 'pdf' && subView === 'preview' && (
              <PdfCanvasViewer
                fileUrl={data.file_url}
                fileName={data.name}
                isDark={isDark}
                onTextSelected={(txt, pg) =>
                  setSelectionQuote({
                    filePath: data.path,
                    fileName: data.name,
                    contextLabel: `Page ${pg} in ${data.name}`,
                    excerpt: txt.slice(0, 1200),
                  })
                }
              />
            )}
            {data.kind === 'pdf' && subView === 'source' && (
              <div className="space-y-3">
                {(data.pages || []).map((p) => (
                  <div
                    key={p.page}
                    className={`rounded-xl border p-3 text-xs leading-relaxed whitespace-pre-wrap ${
                      isDark ? 'bg-slate-900/70 border-slate-800 text-slate-200' : 'bg-slate-50 border-slate-200 text-slate-800'
                    }`}
                  >
                    <div className="text-[10px] font-mono font-bold text-cyan-500 mb-1.5">PAGE {p.page}</div>
                    {p.text || '(No selectable text on this page)'}
                  </div>
                ))}
              </div>
            )}

            {/* Video Player */}
            {data.kind === 'video' && (
              <div className="space-y-3">
                <video
                  ref={videoRef}
                  src={data.file_url}
                  controls
                  className="w-full rounded-xl border border-slate-700/60 bg-black max-h-[65vh]"
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => handleAskMediaTimestamp(videoRef.current)}
                    className="px-3 py-1.5 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                  >
                    <MessageSquarePlus size={13} />
                    <span>Ask SAM about current timestamp</span>
                  </button>
                </div>
              </div>
            )}

            {/* Audio Player */}
            {data.kind === 'audio' && (
              <div className="space-y-3 pt-4">
                <div
                  className={`rounded-xl border p-4 space-y-3 ${
                    isDark ? 'bg-slate-900/70 border-slate-800' : 'bg-slate-50 border-slate-200'
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-bold">
                    <Music size={15} className="text-amber-400" />
                    <span>{data.name}</span>
                  </div>
                  <audio ref={audioRef} src={data.file_url} controls className="w-full" />
                  <button
                    type="button"
                    onClick={() => handleAskMediaTimestamp(audioRef.current)}
                    className="px-3 py-1.5 rounded-lg bg-[#0e7490] hover:bg-[#155e75] text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                  >
                    <MessageSquarePlus size={13} />
                    <span>Ask SAM about current timestamp</span>
                  </button>
                </div>
              </div>
            )}

            {/* Image Viewer */}
            {data.kind === 'image' && (
              <div className="flex items-center justify-center p-2">
                <img
                  src={data.file_url}
                  alt={data.name}
                  className="max-w-full max-h-[75vh] rounded-xl border border-slate-700/40 object-contain shadow"
                />
              </div>
            )}

            {/* Excel / CSV Spreadsheet Viewer */}
            {data.kind === 'spreadsheet' && activeSheet && (
              <div className="space-y-2.5">
                {data.sheets && data.sheets.length > 1 && (
                  <div className="flex flex-wrap gap-1">
                    {data.sheets.map((s, idx) => (
                      <button
                        key={s.name}
                        type="button"
                        onClick={() => setActiveSheetIdx(idx)}
                        className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border cursor-pointer ${
                          idx === activeSheetIdx
                            ? 'bg-emerald-600 text-white border-emerald-500'
                            : isDark
                              ? 'bg-slate-900 border-slate-700 text-slate-300'
                              : 'bg-slate-100 border-slate-200 text-slate-700'
                        }`}
                      >
                        {s.name} ({s.total_rows})
                      </button>
                    ))}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 text-[10px]">
                  <span className="opacity-65">
                    Showing rows {sheetOffset + 1}–{sheetOffset + activeSheet.rows.length} of {activeSheet.total_rows} · click any row to ask SAM.
                  </span>
                  {activeSheet.total_rows > 200 && (
                    <div className="flex items-center gap-1 font-mono">
                      <button
                        type="button"
                        disabled={sheetOffset <= 0}
                        onClick={() => loadPreview(artifactPath, Math.max(0, sheetOffset - 200))}
                        className="px-2 py-0.5 rounded border border-slate-700/50 disabled:opacity-35 cursor-pointer"
                      >
                        Prev 200
                      </button>
                      <button
                        type="button"
                        disabled={!activeSheet.has_more}
                        onClick={() => loadPreview(artifactPath, sheetOffset + 200)}
                        className="px-2 py-0.5 rounded border border-slate-700/50 disabled:opacity-35 cursor-pointer"
                      >
                        Next 200
                      </button>
                    </div>
                  )}
                </div>

                <div className="overflow-auto rounded-xl border border-slate-700/50">
                  <table className="w-full text-left border-collapse text-[11px] font-mono">
                    <thead>
                      <tr className={isDark ? 'bg-slate-900 text-cyan-300' : 'bg-slate-100 text-slate-800'}>
                        <th className="px-2 py-1.5 border-b border-slate-700/40 w-8">#</th>
                        {(activeSheet.headers || []).map((h, ci) => (
                          <th key={ci} className="px-2.5 py-1.5 border-b border-slate-700/40 whitespace-nowrap font-bold">
                            {h || `Col ${ci + 1}`}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(activeSheet.rows || []).map((row, ri) => (
                        <tr
                          key={ri}
                          onClick={() =>
                            setSelectionQuote({
                              filePath: data.path,
                              fileName: data.name,
                              contextLabel: `Row ${ri + 2} in ${data.name} (${activeSheet.name})`,
                              excerpt: activeSheet.headers
                                .map((h, ci) => `${h || `Col${ci + 1}`}: ${row[ci] ?? ''}`)
                                .join(' | '),
                            })
                          }
                          className={`cursor-pointer transition ${
                            isDark ? 'hover:bg-cyan-950/30 border-b border-slate-800/70' : 'hover:bg-cyan-50 border-b border-slate-200'
                          }`}
                        >
                          <td className="px-2 py-1 opacity-50">{sheetOffset + ri + 2}</td>
                          {activeSheet.headers.map((_, ci) => (
                            <td key={ci} className="px-2.5 py-1 max-w-[220px] truncate" title={row[ci] || ''}>
                              {row[ci] ?? ''}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Word (.docx) Viewer */}
            {data.kind === 'docx' && (
              <div className="space-y-3">
                {(data.blocks || []).map((b, i) => (
                  <div
                    key={i}
                    className={
                      b.type === 'heading'
                        ? 'text-sm font-bold text-cyan-400 pt-1'
                        : 'text-xs leading-relaxed whitespace-pre-wrap'
                    }
                  >
                    {b.text}
                  </div>
                ))}
                {(data.tables || []).map((tbl, ti) => (
                  <div key={ti} className="overflow-auto rounded-lg border border-slate-700/50">
                    <table className="w-full text-[11px] border-collapse">
                      <tbody>
                        {tbl.map((row, ri) => (
                          <tr key={ri} className="border-b border-slate-700/40">
                            {row.map((cell, ci) => (
                              <td key={ci} className={`px-2 py-1 ${ri === 0 ? 'font-bold bg-slate-800/40' : ''}`}>
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ))}
              </div>
            )}

            {/* PowerPoint (.pptx) Slide Cards */}
            {data.kind === 'pptx' && (
              <div className="space-y-3">
                {(data.slides || []).map((sl) => (
                  <div
                    key={sl.slide_num}
                    className={`rounded-xl border p-3.5 space-y-2 ${
                      isDark ? 'bg-slate-900/70 border-slate-800' : 'bg-slate-50 border-slate-200'
                    }`}
                  >
                    <div className="text-[10px] font-mono font-bold text-amber-400">SLIDE {sl.slide_num}</div>
                    {sl.texts.map((t, ti) => (
                      <div key={ti} className={ti === 0 ? 'text-sm font-bold' : 'text-xs whitespace-pre-wrap opacity-90'}>
                        {t}
                      </div>
                    ))}
                    {sl.notes && (
                      <div className="text-[11px] italic opacity-65 pt-1 border-t border-slate-700/30">
                        Notes: {sl.notes}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* HTML Live Preview + Source */}
            {data.kind === 'html' && subView === 'preview' && (
              data.preview_url ? (
                <iframe
                  sandbox="allow-scripts allow-same-origin"
                  src={data.preview_url}
                  onLoad={handleHtmlIframeLoad}
                  title={data.name}
                  style={{ pointerEvents: isDraggingResize ? 'none' : 'auto' }}
                  className="w-full h-full min-h-[540px] rounded-xl border border-slate-700/50 bg-white"
                />
              ) : (
                <iframe
                  sandbox="allow-scripts"
                  srcDoc={htmlWithSelectionBridge}
                  title={data.name}
                  style={{ pointerEvents: isDraggingResize ? 'none' : 'auto' }}
                  className="w-full h-full min-h-[540px] rounded-xl border border-slate-700/50 bg-white"
                />
              )
            )}

            {/* Markdown Rendered Preview */}
            {data.kind === 'markdown' && subView === 'preview' && (
              <MarkdownRenderer content={data.content || ''} variant={isDark ? 'dark' : 'light'} />
            )}

            {/* Source / Code Viewer */}
            {(data.kind === 'code' || ((data.kind === 'html' || data.kind === 'markdown') && subView === 'source')) && (
              <pre
                className={`rounded-xl border p-3 text-xs font-mono leading-relaxed overflow-auto ${
                  isDark ? 'bg-[#070B13] border-slate-800 text-slate-200' : 'bg-slate-50 border-slate-200 text-slate-800'
                }`}
              >
                {(data.content || '').split('\n').map((ln, idx) => (
                  <div key={idx} className="flex gap-3">
                    <span className="select-none opacity-35 w-8 text-right flex-shrink-0">{idx + 1}</span>
                    <span className="whitespace-pre">{ln || ' '}</span>
                  </div>
                ))}
              </pre>
            )}
          </>
        )}
      </div>
    </aside>
  )
}

export default ArtifactViewerPanel
