import { app, BrowserWindow, Menu, screen, session, desktopCapturer, nativeImage, nativeTheme } from 'electron'
import { join, dirname } from 'path'
import { homedir, tmpdir } from 'os'
import { spawn, ChildProcess, execSync } from 'child_process'
import { readFileSync, writeFileSync, existsSync, appendFileSync, mkdirSync, copyFileSync, statSync, chmodSync } from 'fs'
import { registerIpcHandlers, readConfig } from './ipc'
import {
  getCurrentAccessState,
  getSidecarGateSecret,
  isAccessUnlocked,
  startAccessVerificationLoop,
  stopAccessVerificationLoop,
  syncBackendAccessGate,
  verifyCurrentAccess,
} from './accessLock'

// Ensure consistent application name and Linux desktop entry association
app.setName('SAM OS')
if (process.platform === 'linux' && typeof (app as any).setDesktopName === 'function') {
  try {
    ;(app as any).setDesktopName('sam-os-desktop.desktop')
  } catch {}
}

function resolveAppIconPath(): string | undefined {
  const candidates = [
    app.isPackaged ? join(process.resourcesPath, process.platform === 'win32' ? 'icon.ico' : 'icon.png') : '',
    app.isPackaged ? join(process.resourcesPath, 'icon.png') : '',
    join(__dirname, '../../resources', process.platform === 'win32' ? 'icon.ico' : 'icon.png'),
    join(__dirname, '../../resources/icon.png'),
    join(app.getAppPath(), 'resources/icon.png'),
    join(app.getAppPath(), 'src/renderer/src/assets/sam-logo.png'),
  ].filter(Boolean)
  return candidates.find((p) => existsSync(p))
}

function getAppIcon(): Electron.NativeImage | undefined {
  const iconPath = resolveAppIconPath()
  if (!iconPath) return undefined
  try {
    const img = nativeImage.createFromPath(iconPath)
    return img.isEmpty() ? undefined : img
  } catch {
    return undefined
  }
}

function ensureLinuxDesktopIntegration(): void {
  if (app.isPackaged || process.platform !== 'linux') return
  const iconPath = resolveAppIconPath()
  if (!iconPath) return
  try {
    const repoRoot = join(__dirname, '../../..')
    const iconDir = join(homedir(), '.local', 'share', 'icons', 'hicolor', '256x256', 'apps')
    mkdirSync(iconDir, { recursive: true })
    copyFileSync(iconPath, join(iconDir, 'sam-os-desktop.png'))

    const appsDir = join(homedir(), '.local', 'share', 'applications')
    mkdirSync(appsDir, { recursive: true })
    const desktopFile = join(appsDir, 'sam-os-desktop.desktop')
    const execLine = existsSync(join(repoRoot, 'package.json'))
      ? `Exec=pnpm --dir ${repoRoot} run sam-os`
      : `Exec=${process.execPath}`
    const content = [
      '[Desktop Entry]',
      'Version=1.0',
      'Type=Application',
      'Name=SAM OS',
      'Comment=SAM 9.1 Autonomous OS & Browser Agent',
      execLine,
      `Icon=${iconPath}`,
      'Terminal=false',
      'Categories=Utility;Development;',
      'StartupWMClass=sam-os-desktop',
      'StartupNotify=true',
      '',
    ].join('\n')
    writeFileSync(desktopFile, content, 'utf-8')
  } catch {}
}

// Disable hardware acceleration on Linux where headless/VM/X11 GPU drivers can crash Chromium
if (process.platform === 'linux') {
  app.disableHardwareAcceleration()
  if (app?.commandLine) {
    app.commandLine.appendSwitch('no-sandbox')
    app.commandLine.appendSwitch('disable-dev-shm-usage')
    app.commandLine.appendSwitch('disable-gpu')
  }
}

let mainWindow: BrowserWindow | null = null
let labWindow: BrowserWindow | null = null
let automationsWindow: BrowserWindow | null = null
let notepadWindow: BrowserWindow | null = null
let overlayWindow: BrowserWindow | null = null
let pythonProcess: ChildProcess | null = null
const ELECTRON_LOG_FILE = join(tmpdir(), 'sam-electron.log')
let isAppQuitting = false
let sidecarRespawnCount = 0
let isOverlayVisible = false

function findListeningPids(port: number): string[] {
  try {
    if (process.platform === 'win32') {
      const out = execSync('netstat -ano -p tcp', {
        encoding: 'utf-8',
        stdio: ['ignore', 'pipe', 'ignore'],
      })
      const pids = new Set<string>()
      for (const line of out.split(/\r?\n/)) {
        const trimmed = line.trim()
        if (!trimmed.includes(`:${port} `) || !trimmed.toUpperCase().includes('LISTENING')) continue
        const parts = trimmed.split(/\s+/)
        const pid = parts[parts.length - 1]
        if (pid && /^\d+$/.test(pid) && pid !== '0') pids.add(pid)
      }
      return Array.from(pids)
    }
    const out = execSync(
      `fuser ${port}/tcp 2>/dev/null || lsof -ti tcp:${port} 2>/dev/null || true`,
      { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'ignore'] }
    ).trim()
    return out ? out.split(/\s+/).filter((p) => /^\d+$/.test(p)) : []
  } catch {
    return []
  }
}

function killPort(port: number): void {
  try {
    if (process.platform === 'win32') {
      for (const pid of findListeningPids(port)) {
        try {
          execSync(`taskkill /F /PID ${pid}`, { stdio: 'ignore' })
        } catch {}
      }
      return
    }
    execSync(
      `fuser -k ${port}/tcp 2>/dev/null || (lsof -ti tcp:${port} 2>/dev/null | xargs -r kill -9 2>/dev/null) || true`,
      { stdio: 'ignore' }
    )
  } catch {}
}

function getDefaultWindowSize(): { width: number; height: number } {
  try {
    const workArea = screen.getPrimaryDisplay().workAreaSize
    return {
      width: Math.min(1080, Math.max(760, workArea.width - 80)),
      height: Math.min(880, Math.max(620, workArea.height - 60)),
    }
  } catch {
    return { width: 1080, height: 860 }
  }
}

export function setOverlayActive(_active: boolean): void {
  // Disabled: Fullscreen overlay window causes solid opaque white screen bug on Linux desktops
  isOverlayVisible = false
}

function killPythonSidecar(): void {
  isAppQuitting = true
  if (pythonProcess && !pythonProcess.killed) {
    try {
      pythonProcess.kill('SIGTERM')
    } catch {}
    setTimeout(() => {
      try {
        if (pythonProcess && !pythonProcess.killed) {
          pythonProcess.kill('SIGKILL')
        }
      } catch {}
    }, 1500)
  }
  killPort(8765)
}

export function openLabWindow(tab?: string): void {
  if (!isAccessUnlocked()) return
  const hash = tab ? `#/lab?tab=${tab}` : `#/lab`
  if (labWindow && !labWindow.isDestroyed()) {
    labWindow.show()
    labWindow.focus()
    if (tab) {
      labWindow.webContents.send('sam:switch-lab-tab', tab)
    }
    return
  }

  const appIcon = getAppIcon()
  labWindow = new BrowserWindow({
    width: 1040,
    height: 840,
    minWidth: 720,
    minHeight: 650,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0F172A' : '#f8fafc',
    autoHideMenuBar: true,
    icon: appIcon,
    title: 'SAM Developer Laboratory & Configuration',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      backgroundThrottling: false,
      webSecurity: false
    },
    titleBarStyle: 'default',
    resizable: true
  })

  labWindow.setMenu(null)

  if (process.env['ELECTRON_RENDERER_URL']) {
    labWindow.loadURL(`${process.env['ELECTRON_RENDERER_URL']}${hash}`)
  } else {
    labWindow.loadFile(join(__dirname, '../renderer/index.html'), { hash: tab ? `/lab?tab=${tab}` : `/lab` })
  }

  labWindow.on('closed', () => {
    labWindow = null
  })
}

export function openAutomationsWindow(): void {
  if (!isAccessUnlocked()) return
  const hash = '#/automations'
  if (automationsWindow && !automationsWindow.isDestroyed()) {
    automationsWindow.show()
    automationsWindow.focus()
    return
  }

  const appIcon = getAppIcon()
  automationsWindow = new BrowserWindow({
    width: 1420,
    height: 900,
    minWidth: 960,
    minHeight: 700,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0B0F19' : '#f1f5f9',
    autoHideMenuBar: true,
    icon: appIcon,
    title: 'SAM OS — Node & Subagent Automations',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      backgroundThrottling: false,
      webSecurity: false
    },
    titleBarStyle: 'default',
    resizable: true
  })

  automationsWindow.setMenu(null)

  if (process.env['ELECTRON_RENDERER_URL']) {
    automationsWindow.loadURL(`${process.env['ELECTRON_RENDERER_URL']}${hash}`)
  } else {
    automationsWindow.loadFile(join(__dirname, '../renderer/index.html'), { hash: '/automations' })
  }

  automationsWindow.on('closed', () => {
    automationsWindow = null
  })
}

export function openNotepadWindow(): void {
  if (!isAccessUnlocked()) return
  const hash = '#/notepad'
  if (notepadWindow && !notepadWindow.isDestroyed()) {
    if (notepadWindow.isMinimized()) notepadWindow.restore()
    notepadWindow.show()
    notepadWindow.focus()
    return
  }

  const appIcon = getAppIcon()
  const workArea = screen.getPrimaryDisplay().workArea
  const winWidth = Math.min(760, Math.floor(workArea.width * 0.5))
  const winHeight = Math.min(820, workArea.height - 60)
  const posX = workArea.x + Math.max(20, workArea.width - winWidth - 24)
  const posY = workArea.y + 30

  notepadWindow = new BrowserWindow({
    width: winWidth,
    height: winHeight,
    x: posX,
    y: posY,
    minWidth: 460,
    minHeight: 420,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0B1120' : '#f8fafc',
    autoHideMenuBar: true,
    icon: appIcon,
    title: 'SAM Live Notepad (Auto-Saved)',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      backgroundThrottling: false,
      webSecurity: false
    },
    titleBarStyle: 'default',
    resizable: true
  })

  notepadWindow.setMenu(null)

  if (process.env['ELECTRON_RENDERER_URL']) {
    notepadWindow.loadURL(`${process.env['ELECTRON_RENDERER_URL']}${hash}`)
  } else {
    notepadWindow.loadFile(join(__dirname, '../renderer/index.html'), { hash: '/notepad' })
  }

  notepadWindow.on('closed', () => {
    notepadWindow = null
  })
}

export function setNotepadAlwaysOnTop(alwaysOnTop: boolean): boolean {
  if (notepadWindow && !notepadWindow.isDestroyed()) {
    notepadWindow.setAlwaysOnTop(Boolean(alwaysOnTop))
    return Boolean(alwaysOnTop)
  }
  return false
}

function createOverlayWindow(): void {
  // Disabled: Fullscreen overlay causes opaque white screen covering the entire desktop on Linux
  overlayWindow = null
}

function isRegularFile(p: string): boolean {
  try {
    return existsSync(p) && statSync(p).isFile()
  } catch {
    return false
  }
}

function getBackendDir(): string {
  const frozenExeName = process.platform === 'win32' ? 'sam-server.exe' : 'sam-server'
  const candidates = [
    app.isPackaged ? join(process.resourcesPath, 'backend') : '',
    join(app.getAppPath(), 'backend'),
    join(__dirname, '../../backend'),
    join(process.cwd(), 'backend'),
    join(process.cwd(), 'sam-os', 'backend'),
  ].filter(Boolean)

  for (const dir of candidates) {
    if (
      isRegularFile(join(dir, 'sam-server', frozenExeName)) ||
      isRegularFile(join(dir, frozenExeName)) ||
      isRegularFile(join(dir, 'server.py'))
    ) {
      return dir
    }
  }
  return join(__dirname, '../../backend')
}

function resolveSidecarCommand(backendPath: string): { cmd: string; args: string[]; cwd: string } {
  const frozenExeName = process.platform === 'win32' ? 'sam-server.exe' : 'sam-server'
  const frozenCandidates = [
    join(backendPath, 'sam-server', frozenExeName),
    join(backendPath, frozenExeName),
  ]
  const serverScript = join(backendPath, 'server.py')

  // Packaged app always runs the frozen binary when bundled; dev runs live venv Python on server.py
  if (app.isPackaged || !isRegularFile(serverScript)) {
    for (const exe of frozenCandidates) {
      if (isRegularFile(exe)) {
        if (process.platform !== 'win32') {
          try {
            chmodSync(exe, 0o755)
          } catch {}
        }
        return { cmd: exe, args: [], cwd: dirname(exe) }
      }
    }
  }

  const venvPython =
    process.platform === 'win32'
      ? join(backendPath, 'venv', 'Scripts', 'python.exe')
      : join(backendPath, 'venv', 'bin', 'python3')
  const fallbackPython = process.platform === 'win32' ? 'python' : 'python3'
  const pythonCmd = isRegularFile(venvPython) ? venvPython : fallbackPython
  return { cmd: pythonCmd, args: [serverScript], cwd: backendPath }
}

function resolveWaBridgeDir(backendPath: string): string | undefined {
  const candidates = [
    join(backendPath, 'channels', 'wa_bridge'),
    app.isPackaged ? join(process.resourcesPath, 'backend', 'channels', 'wa_bridge') : '',
    join(__dirname, '../../backend/channels/wa_bridge'),
  ].filter(Boolean)
  return candidates.find((p) => existsSync(join(p, 'bridge.mjs')))
}

function resolveExtensionDir(backendPath: string): string | undefined {
  const candidates = [
    app.isPackaged ? join(process.resourcesPath, 'samtools-extension') : '',
    join(backendPath, '../resources/samtools-extension'),
    join(__dirname, '../../resources/samtools-extension'),
    join(app.getAppPath(), 'resources/samtools-extension'),
  ].filter(Boolean)
  return candidates.find((p) => existsSync(join(p, 'manifest.json')))
}

function spawnPythonSidecar(): void {
  if (isAppQuitting) return

  // Ensure port 8765 is completely free before spawning
  killPort(8765)

  const backendPath = getBackendDir()
  const { cmd, args, cwd } = resolveSidecarCommand(backendPath)
  const waBridgeDir = resolveWaBridgeDir(backendPath)
  const extensionDir = resolveExtensionDir(backendPath)

  const sidecarEnv: NodeJS.ProcessEnv = {
    ...process.env,
    PYTHONUNBUFFERED: '1',
    PYTHONPATH: backendPath,
    SAM_NODE_BIN: process.execPath,
    SAM_NODE_RUN_AS_NODE: '1',
    SAM_ACCESS_LOCK_ENABLED: '1',
    SAM_ACCESS_TOKEN: getSidecarGateSecret(),
  }
  if (waBridgeDir) sidecarEnv.SAM_WA_BRIDGE_DIR = waBridgeDir
  if (extensionDir) sidecarEnv.SAM_EXTENSION_DIR = extensionDir

  pythonProcess = spawn(cmd, args, {
    cwd,
    env: sidecarEnv,
    stdio: ['pipe', 'pipe', 'pipe'],
    windowsHide: true,
  })

  pythonProcess.stdout?.on('data', (data: Buffer) => {
    const line = data.toString().trim()
    console.log(`[Python] ${line}`)
    if (line.includes('Core backend initialized') || line.includes('Uvicorn running')) {
      void syncBackendAccessGate(6)
    }
  })

  pythonProcess.stderr?.on('data', (data: Buffer) => {
    console.error(`[Python ERR] ${data.toString().trim()}`)
  })

  pythonProcess.on('error', (err: Error) => {
    console.error(`[Python SPAWN ERROR] ${err.message}`)
  })

  // Reset respawn count if sidecar runs stably for 10 seconds
  const stableTimer = setTimeout(() => {
    sidecarRespawnCount = 0
  }, 10000)

  pythonProcess.on('exit', (code: number | null) => {
    clearTimeout(stableTimer)
    console.log(`[Python] exited with code ${code}`)
    pythonProcess = null
    if (!isAppQuitting && sidecarRespawnCount < 10) {
      sidecarRespawnCount++
      console.log(`[Python] Restarting sidecar (attempt ${sidecarRespawnCount}/10 in 1s)...`)
      setTimeout(() => spawnPythonSidecar(), 1000)
    }
  })
}

function createWindow(): void {
  // Remove default application menu
  Menu.setApplicationMenu(null)
  const appIcon = getAppIcon()
  const defaultSize = getDefaultWindowSize()

  mainWindow = new BrowserWindow({
    width: defaultSize.width,
    height: defaultSize.height,
    minWidth: 480,
    minHeight: 600,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0B0F19' : '#F8F9FB',
    icon: appIcon,
    title: 'SAM 9.1 Desktop',
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      backgroundThrottling: false,
      webSecurity: false
    },
    titleBarStyle: 'default',
    resizable: true
  })

  if (appIcon) {
    try {
      mainWindow.setIcon(appIcon)
    } catch {}
  }

  mainWindow.setMenu(null)
  mainWindow.center()

  mainWindow.webContents.on('console-message', (_event, level, message, line, sourceId) => {
    try {
      appendFileSync(ELECTRON_LOG_FILE, `[Renderer L${level}] ${message} (${sourceId}:${line})\n`)
    } catch {}
  })

  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
    try {
      appendFileSync(ELECTRON_LOG_FILE, `[Renderer FAIL] ${errorCode}: ${errorDescription} on ${validatedURL}\n`)
    } catch {}
  })

  // Register IPC handlers
  registerIpcHandlers(mainWindow)

  mainWindow.webContents.on('did-finish-load', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('sam:access-state-changed', getCurrentAccessState())
    }
  })

  // Load renderer
  if (process.env['ELECTRON_RENDERER_URL']) {
    mainWindow.loadURL(process.env['ELECTRON_RENDERER_URL'])
  } else {
    mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

app.whenReady().then(() => {
  ensureLinuxDesktopIntegration()
  if (session?.defaultSession) {
    // Enable reliable cross-platform getDisplayMedia() screen sharing in Electron (Linux/Windows/macOS)
    try {
      session.defaultSession.setDisplayMediaRequestHandler(async (_request, callback) => {
        try {
          const sources = await desktopCapturer.getSources({
            types: ['screen', 'window'],
            thumbnailSize: { width: 320, height: 180 },
          })
          const screenSource = sources.find((s) => s.id.startsWith('screen:')) || sources[0]
          if (screenSource) {
            callback({ video: screenSource })
          } else {
            callback({})
          }
        } catch {
          callback({})
        }
      })
    } catch {}

    session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
      const responseHeaders = { ...details.responseHeaders }
      delete responseHeaders['x-frame-options']
      delete responseHeaders['X-Frame-Options']
      if (responseHeaders['content-security-policy']) {
        responseHeaders['content-security-policy'] = responseHeaders['content-security-policy'].map(csp =>
          csp.replace(/frame-ancestors\s+[^;]+/gi, 'frame-ancestors *')
        )
      }
      if (responseHeaders['Content-Security-Policy']) {
        responseHeaders['Content-Security-Policy'] = responseHeaders['Content-Security-Policy'].map(csp =>
          csp.replace(/frame-ancestors\s+[^;]+/gi, 'frame-ancestors *')
        )
      }
      if (responseHeaders['set-cookie']) {
        responseHeaders['set-cookie'] = responseHeaders['set-cookie'].map(c =>
          c.replace(/;\s*SameSite=Strict/gi, '; SameSite=None; Secure')
           .replace(/;\s*SameSite=Lax/gi, '; SameSite=None; Secure')
        )
      }
      callback({ responseHeaders })
    })
  }

  spawnPythonSidecar()
  createWindow()
  startAccessVerificationLoop()
})

app.on('browser-window-focus', () => {
  const st = getCurrentAccessState()
  if (!st.checkedAt || Date.now() - st.checkedAt > 120000) {
    void verifyCurrentAccess(false)
  }
})

app.on('window-all-closed', () => {
  stopAccessVerificationLoop()
  killPythonSidecar()
  app.quit()
})

app.on('will-quit', () => {
  stopAccessVerificationLoop()
  killPythonSidecar()
})

process.on('SIGINT', () => {
  killPythonSidecar()
  process.exit(0)
})

process.on('SIGTERM', () => {
  killPythonSidecar()
  process.exit(0)
})
