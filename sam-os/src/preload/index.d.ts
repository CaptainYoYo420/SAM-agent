export interface SamConfig {
  provider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  model?: string
  apiKey?: string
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
  skillCreationProvider?: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
  skillCreationModel?: string
  userName?: string
  userPreferences?: string
  [key: string]: any
}

export interface SamAPI {
  sendMessage: (text: string, chatId?: string) => Promise<{ success: boolean; response?: string; stopped?: boolean; error?: string }>
  stopGeneration: (silent?: boolean) => Promise<{ success: boolean; stopped?: boolean; error?: string }>
  setOverlayActive: (active: boolean) => Promise<{ success: boolean }>
  onOverlayToggle: (callback: (active: boolean) => void) => () => void
  onReceiveChunk: (callback: (chunk: { content?: string; text?: string; type?: string; [key: string]: any }) => void) => () => void
  onTaskStatus: (callback: (status: { action?: string; status?: string; result?: any; error?: string; message?: string } | string) => void) => () => void
  updateConfig: (config: SamConfig) => Promise<{ success: boolean; warning?: string; error?: string }>
  getConfig: () => Promise<{ success: boolean; config?: SamConfig; [key: string]: any }>
  executeAction: (action: string, params?: any) => Promise<{ success: boolean; result?: any; error?: string }>
  openLabWindow: (tab?: string) => Promise<{ success: boolean }>
  onSwitchLabTab?: (callback: (tab: string) => void) => () => void
  callLabApi: (endpoint: string, method?: string, data?: any) => Promise<{ success: boolean; data?: any; error?: string }>
  searchFiles: (query: string) => Promise<{ success: boolean; files?: Array<{ name: string; path: string; isDirectory: boolean; size?: number }>; error?: string }>
  openPath: (path: string) => Promise<{ success: boolean; error?: string }>
  clearAllChatAndMemory?: () => Promise<{ success: boolean; message?: string; error?: string; [key: string]: any }>
  openAutomationsWindow?: () => Promise<{ success: boolean }>
  openNotepadWindow?: () => Promise<{ success: boolean }>
  setNotepadAlwaysOnTop?: (pinned: boolean) => Promise<{ success: boolean; pinned: boolean }>
  getAccessState?: () => Promise<any>
  signInWithGoogle?: () => Promise<any>
  recheckAccess?: () => Promise<any>
  signOutAccess?: () => Promise<any>
  openAdminPortal?: () => Promise<{ success: boolean }>
  onAccessStateChanged?: (callback: (state: any) => void) => () => void
}

declare global {
  interface Window {
    samAPI: SamAPI
  }
}
