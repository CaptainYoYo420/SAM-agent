import React, { useState } from 'react'
import { FileText, ExternalLink, Copy, Check } from 'lucide-react'

interface PdfReportCardProps {
  filePath: string
  title?: string
}

export const PdfReportCard: React.FC<PdfReportCardProps> = ({ filePath, title }) => {
  const [copied, setCopied] = useState(false)
  const [openStatus, setOpenStatus] = useState<string | null>(null)

  // Extract clean file name and path
  let cleanPath = filePath.trim()
  if (/^file:\/\/\/[A-Za-z]:/i.test(cleanPath)) {
    cleanPath = cleanPath.slice(8)
  } else if (cleanPath.startsWith('file://localhost/')) {
    cleanPath = cleanPath.slice(16)
  } else if (/^file:\/\//i.test(cleanPath)) {
    cleanPath = cleanPath.slice(7)
  }
  try {
    cleanPath = decodeURIComponent(cleanPath)
  } catch {}
  const fileName = title || cleanPath.split(/[\\/]/).pop() || 'Generated_Report.pdf'

  const handlePreviewPdf = () => {
    window.dispatchEvent(new CustomEvent('sam:open-artifact', { detail: { path: cleanPath } }))
  }

  const handleOpenExternalPdf = async () => {
    if (!window.samAPI?.openPath) return
    setOpenStatus('Opening...')
    const res = await window.samAPI.openPath(cleanPath)
    if (res?.success) {
      setOpenStatus('Opened!')
      setTimeout(() => setOpenStatus(null), 2500)
    } else {
      setOpenStatus(res?.error ? 'Error opening' : 'Opened')
      setTimeout(() => setOpenStatus(null), 3000)
    }
  }

  const handleCopyPath = () => {
    navigator.clipboard.writeText(cleanPath)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="my-2.5 rounded-xl border border-slate-200 bg-white p-3 shadow-2xs hover:shadow-xs transition">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          {/* PDF Badge Icon */}
          <div className="w-9 h-9 rounded-lg bg-rose-50 border border-rose-200 text-rose-600 flex items-center justify-center flex-shrink-0 shadow-2xs">
            <FileText size={18} className="stroke-[2.2]" />
          </div>

          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-bold text-slate-900 text-xs truncate" title={fileName}>
                {fileName}
              </span>
              <span className="bg-rose-50 border border-rose-200 text-rose-700 text-[9px] font-bold px-1.5 py-0.5 rounded uppercase tracking-wider font-mono">
                PDF Report
              </span>
            </div>
            <p className="text-[11px] text-slate-500 font-mono truncate mt-0.5" title={cleanPath}>
              {cleanPath}
            </p>
          </div>
        </div>

        {/* Status indicator if active */}
        {openStatus && (
          <span className="text-[10px] font-bold text-emerald-600 bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200 animate-breath">
            {openStatus}
          </span>
        )}
      </div>

      {/* Action Buttons */}
      <div className="flex items-center gap-2 mt-2.5 pt-2 border-t border-slate-100">
        <button
          onClick={handlePreviewPdf}
          className="flex-1 flex items-center justify-center gap-1.5 bg-[#0e7490] hover:bg-[#155e75] active:bg-[#164e63] text-white text-xs font-semibold py-1.5 px-3 rounded-lg shadow-2xs transition cursor-pointer btn-tactile"
        >
          <FileText size={13} />
          <span>Preview in Panel</span>
        </button>

        <button
          onClick={handleOpenExternalPdf}
          title="Open externally"
          className="flex items-center justify-center gap-1 bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 text-xs font-medium py-1.5 px-2.5 rounded-lg transition cursor-pointer btn-tactile"
        >
          <ExternalLink size={12} />
          <span className="text-[11px]">External</span>
        </button>

        <button
          onClick={handleCopyPath}
          title="Copy file path"
          className="flex items-center justify-center gap-1 bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 text-xs font-medium py-1.5 px-2.5 rounded-lg transition cursor-pointer btn-tactile"
        >
          {copied ? (
            <>
              <Check size={12} className="text-emerald-500" />
              <span className="text-emerald-600 text-[11px] font-semibold">Copied</span>
            </>
          ) : (
            <>
              <Copy size={12} />
              <span className="text-[11px]">Copy Path</span>
            </>
          )}
        </button>
      </div>
    </div>
  )
}

export default PdfReportCard
