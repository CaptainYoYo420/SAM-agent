export interface ExecutionStepStage {
  stage: 'ai_reasoning' | 'running_command' | 'awaiting_response' | 'completed' | 'error'
  label: string
  timestamp: number
  duration?: number
  code?: string
  command?: string
  stdout?: string
  stderr?: string
  thought?: string
  result?: string
  success?: boolean
}

export interface SubagentLiveStep {
  step_num?: number
  action?: string
  command?: string
  result?: string
  success?: boolean
  duration?: number
  status?: string
}

export interface SubagentLiveTrace {
  handle: string
  name?: string
  model?: string
  provider?: string
  turn?: number
  stage?: string
  message?: string
  thoughts: string[]
  steps: SubagentLiveStep[]
  elapsed_sec?: number
}

export interface ExecutionStep {
  step_num: number
  action: string
  result: string
  ai_response?: string
  script_response?: string
  timestamp?: number
  success?: boolean
  duration?: number
  ai_duration?: number
  code?: string
  command?: string
  stdout?: string
  stderr?: string
  stages?: ExecutionStepStage[]
  subagent_trace?: SubagentLiveTrace
}

export interface TimerItem {
  id: string
  label: string
  goal?: string
  chat_id?: string
  duration_seconds: number
  started_at: number
  target_epoch: number
  auto_wakeup: boolean
  wakeup_prompt?: string
  is_expired: boolean
  is_cancelled: boolean
  remaining_seconds: number
  formatted_remaining: string
}

export interface AlarmItem {
  id: string
  label: string
  goal?: string
  chat_id?: string
  target_time_str: string
  target_epoch: number
  created_at: number
  auto_wakeup: boolean
  wakeup_prompt?: string
  is_triggered: boolean
  is_cancelled: boolean
  remaining_seconds: number
  formatted_remaining: string
  target_clock: string
}

export type AIProviderId = 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'local_gguf'

export interface ProviderKeyProfile {
  id: string
  provider: AIProviderId
  label: string
  apiKey: string
  baseUrl?: string
  models: string[]
}

export interface FailoverSequenceEntry {
  id: string
  keyId: string
  provider: AIProviderId
  model: string
  enabled?: boolean
}

export interface ChatMessage {
  id: string
  role: 'sam' | 'user'
  text: string
  timestamp: Date
  steps?: ExecutionStep[]
  statusHistory?: string[]
  modelThoughts?: string[]
  subagentTraces?: SubagentLiveTrace[]
  thinkingDuration?: number
  isDelegatedRunning?: boolean
  isError?: boolean
  retryable?: boolean
  retryPrompt?: string
  hadPartialSteps?: boolean
  activeProviderUsed?: AIProviderId | string
  activeModelUsed?: string
  activeKeyLabelUsed?: string
  failedAttempts?: Array<{ provider: string; model: string; key_label?: string; error: string }>
}

export interface SamConfig {
  provider?: AIProviderId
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
  viewImageProvider?: AIProviderId
  viewVideoModel?: string
  listenFileModel?: string
  listenFileProvider?: AIProviderId
  contextWindowLimit?: number
  context_window_limit?: number
  geminiLiveApiKey?: string
  geminiLiveModel?: string
  geminiLiveVoice?: string
  geminiLiveThinkingLevel?: string
  geminiLiveVision?: boolean
  imageGenProvider?: AIProviderId | string
  imageGenModel?: string
  videoGenProvider?: AIProviderId | string
  videoGenModel?: string
  musicGenProvider?: AIProviderId | string
  musicGenModel?: string
  audioGenProvider?: AIProviderId | string
  audioGenModel?: string
  favoriteNodesTools?: string[]
  favoriteToolGroups?: string[]
  wakeWordEnabled?: boolean
  wakeWordPhrases?: string[]
  summarizerModel?: string
  summarizerProvider?: string
  permanentSkills?: string[]
  connectedSkills?: Array<{ name: string; description?: string; content: string }>
  customConnectedTools?: Array<{ name: string; description?: string; schema: string }>
  [key: string]: any
}

declare global {
  interface Window {
    samAPI: {
      sendMessage: (text: string, chatId?: string) => Promise<any>
      onReceiveChunk: (callback: (chunk: any) => void) => () => void
      onTaskStatus: (callback: (status: any) => void) => () => void
      updateConfig: (config: SamConfig) => Promise<any>
      getConfig: () => Promise<{ success: boolean; config?: SamConfig; [key: string]: any }>
      onConfigUpdated?: (callback: (config: SamConfig) => void) => () => void
      executeAction: (action: string, params?: any) => Promise<any>
      openLabWindow: (tab?: string) => Promise<any>
      onSwitchLabTab?: (callback: (tab: string) => void) => () => void
      callLabApi: (endpoint: string, method?: string, data?: any) => Promise<any>
      stopGeneration?: (silent?: boolean) => Promise<any>
      searchFiles?: (query: string) => Promise<any>
      openPath?: (path: string) => Promise<any>
      onOverlayToggle?: (callback: (active: boolean) => void) => () => void
      clearAllChatAndMemory?: () => Promise<any>
      openAutomationsWindow?: () => Promise<{ success: boolean }>
      openNotepadWindow?: () => Promise<{ success: boolean }>
      setNotepadAlwaysOnTop?: (pinned: boolean) => Promise<{ success: boolean; pinned: boolean }>
    }
  }
}

export interface ImplementationPlanStep {
  id: string
  index: number
  title: string
  description?: string
  status?: 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped' | string
  done?: boolean
}

export interface ImplementationPlan {
  plan_id: string
  chat_id?: string
  title: string
  steps: ImplementationPlanStep[]
  target_files: string[]
  status: 'pending_approval' | 'draft' | 'approved' | 'completed' | 'rejected' | string
  dismissed?: boolean
  awaiting_approval?: boolean
  version: number
  created_at?: number
  updated_at?: number
  last_edited_by?: string
  markdown_path?: string
}

export interface LiveNotepadItem {
  file_name: string
  path: string
  size?: number
  updated_at?: number
  preview?: string
}

export interface LiveNotepadSnapshot {
  active_file: string
  active_path: string
  notes_dir: string
  content: string
  lines: string[]
  line_count: number
  listen_and_note: boolean
  last_edited_lines: number[]
  updated_at: number
  notes: LiveNotepadItem[]
}

export interface SubagentTerminalConfig {
  enabled: boolean
  cwd: string
  mode: 'none' | 'scoped' | 'full'
  allowed_commands: string[]
  cli_notes?: string
}

export interface SubagentModelProfile {
  key_id?: string
  provider?: string
  model?: string
  fallback_to_global_sequence?: boolean
}

export interface SubagentExecutionPolicy {
  uses_chrome?: boolean
  uses_desktop?: boolean
  max_steps?: number
  allow_self_learning?: boolean
  can_mention_agents?: string[]
  require_tool_first_check?: boolean
}

export interface SubagentMemoryProfile {
  hippograph_enabled?: boolean
  memory_locked?: boolean
  per_sender_isolation?: boolean
  short_term_window?: number
  consolidation_threshold?: number
  knowledge_top_k?: number
  conversation_top_k?: number
  linked_memorybase_ids?: string[]
}

export interface SubagentTemplate {
  handle: string
  name: string
  role: string
  status: 'draft' | 'validated' | 'paused' | 'active' | string
  version: number
  is_builtin?: boolean
  system_prompt: string
  playbook_md: string
  playbook_file?: string
  workspace_dir: string
  env_dir?: string
  terminal: SubagentTerminalConfig
  allowed_tools: string[]
  allowed_nodes: string[]
  allowed_mcp?: Record<string, string[]>
  allowed_auth_profiles?: string[]
  model_profile?: SubagentModelProfile
  execution_policy?: SubagentExecutionPolicy
  memory_profile?: SubagentMemoryProfile
  missing_dependencies?: string[]
  last_validation?: Record<string, any>
  created_at?: number
  updated_at?: number
}

export interface SubagentPreviewDraft {
  draft_id: string
  status: string
  version: number
  template: SubagentTemplate
  created_at?: number
  updated_at?: number
}

export interface ArtifactRecord {
  artifact_id: string
  kind: 'video' | 'image' | 'audio' | 'document' | 'data' | 'text' | string
  path: string
  filename?: string
  mime?: string
  size_bytes?: number
  meta?: Record<string, any>
  producer?: string
  summary?: string
  project_id?: string
  created_at?: number
}

export interface TeamMessage {
  id: string
  sender: string
  sender_name: string
  role: 'user' | 'coordinator' | 'subagent' | 'system' | string
  content: string
  mentions?: string[]
  artifacts?: ArtifactRecord[]
  thoughts?: string[]
  internal_steps?: ExecutionStep[]
  status_logs?: string[]
  provider?: string
  model?: string
  duration_sec?: number
  run_id?: string
  status?: string
  timestamp: number
}

export interface ProjectSession {
  project_id: string
  title: string
  description?: string
  members: string[]
  max_handoffs?: number
  coordination_mode?: 'coordinator_sam' | 'direct_peer' | string
  status?: string
  workspace_dir?: string
  created_at?: number
  updated_at?: number
}

export interface AskUserQuestionItem {
  id: string
  question: string
  options: string[]
  multi_select?: boolean
}

export interface AskUserPromptRequest {
  request_id: string
  scope: 'main_chat' | 'team_room' | string
  project_id?: string
  agent_handle?: string
  agent_name?: string
  questions: AskUserQuestionItem[]
  status?: 'pending' | 'answered' | 'cancelled' | 'timed_out' | string
  created_at?: number
  answers?: Record<string, any>
}

export {}
