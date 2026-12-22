import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  X,
  Play,
  Square,
  Download,
  Upload,
  CheckCircle2,
  AlertTriangle,
  Lock,
  FileSpreadsheet,
  RotateCcw,
} from 'lucide-react'
import { AUTOMATIONS_API, collectNodeOutputVarNames, NodeRunStatus, SamscriptWorkflow, uploadAutomationFile } from './types'

interface RunWorkflowDrawerProps {
  workflow: SamscriptWorkflow
  isOpen: boolean
  onClose: () => void
  onNodeStatusChange: (statuses: Record<string, NodeRunStatus>) => void
}

export const RunWorkflowDrawer: React.FC<RunWorkflowDrawerProps> = ({
  workflow,
  isOpen,
  onClose,
  onNodeStatusChange,
}) => {
  const emptyVars = workflow.variables.filter((v) => v.defaultValue.trim().length === 0)
  const lockedVars = workflow.variables.filter((v) => v.defaultValue.trim().length > 0)
  const outputVarSet = useMemo(() => collectNodeOutputVarNames(workflow.nodes), [workflow.nodes])
  const entryInputVars = useMemo(
    () => emptyVars.filter((v) => !outputVarSet.has(v.name.toLowerCase())),
    [emptyVars, outputVarSet]
  )
  const nodeOutputVars = useMemo(
    () => emptyVars.filter((v) => outputVarSet.has(v.name.toLowerCase())),
    [emptyVars, outputVarSet]
  )

  const [manualInputs, setManualInputs] = useState<Record<string, string>>({})
  const [showOutputOverrides, setShowOutputOverrides] = useState(false)
  const [csvText, setCsvText] = useState('')
  const [csvFileName, setCsvFileName] = useState('')
  const [isRunning, setIsRunning] = useState(false)
  const [activeRunId, setActiveRunId] = useState<string | null>(null)
  const [logs, setLogs] = useState<string[]>([])
  const [finalResult, setFinalResult] = useState<any>(null)
  const [rowProgress, setRowProgress] = useState<{
    current: number
    total: number
    succeeded: number
    failed: number
  }>({ current: 0, total: 0, succeeded: 0, failed: 0 })
  const [csvRowsPreview, setCsvRowsPreview] = useState<any[]>([])

  const abortRef = useRef<AbortController | null>(null)

  // Clear stale inputs, logs, and results whenever workflow changes or drawer closes/reopens
  useEffect(() => {
    setManualInputs({})
    setShowOutputOverrides(false)
    setFinalResult(null)
    setLogs([])
  }, [workflow.id])

  useEffect(() => {
    if (!isOpen) {
      setManualInputs({})
      setShowOutputOverrides(false)
    }
  }, [isOpen])

  const startRef = useRef<() => void>(() => {})

  useEffect(() => {
    if (!isOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        onClose()
      } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !isRunning) {
        e.preventDefault()
        e.stopPropagation()
        startRef.current()
      }
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [isOpen, isRunning, onClose])

  if (!isOpen) return null

  const handleUploadCsv = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setCsvFileName(f.name)
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') setCsvText(reader.result)
    }
    reader.readAsText(f)
  }

  const handleStop = async () => {
    if (activeRunId) {
      fetch(`${AUTOMATIONS_API}/runs/${activeRunId}/stop`, { method: 'POST' }).catch(() => {})
    }
    abortRef.current?.abort()
    setIsRunning(false)
    setLogs((prev) => [...prev, '■ Stop requested by user.'])
  }

  const handleStart = async () => {
    if (isRunning) return
    setIsRunning(true)
    setLogs([])
    setFinalResult(null)
    setCsvRowsPreview([])
    setRowProgress({ current: 0, total: 0, succeeded: 0, failed: 0 })
    const liveStatuses: Record<string, NodeRunStatus> = {}
    onNodeStatusChange({})

    const ctrl = new AbortController()
    abortRef.current = ctrl

    try {
      // Only send entry inputs (and any explicitly filled output overrides for this run)
      const freshVars: Record<string, string> = {}
      for (const v of emptyVars) {
        const val = manualInputs[v.name]
        if (val !== undefined && val !== '') {
          freshVars[v.name] = val
        }
      }
      const bodyPayload =
        workflow.type === 'auto'
          ? { csv_text: csvText || undefined }
          : { variables: freshVars }

      const resp = await fetch(`${AUTOMATIONS_API}/workflows/${workflow.id}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(bodyPayload),
        signal: ctrl.signal,
      })

      if (!resp.ok || !resp.body) {
        const errText = await resp.text()
        setLogs((p) => [...p, `⚠️ Failed starting run: ${errText}`])
        setIsRunning(false)
        return
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() || ''

        for (const ln of lines) {
          const trimmed = ln.trim()
          if (!trimmed.startsWith('data:')) continue
          const jsonStr = trimmed.slice(5).trim()
          if (!jsonStr) continue
          try {
            const ev = JSON.parse(jsonStr)
            if (ev.run_id) setActiveRunId(ev.run_id)

            if (ev.type === 'run_started') {
              setLogs((p) => [
                ...p,
                ev.total_rows !== undefined
                  ? `▶ Batch run started (${ev.total_rows} CSV row(s)).`
                  : `▶ Manual M-samscript run started.`,
              ])
              if (ev.total_rows !== undefined) {
                setRowProgress((r) => ({ ...r, total: ev.total_rows }))
              }
            } else if (ev.type === 'row_started') {
              onNodeStatusChange({})
              Object.keys(liveStatuses).forEach((k) => delete liveStatuses[k])
              setRowProgress((r) => ({ ...r, current: ev.row_index }))
              setLogs((p) => [...p, `\n--- Row #${ev.row_index} / ${ev.total_rows} ---`])
            } else if (ev.type === 'node_started') {
              liveStatuses[ev.node_id] = { status: 'running' }
              onNodeStatusChange({ ...liveStatuses })
            } else if (ev.type === 'node_completed') {
              liveStatuses[ev.node_id] = {
                status: 'success',
                remarks: ev.remarks,
                duration_sec: ev.duration_sec,
              }
              onNodeStatusChange({ ...liveStatuses })
              const outEntries = Object.entries(ev.outputs || {})
              const outStr =
                outEntries.length > 0
                  ? ` -> [${outEntries.map(([k, v]) => `${k}=${String(v).slice(0, 45)}`).join(', ')}]`
                  : ''
              setLogs((p) => [...p, `  ✓ [${ev.kind}] ${ev.remarks}${outStr} (${ev.duration_sec}s)`])
            } else if (ev.type === 'node_failed') {
              liveStatuses[ev.node_id] = { status: 'failed', remarks: ev.error }
              onNodeStatusChange({ ...liveStatuses })
              setLogs((p) => [...p, `  ✕ [${ev.kind}] ERROR: ${ev.error}`])
            } else if (ev.type === 'node_log') {
              setLogs((p) => [...p, `    • ${ev.message}`])
            } else if (ev.type === 'row_completed') {
              setRowProgress((r) => ({
                ...r,
                current: ev.row_index,
                succeeded: r.succeeded + (ev.status === 'success' ? 1 : 0),
                failed: r.failed + (ev.status === 'success' ? 0 : 1),
              }))
              if (ev.row_data) {
                setCsvRowsPreview((p) => [...p, ev.row_data])
              }
              setLogs((p) => [...p, `Row #${ev.row_index} -> ${ev.status}: ${ev.remark}`])
            } else if (ev.type === 'run_completed') {
              setFinalResult(ev)
              setLogs((p) => [
                ...p,
                workflow.type === 'auto'
                  ? `✅ Batch Finished: ${ev.succeeded_rows}/${ev.total_rows} succeeded, ${ev.failed_rows} failed.`
                  : `✅ Run Complete (${ev.status}): ${ev.remark || ''}`,
              ])
            }
          } catch {}
        }
      }
    } catch (e: any) {
      if (e?.name !== 'AbortError') {
        setLogs((p) => [...p, `⚠️ Stream error: ${e?.message || e}`])
      }
    } finally {
      setIsRunning(false)
      // Clear any one-off node output variable overrides so they never leak into the next run
      if (nodeOutputVars.length > 0) {
        setManualInputs((prev) => {
          const next = { ...prev }
          for (const v of nodeOutputVars) {
            delete next[v.name]
          }
          return next
        })
      }
    }
  }
  startRef.current = handleStart

  return (
    <div className="fixed inset-y-0 right-0 w-full max-w-xl bg-[#0F172A] border-l border-gray-800 shadow-2xl z-40 flex flex-col">
      <div className="px-5 py-3.5 border-b border-gray-800 flex items-center justify-between">
        <div>
          <div className="flex items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase ${
                workflow.type === 'auto'
                  ? 'bg-amber-500/20 text-amber-300'
                  : 'bg-cyan-500/20 text-cyan-300'
              }`}
            >
              {workflow.type === 'auto' ? 'Auto-samscript (CSV)' : 'M-samscript (Tool)'}
            </span>
            <h3 className="text-sm font-bold text-white">{workflow.name}</h3>
          </div>
          <p className="text-[11px] text-gray-400">
            Save workflow first if you made recent canvas changes before executing.
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-gray-800 cursor-pointer"
        >
          <X size={16} />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-5 space-y-4">
        {/* M-samscript Input Prompt (ONLY empty variables prompt; locked constants stay read-only) */}
        {workflow.type === 'manual' && (
          <div className="space-y-3 rounded-xl border border-gray-800 bg-gray-900/60 p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-bold text-cyan-300">
                Runtime Entry Inputs ({entryInputVars.length})
              </div>
              {Object.values(manualInputs).some((val) => val.length > 0) && (
                <button
                  type="button"
                  onClick={() => setManualInputs({})}
                  className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-gray-800 hover:bg-gray-700 text-gray-300 cursor-pointer"
                  title="Clear all runtime input fields"
                >
                  <RotateCcw size={10} /> Clear Inputs
                </button>
              )}
            </div>

            {entryInputVars.length === 0 ? (
              <p className="text-xs text-gray-400">
                No manual entry inputs required — click Run to start!
              </p>
            ) : (
              entryInputVars.map((v) => (
                <div key={v.name} className="space-y-1">
                  <label className="text-[11px] font-mono text-gray-200 flex items-center gap-1.5">
                    <span>[{v.name}]</span>
                    {v.varType === 'file' && (
                      <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/40 text-emerald-300">
                        File
                      </span>
                    )}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={manualInputs[v.name] || ''}
                      onChange={(e) =>
                        setManualInputs((prev) => ({ ...prev, [v.name]: e.target.value }))
                      }
                      placeholder={v.varType === 'file' ? `Upload or paste file path for ${v.name}...` : `Enter fresh value for ${v.name}...`}
                      className="flex-1 min-w-0 bg-gray-950 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500"
                    />
                    {v.varType === 'file' && (
                      <label className="px-2.5 py-1.5 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 text-white text-[11px] font-semibold flex items-center gap-1 cursor-pointer flex-shrink-0">
                        <Upload size={11} /> Choose File
                        <input
                          type="file"
                          className="hidden"
                          onChange={async (e) => {
                            const f = e.target.files?.[0]
                            if (!f) return
                            try {
                              const savedPath = await uploadAutomationFile(f)
                              setManualInputs((prev) => ({ ...prev, [v.name]: savedPath }))
                            } catch (err: any) {
                              setLogs((p) => [...p, `⚠️ File upload failed for [${v.name}]: ${err?.message || 'error'}`])
                            }
                            e.target.value = ''
                          }}
                        />
                      </label>
                    )}
                  </div>
                </div>
              ))
            )}

            {nodeOutputVars.length > 0 && (
              <div className="pt-2 border-t border-gray-800 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] text-gray-400">
                    Cleared by Start ({nodeOutputVars.length} node output vars)
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowOutputOverrides((v) => !v)}
                    className="text-[10px] font-semibold text-cyan-400 hover:text-cyan-300 cursor-pointer"
                  >
                    {showOutputOverrides ? 'Hide Overrides' : 'Pre-seed Overrides'}
                  </button>
                </div>
                {showOutputOverrides && (
                  <div className="space-y-2 pt-1">
                    {nodeOutputVars.map((v) => (
                      <div key={v.name} className="space-y-1">
                        <label className="text-[10px] font-mono text-gray-400 block">[{v.name}] (auto-populated)</label>
                        <input
                          type="text"
                          value={manualInputs[v.name] || ''}
                          onChange={(e) =>
                            setManualInputs((prev) => ({ ...prev, [v.name]: e.target.value }))
                          }
                          placeholder={`Optional override for ${v.name} (cleared on next run)`}
                          className="w-full bg-gray-950 border border-gray-700 rounded-lg px-2.5 py-1 text-[11px] text-white font-mono focus:outline-none focus:border-cyan-500"
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {lockedVars.length > 0 && (
              <div className="pt-2 border-t border-gray-800 flex flex-wrap gap-1.5">
                {lockedVars.map((lv) => (
                  <span
                    key={lv.name}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-950/30 border border-amber-500/30 text-[10px] font-mono text-amber-200"
                  >
                    <Lock size={9} /> [{lv.name}] = {lv.defaultValue}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Auto-samscript CSV Controls */}
        {workflow.type === 'auto' && (
          <div className="space-y-3 rounded-xl border border-gray-800 bg-gray-900/60 p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-bold text-amber-300 flex items-center gap-1.5">
                <FileSpreadsheet size={14} /> Batch CSV Input
              </div>
              <a
                href={`${AUTOMATIONS_API}/workflows/${workflow.id}/sample-csv`}
                download
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-[11px] font-semibold text-cyan-300 cursor-pointer"
              >
                <Download size={12} /> Download Sample CSV
              </a>
            </div>

            <label className="flex items-center justify-center gap-2 py-3 px-4 rounded-xl border border-dashed border-gray-700 bg-gray-950/60 hover:border-amber-500/60 text-xs text-gray-300 cursor-pointer">
              <Upload size={14} className="text-amber-400" />
              <span>{csvFileName ? `Loaded: ${csvFileName}` : 'Upload Input .CSV File'}</span>
              <input type="file" accept=".csv,text/csv" onChange={handleUploadCsv} className="hidden" />
            </label>

            <textarea
              rows={4}
              value={csvText}
              onChange={(e) => setCsvText(e.target.value)}
              placeholder={`Paste or inspect CSV rows here (columns: ${workflow.variables.map((v) => v.name).join(', ')})`}
              className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2.5 text-[11px] font-mono text-gray-200 focus:outline-none focus:border-amber-500"
            />
          </div>
        )}

        {/* Run / Stop Buttons */}
        <div className="flex items-center gap-2">
          {!isRunning ? (
            <button
              type="button"
              onClick={handleStart}
              title="Start execution (Ctrl+Enter)"
              className="flex-1 py-2.5 rounded-xl bg-gradient-to-r from-cyan-600 to-violet-600 hover:from-cyan-500 hover:to-violet-500 text-white text-xs font-bold flex items-center justify-center gap-2 cursor-pointer shadow-lg"
            >
              <Play size={14} />
              <span>{workflow.type === 'auto' ? 'Start CSV Batch Automation' : 'Run M-samscript Now'}</span>
              <kbd className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-black/25 text-white/90">Ctrl+Enter</kbd>
            </button>
          ) : (
            <button
              type="button"
              onClick={handleStop}
              className="flex-1 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold flex items-center justify-center gap-2 cursor-pointer"
            >
              <Square size={14} />
              <span>Stop Execution</span>
            </button>
          )}
        </div>

        {/* Batch Row Counter + Download Output CSV */}
        {workflow.type === 'auto' && rowProgress.total > 0 && (
          <div className="rounded-xl border border-gray-800 bg-gray-900/70 p-3 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-bold text-white">
                Row Progress: {rowProgress.current} / {rowProgress.total}
              </span>
              <span className="font-mono text-[11px]">
                <span className="text-emerald-400">{rowProgress.succeeded} ok</span> •{' '}
                <span className="text-rose-400">{rowProgress.failed} failed</span>
              </span>
            </div>
            <div className="w-full h-2 rounded-full bg-gray-800 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-cyan-500 to-emerald-500 transition-all"
                style={{ width: `${Math.round((rowProgress.current / rowProgress.total) * 100)}%` }}
              />
            </div>
            {activeRunId && csvRowsPreview.length > 0 && (
              <a
                href={`${AUTOMATIONS_API}/runs/${activeRunId}/output-csv`}
                download
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold cursor-pointer"
              >
                <Download size={13} />
                <span>Download output.csv ({csvRowsPreview.length} rows)</span>
              </a>
            )}
          </div>
        )}

        {/* Final M-samscript Output Card */}
        {finalResult && workflow.type === 'manual' && (
          <div
            className={`rounded-xl border p-3.5 space-y-2 ${
              finalResult.status === 'success'
                ? 'bg-emerald-950/30 border-emerald-500/40'
                : 'bg-rose-950/30 border-rose-500/40'
            }`}
          >
            <div className="flex items-center gap-2 text-xs font-bold">
              {finalResult.status === 'success' ? (
                <CheckCircle2 size={15} className="text-emerald-400" />
              ) : (
                <AlertTriangle size={15} className="text-rose-400" />
              )}
              <span className="text-white">End Node Remark</span>
            </div>
            <div className="text-xs text-gray-200 whitespace-pre-wrap font-mono bg-gray-950/60 p-2.5 rounded-lg border border-gray-800">
              {finalResult.remark || finalResult.error || '(No remark)'}
            </div>
            {finalResult.variables && Object.keys(finalResult.variables).length > 0 && (
              <div className="space-y-1 pt-1">
                <div className="text-[10px] font-bold uppercase tracking-wider text-cyan-300">
                  Final Variable Values
                </div>
                <div className="max-h-40 overflow-y-auto space-y-1 bg-gray-950/60 p-2 rounded-lg border border-gray-800">
                  {Object.entries(finalResult.variables).map(([vk, vv]) => (
                    <div key={vk} className="text-[11px] font-mono text-gray-200 break-all">
                      <span className="text-cyan-300">[{vk}]</span> ={' '}
                      <span className="text-gray-100">{String(vv || '(empty)')}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Live Telemetry Log */}
        <div className="space-y-1.5">
          <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">
            Execution Trace Log
          </div>
          <pre className="bg-[#080C14] border border-gray-800 rounded-xl p-3 text-[11px] font-mono text-gray-300 max-h-64 overflow-y-auto whitespace-pre-wrap">
            {logs.length > 0 ? logs.join('\n') : 'Waiting to run...'}
          </pre>
        </div>
      </div>
    </div>
  )
}
