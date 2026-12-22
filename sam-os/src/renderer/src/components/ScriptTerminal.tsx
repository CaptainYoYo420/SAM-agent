import React, { useState, useEffect } from 'react'
import {
  Terminal,
  Play,
  Save,
  RotateCcw,
  CheckCircle2,
  XCircle,
  Clock,
  Sparkles,
  Camera,
  Globe,
  Sliders,
  Copy,
  Check,
  Trash2,
  Plus,
  Package,
  Layers,
  ArrowRight,
  Eye,
  AlertTriangle,
  Code,
  FileCode2
} from 'lucide-react'

interface ScriptStepResult {
  step_number: number
  command: string
  raw_command: string
  tool: string
  status: 'success' | 'failed' | 'skipped'
  remarks: string
  duration_sec: number
  result?: any
}

interface SavedScriptTool {
  id: string
  name: string
  description: string
  script: string
  parameters: {
    name: string
    default?: string
    description?: string
  }[]
  created_at?: number
  updated_at?: number
}

const DEFAULT_SCRIPT_TEMPLATE = `# Example: Automated Email Sender Script
browser_Navigate [https://mail.google.com]
browser_wait_for_text [current, Compose, 5000]
browser_find&click [current, Compose]
browser_find&fill [current, To, recipts]
browser_find&fill [current, Subject, subject]
browser_find&fill [current, "Message Body", Message Body]

recipts = "colleague@company.com"
subject = "Weekly Project Status Report"
Message Body = "Hello Team,

Here is the automated status update for this week.
All pipelines are active and running.

Best,
SAM-OS"
`

export function ScriptTerminal() {
  const [scriptText, setScriptText] = useState(DEFAULT_SCRIPT_TEMPLATE)
  const [startStep, setStartStep] = useState(1)
  const [loading, setLoading] = useState(false)
  const [executionResult, setExecutionResult] = useState<any>(null)
  const [stepResults, setStepResults] = useState<ScriptStepResult[]>([])

  // Saved Tools Library
  const [savedTools, setSavedTools] = useState<SavedScriptTool[]>([])
  const [selectedTool, setSelectedTool] = useState<SavedScriptTool | null>(null)

  // Save Modal
  const [showSaveModal, setShowSaveModal] = useState(false)
  const [toolName, setToolName] = useState('send_email')
  const [toolDesc, setToolDesc] = useState('Sends an automated email via Gmail')

  // Inspection output
  const [inspectionData, setInspectionData] = useState<any>(null)
  const [copied, setCopied] = useState(false)

  const fetchSavedTools = async () => {
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/script-tools')
      if (res.ok) {
        const data = await res.json()
        if (data.tools) setSavedTools(data.tools)
      }
    } catch (e) {
      console.error('Error fetching saved script tools:', e)
    }
  }

  useEffect(() => {
    fetchSavedTools()
  }, [])

  const handleRunScript = async (stepToStartFrom?: number) => {
    const sStep = stepToStartFrom !== undefined ? stepToStartFrom : startStep
    if (!scriptText.trim() || loading) return
    setLoading(true)
    setExecutionResult(null)
    setStepResults([])
    setInspectionData(null)

    try {
      const res = await fetch('http://127.0.0.1:8765/lab/global/execute_script', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          script: scriptText,
          start_step: sStep,
          stop_on_failure: true,
          default_delay_ms: 300
        })
      })
      if (res.ok) {
        const data = await res.json()
        setExecutionResult(data)
        if (data.steps) {
          setStepResults(data.steps)
        }
      }
    } catch (e) {
      console.error('Error running script:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleSaveTool = async () => {
    if (!toolName.trim() || !scriptText.trim() || loading) return
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/script-tools', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: toolName.trim(),
          script: scriptText.trim(),
          description: toolDesc.trim()
        })
      })
      if (res.ok) {
        setShowSaveModal(false)
        await fetchSavedTools()
      }
    } catch (e) {
      console.error('Error saving tool:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleDeleteTool = async (toolId: string) => {
    if (!window.confirm(`Delete saved tool '${toolId}'?`)) return
    try {
      const res = await fetch(`http://127.0.0.1:8765/lab/script-tools/${encodeURIComponent(toolId)}`, {
        method: 'DELETE'
      })
      if (res.ok) {
        await fetchSavedTools()
      }
    } catch (e) {
      console.error('Error deleting tool:', e)
    }
  }

  const handleQuickSnapshot = async () => {
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/global/execute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command: 'get_page_context []' })
      })
      if (res.ok) {
        const data = await res.json()
        setInspectionData({
          type: 'browser_snapshot',
          data
        })
      }
    } catch (e) {
      console.error('Error running snapshot:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleQuickScreenshot = async () => {
    setLoading(true)
    try {
      const res = await fetch('http://127.0.0.1:8765/lab/global/execute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command: 'screen_capture []' })
      })
      if (res.ok) {
        const data = await res.json()
        setInspectionData({
          type: 'screen_capture',
          data
        })
      }
    } catch (e) {
      console.error('Error running screen capture:', e)
    } finally {
      setLoading(false)
    }
  }

  const handleInsertBatchCall = (tool: SavedScriptTool) => {
    const params = tool.parameters.map((p) => p.name).join(', ')
    const callSnippet = `${tool.name} [ ${params} ]`
    setScriptText((prev) => `${prev.trim()}\n${callSnippet}\n`)
  }

  const linesCount = scriptText.split('\n').length

  return (
    <div className="flex-1 flex flex-col h-full bg-[#070C18] text-gray-200 overflow-hidden font-mono">
      {/* Terminal Title Bar */}
      <div className="bg-[#0C1322] px-4 py-2 border-b border-gray-800 flex items-center justify-between flex-shrink-0 text-xs">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-red-500/80 inline-block" />
            <span className="w-3 h-3 rounded-full bg-amber-500/80 inline-block" />
            <span className="w-3 h-3 rounded-full bg-emerald-500/80 inline-block" />
          </div>
          <span className="font-bold text-gray-200 flex items-center gap-2">
            <Terminal size={14} className="text-cyan-400" />
            <span>SAM Script Terminal v2.0 (Step Execution &amp; Tool Studio)</span>
          </span>
        </div>

        <div className="flex items-center gap-3">
          <span className="text-[11px] text-gray-400">
            {savedTools.length} Reusable Tool(s) Registered
          </span>
          <button
            onClick={() => setScriptText(DEFAULT_SCRIPT_TEMPLATE)}
            className="text-[11px] text-gray-400 hover:text-white flex items-center gap-1 cursor-pointer"
          >
            <RotateCcw size={12} /> Reset Template
          </button>
        </div>
      </div>

      {/* Main 2-Column Terminal Layout */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left: Script Editor & Execution Stepper (Flex 1) */}
        <div className="flex-1 flex flex-col border-r border-gray-800 overflow-hidden">
          {/* Script Editor Pane */}
          <div className="flex-1 flex flex-col bg-[#070C18] min-h-0">
            {/* Editor Controls Bar */}
            <div className="px-4 py-2 bg-[#0C1322] border-b border-gray-800 flex items-center justify-between text-xs flex-shrink-0">
              <div className="flex items-center gap-3">
                <span className="text-gray-400 font-semibold flex items-center gap-1.5">
                  <FileCode2 size={13} className="text-purple-400" />
                  <span>Script Editor</span>
                </span>
                <span className="text-[11px] text-gray-500">
                  {linesCount} lines • Parameterized Variables Supported
                </span>
              </div>

              {/* Start Step Controls */}
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-1.5 bg-[#141E33] px-2.5 py-1 rounded-lg border border-gray-700">
                  <span className="text-[11px] text-cyan-300 font-bold">Start from Step:</span>
                  <input
                    type="number"
                    min={1}
                    value={startStep}
                    onChange={(e) => setStartStep(Math.max(1, parseInt(e.target.value) || 1))}
                    className="w-12 bg-transparent text-white font-bold text-center outline-none"
                  />
                </div>

                <button
                  onClick={() => handleRunScript()}
                  disabled={loading}
                  className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-gradient-to-r from-emerald-600 to-teal-600 hover:opacity-95 text-white font-bold transition cursor-pointer shadow-md shadow-emerald-900/30 text-xs"
                >
                  <Play size={13} className={loading ? 'animate-spin' : ''} />
                  <span>Run Script (toolscript_run)</span>
                </button>

                <button
                  onClick={() => setShowSaveModal(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600/80 hover:bg-purple-600 text-white font-bold transition cursor-pointer text-xs"
                >
                  <Save size={13} />
                  <span>Save as Tool (save_script)</span>
                </button>
              </div>
            </div>

            {/* Script Textarea */}
            <div className="flex-1 p-3 flex bg-[#060A14] overflow-hidden">
              <textarea
                value={scriptText}
                onChange={(e) => setScriptText(e.target.value)}
                placeholder="Write your text commands sequentially..."
                className="w-full h-full bg-transparent text-gray-200 outline-none resize-none font-mono text-xs leading-relaxed"
                spellCheck={false}
              />
            </div>

            {/* Quick Inspection Toolbar */}
            <div className="px-4 py-2 bg-[#0C1322] border-t border-gray-800 flex items-center justify-between text-xs flex-shrink-0">
              <span className="text-[11px] text-gray-400">
                🔍 Failure Diagnosis &amp; Snapshot Inspection:
              </span>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleQuickSnapshot}
                  disabled={loading}
                  className="flex items-center gap-1 px-2.5 py-1 rounded bg-[#18233C] hover:bg-[#202E4E] text-cyan-300 transition cursor-pointer text-[11px]"
                >
                  <Globe size={12} />
                  <span>Snapshot (get_page_context)</span>
                </button>
                <button
                  onClick={handleQuickScreenshot}
                  disabled={loading}
                  className="flex items-center gap-1 px-2.5 py-1 rounded bg-[#18233C] hover:bg-[#202E4E] text-teal-300 transition cursor-pointer text-[11px]"
                >
                  <Camera size={12} />
                  <span>Screen Capture (screen_capture)</span>
                </button>
              </div>
            </div>
          </div>

          {/* Execution Log & Inspection Output Pane (Height: 280px) */}
          <div className="h-[280px] bg-[#070C18] border-t border-gray-800 flex flex-col flex-shrink-0">
            <div className="px-4 py-2 bg-[#0C1322] border-b border-gray-800 flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                <span className="font-bold text-gray-300 flex items-center gap-1.5">
                  <Terminal size={13} className="text-emerald-400" />
                  <span>Execution Stepper Log &amp; Remarks</span>
                </span>
                {executionResult && (
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded-full font-bold uppercase ${
                      executionResult.status === 'success'
                        ? 'bg-emerald-950 text-emerald-400 border border-emerald-800'
                        : 'bg-red-950 text-red-400 border border-red-800'
                    }`}
                  >
                    {executionResult.status} ({executionResult.completed_steps}/{executionResult.total_steps} steps in {executionResult.duration_sec}s)
                  </span>
                )}
              </div>

              {executionResult?.failed_step && (
                <button
                  onClick={() => {
                    setStartStep(executionResult.failed_step)
                    handleRunScript(executionResult.failed_step)
                  }}
                  className="text-[11px] px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-bold cursor-pointer transition flex items-center gap-1"
                >
                  <Play size={11} />
                  <span>Resume from Failed Step #{executionResult.failed_step}</span>
                </button>
              )}
            </div>

            {/* Stepper Log Feed */}
            <div className="flex-1 p-3 overflow-y-auto space-y-2 text-xs">
              {inspectionData && (
                <div className="p-2.5 bg-[#0F172A] border border-cyan-800/40 rounded-lg text-cyan-200">
                  <span className="font-bold block mb-1">
                    🔍 Inspection Snapshot Result:
                  </span>
                  <pre className="text-[11px] text-gray-300 max-h-36 overflow-y-auto">
                    {JSON.stringify(inspectionData.data, null, 2)}
                  </pre>
                </div>
              )}

              {stepResults.length === 0 && !inspectionData && (
                <div className="h-full flex items-center justify-center text-gray-500 text-xs">
                  Click "Run Script" to execute text commands sequentially or diagnose failures.
                </div>
              )}

              {stepResults.map((step) => {
                const isSuccess = step.status === 'success'
                const isSkipped = step.status === 'skipped'
                return (
                  <div
                    key={step.step_number}
                    className={`p-2 rounded-lg border text-xs flex items-start justify-between gap-3 ${
                      isSkipped
                        ? 'bg-gray-900/60 border-gray-800 text-gray-500'
                        : isSuccess
                        ? 'bg-emerald-950/20 border-emerald-900/50 text-emerald-200'
                        : 'bg-red-950/30 border-red-800/60 text-red-200'
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        {isSkipped ? (
                          <span className="text-[10px] bg-gray-800 text-gray-400 px-1.5 py-0.5 rounded font-bold">
                            STEP #{step.step_number} SKIPPED
                          </span>
                        ) : isSuccess ? (
                          <span className="text-[10px] bg-emerald-950 text-emerald-400 border border-emerald-800 px-1.5 py-0.5 rounded font-bold flex items-center gap-1">
                            <CheckCircle2 size={11} /> STEP #{step.step_number} SUCCESS
                          </span>
                        ) : (
                          <span className="text-[10px] bg-red-950 text-red-400 border border-red-800 px-1.5 py-0.5 rounded font-bold flex items-center gap-1">
                            <XCircle size={11} /> STEP #{step.step_number} FAILED
                          </span>
                        )}
                        <span className="font-mono text-gray-300">{step.command}</span>
                      </div>
                      <p className="text-[11px] text-gray-400 pl-5 leading-snug">
                        {step.remarks || '(no output)'}
                      </p>
                    </div>

                    <div className="text-right flex-shrink-0">
                      <span className="text-[10px] text-gray-500 font-mono">
                        {step.duration_sec}s
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        {/* Right Drawer: Saved Reusable Tools Studio (360px) */}
        <div className="w-[360px] bg-[#0C1322] flex flex-col flex-shrink-0 text-xs overflow-hidden">
          {/* Header */}
          <div className="p-3 border-b border-gray-800 flex items-center justify-between flex-shrink-0">
            <span className="font-bold text-gray-200 flex items-center gap-1.5">
              <Package size={14} className="text-purple-400" />
              <span>Reusable Custom Tools Library</span>
            </span>
            <button
              onClick={() => setShowSaveModal(true)}
              className="px-2 py-1 rounded bg-purple-600 hover:bg-purple-500 text-white font-bold text-[11px] flex items-center gap-1 cursor-pointer"
            >
              <Plus size={12} /> New Tool
            </button>
          </div>

          <p className="px-3 py-2 text-[11px] text-gray-400 border-b border-gray-800/60 leading-snug">
            Saved scripts become callable tools. SAM or Dev can invoke them up to 100 times at once inside scripts (e.g. <code className="text-purple-300 font-mono">send_email [to, subj, body]</code>).
          </p>

          {/* Tools List */}
          <div className="flex-1 p-3 overflow-y-auto space-y-2">
            {savedTools.length === 0 && (
              <div className="text-center py-8 text-gray-500">
                No custom script tools saved yet.
              </div>
            )}

            {savedTools.map((tool) => (
              <div
                key={tool.id}
                className="p-2.5 bg-[#141E33] border border-gray-700/60 rounded-xl space-y-2 hover:border-purple-500/60 transition"
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-purple-300 font-mono text-[12px]">
                    {tool.name}
                  </span>
                  <button
                    onClick={() => handleDeleteTool(tool.id)}
                    className="text-gray-500 hover:text-red-400 p-1 cursor-pointer"
                    title="Delete tool"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>

                <p className="text-[11px] text-gray-400 leading-snug">
                  {tool.description || 'Custom automated script tool'}
                </p>

                <div className="bg-[#0A0F1D] p-1.5 rounded font-mono text-[10px] text-cyan-300 truncate">
                  {tool.name} [{tool.parameters.map((p) => p.name).join(', ')}]
                </div>

                <div className="flex items-center gap-1.5 pt-1">
                  <button
                    onClick={() => setScriptText(tool.script)}
                    className="flex-1 py-1 rounded bg-[#1D2B48] hover:bg-[#25375C] text-gray-200 font-bold text-[10px] cursor-pointer"
                  >
                    Load into Editor
                  </button>
                  <button
                    onClick={() => handleInsertBatchCall(tool)}
                    className="flex-1 py-1 rounded bg-purple-950 hover:bg-purple-900 border border-purple-800 text-purple-300 font-bold text-[10px] cursor-pointer"
                    title="Insert as step into editor"
                  >
                    Insert Chained Call
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Save Tool Modal */}
      {showSaveModal && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
          <div className="bg-[#111A2E] border border-purple-500/50 rounded-2xl w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-gray-800 pb-3">
              <h3 className="font-bold text-white text-sm flex items-center gap-2">
                <Package size={16} className="text-purple-400" />
                <span>Save Script as Reusable Tool</span>
              </h3>
              <button
                onClick={() => setShowSaveModal(false)}
                className="text-gray-400 hover:text-white cursor-pointer"
              >
                ✕
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="text-gray-300 font-semibold block mb-1">
                  Tool Name (Callable Signature):
                </label>
                <input
                  type="text"
                  value={toolName}
                  onChange={(e) => setToolName(e.target.value)}
                  placeholder="e.g. send_email"
                  className="w-full bg-[#080E1C] border border-gray-700 rounded-lg p-2.5 text-white outline-none focus:border-purple-500 font-mono"
                />
              </div>

              <div>
                <label className="text-gray-300 font-semibold block mb-1">
                  Description:
                </label>
                <input
                  type="text"
                  value={toolDesc}
                  onChange={(e) => setToolDesc(e.target.value)}
                  placeholder="e.g. Automatically sends email via Gmail with parameters"
                  className="w-full bg-[#080E1C] border border-gray-700 rounded-lg p-2.5 text-white outline-none focus:border-purple-500"
                />
              </div>

              <div className="p-3 bg-[#080E1C] rounded-xl border border-gray-800 space-y-1 text-[11px] text-gray-400">
                <span className="font-bold text-purple-300 block">Preview Signature:</span>
                <code className="text-cyan-300 font-mono block">
                  {toolName.trim() || 'my_tool'} [ recipts, subject, Message Body ]
                </code>
                <p className="text-[10px] text-gray-500">
                  Parameters will be automatically extracted from your script's declared variables.
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowSaveModal(false)}
                className="px-4 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-bold text-xs cursor-pointer"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveTool}
                disabled={loading || !toolName.trim()}
                className="px-4 py-2 rounded-lg bg-purple-600 hover:bg-purple-500 text-white font-bold text-xs cursor-pointer transition shadow-md shadow-purple-900/30"
              >
                💾 Save Tool into Memory
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
export default ScriptTerminal
