import React, { useState, useEffect, useCallback } from 'react'
import {
  Globe,
  Monitor,
  Sparkles,
  Search,
  MessageSquare,
  Brain,
  RefreshCw,
  Play,
  Copy,
  Check,
  ExternalLink,
  Layers,
  Terminal,
  Activity,
  CheckCircle2,
  AlertTriangle,
  Maximize2,
  Code2,
  Eye,
  Zap,
  CornerDownRight,
  FileText,
  FileSpreadsheet,
  FolderSearch,
  FileCode,
  Video,
  Image,
  FileAudio,
  Table,
  BookOpen
} from 'lucide-react'

interface SamToolsStatus {
  running: boolean
  port: number
  connected: boolean
  agent?: string
  version?: string
  capabilities_count?: number
  capabilities?: string[]
  client_remote?: string
  connected_at?: number
  error?: string
}

interface ToolItem {
  name: string
  description: string
  usage: string
}

interface OpenWindowItem {
  id: string
  desktop: string
  wm_class: string
  client: string
  title: string
}

type ControlSection = 'samtools' | 'desktop' | 'universal' | 'script_batch' | 'raw_runner'
type ScriptBatchSubCategory = 'script_engine' | 'filesystem' | 'office' | 'media_code'

export default function ConnectedToolsControl() {
  const [activeSection, setActiveSection] = useState<ControlSection>('samtools')
  const [scriptSubCat, setScriptSubCat] = useState<ScriptBatchSubCategory>('script_engine')
  const [loading, setLoading] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [output, setOutput] = useState<any>(null)

  // System statuses
  const [samStatus, setSamStatus] = useState<SamToolsStatus | null>(null)
  const [samToolsList, setSamToolsList] = useState<ToolItem[]>([])
  const [desktopToolsList, setDesktopToolsList] = useState<ToolItem[]>([])
  const [universalToolsList, setUniversalToolsList] = useState<ToolItem[]>([])
  const [scriptBatchToolsList, setScriptBatchToolsList] = useState<ToolItem[]>([])

  // Desktop tool states
  const [openWindows, setOpenWindows] = useState<OpenWindowItem[]>([])
  const [searchAppName, setSearchAppName] = useState('')
  const [installedApps, setInstalledApps] = useState<string[]>([])
  const [launchAppInput, setLaunchAppInput] = useState('google-chrome')
  const [focusWindowInput, setFocusWindowInput] = useState('')

  // SamTools states
  const [browserUrl, setBrowserUrl] = useState('https://google.com')
  const [domSelector, setDomSelector] = useState('')
  const [domActionTarget, setDomActionTarget] = useState('button')
  const [domActionType, setDomActionType] = useState<'click' | 'fill' | 'hover'>('click')
  const [domActionValue, setDomActionValue] = useState('')
  const [consoleScript, setConsoleScript] = useState('document.title')
  const [apiLimit, setApiLimit] = useState(15)

  // Universal tool states
  const [researchQuery, setResearchQuery] = useState('Google Chrome extension manifest v3 background websocket best practices')
  const [askQuestion, setAskQuestion] = useState('Do you confirm running this automated browser action?')
  const [askOptions, setAskOptions] = useState('Yes, Cancel, Ask Again')
  const [memoryText, setMemoryText] = useState('User is running SAM 9.1 with SamTools extension active on ws://localhost:7331')
  const [preserveSteps, setPreserveSteps] = useState('4')

  // Script & Batch Automation states (20 Tools)
  // Sub-group 1: Script & Batch
  const [pyScriptCode, setPyScriptCode] = useState('print("Testing Python Execution in SAM OS")\nimport sys\nprint("Python version:", sys.version.split()[0])')
  const [saveScriptName, setSaveScriptName] = useState('quick_health_check')
  const [saveScriptBody, setSaveScriptBody] = useState('get_open_windows []\nresearch ["SAM OS status"]')
  const [saveScriptParams, setSaveScriptParams] = useState('')
  const [toolScriptBody, setToolScriptBody] = useState('get_open_windows []\nget_installed_app_name ["chrome"]')
  const [toolScriptStartStep, setToolScriptStartStep] = useState(1)
  const [excelBatchPath, setExcelBatchPath] = useState('~/sam_workspace/leads.xlsx')
  const [excelBatchMode, setExcelBatchMode] = useState<'api_replay' | 'dom_macro'>('api_replay')
  const [excelBatchConfig, setExcelBatchConfig] = useState('{\n  "concurrency": 2,\n  "timeout_sec": 30\n}')

  // Sub-group 2: File System & Search
  const [exploreFolderPath, setExploreFolderPath] = useState('~/sam_workspace')
  const [findFileName, setFindFileName] = useState('package.json')
  const [findFileFolder, setFindFileFolder] = useState('~/sam_workspace')
  const [grapTargetPath, setGrapTargetPath] = useState('~/sam_workspace')
  const [grapSearchQuery, setGrapSearchQuery] = useState('UniversalToolsTester')
  const [readFileTarget, setReadFileTarget] = useState('~/sam_workspace/package.json')

  // Sub-group 3: Office & Documents
  const [readPdfPath, setReadPdfPath] = useState('~/sam_workspace/document.pdf')
  const [createPdfHtml, setCreatePdfHtml] = useState('<h1>SAM Automated Report</h1><p>Generated via WeasyPrint PDF Engine.</p>')
  const [createPdfOutput, setCreatePdfOutput] = useState('~/sam_workspace/sam_report.pdf')
  const [readXlsxPath, setReadXlsxPath] = useState('~/sam_workspace/data.xlsx')
  const [writeXlsxScript, setWriteXlsxScript] = useState('import pandas as pd\ndf = pd.DataFrame({"Name": ["Alpha", "Beta"], "Score": [98, 95]})\ndf.to_excel("/tmp/sample.xlsx", index=False)')
  const [readPptxPath, setReadPptxPath] = useState('~/sam_workspace/presentation.pptx')
  const [writePptxScript, setWritePptxScript] = useState('from pptx import Presentation\nprs = Presentation()\nslide = prs.slides.add_slide(prs.slide_layouts[0])\nslide.shapes.title.text = "SAM OS Presentation"\nprs.save("/tmp/output.pptx")')

  // Sub-group 4: Media, Code & Web
  const [viewImagePath, setViewImagePath] = useState('/tmp/screenshot.png')
  const [viewImagePrompt, setViewImagePrompt] = useState('Describe this UI screenshot in detail.')
  const [viewVideoPath, setViewVideoPath] = useState('/tmp/recording.mp4')
  const [viewVideoPrompt, setViewVideoPrompt] = useState('Summarize this video with a clear timeline breakdown.')
  const [editVideoPath, setEditVideoPath] = useState('/tmp/input.mp4')
  const [editVideoScript, setEditVideoScript] = useState('-ss 00:00:00 -t 00:00:05 -c copy /tmp/output_clip.mp4')
  const [listenFilePath, setListenFilePath] = useState('/tmp/audio.mp3')
  const [writeCodeFile, setWriteCodeFile] = useState('~/sam_workspace/sample.py')
  const [writeCodeOld, setWriteCodeOld] = useState('OLD_VALUE')
  const [writeCodeNew, setWriteCodeNew] = useState('NEW_VALUE')
  const [webResearchQuery, setWebResearchQuery] = useState('fastapi websockets tutorial python')

  // Raw runner state
  const [rawCommand, setRawCommand] = useState('get_open_windows []')

  // Helper API caller
  const apiCall = useCallback(async (endpoint: string, method = 'GET', body: any = null) => {
    setLoading(true)
    setError(null)
    try {
      const opts: RequestInit = {
        method,
        headers: { 'Content-Type': 'application/json' }
      }
      if (body) {
        opts.body = JSON.stringify(body)
      }
      const res = await fetch(`http://127.0.0.1:8765${endpoint}`, opts)
      if (!res.ok) {
        const text = await res.text()
        throw new Error(`API ${res.status}: ${text || res.statusText}`)
      }
      const data = await res.json()
      setOutput(data)
      return data
    } catch (e: any) {
      setError(e.message || 'API request failed')
      setOutput({ error: e.message })
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  // Fetch full tools status & SamTools connection
  const refreshAllStatus = useCallback(async () => {
    try {
      const data = await fetch('http://127.0.0.1:8765/lab/tools/connected').then((r) => r.json())
      if (data) {
        if (data.samtools) {
          setSamStatus({
            running: data.samtools.running,
            port: data.samtools.port,
            connected: data.samtools.connected,
            agent: data.samtools.agent,
            version: data.samtools.version,
            capabilities_count: data.samtools.capabilities?.length || 0,
            capabilities: data.samtools.capabilities || [],
            client_remote: data.samtools.client_remote,
            connected_at: data.samtools.connected_at
          })
          setSamToolsList(data.samtools.tools || [])
        }
        if (data.desktop) {
          setDesktopToolsList(data.desktop.tools || [])
        }
        if (data.universal) {
          setUniversalToolsList(data.universal.tools || [])
        }
        if (data.script_batch) {
          setScriptBatchToolsList(data.script_batch.tools || [])
        }
      }
    } catch (err: any) {
      console.error('Error fetching tool status:', err)
    }
  }, [])

  useEffect(() => {
    refreshAllStatus()
    const timer = setInterval(refreshAllStatus, 5000)
    return () => clearInterval(timer)
  }, [refreshAllStatus])

  const copyOutput = () => {
    if (!output) return
    navigator.clipboard.writeText(typeof output === 'string' ? output : JSON.stringify(output, null, 2))
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  // --- SamTools actions ---
  const handleLaunchChrome = async () => {
    await apiCall('/lab/samtools/launch-chrome', 'POST')
    setTimeout(refreshAllStatus, 1500)
  }

  const handleReconnectSamTools = async () => {
    await apiCall('/lab/samtools/connect', 'POST')
    setTimeout(refreshAllStatus, 1000)
  }

  const runSamToolsAction = async (action: string, payload: any = {}) => {
    await apiCall('/lab/samtools/action', 'POST', { action, payload, timeout: 15.0 })
  }

  // --- Desktop actions ---
  const fetchOpenWindows = async () => {
    const res = await apiCall('/lab/tools/execute', 'POST', { command: 'get_open_windows []' })
    if (res?.result?.windows) {
      setOpenWindows(res.result.windows)
    }
  }

  const handleFocusWindow = async (title: string) => {
    await apiCall('/lab/tools/execute', 'POST', { command: `focus_window ["${title}"]` })
  }

  const handleOpenApp = async (appName: string) => {
    await apiCall('/lab/tools/execute', 'POST', { command: `open_app ["${appName}"]` })
  }

  const handleSearchApps = async () => {
    const res = await apiCall('/lab/tools/execute', 'POST', { command: `get_installed_app_name ["${searchAppName}"]` })
    if (res?.result?.apps) {
      const all: string[] = res.result.apps
      if (searchAppName.trim()) {
        setInstalledApps(all.filter((a) => a.toLowerCase().includes(searchAppName.toLowerCase())))
      } else {
        setInstalledApps(all.slice(0, 30))
      }
    }
  }

  // --- Universal actions ---
  const handleRunResearch = async () => {
    if (!researchQuery.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `research ["${researchQuery}"]` })
  }

  const handleRunAskUser = async () => {
    if (!askQuestion.trim()) return
    const optParam = askOptions.trim() ? `, [${askOptions.split(',').map((s) => `"${s.trim()}"`).join(', ')}]` : ''
    await apiCall('/lab/tools/execute', 'POST', { command: `ask_user ["${askQuestion}"${optParam}]` })
  }

  const handleSaveMemory = async () => {
    if (!memoryText.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `save_memory ["${memoryText}"]` })
  }

  const handleCompactContext = async () => {
    await apiCall('/lab/tools/execute', 'POST', { command: `compact_context ["${preserveSteps || '4'}"]` })
  }

  // --- Script & Batch Automation actions (20 Tools) ---
  const handleRunPythonScript = async () => {
    if (!pyScriptCode.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `run_script [${JSON.stringify(pyScriptCode)}]` })
  }

  const handleSaveScriptTool = async () => {
    if (!saveScriptName.trim() || !saveScriptBody.trim()) return
    const paramsArg = saveScriptParams.trim() ? `, [${saveScriptParams}]` : ''
    await apiCall('/lab/tools/execute', 'POST', { command: `save_script ["${saveScriptName.trim()}", ${JSON.stringify(saveScriptBody)}${paramsArg}]` })
  }

  const handleRunToolScript = async () => {
    if (!toolScriptBody.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `toolscript_run [${JSON.stringify(toolScriptBody)}, ${toolScriptStartStep}]` })
  }

  const handleRunBatchExcel = async () => {
    if (!excelBatchPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', {
      command: `batch_run_excel ["${excelBatchPath.trim()}", "${excelBatchMode}", ${JSON.stringify(excelBatchConfig)}]`
    })
  }

  const handleExploreFolder = async () => {
    if (!exploreFolderPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `explore_folder ["${exploreFolderPath.trim()}"]` })
  }

  const handleFindFile = async () => {
    if (!findFileName.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `find_file ["${findFileName.trim()}"]` })
  }

  const handleGrapText = async () => {
    if (!grapTargetPath.trim() || !grapSearchQuery.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `grap_text ["${grapTargetPath.trim()}", "${grapSearchQuery.trim()}"]` })
  }

  const handleReadFile = async () => {
    if (!readFileTarget.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `read_file ["${readFileTarget.trim()}"]` })
  }

  const handleReadPdf = async () => {
    if (!readPdfPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `read_pdf ["${readPdfPath.trim()}"]` })
  }

  const handleCreatePdf = async () => {
    if (!createPdfHtml.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `create_pdf [${JSON.stringify(createPdfHtml)}, "${createPdfOutput.trim()}"]` })
  }

  const handleReadXlsx = async () => {
    if (!readXlsxPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `read_xlsx ["${readXlsxPath.trim()}"]` })
  }

  const handleWriteXlsx = async () => {
    if (!writeXlsxScript.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `write_xlsx [${JSON.stringify(writeXlsxScript)}]` })
  }

  const handleReadPptx = async () => {
    if (!readPptxPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `read_pptx ["${readPptxPath.trim()}"]` })
  }

  const handleWritePptx = async () => {
    if (!writePptxScript.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `write_pptx [${JSON.stringify(writePptxScript)}]` })
  }

  const handleViewImage = async () => {
    if (!viewImagePath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `view_image ["${viewImagePath.trim()}", "${viewImagePrompt.trim()}"]` })
  }

  const handleViewVideo = async () => {
    if (!viewVideoPath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `view_video ["${viewVideoPath.trim()}", "${viewVideoPrompt.trim()}"]` })
  }

  const handleEditVideo = async () => {
    if (!editVideoPath.trim() || !editVideoScript.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `edit_video ["${editVideoPath.trim()}", "${editVideoScript.trim()}"]` })
  }

  const handleListenFile = async () => {
    if (!listenFilePath.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `listen_file ["${listenFilePath.trim()}"]` })
  }

  const handleWriteCode = async () => {
    if (!writeCodeFile.trim() || !writeCodeOld.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `write_code ["${writeCodeFile.trim()}", "${writeCodeOld}", "${writeCodeNew}"]` })
  }

  const handleWebResearch = async () => {
    if (!webResearchQuery.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: `web_research ["${webResearchQuery.trim()}"]` })
  }

  // --- Raw runner ---
  const handleExecuteRawCommand = async () => {
    if (!rawCommand.trim()) return
    await apiCall('/lab/tools/execute', 'POST', { command: rawCommand.trim() })
  }

  return (
    <div className="flex-1 flex flex-col h-full bg-[#0B0F19] text-gray-200 overflow-hidden font-sans">
      {/* Top Overview Cards Banner */}
      <div className="p-4 border-b border-gray-800 bg-[#0F172A]/80 flex-shrink-0">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          {/* Card 1: SamTools Extension */}
          <div
            onClick={() => setActiveSection('samtools')}
            className={`p-3.5 rounded-xl border transition-all cursor-pointer relative overflow-hidden ${
              activeSection === 'samtools'
                ? 'bg-gradient-to-br from-indigo-950/60 to-purple-950/40 border-indigo-500/60 ring-1 ring-indigo-500/40 shadow-lg shadow-indigo-900/20'
                : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
            }`}
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-indigo-500/20 text-indigo-400">
                  <Globe size={16} />
                </div>
                <span className="text-xs font-bold text-white tracking-wide">SamTools Extension</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span
                  className={`w-2 h-2 rounded-full ${
                    samStatus?.connected ? 'bg-emerald-400 animate-pulse' : 'bg-rose-500'
                  }`}
                />
                <span
                  className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded-full ${
                    samStatus?.connected
                      ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-500/30 font-bold'
                      : 'bg-rose-950/80 text-rose-400 border border-rose-500/30'
                  }`}
                >
                  {samStatus?.connected ? 'Connected' : 'Disconnected'}
                </span>
              </div>
            </div>
            <p className="text-[11px] text-gray-400 mb-2">
              WebSocket bridge on <code className="text-indigo-300 font-mono">ws://localhost:7331</code>
            </p>
            <div className="flex items-center justify-between text-[10px] text-gray-500">
              <span>{samStatus?.capabilities_count || 30} DevTools capabilities</span>
              <span className="font-mono">{samStatus?.agent || 'SamTools'} v{samStatus?.version || '1.0.0'}</span>
            </div>
          </div>

          {/* Card 2: Desktop Window Tools */}
          <div
            onClick={() => setActiveSection('desktop')}
            className={`p-3.5 rounded-xl border transition-all cursor-pointer relative overflow-hidden ${
              activeSection === 'desktop'
                ? 'bg-gradient-to-br from-cyan-950/60 to-blue-950/40 border-cyan-500/60 ring-1 ring-cyan-500/40 shadow-lg shadow-cyan-900/20'
                : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
            }`}
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-cyan-500/20 text-cyan-400">
                  <Monitor size={16} />
                </div>
                <span className="text-xs font-bold text-white tracking-wide">Desktop Tools</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-emerald-950/80 text-emerald-400 border border-emerald-500/30 font-bold">
                  Active
                </span>
              </div>
            </div>
            <p className="text-[11px] text-gray-400 mb-2">
              X11 window manager, app launcher & focus driver
            </p>
            <div className="flex items-center justify-between text-[10px] text-gray-500">
              <span>5 window management tools</span>
              <span className="font-mono">open_app, get_open_windows...</span>
            </div>
          </div>

          {/* Card 3: Universal Agent Tools */}
          <div
            onClick={() => setActiveSection('universal')}
            className={`p-3.5 rounded-xl border transition-all cursor-pointer relative overflow-hidden ${
              activeSection === 'universal'
                ? 'bg-gradient-to-br from-purple-950/60 to-fuchsia-950/40 border-purple-500/60 ring-1 ring-purple-500/40 shadow-lg shadow-purple-900/20'
                : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
            }`}
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-purple-500/20 text-purple-400">
                  <Sparkles size={16} />
                </div>
                <span className="text-xs font-bold text-white tracking-wide">Universal Tools</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-emerald-950/80 text-emerald-400 border border-emerald-500/30 font-bold">
                  Active
                </span>
              </div>
            </div>
            <p className="text-[11px] text-gray-400 mb-2">
              Web research, dialog prompt & HippoGraph memory
            </p>
            <div className="flex items-center justify-between text-[10px] text-gray-500">
              <span>4 core cognitive tools</span>
              <span className="font-mono">research, ask_user, save_memory, compact_context</span>
            </div>
          </div>

          {/* Card 4: Script & Batch Automation (20 Tools) */}
          <div
            onClick={() => setActiveSection('script_batch')}
            className={`p-3.5 rounded-xl border transition-all cursor-pointer relative overflow-hidden ${
              activeSection === 'script_batch'
                ? 'bg-gradient-to-br from-amber-950/60 to-orange-950/40 border-amber-500/60 ring-1 ring-amber-500/40 shadow-lg shadow-amber-900/20'
                : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
            }`}
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-amber-500/20 text-amber-400">
                  <Terminal size={16} />
                </div>
                <span className="text-xs font-bold text-white tracking-wide">Script & Batch</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-emerald-950/80 text-emerald-400 border border-emerald-500/30 font-bold">
                  20 Tools
                </span>
              </div>
            </div>
            <p className="text-[11px] text-gray-400 mb-2">
              Python runner, toolscript, batch excel & 16 file tools
            </p>
            <div className="flex items-center justify-between text-[10px] text-gray-500">
              <span>Extended file & office engine</span>
              <span className="font-mono">run_script, explore_folder...</span>
            </div>
          </div>
        </div>

        {/* Sub-navigation bar */}
        <div className="flex items-center justify-between mt-3 pt-3 border-t border-gray-800/80">
          <div className="flex items-center gap-2 overflow-x-auto">
            <button
              onClick={() => setActiveSection('samtools')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                activeSection === 'samtools'
                  ? 'bg-indigo-600 text-white shadow-md shadow-indigo-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
              }`}
            >
              <Globe size={13} /> SamTools Extension (Port 7331)
            </button>
            <button
              onClick={() => setActiveSection('desktop')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                activeSection === 'desktop'
                  ? 'bg-cyan-600 text-white shadow-md shadow-cyan-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
              }`}
            >
              <Monitor size={13} /> Desktop Windows (5 Tools)
            </button>
            <button
              onClick={() => setActiveSection('universal')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                activeSection === 'universal'
                  ? 'bg-purple-600 text-white shadow-md shadow-purple-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
              }`}
            >
              <Sparkles size={13} /> Universal Tools (4 Tools)
            </button>
            <button
              onClick={() => setActiveSection('script_batch')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                activeSection === 'script_batch'
                  ? 'bg-amber-600 text-white shadow-md shadow-amber-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
              }`}
            >
              <Terminal size={13} /> Script & Batch Automation (20 Tools)
            </button>
            <button
              onClick={() => setActiveSection('raw_runner')}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                activeSection === 'raw_runner'
                  ? 'bg-emerald-600 text-white shadow-md shadow-emerald-500/30'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800/60'
              }`}
            >
              <Code2 size={13} /> Raw Tool Console
            </button>
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            <button
              onClick={refreshAllStatus}
              title="Refresh status from backend"
              className="p-1.5 text-gray-400 hover:text-white bg-gray-900 border border-gray-800 rounded-lg hover:border-gray-700 text-xs transition"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin text-indigo-400' : ''} />
            </button>
          </div>
        </div>
      </div>

      {/* Main Workbench Body: 2 Columns */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Interactive Control Panel */}
        <div className="w-1/2 p-4 overflow-y-auto border-r border-gray-800 flex flex-col gap-4">
          {/* =========================================================================
              SECTION 1: SAMTOOLS EXTENSION CONTROL
             ========================================================================= */}
          {activeSection === 'samtools' && (
            <div className="space-y-4">
              <div className="p-3.5 bg-gray-900/60 rounded-xl border border-gray-800">
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-indigo-400 flex items-center gap-2">
                    <Activity size={14} /> Extension Connection Controls
                  </h3>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleReconnectSamTools}
                      className="px-2.5 py-1 text-[11px] font-semibold bg-gray-800 hover:bg-gray-700 text-gray-200 rounded-lg border border-gray-700 transition"
                    >
                      Restart Bridge
                    </button>
                    <button
                      onClick={handleLaunchChrome}
                      className="px-2.5 py-1 text-[11px] font-bold bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg shadow-sm transition flex items-center gap-1.5"
                    >
                      <ExternalLink size={12} /> Launch Chrome
                    </button>
                  </div>
                </div>

                <div className="text-[11px] text-gray-400 space-y-1 bg-black/30 p-2.5 rounded-lg border border-gray-800/80 font-mono">
                  <div className="flex justify-between">
                    <span>WebSocket URL:</span>
                    <span className="text-indigo-300">ws://localhost:{samStatus?.port || 7331}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Status:</span>
                    <span className={samStatus?.connected ? 'text-emerald-400 font-bold' : 'text-rose-400'}>
                      {samStatus?.connected ? 'Connected & Ready' : 'Disconnected (Launch Chrome)'}
                    </span>
                  </div>
                  {samStatus?.client_remote && (
                    <div className="flex justify-between">
                      <span>Client Remote:</span>
                      <span className="text-gray-300">{samStatus.client_remote}</span>
                    </div>
                  )}
                </div>
              </div>

              {/* Action 1: Navigate Tab / Open URL */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Globe size={14} className="text-indigo-400" />
                  1. Open URL in Chrome Tab (browser_openurl)
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={browserUrl}
                    onChange={(e) => setBrowserUrl(e.target.value)}
                    placeholder="https://example.com"
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500 font-mono"
                  />
                  <button
                    onClick={() => runSamToolsAction('NAVIGATE_TAB', { url: browserUrl })}
                    className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-bold transition flex items-center gap-1"
                  >
                    <Play size={12} /> Open
                  </button>
                </div>
              </div>

              {/* Action 2: Page Inspection */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Eye size={14} className="text-indigo-400" />
                  2. Page Context & DOM Elements Inspection
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    onClick={() => runSamToolsAction('GET_PAGE_CONTEXT', {})}
                    className="px-3 py-2 bg-gray-800/80 hover:bg-gray-800 border border-gray-700/80 rounded-lg text-xs text-left font-medium text-gray-200 transition"
                  >
                    <div className="font-bold text-white">get_page_context []</div>
                    <div className="text-[10px] text-gray-400">Snapshot title, url, inputs</div>
                  </button>
                  <button
                    onClick={() => runSamToolsAction('SCAN_PAGE_TEXT', {})}
                    className="px-3 py-2 bg-gray-800/80 hover:bg-gray-800 border border-gray-700/80 rounded-lg text-xs text-left font-medium text-gray-200 transition"
                  >
                    <div className="font-bold text-white">scan_page_text []</div>
                    <div className="text-[10px] text-gray-400">Extract readable text</div>
                  </button>
                </div>

                <div className="pt-2 flex gap-2">
                  <input
                    type="text"
                    value={domSelector}
                    onChange={(e) => setDomSelector(e.target.value)}
                    placeholder="CSS Selector (optional, e.g. button, a, input)"
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500 font-mono"
                  />
                  <button
                    onClick={() => runSamToolsAction('SCAN_DOM_ELEMENTS', domSelector ? { selector: domSelector } : {})}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-white rounded-lg text-xs font-bold transition"
                  >
                    Scan DOM
                  </button>
                </div>
              </div>

              {/* Action 3: DOM Interactions */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Zap size={14} className="text-indigo-400" />
                  3. Execute DOM Action (click / fill / hover)
                </label>
                <div className="grid grid-cols-3 gap-2">
                  <input
                    type="text"
                    value={domActionTarget}
                    onChange={(e) => setDomActionTarget(e.target.value)}
                    placeholder="element_id or selector"
                    className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500 font-mono"
                  />
                  <select
                    value={domActionType}
                    onChange={(e: any) => setDomActionType(e.target.value)}
                    className="bg-gray-950 border border-gray-800 rounded-lg px-2 py-1.5 text-xs text-gray-200 focus:outline-none"
                  >
                    <option value="click">click</option>
                    <option value="fill">fill / type</option>
                    <option value="hover">hover</option>
                  </select>
                  <input
                    type="text"
                    value={domActionValue}
                    onChange={(e) => setDomActionValue(e.target.value)}
                    placeholder="value to type..."
                    disabled={domActionType === 'click' || domActionType === 'hover'}
                    className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500 font-mono disabled:opacity-40"
                  />
                </div>
                <button
                  onClick={() =>
                    runSamToolsAction('EXECUTE_DOM_ACTION', {
                      action: domActionType,
                      target: domActionTarget,
                      value: domActionValue
                    })
                  }
                  className="w-full mt-2 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1.5"
                >
                  <Play size={12} /> Execute DOM Action
                </button>
              </div>

              {/* Action 4: DevTools Console Script & Network */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Code2 size={14} className="text-indigo-400" />
                  4. DevTools Console Script & Network Requests
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={consoleScript}
                    onChange={(e) => setConsoleScript(e.target.value)}
                    placeholder="JavaScript code (e.g. document.title)"
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500 font-mono"
                  />
                  <button
                    onClick={() => runSamToolsAction('RUN_CONSOLE_SCRIPT', { script: consoleScript })}
                    className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-bold transition"
                  >
                    Run JS
                  </button>
                </div>
                <div className="grid grid-cols-3 gap-2 pt-1">
                  <button
                    onClick={() => runSamToolsAction('GET_CONSOLE_LOGS', { limit: 50 })}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Get Console Logs
                  </button>
                  <button
                    onClick={() => runSamToolsAction('GET_API_Requests', { limit: apiLimit })}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Get Network APIs
                  </button>
                  <button
                    onClick={() => runSamToolsAction('CAPTURE_SCREENSHOT', {})}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Screenshot Tab
                  </button>
                </div>
              </div>

              {/* Action 5: Tab Management */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Layers size={14} className="text-indigo-400" />
                  5. Tab Controls
                </label>
                <div className="grid grid-cols-4 gap-2">
                  <button
                    onClick={() => runSamToolsAction('GET_TAB_INFO', {})}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Get Tabs
                  </button>
                  <button
                    onClick={() => runSamToolsAction('RELOAD_TAB', {})}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Reload Tab
                  </button>
                  <button
                    onClick={() => runSamToolsAction('DUPLICATE_TAB', {})}
                    className="px-2 py-1.5 bg-gray-800 hover:bg-gray-700 rounded-lg text-[11px] font-semibold text-gray-300 text-center transition"
                  >
                    Duplicate
                  </button>
                  <button
                    onClick={() => runSamToolsAction('CLOSE_TAB', {})}
                    className="px-2 py-1.5 bg-rose-950/40 border border-rose-800/40 hover:bg-rose-900/50 rounded-lg text-[11px] font-semibold text-rose-300 text-center transition"
                  >
                    Close Tab
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* =========================================================================
              SECTION 2: DESKTOP WINDOW MANAGEMENT
             ========================================================================= */}
          {activeSection === 'desktop' && (
            <div className="space-y-4">
              {/* Tool 1: get_open_windows */}
              <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="text-xs font-bold text-cyan-400 flex items-center gap-2">
                      <Monitor size={14} /> get_open_windows / get_opened_windows
                    </h3>
                    <p className="text-[11px] text-gray-400">
                      Discovers all currently active windows on desktop with instant 1-click focus.
                    </p>
                  </div>
                  <button
                    onClick={fetchOpenWindows}
                    className="px-3 py-1.5 bg-cyan-600 hover:bg-cyan-500 text-white rounded-lg text-xs font-bold transition flex items-center gap-1.5"
                  >
                    <RefreshCw size={12} /> Scan Windows
                  </button>
                </div>

                {openWindows.length > 0 && (
                  <div className="max-h-56 overflow-y-auto space-y-1.5 pr-1">
                    {openWindows.map((win, idx) => (
                      <div
                        key={idx}
                        className="p-2 bg-black/40 rounded-lg border border-gray-800/80 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="font-medium text-white truncate">{win.title || '(Untitled Window)'}</div>
                          <div className="text-[10px] text-gray-500 font-mono">
                            ID: {win.id} • Class: {win.wm_class}
                          </div>
                        </div>
                        <button
                          onClick={() => handleFocusWindow(win.title)}
                          className="px-2.5 py-1 bg-cyan-950/60 hover:bg-cyan-900 border border-cyan-700/60 text-cyan-300 rounded text-[11px] font-semibold whitespace-nowrap transition flex items-center gap-1"
                        >
                          <Maximize2 size={11} /> Focus
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Tool 2: focus_window */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Maximize2 size={14} className="text-cyan-400" />
                  focus_window [window_title]
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={focusWindowInput}
                    onChange={(e) => setFocusWindowInput(e.target.value)}
                    placeholder="Enter window title substring (e.g. Chrome, WPS, SAM)..."
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-cyan-500"
                  />
                  <button
                    onClick={() => handleFocusWindow(focusWindowInput)}
                    className="px-3 py-1.5 bg-cyan-600 hover:bg-cyan-500 text-white rounded-lg text-xs font-bold transition"
                  >
                    Focus
                  </button>
                </div>
              </div>

              {/* Tool 3: get_installed_app_name & open_app */}
              <div className="p-3.5 bg-gray-900/40 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-gray-300 flex items-center gap-2">
                  <Search size={14} className="text-cyan-400" />
                  get_installed_app_name & open_app
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={searchAppName}
                    onChange={(e) => setSearchAppName(e.target.value)}
                    placeholder="Search installed app name (e.g. chrome, terminal, calc)..."
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-cyan-500"
                  />
                  <button
                    onClick={handleSearchApps}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-white rounded-lg text-xs font-bold transition"
                  >
                    Search
                  </button>
                </div>

                {installedApps.length > 0 && (
                  <div className="max-h-40 overflow-y-auto space-y-1 pr-1 bg-black/20 p-2 rounded-lg border border-gray-800/80">
                    {installedApps.map((app, idx) => (
                      <div key={idx} className="flex items-center justify-between text-xs py-1 px-2 hover:bg-gray-800/40 rounded">
                        <span className="text-gray-300 truncate">{app}</span>
                        <button
                          onClick={() => handleOpenApp(app)}
                          className="px-2 py-0.5 bg-cyan-950 hover:bg-cyan-900 border border-cyan-800/50 text-cyan-300 rounded text-[10px] font-semibold transition"
                        >
                          Launch
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div className="pt-2 flex gap-2">
                  <input
                    type="text"
                    value={launchAppInput}
                    onChange={(e) => setLaunchAppInput(e.target.value)}
                    placeholder="Direct app launch name (e.g. google-chrome)..."
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-cyan-500 font-mono"
                  />
                  <button
                    onClick={() => handleOpenApp(launchAppInput)}
                    className="px-3 py-1.5 bg-cyan-600 hover:bg-cyan-500 text-white rounded-lg text-xs font-bold transition"
                  >
                    open_app
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* =========================================================================
              SECTION 3: UNIVERSAL AGENT TOOLS
             ========================================================================= */}
          {activeSection === 'universal' && (
            <div className="space-y-4">
              {/* Tool 1: research [query] */}
              <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-purple-400 flex items-center gap-2">
                  <Search size={14} /> 1. research [query]
                </label>
                <p className="text-[11px] text-gray-400">
                  Live web research through Google Gemini search grounding with real-time documentation retrieval.
                </p>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={researchQuery}
                    onChange={(e) => setResearchQuery(e.target.value)}
                    placeholder="Enter research topic or technical query..."
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-purple-500"
                  />
                  <button
                    onClick={handleRunResearch}
                    className="px-3 py-1.5 bg-purple-600 hover:bg-purple-500 text-white rounded-lg text-xs font-bold transition flex items-center gap-1"
                  >
                    <Play size={12} /> Research
                  </button>
                </div>
              </div>

              {/* Tool 2: ask_user [question, options] */}
              <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-purple-400 flex items-center gap-2">
                  <MessageSquare size={14} /> 2. ask_user [question, options]
                </label>
                <p className="text-[11px] text-gray-400">
                  Launches a native desktop pop-up dialog window to prompt the user for confirmation or multiple choices.
                </p>
                <input
                  type="text"
                  value={askQuestion}
                  onChange={(e) => setAskQuestion(e.target.value)}
                  placeholder="Question to ask user..."
                  className="w-full bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-purple-500"
                />
                <input
                  type="text"
                  value={askOptions}
                  onChange={(e) => setAskOptions(e.target.value)}
                  placeholder="Comma-separated options (e.g. Approve, Reject, Ask Later)"
                  className="w-full bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-purple-500 font-mono"
                />
                <button
                  onClick={handleRunAskUser}
                  className="w-full py-1.5 bg-purple-600 hover:bg-purple-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                >
                  <MessageSquare size={12} /> Open Dialog Window
                </button>
              </div>

              {/* Tool 3: save_memory [text] */}
              <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-purple-400 flex items-center gap-2">
                  <Brain size={14} /> 3. save_memory [text]
                </label>
                <p className="text-[11px] text-gray-400">
                  Permanently saves durable facts, user preferences, or project workflows directly into HippoGraph episodic memory.
                </p>
                <textarea
                  rows={3}
                  value={memoryText}
                  onChange={(e) => setMemoryText(e.target.value)}
                  placeholder="Fact or preference to remember permanently..."
                  className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 focus:outline-none focus:border-purple-500"
                />
                <button
                  onClick={handleSaveMemory}
                  className="w-full py-1.5 bg-purple-600 hover:bg-purple-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                >
                  <Brain size={12} /> Save to HippoGraph
                </button>
              </div>

              {/* Tool 4: compact_context [preserve_steps] */}
              <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-purple-400 flex items-center gap-2">
                  <Sparkles size={14} /> 4. compact_context [preserve_steps]
                </label>
                <p className="text-[11px] text-gray-400">
                  Condenses active multi-turn context steps into a detailed chronological summary using Gemini, preserving only the most recent N steps.
                </p>
                <div>
                  <label className="text-[10px] text-gray-400 block mb-1">Preserve Recent Steps Count (Default: 4):</label>
                  <input
                    type="number"
                    min="1"
                    max="10"
                    value={preserveSteps}
                    onChange={(e) => setPreserveSteps(e.target.value)}
                    placeholder="4"
                    className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 focus:outline-none focus:border-purple-500"
                  />
                </div>
                <button
                  onClick={handleCompactContext}
                  className="w-full py-1.5 bg-purple-600 hover:bg-purple-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                >
                  <Sparkles size={12} /> Trigger AI Context Compaction
                </button>
              </div>
            </div>
          )}

          {/* =========================================================================
              SECTION 4: SCRIPT TERMINAL & BATCH AUTOMATION (20 TOOLS)
             ========================================================================= */}
          {activeSection === 'script_batch' && (
            <div className="space-y-4">
              {/* Sub-Category Switcher */}
              <div className="flex items-center gap-1.5 bg-gray-900/80 p-1.5 rounded-xl border border-gray-800 overflow-x-auto text-[11px]">
                <button
                  onClick={() => setScriptSubCat('script_engine')}
                  className={`px-3 py-1 rounded-lg font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                    scriptSubCat === 'script_engine'
                      ? 'bg-amber-600 text-white shadow-sm'
                      : 'text-gray-400 hover:text-white'
                  }`}
                >
                  <Terminal size={12} /> Script & Batch (4)
                </button>
                <button
                  onClick={() => setScriptSubCat('filesystem')}
                  className={`px-3 py-1 rounded-lg font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                    scriptSubCat === 'filesystem'
                      ? 'bg-amber-600 text-white shadow-sm'
                      : 'text-gray-400 hover:text-white'
                  }`}
                >
                  <FolderSearch size={12} /> File System & Search (4)
                </button>
                <button
                  onClick={() => setScriptSubCat('office')}
                  className={`px-3 py-1 rounded-lg font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                    scriptSubCat === 'office'
                      ? 'bg-amber-600 text-white shadow-sm'
                      : 'text-gray-400 hover:text-white'
                  }`}
                >
                  <FileSpreadsheet size={12} /> Office & PDF (6)
                </button>
                <button
                  onClick={() => setScriptSubCat('media_code')}
                  className={`px-3 py-1 rounded-lg font-bold transition flex items-center gap-1.5 whitespace-nowrap ${
                    scriptSubCat === 'media_code'
                      ? 'bg-amber-600 text-white shadow-sm'
                      : 'text-gray-400 hover:text-white'
                  }`}
                >
                  <Video size={12} /> Media & Code (6)
                </button>
              </div>

              {/* Sub-Category 1: Script Engine & Batch Automation (4 Tools) */}
              {scriptSubCat === 'script_engine' && (
                <div className="space-y-4">
                  {/* Tool 1: run_script [script] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Terminal size={14} /> 1. run_script [script]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Executes Python code in an isolated subprocess with stdout/stderr capture and 60s timeout.
                    </p>
                    <textarea
                      rows={4}
                      value={pyScriptCode}
                      onChange={(e) => setPyScriptCode(e.target.value)}
                      placeholder="Enter Python code..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleRunPythonScript}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                    >
                      <Play size={12} /> Run Python Script
                    </button>
                  </div>

                  {/* Tool 2: toolscript_run [script, start_step] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                        <Layers size={14} /> 2. toolscript_run [script, start_step]
                      </label>
                      <div className="flex items-center gap-1.5 text-xs">
                        <span className="text-gray-400 text-[11px]">Start Step:</span>
                        <input
                          type="number"
                          min={1}
                          value={toolScriptStartStep}
                          onChange={(e) => setToolScriptStartStep(parseInt(e.target.value) || 1)}
                          className="w-12 bg-gray-950 border border-gray-800 rounded px-1.5 py-0.5 text-xs text-gray-200 font-mono text-center"
                        />
                      </div>
                    </div>
                    <p className="text-[11px] text-gray-400">
                      Executes multi-step chained tools sequentially with output feedback and resumption support.
                    </p>
                    <textarea
                      rows={3}
                      value={toolScriptBody}
                      onChange={(e) => setToolScriptBody(e.target.value)}
                      placeholder="get_open_windows []&#10;browser_openurl [&quot;https://google.com&quot;]"
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleRunToolScript}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                    >
                      <Play size={12} /> Execute ToolScript
                    </button>
                  </div>

                  {/* Tool 3: batch_run_excel [excel_path, mode, config_json] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileSpreadsheet size={14} /> 3. batch_run_excel [excel_path, mode, config_json]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      High-throughput spreadsheet batch processor for thousands of rows (API replay or DOM macro).
                    </p>
                    <div className="grid grid-cols-3 gap-2">
                      <input
                        type="text"
                        value={excelBatchPath}
                        onChange={(e) => setExcelBatchPath(e.target.value)}
                        placeholder="Path to Excel/CSV file..."
                        className="col-span-2 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <select
                        value={excelBatchMode}
                        onChange={(e: any) => setExcelBatchMode(e.target.value)}
                        className="bg-gray-950 border border-gray-800 rounded-lg px-2 py-1.5 text-xs text-gray-200 font-mono focus:outline-none"
                      >
                        <option value="api_replay">api_replay</option>
                        <option value="dom_macro">dom_macro</option>
                      </select>
                    </div>
                    <textarea
                      rows={2}
                      value={excelBatchConfig}
                      onChange={(e) => setExcelBatchConfig(e.target.value)}
                      placeholder="Config JSON..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleRunBatchExcel}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                    >
                      <Play size={12} /> Run Batch Excel Engine
                    </button>
                  </div>

                  {/* Tool 4: save_script [name, script, parameters] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Code2 size={14} /> 4. save_script [name, script, parameters]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Saves an automation script as a permanent, reusable tool callable by name in SAM.
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={saveScriptName}
                        onChange={(e) => setSaveScriptName(e.target.value)}
                        placeholder="Tool Name (e.g. daily_audit)..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={saveScriptParams}
                        onChange={(e) => setSaveScriptParams(e.target.value)}
                        placeholder="Parameters (optional, e.g. target_url)..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <textarea
                      rows={2}
                      value={saveScriptBody}
                      onChange={(e) => setSaveScriptBody(e.target.value)}
                      placeholder="Script body..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleSaveScriptTool}
                      className="w-full py-1.5 bg-gray-800 hover:bg-gray-700 text-amber-300 border border-amber-600/40 rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                    >
                      <Check size={12} /> Save Script Tool
                    </button>
                  </div>
                </div>
              )}

              {/* Sub-Category 2: File System & Search (4 Tools) */}
              {scriptSubCat === 'filesystem' && (
                <div className="space-y-4">
                  {/* Tool 5: explore_folder [folder_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FolderSearch size={14} /> 5. explore_folder [folder_path]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Lists all directory contents, subfolders, file sizes, and modification timestamps.
                    </p>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={exploreFolderPath}
                        onChange={(e) => setExploreFolderPath(e.target.value)}
                        placeholder="Folder path..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleExploreFolder}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Explore
                      </button>
                    </div>
                  </div>

                  {/* Tool 6: find_file [file_name] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Search size={14} /> 6. find_file [file_name]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Searches disk recursively for files or folders matching name or pattern.
                    </p>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={findFileName}
                        onChange={(e) => setFindFileName(e.target.value)}
                        placeholder="Filename or pattern (e.g. package.json)..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleFindFile}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Find
                      </button>
                    </div>
                  </div>

                  {/* Tool 7: grap_text [target_path, search_query] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Search size={14} /> 7. grap_text [target_path, search_query]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Fast regex / text grep across file contents with matching line numbers.
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={grapTargetPath}
                        onChange={(e) => setGrapTargetPath(e.target.value)}
                        placeholder="File or directory path..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={grapSearchQuery}
                        onChange={(e) => setGrapSearchQuery(e.target.value)}
                        placeholder="String or regex query..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <button
                      onClick={handleGrapText}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1"
                    >
                      <Search size={12} /> Grep Text Search
                    </button>
                  </div>

                  {/* Tool 8: read_file [file_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileText size={14} /> 8. read_file [file_path]
                    </label>
                    <p className="text-[11px] text-gray-400">
                      Reads text and code files with line count, size, and syntax preservation.
                    </p>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={readFileTarget}
                        onChange={(e) => setReadFileTarget(e.target.value)}
                        placeholder="Path to file..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleReadFile}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Read File
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {/* Sub-Category 3: Office & Documents (6 Tools) */}
              {scriptSubCat === 'office' && (
                <div className="space-y-4">
                  {/* Tool 9: read_pdf [pdf_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <BookOpen size={14} /> 9. read_pdf [pdf_path]
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={readPdfPath}
                        onChange={(e) => setReadPdfPath(e.target.value)}
                        placeholder="Path to PDF..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleReadPdf}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Read PDF
                      </button>
                    </div>
                  </div>

                  {/* Tool 10: create_pdf [html_code, output_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileText size={14} /> 10. create_pdf [html_code, output_path]
                    </label>
                    <textarea
                      rows={2}
                      value={createPdfHtml}
                      onChange={(e) => setCreatePdfHtml(e.target.value)}
                      placeholder="HTML code..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={createPdfOutput}
                        onChange={(e) => setCreatePdfOutput(e.target.value)}
                        placeholder="Output path..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleCreatePdf}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Create PDF
                      </button>
                    </div>
                  </div>

                  {/* Tool 11: read_xlsx [xlsx_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileSpreadsheet size={14} /> 11. read_xlsx [xlsx_path]
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={readXlsxPath}
                        onChange={(e) => setReadXlsxPath(e.target.value)}
                        placeholder="Path to Excel/CSV..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleReadXlsx}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Read XLSX
                      </button>
                    </div>
                  </div>

                  {/* Tool 12: write_xlsx [script] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Table size={14} /> 12. write_xlsx [script]
                    </label>
                    <textarea
                      rows={2}
                      value={writeXlsxScript}
                      onChange={(e) => setWriteXlsxScript(e.target.value)}
                      placeholder="Python script with pandas..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleWriteXlsx}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Execute Write XLSX
                    </button>
                  </div>

                  {/* Tool 13: read_pptx [pptx_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <BookOpen size={14} /> 13. read_pptx [pptx_path]
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={readPptxPath}
                        onChange={(e) => setReadPptxPath(e.target.value)}
                        placeholder="Path to PPTX presentation..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleReadPptx}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Read PPTX
                      </button>
                    </div>
                  </div>

                  {/* Tool 14: write_pptx [script] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <BookOpen size={14} /> 14. write_pptx [script]
                    </label>
                    <textarea
                      rows={2}
                      value={writePptxScript}
                      onChange={(e) => setWritePptxScript(e.target.value)}
                      placeholder="Python script with python-pptx..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg p-2 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      onClick={handleWritePptx}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Execute Write PPTX
                    </button>
                  </div>
                </div>
              )}

              {/* Sub-Category 4: Media, Code & Web (6 Tools) */}
              {scriptSubCat === 'media_code' && (
                <div className="space-y-4">
                  {/* Tool 15: view_image [file_path, prompt] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Image size={14} /> 15. view_image [file_path, prompt]
                    </label>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={viewImagePath}
                        onChange={(e) => setViewImagePath(e.target.value)}
                        placeholder="Image path..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={viewImagePrompt}
                        onChange={(e) => setViewImagePrompt(e.target.value)}
                        placeholder="Prompt question..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <button
                      onClick={handleViewImage}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Analyze Image with Multimodal AI
                    </button>
                  </div>

                  {/* Tool 16: view_video [file_path, prompt] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Video size={14} /> 16. view_video [file_path, prompt]
                    </label>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={viewVideoPath}
                        onChange={(e) => setViewVideoPath(e.target.value)}
                        placeholder="Video path..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={viewVideoPrompt}
                        onChange={(e) => setViewVideoPrompt(e.target.value)}
                        placeholder="Prompt query..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <button
                      onClick={handleViewVideo}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Analyze Video Timeline
                    </button>
                  </div>

                  {/* Tool 17: edit_video [file_path, script] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Video size={14} /> 17. edit_video [file_path, script]
                    </label>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={editVideoPath}
                        onChange={(e) => setEditVideoPath(e.target.value)}
                        placeholder="Input video path..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={editVideoScript}
                        onChange={(e) => setEditVideoScript(e.target.value)}
                        placeholder="ffmpeg args (e.g. -ss 00:00:00 -t 5 out.mp4)..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <button
                      onClick={handleEditVideo}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Run Video Edit Script
                    </button>
                  </div>

                  {/* Tool 18: listen_file [file_path] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileAudio size={14} /> 18. listen_file [file_path]
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={listenFilePath}
                        onChange={(e) => setListenFilePath(e.target.value)}
                        placeholder="Audio file path (mp3, wav)..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleListenFile}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Inspect Audio
                      </button>
                    </div>
                  </div>

                  {/* Tool 19: write_code [file_path, old_text, new_text] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <FileCode size={14} /> 19. write_code [file_path, old_text, new_text]
                    </label>
                    <input
                      type="text"
                      value={writeCodeFile}
                      onChange={(e) => setWriteCodeFile(e.target.value)}
                      placeholder="File path to edit..."
                      className="w-full bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                    />
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={writeCodeOld}
                        onChange={(e) => setWriteCodeOld(e.target.value)}
                        placeholder="Old text to replace..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                      <input
                        type="text"
                        value={writeCodeNew}
                        onChange={(e) => setWriteCodeNew(e.target.value)}
                        placeholder="New replacement text..."
                        className="bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-amber-500"
                      />
                    </div>
                    <button
                      onClick={handleWriteCode}
                      className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                    >
                      Surgical Replace in File
                    </button>
                  </div>

                  {/* Tool 20: web_research [query] */}
                  <div className="p-3.5 bg-gray-900/50 rounded-xl border border-gray-800 space-y-2">
                    <label className="text-xs font-bold text-amber-400 flex items-center gap-2">
                      <Globe size={14} /> 20. web_research [query]
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={webResearchQuery}
                        onChange={(e) => setWebResearchQuery(e.target.value)}
                        placeholder="Web search query..."
                        className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500"
                      />
                      <button
                        onClick={handleWebResearch}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-bold transition"
                      >
                        Web Search
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* =========================================================================
              SECTION 5: RAW TOOL COMMAND CONSOLE
             ========================================================================= */}
          {activeSection === 'raw_runner' && (
            <div className="space-y-4">
              <div className="p-3.5 bg-gray-900/60 rounded-xl border border-gray-800 space-y-2">
                <label className="text-xs font-bold text-emerald-400 flex items-center gap-2">
                  <Terminal size={14} /> Raw Tool Command Runner
                </label>
                <p className="text-[11px] text-gray-400">
                  Dispatches any valid text command syntax directly through SAM&apos;s command executor:
                </p>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={rawCommand}
                    onChange={(e) => setRawCommand(e.target.value)}
                    placeholder="Tool_Name [arg1, arg2, ...]"
                    className="flex-1 bg-gray-950 border border-gray-800 rounded-lg px-3 py-2 text-xs text-gray-100 font-mono focus:outline-none focus:border-emerald-500"
                  />
                  <button
                    onClick={handleExecuteRawCommand}
                    className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-bold transition flex items-center gap-1.5"
                  >
                    <Play size={13} /> Run
                  </button>
                </div>
              </div>

              {/* Preset quick buttons */}
              <div className="p-3 bg-gray-900/30 rounded-xl border border-gray-800/80 space-y-2">
                <div className="text-[11px] font-bold text-gray-400 uppercase tracking-wider">
                  Preset Command Templates
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    'get_open_windows []',
                    'get_installed_app_name ["chrome"]',
                    'focus_window ["Google Chrome"]',
                    'open_app ["google-chrome"]',
                    'research ["FastAPI WebSocket tutorial"]',
                    'save_memory ["Testing HippoGraph save"]',
                    'run_script ["print(21 * 2)"]',
                    'explore_folder ["~/sam_workspace"]',
                    'find_file ["package.json"]',
                    'read_file ["~/sam_workspace/package.json"]',
                    'browser_openurl ["https://example.com"]',
                    'get_page_context []',
                    'scan_dom_elements ["button"]',
                    'scan_page_text []',
                    'get_api_requests [20]',
                    'get_console_logs [30]',
                    'capture_browser_screenshot []'
                  ].map((preset, idx) => (
                    <button
                      key={idx}
                      onClick={() => setRawCommand(preset)}
                      className="px-2.5 py-1 bg-gray-800/80 hover:bg-gray-700/80 border border-gray-700/60 rounded text-[11px] font-mono text-gray-300 transition"
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Right Output & Result Inspector */}
        <div className="w-1/2 flex flex-col h-full bg-[#080C14] overflow-hidden">
          {/* Header */}
          <div className="px-4 py-2.5 bg-[#0D1322] border-b border-gray-800 flex items-center justify-between flex-shrink-0">
            <div className="flex items-center gap-2">
              <Code2 size={14} className="text-indigo-400" />
              <span className="text-xs font-bold text-white tracking-wide">Live Execution Inspector</span>
              {output?.status && (
                <span
                  className={`text-[10px] font-mono px-2 py-0.5 rounded-full uppercase font-bold ${
                    output.status === 'success' || output.status === 'SUCCESS' || output.status === 'ok'
                      ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-500/40'
                      : 'bg-rose-950/80 text-rose-400 border border-rose-500/40'
                  }`}
                >
                  {output.status}
                </span>
              )}
              {output?.duration_sec !== undefined && (
                <span className="text-[10px] font-mono text-gray-400">({output.duration_sec}s)</span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={copyOutput}
                disabled={!output}
                className="px-2.5 py-1 text-[11px] bg-gray-800 hover:bg-gray-700 text-gray-300 rounded border border-gray-700 transition flex items-center gap-1 disabled:opacity-40"
              >
                {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
                {copied ? 'Copied' : 'Copy'}
              </button>
              <button
                onClick={() => setOutput(null)}
                disabled={!output}
                className="px-2 py-1 text-[11px] text-gray-400 hover:text-white bg-gray-800/60 rounded border border-gray-700/60 transition disabled:opacity-40"
              >
                Clear
              </button>
            </div>
          </div>

          {/* Remarks Banner if available */}
          {output?.remarks && (
            <div className="px-4 py-2 bg-indigo-950/40 border-b border-indigo-900/40 text-xs text-indigo-200 flex items-start gap-2 flex-shrink-0">
              <CornerDownRight size={14} className="text-indigo-400 mt-0.5 flex-shrink-0" />
              <div className="font-mono text-[11px] leading-relaxed break-words">{output.remarks}</div>
            </div>
          )}

          {/* Error Banner */}
          {error && (
            <div className="px-4 py-2 bg-rose-950/50 border-b border-rose-900/60 text-xs text-rose-300 flex items-center gap-2 flex-shrink-0">
              <AlertTriangle size={14} className="text-rose-400 flex-shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* Body JSON View */}
          <div className="flex-1 p-4 overflow-auto font-mono text-xs leading-relaxed text-gray-300">
            {output ? (
              <pre className="whitespace-pre-wrap break-words">{JSON.stringify(output, null, 2)}</pre>
            ) : (
              <div className="h-full flex flex-col items-center justify-center text-gray-500 space-y-2">
                <Code2 size={32} className="text-gray-700" />
                <p className="text-xs">Select any tool action on the left to execute and view results.</p>
                <p className="text-[11px] text-gray-600">
                  Real-time status, execution duration, and JSON structures will appear here.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
