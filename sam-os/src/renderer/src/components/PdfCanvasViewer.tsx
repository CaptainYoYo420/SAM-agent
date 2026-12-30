import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut, Loader2, AlertCircle } from 'lucide-react'
import * as pdfjsLib from 'pdfjs-dist'
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl

interface PdfCanvasViewerProps {
  fileUrl: string
  fileName: string
  isDark?: boolean
  onTextSelected?: (text: string, pageNum: number) => void
}

export const PdfCanvasViewer: React.FC<PdfCanvasViewerProps> = ({
  fileUrl,
  fileName,
  isDark = true,
  onTextSelected,
}) => {
  const [pdfDoc, setPdfDoc] = useState<any>(null)
  const [numPages, setNumPages] = useState(0)
  const [pageNum, setPageNum] = useState(1)
  const [scale, setScale] = useState(1.15)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [textItems, setTextItems] = useState<Array<{ str: string; left: number; top: number; height: number; fontSize: number; transform: number[] }>>([])

  const canvasRef = useRef<HTMLCanvasElement>(null)
  const renderTaskRef = useRef<any>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setPdfDoc(null)
    setPageNum(1)

    const load = async () => {
      try {
        const resp = await fetch(fileUrl)
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        const buf = await resp.arrayBuffer()
        const task = pdfjsLib.getDocument({ data: new Uint8Array(buf) })
        const doc = await task.promise
        if (cancelled) {
          doc.destroy?.()
          return
        }
        setPdfDoc(doc)
        setNumPages(doc.numPages || 1)
      } catch (err: any) {
        if (!cancelled) {
          setError(err?.message || 'Failed to load PDF document.')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()

    return () => {
      cancelled = true
    }
  }, [fileUrl])

  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return
    let cancelled = false

    const renderPage = async () => {
      try {
        if (renderTaskRef.current) {
          try {
            renderTaskRef.current.cancel()
          } catch {}
        }
        const page = await pdfDoc.getPage(pageNum)
        if (cancelled) return
        const viewport = page.getViewport({ scale })
        const canvas = canvasRef.current
        if (!canvas) return
        const ctx = canvas.getContext('2d')
        if (!ctx) return
        const dpr = Math.min(window.devicePixelRatio || 1, 2)
        canvas.width = Math.floor(viewport.width * dpr)
        canvas.height = Math.floor(viewport.height * dpr)
        canvas.style.width = `${Math.floor(viewport.width)}px`
        canvas.style.height = `${Math.floor(viewport.height)}px`
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

        const task = page.render({ canvasContext: ctx, viewport })
        renderTaskRef.current = task
        await task.promise
        if (cancelled) return

        // Lightweight selectable text layer aligned to viewport coordinates
        try {
          const tc = await page.getTextContent()
          if (cancelled) return
          const mapped: typeof textItems = []
          for (const item of tc.items || []) {
            if (!('str' in item) || !item.str) continue
            const tx = pdfjsLib.Util.transform(viewport.transform, item.transform)
            const fontH = Math.hypot(tx[2], tx[3]) || (item.height || 10) * scale
            mapped.push({
              str: item.str,
              left: tx[4],
              top: tx[5] - fontH,
              height: fontH,
              fontSize: Math.max(8, fontH * 0.92),
              transform: tx,
            })
          }
          setTextItems(mapped)
        } catch {
          setTextItems([])
        }
      } catch (err: any) {
        if (err?.name !== 'RenderingCancelledException' && !cancelled) {
          setError(err?.message || 'PDF page render failed.')
        }
      }
    }
    renderPage()

    return () => {
      cancelled = true
    }
  }, [pdfDoc, pageNum, scale])

  const handleMouseUp = () => {
    if (!onTextSelected) return
    const sel = window.getSelection()?.toString().trim() || ''
    if (sel.length >= 2) {
      onTextSelected(sel, pageNum)
    }
  }

  if (loading) {
    return (
      <div className="h-[420px] flex items-center justify-center gap-2 text-xs opacity-70">
        <Loader2 size={16} className="animate-spin text-cyan-400" />
        <span>Rendering {fileName}...</span>
      </div>
    )
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-500/40 bg-rose-950/20 p-4 text-xs text-rose-400 flex items-start gap-2">
        <AlertCircle size={15} className="flex-shrink-0 mt-0.5" />
        <div>
          <div className="font-bold">PDF.js could not render this file</div>
          <div className="font-mono mt-1">{error}</div>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col h-full min-h-[540px] gap-2">
      {/* Toolbar */}
      <div
        className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl border text-[11px] font-mono ${
          isDark ? 'bg-slate-900/90 border-slate-800 text-slate-200' : 'bg-slate-100 border-slate-200 text-slate-800'
        }`}
      >
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={pageNum <= 1}
            onClick={() => setPageNum((p) => Math.max(1, p - 1))}
            className="p-1 rounded hover:bg-slate-700/40 disabled:opacity-30 cursor-pointer"
            title="Previous page"
          >
            <ChevronLeft size={13} />
          </button>
          <input
            type="number"
            min={1}
            max={Math.max(1, numPages)}
            value={pageNum}
            onChange={(e) => {
              const v = Number(e.target.value)
              if (v >= 1 && v <= numPages) setPageNum(v)
            }}
            className={`w-12 text-center rounded border px-1 py-0.5 text-[11px] ${
              isDark ? 'bg-slate-950 border-slate-700 text-white' : 'bg-white border-slate-300 text-slate-900'
            }`}
          />
          <span className="opacity-65">/ {numPages}</span>
          <button
            type="button"
            disabled={pageNum >= numPages}
            onClick={() => setPageNum((p) => Math.min(numPages, p + 1))}
            className="p-1 rounded hover:bg-slate-700/40 disabled:opacity-30 cursor-pointer"
            title="Next page"
          >
            <ChevronRight size={13} />
          </button>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setScale((s) => Math.max(0.5, Number((s - 0.15).toFixed(2))))}
            className="p-1 rounded hover:bg-slate-700/40 cursor-pointer"
            title="Zoom out"
          >
            <ZoomOut size={13} />
          </button>
          <span className="w-11 text-center">{Math.round(scale * 100)}%</span>
          <button
            type="button"
            onClick={() => setScale((s) => Math.min(2.5, Number((s + 0.15).toFixed(2))))}
            className="p-1 rounded hover:bg-slate-700/40 cursor-pointer"
            title="Zoom in"
          >
            <ZoomIn size={13} />
          </button>
        </div>
      </div>

      {/* Scrollable Page Canvas + Selectable Text Layer */}
      <div
        onMouseUp={handleMouseUp}
        className={`flex-1 min-h-0 overflow-auto rounded-xl border p-3 flex justify-center ${
          isDark ? 'bg-slate-950 border-slate-800' : 'bg-slate-200/70 border-slate-300'
        }`}
      >
        <div className="relative shadow-lg bg-white h-fit w-fit select-text">
          <canvas ref={canvasRef} className="block" />
          <div className="absolute inset-0 overflow-hidden pointer-events-auto">
            {textItems.map((it, idx) => (
              <span
                key={idx}
                style={{
                  position: 'absolute',
                  left: `${it.left}px`,
                  top: `${it.top}px`,
                  fontSize: `${it.fontSize}px`,
                  lineHeight: 1,
                  color: 'transparent',
                  whiteSpace: 'pre',
                  transformOrigin: '0 0',
                }}
              >
                {it.str}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

export default PdfCanvasViewer
