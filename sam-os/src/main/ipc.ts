import { ipcMain, BrowserWindow, shell } from 'electron'
import { readFileSync, writeFileSync, existsSync, readdirSync, statSync, mkdirSync } from 'fs'
import { join } from 'path'
import { homedir } from 'os'
import http from 'http'
import { openLabWindow, openAutomationsWindow, openNotepadWindow, setNotepadAlwaysOnTop, setOverlayActive } from './index'
import {
  getCurrentAccessState,
  isAccessUnlocked,
  openAdminPortal,
  signOutAccess,
  startGoogleSignIn,
  verifyCurrentAccess,
} from './accessLock'

export const CONFIG_PATH = join(homedir(), '.sam-config.json')
const SIDECAR_HOST = '127.0.0.1'
const SIDECAR_PORT = 8765

interface ProviderKeyProfile {
  id: string
  provider: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  label: string
  apiKey: string
  baseUrl?: string
  models: string[]
}

interface FailoverSequenceEntry {
  id: string
  keyId: string
  provider: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  model: string
  enabled?: boolean
}

interface SamConfig {
  provider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  model?: string
  apiKey?: string
  activeKeyId?: string
  keyProfiles?: ProviderKeyProfile[]
  modelFailoverSequence?: FailoverSequenceEntry[]
  geminiModel?: string
  geminiApiKey?: string
  nvidiaModel?: string
  nvidiaApiKey?: string
  nvidiaBaseUrl?: string
  openrouterModel?: string
  openrouterApiKey?: string
  openrouterBaseUrl?: string
  agentrouterModel?: string
  agentrouterApiKey?: string
  agentrouterBaseUrl?: string
  userInstructions?: string[]
  customInstructions?: string[]
  viewImageModel?: string
  viewImageProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  viewVideoModel?: string
  listenFileModel?: string
  listenFileProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  summarizerModel?: string
  summarizerProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'same_as_active'
  geminiLiveApiKey?: string
  geminiLiveModel?: string
  geminiLiveVoice?: string
  geminiLiveThinkingLevel?: string
  geminiLiveVision?: boolean
  imageGenProvider?: string
  imageGenModel?: string
  videoGenProvider?: string
  videoGenModel?: string
  musicGenProvider?: string
  musicGenModel?: string
  audioGenProvider?: string
  audioGenModel?: string
  favoriteNodesTools?: string[]
  favoriteToolGroups?: string[]
  wakeWordEnabled?: boolean
  wakeWordPhrases?: string[]
  wakeWordSensitivity?: number
  wake_word_sensitivity?: number
  contextWindowLimit?: number
  context_window_limit?: number
  permanentSkills?: string[]
  connectedSkills?: Array<{ name: string; description?: string; content: string }>
  customConnectedTools?: Array<{ name: string; description?: string; schema: string }>
  skillCreationProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  skillCreationModel?: string
  userName?: string
  userPreferences?: string
}

let activeChatReq: http.ClientRequest | null = null
const abortedChatReqs = new WeakSet<http.ClientRequest>()

export function readConfig(): SamConfig {
  if (!existsSync(CONFIG_PATH)) {
    return {}
  }
  try {
    const raw = readFileSync(CONFIG_PATH, 'utf-8')
    return JSON.parse(raw) as SamConfig
  } catch {
    return {}
  }
}

function writeConfig(config: SamConfig): void {
  const existing = readConfig()
  const merged = { ...existing, ...config }
  writeFileSync(CONFIG_PATH, JSON.stringify(merged, null, 2), 'utf-8')
}

function httpRequest(
  method: string,
  path: string,
  body?: Record<string, unknown>,
  retries: number = 30,
  delayMs: number = 500
): Promise<string> {
  const doRequest = (): Promise<string> => {
    return new Promise((resolve, reject) => {
      const postData = body ? JSON.stringify(body) : undefined
      const options: http.RequestOptions = {
        hostname: SIDECAR_HOST,
        port: SIDECAR_PORT,
        path,
        method,
        headers: {
          'Content-Type': 'application/json',
          ...(postData ? { 'Content-Length': Buffer.byteLength(postData) } : {})
        }
      }

      const req = http.request(options, (res) => {
        let data = ''
        res.on('data', (chunk: Buffer) => {
          data += chunk.toString()
        })
        res.on('end', () => {
          if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
            resolve(data)
          } else {
            reject(new Error(`HTTP ${res.statusCode}: ${data}`))
          }
        })
      })

      req.on('error', (err) => {
        reject(err)
      })

      if (postData) {
        req.write(postData)
      }
      req.end()
    })
  }

  return (async () => {
    for (let attempt = 0; attempt <= retries; attempt++) {
      try {
        return await doRequest()
      } catch (err: any) {
        if (err?.code === 'ECONNREFUSED' && attempt < retries) {
          await new Promise((resolve) => setTimeout(resolve, delayMs))
          continue
        }
        throw err
      }
    }
    throw new Error('Connection refused to Python sidecar')
  })()
}

function connectSSE(
  path: string,
  body: Record<string, unknown>,
  win: BrowserWindow,
  retries: number = 30,
  delayMs: number = 500
): Promise<string> {
  const doConnect = (): Promise<string> => {
    return new Promise((resolve, reject) => {
      const postData = JSON.stringify(body)
      const options: http.RequestOptions = {
        hostname: SIDECAR_HOST,
        port: SIDECAR_PORT,
        path,
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          'Content-Length': Buffer.byteLength(postData)
        }
      }

      const req = http.request(options, (res) => {
        if (res.statusCode && (res.statusCode < 200 || res.statusCode >= 300)) {
          let errBody = ''
          res.on('data', (c) => (errBody += c.toString()))
          res.on('end', () => {
            activeChatReq = null
            setOverlayActive(false)
            reject(new Error(`HTTP ${res.statusCode}: ${errBody}`))
          })
          return
        }

        let fullResponse = ''
        let buffer = ''

        res.on('data', (chunk: Buffer) => {
          buffer += chunk.toString()
          const lines = buffer.split('\n')
          buffer = lines.pop() || ''

          for (const line of lines) {
            const trimmed = line.trim()

            if (trimmed.startsWith('data: ')) {
              const data = trimmed.slice(6)
              if (data === '[DONE]') {
                continue
              }

              try {
                const parsed = JSON.parse(data)
                const chunkType = parsed.type
                if (chunkType === 'keepalive') {
                  continue
                }

                // Only accumulate actual assistant response chunks into fullResponse.
                // Never accumulate intermediate status, step logs, or background execution details.
                if (chunkType === 'chunk') {
                  fullResponse += (parsed.text || parsed.content || parsed.data || '')
                } else if (chunkType === 'complete' && !fullResponse) {
                  fullResponse = parsed.text || parsed.content || parsed.data || ''
                }

                // Auto-trigger overlay was disabled: fullscreen transparent windows cause opaque white overlay on Linux
                if (chunkType === 'step' || chunkType === 'status' || parsed.step) {
                  // No overlay activation
                }

                // Deactivate overlay on completion, error, or stop
                if (parsed.done === true || chunkType === 'complete' || chunkType === 'error' || chunkType === 'stopped') {
                  setOverlayActive(false)
                }

                if (!win.isDestroyed()) {
                  win.webContents.send('sam:receive-chunk', parsed)
                  if (chunkType === 'status' || chunkType === 'model_switch') {
                    win.webContents.send('sam:task-status', parsed.data || parsed.text || '')
                  }
                }
              } catch {
                fullResponse += data
                if (!win.isDestroyed()) {
                  win.webContents.send('sam:receive-chunk', { content: data, text: data, data })
                }
              }
            }
          }
        })

        res.on('end', () => {
          activeChatReq = null
          setOverlayActive(false)
          if (buffer.trim().startsWith('data: ')) {
            const data = buffer.trim().slice(6)
            if (data !== '[DONE]') {
              try {
                const parsed = JSON.parse(data)
                const chunkType = parsed.type
                if (chunkType !== 'keepalive') {
                  if (chunkType === 'chunk') {
                    fullResponse += (parsed.text || parsed.content || parsed.data || '')
                  } else if (chunkType === 'complete' && !fullResponse) {
                    fullResponse = parsed.text || parsed.content || parsed.data || ''
                  }
                  if (!win.isDestroyed()) {
                    win.webContents.send('sam:receive-chunk', parsed)
                  }
                }
              } catch {
                fullResponse += data
                if (!win.isDestroyed()) {
                  win.webContents.send('sam:receive-chunk', { content: data, text: data, data })
                }
              }
            }
          }
          resolve(fullResponse)
        })

        res.on('error', (err) => {
          if (activeChatReq === req) activeChatReq = null
          setOverlayActive(false)
          if (abortedChatReqs.has(req)) {
            resolve(fullResponse)
            return
          }
          reject(err)
        })
      })

      req.on('error', (err) => {
        if (activeChatReq === req) activeChatReq = null
        setOverlayActive(false)
        if (abortedChatReqs.has(req)) {
          resolve('')
          return
        }
        reject(err)
      })

      activeChatReq = req
      req.write(postData)
      req.end()
    })
  }

  return (async () => {
    for (let attempt = 0; attempt <= retries; attempt++) {
      try {
        return await doConnect()
      } catch (err: any) {
        if (err?.code === 'ECONNREFUSED' && attempt < retries) {
          if (!win.isDestroyed()) {
            win.webContents.send(
              'sam:task-status',
              `Connecting to SAM AI Engine (attempt ${attempt + 1}/${retries})...`
            )
          }
          await new Promise((resolve) => setTimeout(resolve, delayMs))
          continue
        }
        throw err
      }
    }
    throw new Error('Connection refused to Python sidecar')
  })()
}

export function registerIpcHandlers(win: BrowserWindow): void {
  ipcMain.handle('sam:get-access-state', () => {
    return getCurrentAccessState()
  })

  ipcMain.handle('sam:sign-in-google', async () => {
    return await startGoogleSignIn(() => {
      if (win && !win.isDestroyed()) {
        if (win.isMinimized()) win.restore()
        win.show()
        win.focus()
      }
    })
  })

  ipcMain.handle('sam:recheck-access', async () => {
    return await verifyCurrentAccess(true)
  })

  ipcMain.handle('sam:sign-out-access', async () => {
    return await signOutAccess()
  })

  ipcMain.handle('sam:open-admin-portal', () => {
    openAdminPortal()
    return { success: true }
  })

  // Send a chat message to the Python sidecar and stream response via SSE
  ipcMain.handle('sam:send-message', async (_event, text: string, chatId?: string) => {
    if (!isAccessUnlocked()) {
      return { success: false, error: 'SAM OS is locked. Sign in with an approved Google account first.' }
    }
    try {
      if (activeChatReq) {
        abortedChatReqs.add(activeChatReq)
        try {
          activeChatReq.destroy()
        } catch {}
        activeChatReq = null
      }
      const config = readConfig()
      let provider = config.provider
      if (!provider) {
        if (
          config.model?.startsWith('meta/') ||
          config.model?.startsWith('nvidia/') ||
          config.model?.startsWith('mistralai/') ||
          config.model?.startsWith('deepseek-ai/') ||
          config.apiKey?.startsWith('nvapi-')
        ) {
          provider = 'nvidia'
        } else if (
          config.model === 'gpt-6.1-sol' ||
          config.agentrouterApiKey
        ) {
          provider = 'agentrouter'
        } else if (
          config.model?.startsWith('anthropic/') ||
          config.apiKey?.startsWith('sk-or-')
        ) {
          provider = 'openrouter'
        } else {
          provider = 'gemini'
        }
      }

      let activeModel = config.model
      let activeKey = config.apiKey
      let activeBaseUrl = undefined

      // Resolve key & baseUrl from matching activeKeyId profile first when present
      const matchedProfile = Array.isArray(config.keyProfiles) && config.activeKeyId
        ? config.keyProfiles.find((p) => p.id === config.activeKeyId)
        : undefined
      if (matchedProfile && matchedProfile.apiKey) {
        provider = matchedProfile.provider || provider
        activeKey = matchedProfile.apiKey
        if (matchedProfile.baseUrl) {
          activeBaseUrl = matchedProfile.baseUrl
        }
        if (!activeModel && Array.isArray(matchedProfile.models) && matchedProfile.models.length > 0) {
          activeModel = matchedProfile.models[0]
        }
      }

      if (provider === 'nvidia') {
        activeModel = activeModel || config.nvidiaModel || 'meta/llama-3.3-70b-instruct'
        activeKey = activeKey || config.nvidiaApiKey
        activeBaseUrl = activeBaseUrl || config.nvidiaBaseUrl
      } else if (provider === 'openrouter') {
        activeModel = activeModel || config.openrouterModel || 'anthropic/claude-3.5-sonnet'
        activeKey = activeKey || config.openrouterApiKey
        activeBaseUrl = activeBaseUrl || config.openrouterBaseUrl || 'https://openrouter.ai/api/v1'
      } else if (provider === 'agentrouter') {
        activeModel = activeModel || config.agentrouterModel || 'gpt-6.1-sol'
        activeKey = activeKey || config.agentrouterApiKey || process.env.AGENTROUTER_API_KEY || ''
        activeBaseUrl = activeBaseUrl || config.agentrouterBaseUrl || 'https://agentrouter.org/v1/responses'
      } else {
        activeModel = activeModel || config.geminiModel || 'gemini-2.5-flash'
        activeKey = activeKey || config.geminiApiKey
      }

      const userInstructions = config.userInstructions || config.customInstructions || []

      const body: Record<string, unknown> = {
        message: text,
        text,
        prompt: text,
        provider,
        model: activeModel,
        api_key: activeKey,
        base_url: activeBaseUrl,
        activeKeyId: config.activeKeyId,
        keyProfiles: config.keyProfiles,
        modelFailoverSequence: config.modelFailoverSequence,
        userInstructions,
        ...(chatId ? { chatId } : {})
      }
      const response = await connectSSE('/chat', body, win)
      return { success: true, response }
    } catch (err) {
      setOverlayActive(false)
      const errorMessage = err instanceof Error ? err.message : String(err)
      console.error('[IPC] send-message error:', errorMessage)
      if (!win.isDestroyed()) {
        win.webContents.send('sam:task-status', '')
        win.webContents.send('sam:receive-chunk', {
          type: 'complete',
          done: true,
          error: errorMessage,
          text: `⚠️ Could not reach SAM AI Engine: ${errorMessage}. The backend process might still be launching or encountered an error.`
        })
      }
      return { success: false, error: errorMessage }
    }
  })

  // Hard stop execution trigger
  ipcMain.handle('sam:stop-generation', async (_event, silent?: boolean) => {
    try {
      // 1. Abort active HTTP SSE connection cleanly without emitting a spurious network-error bubble
      if (activeChatReq) {
        abortedChatReqs.add(activeChatReq)
        try {
          activeChatReq.destroy()
        } catch {}
        activeChatReq = null
      }

      // 2. Hide liquid overlay immediately
      setOverlayActive(false)

      // 3. Post to backend stop endpoint to kill child processes
      await httpRequest('POST', '/chat/stop', {}, 5, 200).catch(() => {})

      // 4. Notify frontend (unless suppressed for silent chat switch / new chat)
      if (!win.isDestroyed()) {
        win.webContents.send('sam:task-status', '')
        if (!silent) {
          win.webContents.send('sam:receive-chunk', {
            type: 'stopped',
            done: true,
            text: '■ Execution stopped by Dev.'
          })
        }
      }

      return { success: true, stopped: true }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      return { success: false, error: msg }
    }
  })

  // Manual or automatic overlay toggle
  ipcMain.handle('sam:overlay-set-active', (_event, active: boolean) => {
    setOverlayActive(active)
    return { success: true }
  })

  // Update config on the Python sidecar and persist locally
  ipcMain.handle(
    'sam:config-update',
    async (_event, config: SamConfig) => {
      try {
        // Persist locally
        writeConfig(config)

        // Notify sidecar
        const body: Record<string, unknown> = {
          provider: config.provider,
          model: config.model,
          api_key: config.apiKey,
          gemini_model: config.geminiModel,
          gemini_api_key: config.geminiApiKey,
          nvidia_model: config.nvidiaModel,
          nvidia_api_key: config.nvidiaApiKey,
          nvidia_base_url: config.nvidiaBaseUrl,
          openrouter_model: config.openrouterModel,
          openrouter_api_key: config.openrouterApiKey,
          openrouter_base_url: config.openrouterBaseUrl,
          agentrouter_model: config.agentrouterModel,
          agentrouter_api_key: config.agentrouterApiKey,
          agentrouter_base_url: config.agentrouterBaseUrl,
          userInstructions: config.userInstructions || config.customInstructions || [],
          viewImageModel: config.viewImageModel,
          viewImageProvider: config.viewImageProvider,
          viewVideoModel: config.viewVideoModel,
          listenFileModel: config.listenFileModel,
          listenFileProvider: config.listenFileProvider,
          summarizerModel: config.summarizerModel,
          summarizerProvider: config.summarizerProvider,
          geminiLiveApiKey: config.geminiLiveApiKey,
          geminiLiveModel: config.geminiLiveModel,
          geminiLiveVoice: config.geminiLiveVoice,
          geminiLiveThinkingLevel: config.geminiLiveThinkingLevel,
          geminiLiveVision: config.geminiLiveVision,
          imageGenProvider: config.imageGenProvider,
          imageGenModel: config.imageGenModel,
          videoGenProvider: config.videoGenProvider,
          videoGenModel: config.videoGenModel,
          musicGenProvider: config.musicGenProvider,
          musicGenModel: config.musicGenModel,
          audioGenProvider: config.audioGenProvider,
          audioGenModel: config.audioGenModel,
          favoriteNodesTools: config.favoriteNodesTools,
          favoriteToolGroups: config.favoriteToolGroups,
          wakeWordEnabled: config.wakeWordEnabled,
          wakeWordPhrases: config.wakeWordPhrases,
          wakeWordSensitivity: config.wakeWordSensitivity ?? config.wake_word_sensitivity,
          contextWindowLimit: config.contextWindowLimit,
          context_window_limit: config.contextWindowLimit,
          permanentSkills: config.permanentSkills || [],
          connectedSkills: config.connectedSkills || [],
          customConnectedTools: config.customConnectedTools || [],
          skillCreationProvider: config.skillCreationProvider,
          skillCreationModel: config.skillCreationModel,
          userName: config.userName,
          userPreferences: config.userPreferences,
          activeKeyId: config.activeKeyId,
          keyProfiles: config.keyProfiles,
          modelFailoverSequence: config.modelFailoverSequence
        }

        await httpRequest('POST', '/config', body)

        const updatedCfg = readConfig()
        for (const w of BrowserWindow.getAllWindows()) {
          if (!w.isDestroyed()) {
            w.webContents.send('sam:config-updated', updatedCfg)
          }
        }

        return { success: true }
      } catch (err) {
        const errorMessage = err instanceof Error ? err.message : String(err)
        console.error('[IPC] config-update error:', errorMessage)
        return { success: true, warning: errorMessage }
      }
    }
  )

  // Read config from local JSON file
  ipcMain.handle('sam:config-get', async () => {
    try {
      const config = readConfig()
      return { success: true, config, ...config }
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : String(err)
      console.error('[IPC] config-get error:', errorMessage)
      return { success: false, error: errorMessage }
    }
  })

  // Execute an action on the Python sidecar
  ipcMain.handle(
    'sam:execute-action',
    async (_event, action: string, params?: Record<string, unknown>) => {
      if (!isAccessUnlocked()) {
        return { success: false, error: 'SAM OS is locked.' }
      }
      try {
        const body: Record<string, unknown> = { action, ...(params || {}) }
        const response = await httpRequest('POST', '/action', body)
        let parsed: unknown
        try {
          parsed = JSON.parse(response)
        } catch {
          parsed = { raw: response }
        }

        if (!win.isDestroyed()) {
          win.webContents.send('sam:task-status', {
            action,
            status: 'completed',
            result: parsed
          })
        }

        return { success: true, result: parsed }
      } catch (err) {
        const errorMessage = err instanceof Error ? err.message : String(err)
        console.error('[IPC] execute-action error:', errorMessage)

        if (!win.isDestroyed()) {
          win.webContents.send('sam:task-status', {
            action,
            status: 'error',
            error: errorMessage
          })
        }

        return { success: false, error: errorMessage }
      }
    }
  )

  // Open the dedicated Developer Laboratory Workbench window
  ipcMain.handle('sam:open-lab-window', (_event, tab?: string) => {
    openLabWindow(tab)
    return { success: true }
  })

  // Laboratory backend HTTP API proxy
  ipcMain.handle(
    'sam:lab-request',
    async (
      _event,
      endpoint: string,
      method: string = 'GET',
      data?: Record<string, unknown>
    ) => {
      if (!isAccessUnlocked()) {
        return { success: false, error: 'SAM OS is locked.' }
      }
      try {
        const response = await httpRequest(method, endpoint, data)
        try {
          return { success: true, data: JSON.parse(response) }
        } catch {
          return { success: true, data: response }
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err)
        return { success: false, error: msg }
      }
    }
  )

  // Fast File & Folder search for @ mentions across common locations
  ipcMain.handle('sam:search-files', (_event, query: string) => {
    try {
      const home = homedir()
      const searchRoots = [
        join(home, 'Downloads'),
        join(home, 'Desktop'),
        join(home, 'Documents'),
        join(home, 'sam-os'),
        home
      ]
      const qLower = (query || '').toLowerCase().trim()
      const results: Array<{ name: string; path: string; isDirectory: boolean; size?: number }> = []
      const seen = new Set<string>()

      for (const root of searchRoots) {
        if (!existsSync(root)) continue
        try {
          const scanDir = (dir: string, depth: number) => {
            if (depth > 2 || results.length >= 20) return
            let entries: string[] = []
            try {
              entries = readdirSync(dir)
            } catch {
              return
            }

            for (const entry of entries) {
              if (
                entry.startsWith('.') ||
                entry === 'node_modules' ||
                entry === 'venv' ||
                entry === '__pycache__' ||
                entry === 'dist' ||
                entry === '.git'
              ) {
                continue
              }
              const fullPath = join(dir, entry)
              if (seen.has(fullPath)) continue

              let isDir = false
              let size: number | undefined
              try {
                const st = statSync(fullPath)
                isDir = st.isDirectory()
                size = st.size
              } catch {
                continue
              }

              if (qLower === '' || entry.toLowerCase().includes(qLower)) {
                seen.add(fullPath)
                results.push({ name: entry, path: fullPath, isDirectory: isDir, size })
                if (results.length >= 20) return
              }

              if (isDir && depth < 2) {
                scanDir(fullPath, depth + 1)
              }
            }
          }

          scanDir(root, 0)
          if (results.length >= 20) break
        } catch {
          // ignore
        }
      }

      return { success: true, files: results }
    } catch (err) {
      return { success: false, error: String(err), files: [] }
    }
  })

  // Open any file / PDF report in native default app with 1 click
  ipcMain.handle('sam:open-path', async (_event, filePath: string) => {
    try {
      let cleanPath = (filePath || '').trim()
      if (/^file:\/\/\/[A-Za-z]:/.test(cleanPath)) {
        cleanPath = cleanPath.slice(8)
      } else if (cleanPath.startsWith('file://localhost/')) {
        cleanPath = cleanPath.slice(16)
      } else if (cleanPath.startsWith('file://')) {
        cleanPath = cleanPath.slice(7)
      }
      try {
        cleanPath = decodeURIComponent(cleanPath)
      } catch {
        // Keep raw path if percent-encoding is malformed
      }
      if (cleanPath === '~' || cleanPath.startsWith('~/') || cleanPath.startsWith('~\\')) {
        cleanPath = join(homedir(), cleanPath.slice(2))
      }
      if (!existsSync(cleanPath)) {
        return { success: false, error: `File does not exist: ${cleanPath}` }
      }
      const err = await shell.openPath(cleanPath)
      if (err) {
        return { success: false, error: err }
      }
      return { success: true }
    } catch (err) {
      return { success: false, error: String(err) }
    }
  })

  // Completely wipe all chat history, context files, and HippoGraph memory
  ipcMain.handle('sam:clear-all-chat-memory', async () => {
    try {
      const response = await httpRequest('POST', '/memory/clear-all', {})
      let parsed: any
      try {
        parsed = JSON.parse(response)
      } catch {
        parsed = { raw: response }
      }
      return { success: true, ...parsed }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      return { success: false, error: msg }
    }
  })

  ipcMain.handle('sam:open-automations-window', () => {
    openAutomationsWindow()
    return { success: true }
  })

  ipcMain.handle('sam:open-notepad-window', () => {
    openNotepadWindow()
    return { success: true }
  })

  ipcMain.handle('sam:notepad-always-on-top', (_event, alwaysOnTop: boolean) => {
    const pinned = setNotepadAlwaysOnTop(Boolean(alwaysOnTop))
    return { success: true, pinned }
  })
}
