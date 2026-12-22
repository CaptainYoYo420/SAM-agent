import { contextBridge, ipcRenderer } from 'electron'

const samAPI = {
  sendMessage: (text: string, chatId?: string) => ipcRenderer.invoke('sam:send-message', text, chatId),
  stopGeneration: (silent?: boolean) => ipcRenderer.invoke('sam:stop-generation', silent),
  setOverlayActive: (active: boolean) => ipcRenderer.invoke('sam:overlay-set-active', active),
  onOverlayToggle: (callback: (active: boolean) => void) => {
    const handler = (_event: any, active: boolean): void => callback(active)
    ipcRenderer.on('sam:overlay-toggle', handler)
    return (): void => {
      ipcRenderer.removeListener('sam:overlay-toggle', handler)
    }
  },
  onReceiveChunk: (callback: (chunk: any) => void) => {
    const handler = (_event: any, chunk: any): void => callback(chunk)
    ipcRenderer.on('sam:receive-chunk', handler)
    return (): void => {
      ipcRenderer.removeListener('sam:receive-chunk', handler)
    }
  },
  onTaskStatus: (callback: (status: any) => void) => {
    const handler = (_event: any, status: any): void => callback(status)
    ipcRenderer.on('sam:task-status', handler)
    return (): void => {
      ipcRenderer.removeListener('sam:task-status', handler)
    }
  },
  updateConfig: (config: Record<string, any>) =>
    ipcRenderer.invoke('sam:config-update', config),
  getConfig: () => ipcRenderer.invoke('sam:config-get'),
  onConfigUpdated: (callback: (config: any) => void) => {
    const handler = (_event: any, config: any) => callback(config)
    ipcRenderer.on('sam:config-updated', handler)
    return () => {
      ipcRenderer.removeListener('sam:config-updated', handler)
    }
  },
  executeAction: (action: string, params?: any) =>
    ipcRenderer.invoke('sam:execute-action', action, params),
  openLabWindow: (tab?: string) => ipcRenderer.invoke('sam:open-lab-window', tab),
  onSwitchLabTab: (callback: (tab: string) => void) => {
    const handler = (_event: any, tab: string) => callback(tab)
    ipcRenderer.on('sam:switch-lab-tab', handler)
    return () => {
      ipcRenderer.removeListener('sam:switch-lab-tab', handler)
    }
  },
  callLabApi: (endpoint: string, method: string = 'GET', data?: any) =>
    ipcRenderer.invoke('sam:lab-request', endpoint, method, data),
  searchFiles: (query: string) => ipcRenderer.invoke('sam:search-files', query),
  openPath: (path: string) => ipcRenderer.invoke('sam:open-path', path),
  clearAllChatAndMemory: () => ipcRenderer.invoke('sam:clear-all-chat-memory'),
  openAutomationsWindow: () => ipcRenderer.invoke('sam:open-automations-window'),
  openNotepadWindow: () => ipcRenderer.invoke('sam:open-notepad-window'),
  setNotepadAlwaysOnTop: (pinned: boolean) => ipcRenderer.invoke('sam:notepad-always-on-top', pinned),
  getAccessState: () => ipcRenderer.invoke('sam:get-access-state'),
  signInWithGoogle: () => ipcRenderer.invoke('sam:sign-in-google'),
  recheckAccess: () => ipcRenderer.invoke('sam:recheck-access'),
  signOutAccess: () => ipcRenderer.invoke('sam:sign-out-access'),
  openAdminPortal: () => ipcRenderer.invoke('sam:open-admin-portal'),
  onAccessStateChanged: (callback: (state: any) => void) => {
    const handler = (_event: any, state: any) => callback(state)
    ipcRenderer.on('sam:access-state-changed', handler)
    return () => {
      ipcRenderer.removeListener('sam:access-state-changed', handler)
    }
  }
}

contextBridge.exposeInMainWorld('samAPI', samAPI)
