import React, { useState, useEffect } from 'react'
import {
  Sparkles,
  Cpu,
  Globe,
  Zap,
  Sliders,
  Plus,
  Trash2,
  BookOpen,
  Wrench,
  Eye,
  EyeOff,
  CheckCircle2,
  AlertTriangle,
  RotateCcw,
  Save,
  Radio,
  SlidersHorizontal,
  ChevronDown,
  ChevronUp,
  Key,
  ShieldCheck,
  FileText,
  Volume2,
  User,
  X,
  ArrowUp,
  ArrowDown,
  ListOrdered,
  Check,
  Image,
  Video,
  Music,
  Mic,
  Terminal,
  Download,
  RefreshCw,
} from 'lucide-react'
import { AIProviderId, ProviderKeyProfile, FailoverSequenceEntry } from '../types'
import { LocalModelConfigurationCard, LocalModelEntry } from './LocalModelConfigurationCard'

const GEMINI_MODELS = [
  'gemini-2.5-flash',
  'gemini-2.5-pro',
  'gemini-2.5-flash-lite',
  'gemini-3.1-flash-lite',
  'gemini-3.5-flash',
  'gemini-3.8-flash',
  'hydrogen',
  'neon',
  'carbon',
  'gemini-2.0-flash',
]

const NVIDIA_MODELS = [
  'meta/llama-3.3-70b-instruct',
  'meta/llama-3.1-405b-instruct',
  'meta/llama-3.1-70b-instruct',
  'meta/llama-3.1-8b-instruct',
  'mistralai/mistral-large-2-instruct',
  'deepseek-ai/deepseek-r1',
  'nvidia/llama-3.1-nemotron-70b-instruct',
  'qwen/qwen2.5-72b-instruct',
]

const OPENROUTER_MODELS = [
  'anthropic/claude-3.5-sonnet',
  'anthropic/claude-3.7-sonnet',
  'anthropic/claude-3-opus',
  'openai/gpt-4o',
  'openai/gpt-4o-mini',
  'deepseek/deepseek-chat',
  'deepseek/deepseek-r1',
  'google/gemini-2.5-flash',
  'meta-llama/llama-3.3-70b-instruct',
]

const AGENTROUTER_MODELS = [
  'gpt-6.1-sol',
  'gpt-4o',
  'o3-mini',
]

const LIVE_VOICE_MODELS = [
  'gemini-4-live',
  'gemini-3.8-live',
  'gemini-live-1',
  'gemini-live-duplex-1',
  'gemini-3.1-flash-live-preview',
  'gemini-2.5-flash-native-audio-latest',
]

const WEBRTC_LIVE_MODEL_SET = new Set(['gemini-live-1', 'gemini-live-duplex-1'])

const IMAGE_GEN_MODELS = {
  gemini: [
    'imagen-4.0-generate-001',
    'imagen-4.0-fast-generate-001',
    'gemini-3.1-flash-image',
    'gemini-3-pro-image',
    'gemini-2.5-flash-image',
    'gemini-nano-banana-2.1',
  ],
  openrouter: [
    'google/gemini-3-pro-image-preview',
    'google/gemini-2.5-flash-image-preview',
    'openai/gpt-image-1.5',
    'black-forest-labs/flux.2-pro',
  ],
}

const VIDEO_GEN_MODELS = {
  gemini: [
    'veo-3.1-generate-preview',
    'veo-2.0-generate-001',
    'gemini-omni-1.1-flash',
    'gemini-omni-flash-preview',
  ],
  openrouter: [
    'minimax/video-01',
    'bytedance/seedance-1.0-pro',
  ],
}

const MUSIC_GEN_MODELS = {
  gemini: [
    'lyria-3.5',
    'lyria-3-pro-preview',
    'lyria-3-clip-preview',
    'lyria-realtime-exp',
  ],
  openrouter: [
    'google/lyria-3-pro-preview',
    'google/lyria-3-clip-preview',
  ],
}

const AUDIO_GEN_MODELS = {
  gemini: [
    'gemini-3.8-flash-tts',
    'gemini-3.8-flash-lite-tts',
    'gemini-3.1-flash-tts-preview',
    'gemini-2.5-flash-preview-tts',
  ],
  openrouter: [
    'openai/gpt-audio-mini',
    'google/gemini-2.5-flash-preview-tts',
  ],
}

const PROVIDER_META: Record<
  AIProviderId,
  { name: string; badge: string; defaultBaseUrl: string; defaultModels: string[]; accentClass: string; keyPlaceholder: string }
> = {
  gemini: {
    name: 'Gemini',
    badge: '🟣',
    defaultBaseUrl: '',
    defaultModels: GEMINI_MODELS,
    accentClass: 'violet',
    keyPlaceholder: 'AIzaSy...',
  },
  nvidia: {
    name: 'NVIDIA NIM',
    badge: '🟢',
    defaultBaseUrl: 'https://integrate.api.nvidia.com/v1',
    defaultModels: NVIDIA_MODELS,
    accentClass: 'emerald',
    keyPlaceholder: 'nvapi-...',
  },
  openrouter: {
    name: 'OpenRouter',
    badge: '🌐',
    defaultBaseUrl: 'https://openrouter.ai/api/v1',
    defaultModels: OPENROUTER_MODELS,
    accentClass: 'sky',
    keyPlaceholder: 'sk-or-v1-...',
  },
  agentrouter: {
    name: 'AgentRouter',
    badge: '⚡',
    defaultBaseUrl: 'https://agentrouter.org/v1/responses',
    defaultModels: AGENTROUTER_MODELS,
    accentClass: 'amber',
    keyPlaceholder: 'sk-...',
  },
  local_gguf: {
    name: 'Local GGUF',
    badge: '🖥️',
    defaultBaseUrl: '',
    defaultModels: [],
    accentClass: 'cyan',
    keyPlaceholder: 'Runs locally (No API Key)',
  },
}

const makeProfileId = (prov: AIProviderId) =>
  `key_${prov}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`

const makeSeqId = () =>
  `seq_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`

interface ConnectedSkill {
  name: string
  description?: string
  content: string
}

interface CustomTool {
  name: string
  description?: string
  schema: string
}

export default function ConfigurationSection() {
  const [provider, setProvider] = useState<AIProviderId>('gemini')
  const [activeKeyId, setActiveKeyId] = useState<string>('')
  const [keyProfiles, setKeyProfiles] = useState<ProviderKeyProfile[]>([])
  const [failoverSequence, setFailoverSequence] = useState<FailoverSequenceEntry[]>([])
  const [revealedKeys, setRevealedKeys] = useState<Record<string, boolean>>({})
  const [newModelInputs, setNewModelInputs] = useState<Record<string, string>>({})
  const [pendingSeqTarget, setPendingSeqTarget] = useState<string>('')

  // AI Nodes (SAM Automations) default API Key & per-node default models
  const [aiNodesKeyId, setAiNodesKeyId] = useState<string>('')
  const [aiScrapModel, setAiScrapModel] = useState<string>('')
  const [aiMindModel, setAiMindModel] = useState<string>('')
  const [localModel, setLocalModel] = useState<string>('')
  const [localLlmModels, setLocalLlmModels] = useState<LocalModelEntry[]>([])
  const [localExtractorModels, setLocalExtractorModels] = useState<LocalModelEntry[]>([])

  // Gemini state
  const [geminiModel, setGeminiModel] = useState('gemini-2.5-flash')
  const [geminiApiKey, setGeminiApiKey] = useState('')

  // NVIDIA NIM state
  const [nvidiaModel, setNvidiaModel] = useState('meta/llama-3.3-70b-instruct')
  const [nvidiaApiKey, setNvidiaApiKey] = useState('')
  const [nvidiaBaseUrl, setNvidiaBaseUrl] = useState('https://integrate.api.nvidia.com/v1')

  // OpenRouter state
  const [openrouterModel, setOpenrouterModel] = useState('anthropic/claude-3.5-sonnet')
  const [openrouterApiKey, setOpenrouterApiKey] = useState('')
  const [openrouterBaseUrl, setOpenrouterBaseUrl] = useState('https://openrouter.ai/api/v1')

  // AgentRouter state
  const [agentrouterModel, setAgentrouterModel] = useState('gpt-6.1-sol')
  const [agentrouterApiKey, setAgentrouterApiKey] = useState('')
  const [agentrouterBaseUrl, setAgentrouterBaseUrl] = useState('https://agentrouter.org/v1/responses')

  // Skill Creation Engine state (for create_tool_skill)
  const [skillCreationProvider, setSkillCreationProvider] = useState<'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'>('gemini')
  const [skillCreationModel, setSkillCreationModel] = useState<string>('gemini-2.5-flash')

  // Context Window Limit (tokens: 20K to 100K)
  const [contextWindowLimit, setContextWindowLimit] = useState<number>(40000)

  // 3 Persistent User Instructions slots
  const [instructions, setInstructions] = useState<[string, string, string]>(['', '', ''])

  // 3 Permanent Skills slots
  const [permanentSkills, setPermanentSkills] = useState<[string, string, string]>(['', '', ''])

  // Connected Skills
  const [connectedSkills, setConnectedSkills] = useState<ConnectedSkill[]>([])
  const [newSkillName, setNewSkillName] = useState('')
  const [newSkillDesc, setNewSkillDesc] = useState('')
  const [newSkillContent, setNewSkillContent] = useState('')
  const [showAddSkill, setShowAddSkill] = useState(false)
  const [expandedSkillIdx, setExpandedSkillIdx] = useState<number | null>(null)

  // Custom Tools
  const [customConnectedTools, setCustomConnectedTools] = useState<CustomTool[]>([])
  const [newToolName, setNewToolName] = useState('')
  const [newToolDesc, setNewToolDesc] = useState('')
  const [newToolSchema, setNewToolSchema] = useState('')
  const [showAddTool, setShowAddTool] = useState(false)
  const [expandedToolIdx, setExpandedToolIdx] = useState<number | null>(null)

  // Gemini Live State
  const [geminiLiveApiKey, setGeminiLiveApiKey] = useState('')
  const [geminiLiveModel, setGeminiLiveModel] = useState('gemini-3.8-live')
  const [geminiLiveVoice, setGeminiLiveVoice] = useState('Aoede')
  const [geminiLiveThinkingLevel, setGeminiLiveThinkingLevel] = useState('minimal')
  const [geminiLiveVision, setGeminiLiveVision] = useState(true)
  const [showGeminiLiveKey, setShowGeminiLiveKey] = useState(false)
  const [wakeWordEnabled, setWakeWordEnabled] = useState(true)
  const [wakeWordPhrasesText, setWakeWordPhrasesText] = useState('wake up sam, hey sam')
  const [wakeWordSensitivity, setWakeWordSensitivity] = useState(65)

  // Separate Media Generation Models (Image, Video, Music/Lyria, Audio/TTS)
  const [imageGenProvider, setImageGenProvider] = useState<'gemini' | 'openrouter'>('gemini')
  const [imageGenModel, setImageGenModel] = useState('imagen-4.0-generate-001')
  const [videoGenProvider, setVideoGenProvider] = useState<'gemini' | 'openrouter'>('gemini')
  const [videoGenModel, setVideoGenModel] = useState('veo-3.1-generate-preview')
  const [musicGenProvider, setMusicGenProvider] = useState<'gemini' | 'openrouter'>('gemini')
  const [musicGenModel, setMusicGenModel] = useState('lyria-3.5')
  const [audioGenProvider, setAudioGenProvider] = useState<'gemini' | 'openrouter'>('gemini')
  const [audioGenModel, setAudioGenModel] = useState('gemini-3.8-flash-tts')

  // Dedicated User Identity & Preferences state
  const [userName, setUserName] = useState('Dev')
  const [userPreferences, setUserPreferences] = useState('')

  // Wipe chat & HippoGraph memory state
  const [clearingMemory, setClearingMemory] = useState(false)
  const [clearConfirmModal, setClearConfirmModal] = useState(false)

  // vercel-labs/agent-desktop (Computer Use) state
  const [agentDesktopStatus, setAgentDesktopStatus] = useState<{
    installed: boolean
    path?: string
    version?: string
    status_output?: string
    npm_available?: boolean
    brew_available?: boolean
    os_key?: 'windows' | 'linux' | 'macos'
    os_platform?: string
    os_profiles?: Record<
      string,
      {
        id: string
        label: string
        methods: Array<{ id: string; label: string; command: string }>
        prereqs: string
        verify_command: string
        permissions_command: string
        notes: string
      }
    >
    releases_url?: string
    install_command?: string
  } | null>(null)
  const [agentDesktopOs, setAgentDesktopOs] = useState<'windows' | 'linux' | 'macos'>('linux')
  const [agentDesktopMethod, setAgentDesktopMethod] = useState<string>('auto')
  const [agentDesktopLoading, setAgentDesktopLoading] = useState(false)
  const [agentDesktopInstalling, setAgentDesktopInstalling] = useState(false)
  const [agentDesktopFeedback, setAgentDesktopFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  // Save feedback state
  const [saving, setSaving] = useState(false)
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const loadConfig = async () => {
    try {
      if (!window.samAPI?.getConfig) return
      const res = await window.samAPI.getConfig()
      const cfg = res?.config || res || {}

      let prov: AIProviderId = 'gemini'
      if (
        cfg.provider &&
        (cfg.provider === 'gemini' ||
          cfg.provider === 'nvidia' ||
          cfg.provider === 'openrouter' ||
          cfg.provider === 'agentrouter' ||
          cfg.provider === 'local_gguf')
      ) {
        prov = cfg.provider
      } else if (
        cfg.model?.startsWith('meta/') ||
        cfg.model?.startsWith('nvidia/') ||
        cfg.model?.startsWith('mistralai/') ||
        cfg.model?.startsWith('deepseek-ai/') ||
        cfg.apiKey?.startsWith('nvapi-')
      ) {
        prov = 'nvidia'
      } else if (
        cfg.model === 'gpt-6.1-sol' ||
        cfg.agentrouterApiKey
      ) {
        prov = 'agentrouter'
      } else if (
        cfg.model?.startsWith('anthropic/') ||
        cfg.apiKey?.startsWith('sk-or-')
      ) {
        prov = 'openrouter'
      }
      setProvider(prov)

      // Legacy resolved fields
      const gMod = cfg.geminiModel || (prov === 'gemini' && cfg.model ? cfg.model : 'gemini-2.5-flash')
      const gKey = cfg.geminiApiKey || (prov === 'gemini' && cfg.apiKey && !cfg.apiKey.startsWith('nvapi-') && !cfg.apiKey.startsWith('sk-') ? cfg.apiKey : '')
      setGeminiModel(gMod)
      setGeminiApiKey(gKey)

      const nMod = cfg.nvidiaModel || (prov === 'nvidia' && cfg.model ? cfg.model : 'meta/llama-3.3-70b-instruct')
      const nKey = cfg.nvidiaApiKey || (cfg.apiKey?.startsWith('nvapi-') ? cfg.apiKey : '')
      const nUrl = cfg.nvidiaBaseUrl || 'https://integrate.api.nvidia.com/v1'
      setNvidiaModel(nMod)
      setNvidiaApiKey(nKey)
      setNvidiaBaseUrl(nUrl)

      const oMod = cfg.openrouterModel || (prov === 'openrouter' && cfg.model ? cfg.model : 'anthropic/claude-3.5-sonnet')
      const oKey = cfg.openrouterApiKey || (cfg.apiKey?.startsWith('sk-or-') ? cfg.apiKey : '')
      const oUrl = cfg.openrouterBaseUrl || 'https://openrouter.ai/api/v1'
      setOpenrouterModel(oMod)
      setOpenrouterApiKey(oKey)
      setOpenrouterBaseUrl(oUrl)

      const aMod = cfg.agentrouterModel || (prov === 'agentrouter' && cfg.model ? cfg.model : 'gpt-6.1-sol')
      const aKey = cfg.agentrouterApiKey || (prov === 'agentrouter' ? cfg.apiKey || '' : '')
      const aUrl = cfg.agentrouterBaseUrl || 'https://agentrouter.org/v1/responses'
      setAgentrouterModel(aMod)
      setAgentrouterApiKey(aKey)
      setAgentrouterBaseUrl(aUrl)

      // Multi-key profiles & models (hydrate from legacy fields on first load)
      let loadedProfiles: ProviderKeyProfile[] = []
      if (Array.isArray(cfg.keyProfiles) && cfg.keyProfiles.length > 0) {
        loadedProfiles = cfg.keyProfiles.map((kp: any, idx: number) => {
          const kpProv: AIProviderId =
            kp.provider === 'nvidia' || kp.provider === 'openrouter' || kp.provider === 'agentrouter'
              ? kp.provider
              : 'gemini'
          const rawModels: string[] = Array.isArray(kp.models) ? kp.models : []
          const cleanedModels = Array.from(new Set(rawModels.map((m) => String(m).trim()).filter(Boolean)))
          return {
            id: String(kp.id || `key_${kpProv}_${idx + 1}`),
            provider: kpProv,
            label: String(kp.label || `${PROVIDER_META[kpProv].name} Key #${idx + 1}`),
            apiKey: String(kp.apiKey || ''),
            baseUrl: kp.baseUrl ? String(kp.baseUrl) : PROVIDER_META[kpProv].defaultBaseUrl,
            models: cleanedModels.length > 0 ? cleanedModels : [PROVIDER_META[kpProv].defaultModels[0]],
          }
        })
      } else {
        if (gKey || prov === 'gemini') {
          loadedProfiles.push({
            id: 'key_gemini_1',
            provider: 'gemini',
            label: 'Gemini Key #1',
            apiKey: gKey,
            models: [gMod],
          })
        }
        if (nKey || prov === 'nvidia') {
          loadedProfiles.push({
            id: 'key_nvidia_1',
            provider: 'nvidia',
            label: 'NVIDIA NIM Key #1',
            apiKey: nKey,
            baseUrl: nUrl,
            models: [nMod],
          })
        }
        if (oKey || prov === 'openrouter') {
          loadedProfiles.push({
            id: 'key_openrouter_1',
            provider: 'openrouter',
            label: 'OpenRouter Key #1',
            apiKey: oKey,
            baseUrl: oUrl,
            models: [oMod],
          })
        }
        if (aKey || prov === 'agentrouter') {
          loadedProfiles.push({
            id: 'key_agentrouter_1',
            provider: 'agentrouter',
            label: 'AgentRouter Key #1',
            apiKey: aKey,
            baseUrl: aUrl,
            models: [aMod],
          })
        }
      }
      setKeyProfiles(loadedProfiles)

      const matchingActive =
        (cfg.activeKeyId && loadedProfiles.find((k) => k.id === cfg.activeKeyId)) ||
        loadedProfiles.find((k) => k.provider === prov) ||
        loadedProfiles[0]
      setActiveKeyId(matchingActive ? matchingActive.id : '')

      if (Array.isArray(cfg.modelFailoverSequence)) {
        setFailoverSequence(
          cfg.modelFailoverSequence
            .filter((s: any) => s && s.model)
            .map((s: any, idx: number) => ({
              id: String(s.id || `seq_${idx + 1}`),
              keyId: String(s.keyId || ''),
              provider: (s.provider === 'nvidia' || s.provider === 'openrouter' || s.provider === 'agentrouter' ? s.provider : 'gemini') as AIProviderId,
              model: String(s.model).trim(),
              enabled: s.enabled !== false,
            }))
        )
      }

      // Skill Creation Engine
      if (cfg.skillCreationProvider) setSkillCreationProvider(cfg.skillCreationProvider)
      if (cfg.skillCreationModel) setSkillCreationModel(cfg.skillCreationModel)

      // AI Nodes (SAM Automations) defaults
      if (cfg.aiNodesKeyId !== undefined) setAiNodesKeyId(String(cfg.aiNodesKeyId || ''))
      if (cfg.aiScrapModel !== undefined) setAiScrapModel(String(cfg.aiScrapModel || ''))
      if (cfg.aiMindModel !== undefined) setAiMindModel(String(cfg.aiMindModel || ''))
      if (cfg.localModel !== undefined) {
        setLocalModel(String(cfg.localModel || ''))
      } else if (prov === 'local_gguf' && cfg.model) {
        setLocalModel(String(cfg.model || ''))
      }

      // Gemini Live
      if (cfg.geminiLiveApiKey) setGeminiLiveApiKey(cfg.geminiLiveApiKey)
      if (cfg.geminiLiveModel) setGeminiLiveModel(cfg.geminiLiveModel)
      if (cfg.geminiLiveVoice) setGeminiLiveVoice(cfg.geminiLiveVoice)
      if (cfg.geminiLiveThinkingLevel !== undefined) setGeminiLiveThinkingLevel(String(cfg.geminiLiveThinkingLevel || 'minimal'))
      if (cfg.geminiLiveVision !== undefined) setGeminiLiveVision(cfg.geminiLiveVision)

      // Media Generation Models
      if (cfg.imageGenProvider === 'openrouter' || cfg.imageGenProvider === 'gemini') setImageGenProvider(cfg.imageGenProvider)
      if (cfg.imageGenModel) setImageGenModel(String(cfg.imageGenModel))
      if (cfg.videoGenProvider === 'openrouter' || cfg.videoGenProvider === 'gemini') setVideoGenProvider(cfg.videoGenProvider)
      if (cfg.videoGenModel) setVideoGenModel(String(cfg.videoGenModel))
      if (cfg.musicGenProvider === 'openrouter' || cfg.musicGenProvider === 'gemini') setMusicGenProvider(cfg.musicGenProvider)
      if (cfg.musicGenModel) setMusicGenModel(String(cfg.musicGenModel))
      if (cfg.audioGenProvider === 'openrouter' || cfg.audioGenProvider === 'gemini') setAudioGenProvider(cfg.audioGenProvider)
      if (cfg.audioGenModel) setAudioGenModel(String(cfg.audioGenModel))
      if (cfg.wakeWordEnabled !== undefined) setWakeWordEnabled(Boolean(cfg.wakeWordEnabled))
      if (Array.isArray(cfg.wakeWordPhrases) && cfg.wakeWordPhrases.length > 0) {
        setWakeWordPhrasesText(cfg.wakeWordPhrases.join(', '))
      }
      const rawSens = cfg.wakeWordSensitivity ?? cfg.wake_word_sensitivity
      if (rawSens !== undefined && !Number.isNaN(Number(rawSens))) {
        setWakeWordSensitivity(Math.max(0, Math.min(100, Math.round(Number(rawSens)))))
      }

      // Context Window Limit
      if (cfg.contextWindowLimit) {
        setContextWindowLimit(Number(cfg.contextWindowLimit))
      } else if (cfg.context_window_limit) {
        setContextWindowLimit(Number(cfg.context_window_limit))
      }

      // Instructions
      const inst = cfg.userInstructions || cfg.customInstructions || []
      const i1 = typeof inst[0] === 'string' ? inst[0] : ''
      const i2 = typeof inst[1] === 'string' ? inst[1] : ''
      const i3 = typeof inst[2] === 'string' ? inst[2] : ''
      setInstructions([i1, i2, i3])

      // Permanent Skills
      const pSkills = cfg.permanentSkills || cfg.permanent_skills || []
      const p1 = typeof pSkills[0] === 'string' ? pSkills[0] : ''
      const p2 = typeof pSkills[1] === 'string' ? pSkills[1] : ''
      const p3 = typeof pSkills[2] === 'string' ? pSkills[2] : ''
      setPermanentSkills([p1, p2, p3])

      // Connected Skills
      const cSkills = cfg.connectedSkills || cfg.connected_skills || []
      if (Array.isArray(cSkills)) {
        setConnectedSkills(cSkills)
      }

      // Custom Connected Tools
      const cTools = cfg.customConnectedTools || cfg.custom_connected_tools || []
      if (Array.isArray(cTools)) {
        setCustomConnectedTools(cTools)
      }

      // User Identity & Preferences
      if (cfg.userName || cfg.user_name) {
        setUserName(String(cfg.userName || cfg.user_name))
      }
      if (cfg.userPreferences || cfg.user_preferences) {
        setUserPreferences(String(cfg.userPreferences || cfg.user_preferences))
      }
    } catch (err: any) {
      console.error('Failed to load configuration:', err)
    }
  }

  useEffect(() => {
    loadConfig()
    loadAgentDesktopStatus(false)
  }, [])

  const loadAgentDesktopStatus = async (refresh = false) => {
    setAgentDesktopLoading(true)
    try {
      const ep = refresh ? '/api/agent-desktop/status?refresh=true' : '/api/agent-desktop/status'
      let data: any = null
      if (window.samAPI?.callLabApi) {
        const res = await window.samAPI.callLabApi(ep, 'GET')
        if (res?.success && res?.data) data = res.data
      } else {
        const r = await fetch(`http://127.0.0.1:8000${ep}`)
        if (r.ok) data = await r.json()
      }
      if (data) {
        setAgentDesktopStatus(data)
        if (data.os_key && !refresh) {
          setAgentDesktopOs(data.os_key)
        }
      }
    } catch (err: any) {
      setAgentDesktopFeedback({ type: 'err', text: `Status check failed: ${err?.message || err}` })
    } finally {
      setAgentDesktopLoading(false)
    }
  }

  const handleInstallAgentDesktop = async (method?: string, targetOs?: string) => {
    setAgentDesktopInstalling(true)
    setAgentDesktopFeedback(null)
    const chosenMethod = method || agentDesktopMethod || 'auto'
    const chosenOs = targetOs || agentDesktopOs || 'auto'
    try {
      let data: any = null
      if (window.samAPI?.callLabApi) {
        const res = await window.samAPI.callLabApi('/api/agent-desktop/install', 'POST', {
          method: chosenMethod,
          target_os: chosenOs,
        })
        data = res?.data || res
      } else {
        const r = await fetch('http://127.0.0.1:8000/api/agent-desktop/install', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ method: chosenMethod, target_os: chosenOs }),
        })
        data = await r.json()
      }
      if (data?.status) setAgentDesktopStatus(data.status)
      if (data?.success) {
        setAgentDesktopFeedback({
          type: 'ok',
          text: `Installed vercel-labs/agent-desktop (${data.target_os || chosenOs} / ${data.method}) at ${data.status?.path || 'PATH'}.`,
        })
      } else {
        setAgentDesktopFeedback({
          type: 'err',
          text: data?.error || 'Installation failed. Check npm/brew availability.',
        })
      }
    } catch (err: any) {
      setAgentDesktopFeedback({ type: 'err', text: `Install error: ${err?.message || err}` })
    } finally {
      setAgentDesktopInstalling(false)
    }
  }

  const getActiveModelForProvider = (p: AIProviderId): string => {
    if (p === 'local_gguf') return localModel || localLlmModels[0]?.id || 'local_gguf'
    if (p === 'nvidia') return nvidiaModel
    if (p === 'openrouter') return openrouterModel
    if (p === 'agentrouter') return agentrouterModel
    return geminiModel
  }

  const setActiveModelForProvider = (p: AIProviderId, m: string) => {
    if (p === 'local_gguf') setLocalModel(m)
    else if (p === 'nvidia') setNvidiaModel(m)
    else if (p === 'openrouter') setOpenrouterModel(m)
    else if (p === 'agentrouter') setAgentrouterModel(m)
    else setGeminiModel(m)
  }

  const handleUseLocalLlmForChat = async (modelId: string) => {
    setProvider('local_gguf')
    setActiveKeyId('')
    setLocalModel(modelId)
    setSaveSuccess(null)
    setErrorMessage(null)
    try {
      await fetch('http://127.0.0.1:8765/local-models/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ defaultLlmModelId: modelId }),
      }).catch(() => {})
      if (window.samAPI?.updateConfig) {
        await window.samAPI.updateConfig({
          provider: 'local_gguf',
          model: modelId,
          localModel: modelId,
          activeKeyId: '',
        })
      }
      setSaveSuccess(`SAM Chat switched to Local GGUF model '${modelId}'.`)
      setTimeout(() => setSaveSuccess(null), 3000)
    } catch (err: any) {
      setErrorMessage(err?.message || 'Failed activating local GGUF model')
    }
  }

  const handleActivateKeyAndModel = (prof: ProviderKeyProfile, modelId?: string) => {
    const chosenModel = modelId || prof.models[0] || PROVIDER_META[prof.provider].defaultModels[0]
    setProvider(prof.provider)
    setActiveKeyId(prof.id)
    setActiveModelForProvider(prof.provider, chosenModel)
    if (prof.provider === 'gemini') {
      setGeminiApiKey(prof.apiKey)
    } else if (prof.provider === 'nvidia') {
      setNvidiaApiKey(prof.apiKey)
      if (prof.baseUrl) setNvidiaBaseUrl(prof.baseUrl)
    } else if (prof.provider === 'openrouter') {
      setOpenrouterApiKey(prof.apiKey)
      if (prof.baseUrl) setOpenrouterBaseUrl(prof.baseUrl)
    } else {
      setAgentrouterApiKey(prof.apiKey)
      if (prof.baseUrl) setAgentrouterBaseUrl(prof.baseUrl)
    }
  }

  const handleAddKeyProfile = (targetProv: AIProviderId) => {
    const existingCount = keyProfiles.filter((k) => k.provider === targetProv).length
    const newId = makeProfileId(targetProv)
    const meta = PROVIDER_META[targetProv]
    const defaultModel = getActiveModelForProvider(targetProv) || meta.defaultModels[0]
    const newProfile: ProviderKeyProfile = {
      id: newId,
      provider: targetProv,
      label: `${meta.name} Key #${existingCount + 1}`,
      apiKey: '',
      baseUrl: meta.defaultBaseUrl,
      models: defaultModel ? [defaultModel] : [],
    }
    setKeyProfiles((prev) => [...prev, newProfile])
    if (existingCount === 0 || !keyProfiles.some((k) => k.id === activeKeyId)) {
      setActiveKeyId(newId)
    }
    setRevealedKeys((prev) => ({ ...prev, [newId]: true }))
  }

  const handleUpdateKeyProfile = (id: string, patch: Partial<ProviderKeyProfile>) => {
    setKeyProfiles((prev) =>
      prev.map((kp) => {
        if (kp.id !== id) return kp
        const updated = { ...kp, ...patch }
        if (id === activeKeyId) {
          if (updated.provider === 'gemini') setGeminiApiKey(updated.apiKey)
          else if (updated.provider === 'nvidia') {
            setNvidiaApiKey(updated.apiKey)
            if (updated.baseUrl !== undefined) setNvidiaBaseUrl(updated.baseUrl)
          } else if (updated.provider === 'openrouter') {
            setOpenrouterApiKey(updated.apiKey)
            if (updated.baseUrl !== undefined) setOpenrouterBaseUrl(updated.baseUrl)
          } else {
            setAgentrouterApiKey(updated.apiKey)
            if (updated.baseUrl !== undefined) setAgentrouterBaseUrl(updated.baseUrl)
          }
        }
        return updated
      })
    )
  }

  const handleDeleteKeyProfile = (id: string) => {
    setKeyProfiles((prev) => {
      const next = prev.filter((kp) => kp.id !== id)
      if (activeKeyId === id) {
        const replacement = next.find((kp) => kp.provider === provider) || next[0]
        setActiveKeyId(replacement ? replacement.id : '')
        if (replacement) {
          handleActivateKeyAndModel(replacement)
        }
      }
      return next
    })
    setFailoverSequence((prev) => prev.filter((seq) => seq.keyId !== id))
  }

  const handleAddModelToKey = (keyId: string, rawText: string) => {
    const entries = rawText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    if (entries.length === 0) return

    setKeyProfiles((prev) =>
      prev.map((kp) => {
        if (kp.id !== keyId) return kp
        const merged = [...kp.models]
        for (const m of entries) {
          if (!merged.includes(m)) merged.push(m)
        }
        return { ...kp, models: merged }
      })
    )
    setNewModelInputs((prev) => ({ ...prev, [keyId]: '' }))
  }

  const handleRemoveModelFromKey = (keyId: string, modelId: string) => {
    setKeyProfiles((prev) =>
      prev.map((kp) => {
        if (kp.id !== keyId) return kp
        return { ...kp, models: kp.models.filter((m) => m !== modelId) }
      })
    )
    setFailoverSequence((prev) => prev.filter((seq) => !(seq.keyId === keyId && seq.model === modelId)))
  }

  const handleAddToSequence = (keyId: string, seqProvider: AIProviderId, modelId: string) => {
    if (!modelId.trim()) return
    setFailoverSequence((prev) => {
      if (prev.some((s) => s.keyId === keyId && s.model === modelId)) {
        return prev
      }
      return [
        ...prev,
        {
          id: makeSeqId(),
          keyId,
          provider: seqProvider,
          model: modelId.trim(),
          enabled: true,
        },
      ]
    })
  }

  const handleMoveSequenceItem = (index: number, delta: number) => {
    setFailoverSequence((prev) => {
      const targetIdx = index + delta
      if (targetIdx < 0 || targetIdx >= prev.length) return prev
      const next = [...prev]
      const temp = next[index]
      next[index] = next[targetIdx]
      next[targetIdx] = temp
      return next
    })
  }

  const handleToggleSequenceItem = (id: string) => {
    setFailoverSequence((prev) =>
      prev.map((s) => (s.id === id ? { ...s, enabled: s.enabled === false } : s))
    )
  }

  const handleRemoveSequenceItem = (id: string) => {
    setFailoverSequence((prev) => prev.filter((s) => s.id !== id))
  }

  const handleSave = async () => {
    setSaving(true)
    setSaveSuccess(null)
    setErrorMessage(null)

    try {
      const activeProf =
        keyProfiles.find((k) => k.id === activeKeyId && k.provider === provider) ||
        keyProfiles.find((k) => k.provider === provider)

      const firstFor = (p: AIProviderId) =>
        (activeProf && activeProf.provider === p ? activeProf : keyProfiles.find((k) => k.provider === p))

      const effGeminiKey = (firstFor('gemini')?.apiKey ?? geminiApiKey).trim() || geminiApiKey
      const effGeminiModel =
        (provider === 'gemini' ? geminiModel : firstFor('gemini')?.models?.[0] || geminiModel) || 'gemini-2.5-flash'

      const effNvidiaKey = (firstFor('nvidia')?.apiKey ?? nvidiaApiKey).trim() || nvidiaApiKey
      const effNvidiaUrl = (firstFor('nvidia')?.baseUrl ?? nvidiaBaseUrl).trim() || 'https://integrate.api.nvidia.com/v1'
      const effNvidiaModel =
        (provider === 'nvidia' ? nvidiaModel : firstFor('nvidia')?.models?.[0] || nvidiaModel) || 'meta/llama-3.3-70b-instruct'

      const effOpenrouterKey = (firstFor('openrouter')?.apiKey ?? openrouterApiKey).trim() || openrouterApiKey
      const effOpenrouterUrl = (firstFor('openrouter')?.baseUrl ?? openrouterBaseUrl).trim() || 'https://openrouter.ai/api/v1'
      const effOpenrouterModel =
        (provider === 'openrouter' ? openrouterModel : firstFor('openrouter')?.models?.[0] || openrouterModel) || 'anthropic/claude-3.5-sonnet'

      const effAgentrouterKey = (firstFor('agentrouter')?.apiKey ?? agentrouterApiKey).trim() || agentrouterApiKey
      const effAgentrouterUrl = (firstFor('agentrouter')?.baseUrl ?? agentrouterBaseUrl).trim() || 'https://agentrouter.org/v1/responses'
      const effAgentrouterModel =
        (provider === 'agentrouter' ? agentrouterModel : firstFor('agentrouter')?.models?.[0] || agentrouterModel) || 'gpt-6.1-sol'

      const effLocalModel = localModel || localLlmModels[0]?.id || ''

      const activeModel =
        provider === 'local_gguf'
          ? effLocalModel
          : provider === 'nvidia'
          ? effNvidiaModel
          : provider === 'openrouter'
          ? effOpenrouterModel
          : provider === 'agentrouter'
          ? effAgentrouterModel
          : effGeminiModel

      const activeApiKey =
        provider === 'local_gguf'
          ? 'local'
          : provider === 'nvidia'
          ? effNvidiaKey
          : provider === 'openrouter'
          ? effOpenrouterKey
          : provider === 'agentrouter'
          ? effAgentrouterKey
          : effGeminiKey

      const payload = {
        provider,
        model: activeModel,
        apiKey: activeApiKey,
        activeKeyId: provider === 'local_gguf' ? '' : activeProf?.id || activeKeyId,
        keyProfiles,
        modelFailoverSequence: failoverSequence,
        aiNodesKeyId,
        aiScrapModel,
        aiMindModel,
        localModel: effLocalModel,
        geminiModel: effGeminiModel,
        geminiApiKey: effGeminiKey,
        nvidiaModel: effNvidiaModel,
        nvidiaApiKey: effNvidiaKey,
        nvidiaBaseUrl: effNvidiaUrl,
        openrouterModel: effOpenrouterModel,
        openrouterApiKey: effOpenrouterKey,
        openrouterBaseUrl: effOpenrouterUrl,
        agentrouterModel: effAgentrouterModel,
        agentrouterApiKey: effAgentrouterKey,
        agentrouterBaseUrl: effAgentrouterUrl,
        skillCreationProvider,
        skillCreationModel,
        userInstructions: instructions,
        customInstructions: instructions,
        permanentSkills,
        permanent_skills: permanentSkills,
        connectedSkills,
        connected_skills: connectedSkills,
        customConnectedTools,
        custom_connected_tools: customConnectedTools,
        geminiLiveApiKey,
        geminiLiveModel,
        geminiLiveVoice,
        geminiLiveThinkingLevel,
        geminiLiveVision,
        imageGenProvider,
        imageGenModel,
        videoGenProvider,
        videoGenModel,
        musicGenProvider,
        musicGenModel,
        audioGenProvider,
        audioGenModel,
        wakeWordEnabled,
        wakeWordPhrases: wakeWordPhrasesText
          .split(',')
          .map((p) => p.trim())
          .filter(Boolean),
        wakeWordSensitivity,
        contextWindowLimit,
        context_window_limit: contextWindowLimit,
        userName: userName.trim() || 'Dev',
        user_name: userName.trim() || 'Dev',
        userPreferences: userPreferences.trim(),
        user_preferences: userPreferences.trim(),
      }

      if (window.samAPI?.updateConfig) {
        await window.samAPI.updateConfig(payload)
      }

      setSaveSuccess('Configuration saved to ~/.sam-config.json and active runtime updated!')
      setTimeout(() => setSaveSuccess(null), 4000)
    } catch (err: any) {
      setErrorMessage(`Failed to save configuration: ${err?.message || String(err)}`)
    } finally {
      setSaving(false)
    }
  }

  const handleAddConnectedSkill = () => {
    if (!newSkillName.trim() || !newSkillContent.trim()) return
    const updated = [
      ...connectedSkills,
      {
        name: newSkillName.trim(),
        description: newSkillDesc.trim(),
        content: newSkillContent.trim(),
      },
    ]
    setConnectedSkills(updated)
    setNewSkillName('')
    setNewSkillDesc('')
    setNewSkillContent('')
    setShowAddSkill(false)
  }

  const handleDeleteConnectedSkill = (idx: number) => {
    setConnectedSkills(connectedSkills.filter((_, i) => i !== idx))
  }

  const handleAddCustomTool = () => {
    if (!newToolName.trim() || !newToolSchema.trim()) return
    const updated = [
      ...customConnectedTools,
      {
        name: newToolName.trim(),
        description: newToolDesc.trim(),
        schema: newToolSchema.trim(),
      },
    ]
    setCustomConnectedTools(updated)
    setNewToolName('')
    setNewToolDesc('')
    setNewToolSchema('')
    setShowAddTool(false)
  }

  const handleDeleteCustomTool = (idx: number) => {
    setCustomConnectedTools(customConnectedTools.filter((_, i) => i !== idx))
  }

  const handleClearAllChatAndMemory = async () => {
    setClearingMemory(true)
    setSaveSuccess(null)
    setErrorMessage(null)
    try {
      let res: any = null
      if (window.samAPI?.clearAllChatAndMemory) {
        res = await window.samAPI.clearAllChatAndMemory()
      } else if (window.samAPI?.callLabApi) {
        res = await window.samAPI.callLabApi('/memory/clear-all', 'POST', {})
      }
      if (res?.success || res?.status === 'ok') {
        setSaveSuccess('All chat history, context.md files, and HippoGraph memory have been completely cleared!')
        setClearConfirmModal(false)
        setTimeout(() => setSaveSuccess(null), 5000)
      } else {
        setErrorMessage(res?.error || res?.message || 'Failed to clear chat and memory.')
      }
    } catch (err: any) {
      setErrorMessage(`Failed to clear: ${err?.message || String(err)}`)
    } finally {
      setClearingMemory(false)
    }
  }

  return (
    <div className="h-full flex flex-col bg-[#0B0F19] text-gray-200 overflow-y-auto p-6 space-y-6">
      {/* Header Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-gray-800">
        <div>
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-violet-600 to-cyan-600 flex items-center justify-center shadow-md shadow-violet-600/30">
              <Sliders size={18} className="text-white" />
            </div>
            <h1 className="text-xl font-bold text-white tracking-tight">System Configuration</h1>
            <span className="text-xs px-2.5 py-0.5 rounded-full font-bold bg-violet-950/80 text-violet-400 border border-violet-700/50">
              Developer Laboratory
            </span>
          </div>
          <p className="text-xs text-gray-400 mt-1">
            Configure primary AI models, API keys, persistent user instructions, context thresholds, and tool capabilities.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={loadConfig}
            className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-gray-800/80 hover:bg-gray-700 text-gray-300 text-xs font-semibold border border-gray-700 transition"
            title="Reload saved settings"
          >
            <RotateCcw size={14} />
            <span>Reload</span>
          </button>

          <button
            onClick={handleSave}
            disabled={saving}
            className="flex items-center gap-1.5 px-5 py-2 rounded-lg bg-gradient-to-r from-violet-600 to-fuchsia-600 hover:from-violet-500 hover:to-fuchsia-500 text-white text-xs font-bold shadow-lg shadow-violet-600/30 transition disabled:opacity-50 cursor-pointer"
          >
            <Save size={14} />
            <span>{saving ? 'Saving...' : 'Save & Apply'}</span>
          </button>
        </div>
      </div>

      {/* Notifications */}
      {saveSuccess && (
        <div className="p-3 bg-emerald-950/60 border border-emerald-500/40 rounded-xl flex items-center gap-2.5 text-xs text-emerald-300">
          <CheckCircle2 size={16} className="text-emerald-400 flex-shrink-0" />
          <span>{saveSuccess}</span>
        </div>
      )}

      {errorMessage && (
        <div className="p-3 bg-rose-950/60 border border-rose-500/40 rounded-xl flex items-center gap-2.5 text-xs text-rose-300">
          <AlertTriangle size={16} className="text-rose-400 flex-shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {/* User Identity & User Preferences (Phase 3 Requirement: Always Know Name & Obey Preferences) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Section 1: User Name & Identity */}
        <div className="bg-[#111827]/90 border border-indigo-900/40 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center font-bold">
                <User size={16} />
              </div>
              <div>
                <h2 className="text-sm font-bold text-white">User Identity & Name</h2>
                <p className="text-[11px] text-gray-400">SAM always recognizes and addresses you by this name.</p>
              </div>
            </div>
            <span className="text-[10px] text-indigo-400 font-bold bg-indigo-950/70 px-2.5 py-0.5 rounded-full border border-indigo-800/50">
              IDENTITY
            </span>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-semibold text-gray-300 block">
              Your Name / Preferred Handle
            </label>
            <input
              type="text"
              value={userName}
              onChange={(e) => setUserName(e.target.value)}
              placeholder="e.g. Devash, Dev, Alexander"
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-indigo-500 transition font-medium"
            />
            <p className="text-[11px] text-gray-400">
              Active Name: <span className="text-indigo-400 font-semibold">{userName || 'Dev'}</span>. Formats WhatsApp turns in context.md as: <code className="text-indigo-300 bg-gray-900 px-1.5 py-0.5 rounded border border-gray-800">{userName || 'Dev'} : message</code>
            </p>
          </div>
        </div>

        {/* Section 2: User Preferences & Global Working Style */}
        <div className="bg-[#111827]/90 border border-purple-900/40 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg bg-purple-500/20 text-purple-400 flex items-center justify-center font-bold">
                <Sparkles size={16} />
              </div>
              <div>
                <h2 className="text-sm font-bold text-white">User Preferences & Working Style</h2>
                <p className="text-[11px] text-gray-400">Permanent conventions, rules, and guidelines SAM must obey.</p>
              </div>
            </div>
            <span className="text-[10px] text-purple-400 font-bold bg-purple-950/70 px-2.5 py-0.5 rounded-full border border-purple-800/50">
              PREFERENCES
            </span>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-semibold text-gray-300 block">
              Global Preferences & Directives
            </label>
            <textarea
              rows={3}
              value={userPreferences}
              onChange={(e) => setUserPreferences(e.target.value)}
              placeholder="e.g. Always write clean TypeScript. Prefer terminal tools over GUI automation. Keep direct answers concise."
              className="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-purple-500 transition font-mono leading-relaxed"
            />
            <p className="text-[11px] text-gray-400">
              Embedded permanently in SAM's top-level system instructions across all reasoning turns.
            </p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Card 1: AI Providers, Multi-Key Profiles & Multi-Models */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <Cpu size={16} className="text-violet-400" />
              <div>
                <h2 className="text-sm font-bold text-white">AI Providers, API Keys &amp; Models</h2>
                <p className="text-[11px] text-gray-400">
                  Add multiple keys per provider and assign multiple models to each key.
                </p>
              </div>
            </div>
            <span className="text-[11px] font-mono text-gray-400 uppercase tracking-wider text-right">
              Active: <span className="text-violet-400 font-bold">{provider}</span>
              <span className="block text-[10px] text-emerald-400 truncate max-w-[140px]">
                {getActiveModelForProvider(provider)}
              </span>
            </span>
          </div>

          {/* Provider Selection Tabs */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            {(['gemini', 'nvidia', 'openrouter', 'agentrouter', 'local_gguf'] as AIProviderId[]).map((pId) => {
              const meta = PROVIDER_META[pId]
              const keyCount =
                pId === 'local_gguf'
                  ? localLlmModels.length
                  : keyProfiles.filter((k) => k.provider === pId && k.apiKey.trim().length > 0).length
              const isTab = provider === pId
              const tabColor =
                pId === 'gemini'
                  ? 'bg-violet-600/20 text-violet-300 border-violet-500/60'
                  : pId === 'nvidia'
                  ? 'bg-emerald-600/20 text-emerald-300 border-emerald-500/60'
                  : pId === 'openrouter'
                  ? 'bg-sky-600/20 text-sky-300 border-sky-500/60'
                  : pId === 'local_gguf'
                  ? 'bg-cyan-600/20 text-cyan-300 border-cyan-500/60'
                  : 'bg-amber-600/20 text-amber-300 border-amber-500/60'
              return (
                <button
                  key={pId}
                  type="button"
                  onClick={() => {
                    setProvider(pId)
                    if (pId === 'local_gguf') {
                      setActiveKeyId('')
                      if (!localModel && localLlmModels[0]?.id) {
                        setLocalModel(localLlmModels[0].id)
                      }
                      return
                    }
                    const matching = keyProfiles.find((k) => k.provider === pId)
                    if (matching) {
                      setActiveKeyId(matching.id)
                      if (matching.models.length > 0 && !matching.models.includes(getActiveModelForProvider(pId))) {
                        setActiveModelForProvider(pId, matching.models[0])
                      }
                    }
                  }}
                  className={`flex flex-col items-center justify-center py-2 px-2 rounded-lg text-xs font-bold transition cursor-pointer border ${
                    isTab
                      ? `${tabColor} shadow-xs`
                      : 'bg-gray-800/40 text-gray-400 border-gray-800 hover:text-gray-200 hover:bg-gray-800'
                  }`}
                >
                  <div className="flex items-center gap-1">
                    <span>{meta.badge}</span>
                    <span>{meta.name}</span>
                  </div>
                  <span className="text-[10px] font-mono opacity-75 mt-0.5">
                    {pId === 'local_gguf'
                      ? `${keyCount} ${keyCount === 1 ? 'model' : 'models'}`
                      : `${keyCount} ${keyCount === 1 ? 'key' : 'keys'}`}
                  </span>
                </button>
              )
            })}
          </div>

          {/* Keys & Models List for Active Provider */}
          {provider === 'local_gguf' ? (
            <div className="rounded-xl border border-cyan-800/40 bg-cyan-950/20 p-4 space-y-2.5">
              <div className="text-xs font-bold text-cyan-200">
                Active Provider: Embedded Local GGUF (llama.cpp)
              </div>
              <p className="text-[11px] text-gray-300">
                Runs completely offline using Hugging Face GGUF weights — no API key or Ollama needed. Download &amp; manage Local LLM models in the{' '}
                <span className="font-semibold text-cyan-300">Local Model Configuration</span> section below.
              </p>
              {localLlmModels.length > 0 ? (
                <div className="space-y-1">
                  <label className="text-[10px] font-bold text-gray-400 uppercase block">
                    Selected Local LLM for SAM Chat
                  </label>
                  <select
                    value={localModel || localLlmModels[0]?.id || ''}
                    onChange={(e) => handleUseLocalLlmForChat(e.target.value)}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono cursor-pointer"
                  >
                    {localLlmModels.map((lm) => (
                      <option key={lm.id} value={lm.id}>
                        {lm.label} ({lm.quant})
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="text-[11px] text-amber-300">
                  No Local LLM downloaded yet — download one below to chat offline.
                </div>
              )}
            </div>
          ) : (() => {
            const meta = PROVIDER_META[provider]
            const providerKeys = keyProfiles.filter((k) => k.provider === provider)
            const activeModelNow = getActiveModelForProvider(provider)

            return (
              <div className="space-y-3 pt-1">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider">
                    {meta.name} API Keys ({providerKeys.length})
                  </span>
                  <button
                    type="button"
                    onClick={() => handleAddKeyProfile(provider)}
                    className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-violet-600/20 hover:bg-violet-600/30 border border-violet-500/40 text-violet-300 text-xs font-semibold transition cursor-pointer"
                  >
                    <Plus size={13} />
                    <span>Add {meta.name} API Key</span>
                  </button>
                </div>

                {providerKeys.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-gray-700 bg-gray-900/40 p-4 text-center space-y-2">
                    <p className="text-xs text-gray-400">
                      No API key profile added for {meta.name} yet.
                    </p>
                    <button
                      type="button"
                      onClick={() => handleAddKeyProfile(provider)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition cursor-pointer"
                    >
                      <Plus size={13} />
                      <span>Create First {meta.name} Key</span>
                    </button>
                  </div>
                ) : (
                  <div className="space-y-3 max-h-[520px] overflow-y-auto pr-1">
                    {providerKeys.map((prof) => {
                      const isKeyActive = activeKeyId === prof.id
                      const isRevealed = !!revealedKeys[prof.id]
                      const draftModel = newModelInputs[prof.id] || ''

                      return (
                        <div
                          key={prof.id}
                          className={`rounded-xl border p-3.5 space-y-3 transition ${
                            isKeyActive
                              ? 'bg-gray-900/90 border-violet-500/60 shadow-sm'
                              : 'bg-gray-900/50 border-gray-800 hover:border-gray-700'
                          }`}
                        >
                          {/* Key Profile Header Row */}
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2 flex-1 min-w-0">
                              <Key size={13} className={isKeyActive ? 'text-violet-400 flex-shrink-0' : 'text-gray-500 flex-shrink-0'} />
                              <input
                                type="text"
                                value={prof.label}
                                onChange={(e) => handleUpdateKeyProfile(prof.id, { label: e.target.value })}
                                placeholder={`${meta.name} Key Name`}
                                className="bg-transparent border-b border-transparent focus:border-violet-500 text-xs font-bold text-white focus:outline-none w-full truncate py-0.5"
                              />
                            </div>

                            <div className="flex items-center gap-1.5 flex-shrink-0">
                              {isKeyActive ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[10px] font-bold">
                                  <Check size={10} />
                                  ACTIVE KEY
                                </span>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => handleActivateKeyAndModel(prof, prof.models[0])}
                                  className="px-2 py-0.5 rounded-md bg-gray-800 hover:bg-gray-700 border border-gray-700 text-gray-300 text-[10px] font-semibold cursor-pointer transition"
                                >
                                  Use Key
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => handleDeleteKeyProfile(prof.id)}
                                className="p-1 rounded-md text-gray-500 hover:text-red-400 hover:bg-red-500/10 transition cursor-pointer"
                                title="Remove this API key profile"
                              >
                                <Trash2 size={13} />
                              </button>
                            </div>
                          </div>

                          {/* API Key Input */}
                          <div>
                            <div className="flex items-center justify-between mb-1">
                              <label className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">
                                API Key
                              </label>
                              <button
                                type="button"
                                onClick={() =>
                                  setRevealedKeys((prev) => ({ ...prev, [prof.id]: !isRevealed }))
                                }
                                className="text-[10px] text-gray-400 hover:text-gray-200 flex items-center gap-1 cursor-pointer"
                              >
                                {isRevealed ? <EyeOff size={11} /> : <Eye size={11} />}
                                <span>{isRevealed ? 'Hide' : 'Show'}</span>
                              </button>
                            </div>
                            <input
                              type={isRevealed ? 'text' : 'password'}
                              value={prof.apiKey}
                              onChange={(e) => handleUpdateKeyProfile(prof.id, { apiKey: e.target.value })}
                              placeholder={meta.keyPlaceholder}
                              className="w-full bg-gray-950/80 border border-gray-700/80 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-violet-500 font-mono"
                            />
                          </div>

                          {/* Optional Base URL for OpenAI-compat providers */}
                          {provider !== 'gemini' && (
                            <div>
                              <label className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                                Base URL
                              </label>
                              <input
                                type="text"
                                value={prof.baseUrl || meta.defaultBaseUrl}
                                onChange={(e) => handleUpdateKeyProfile(prof.id, { baseUrl: e.target.value })}
                                placeholder={meta.defaultBaseUrl}
                                className="w-full bg-gray-950/80 border border-gray-800 rounded-lg px-2.5 py-1 text-[11px] text-gray-300 focus:outline-none focus:border-violet-500 font-mono"
                              />
                            </div>
                          )}

                          {/* Models Assigned to This Key */}
                          <div className="pt-1 border-t border-gray-800/80 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">
                                Models for this Key ({prof.models.length})
                              </span>
                              <span className="text-[10px] text-gray-500">
                                Click model to set active • +Seq for failover
                              </span>
                            </div>

                            <div className="flex flex-wrap gap-1.5">
                              {prof.models.map((m) => {
                                const isModelActive = isKeyActive && activeModelNow === m
                                const inSequence = failoverSequence.some(
                                  (s) => s.keyId === prof.id && s.model === m
                                )
                                return (
                                  <div
                                    key={m}
                                    className={`inline-flex items-center gap-1 rounded-lg border pl-2 pr-1 py-1 text-[11px] font-mono transition ${
                                      isModelActive
                                        ? 'bg-emerald-500/15 border-emerald-500/60 text-emerald-200 font-semibold'
                                        : 'bg-gray-950/70 border-gray-700/80 text-gray-300 hover:border-gray-600'
                                    }`}
                                  >
                                    <button
                                      type="button"
                                      onClick={() => handleActivateKeyAndModel(prof, m)}
                                      className="flex items-center gap-1 cursor-pointer text-left"
                                      title="Set as Active Model with this API Key"
                                    >
                                      {isModelActive && (
                                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                                      )}
                                      <span>{m}</span>
                                    </button>

                                    <button
                                      type="button"
                                      onClick={() => handleAddToSequence(prof.id, prof.provider, m)}
                                      disabled={inSequence}
                                      className={`ml-1 px-1.5 py-0.5 rounded text-[9px] font-sans font-bold transition ${
                                        inSequence
                                          ? 'bg-violet-500/20 text-violet-300 border border-violet-500/30 cursor-default'
                                          : 'bg-gray-800 hover:bg-violet-600/30 text-gray-300 hover:text-violet-200 cursor-pointer'
                                      }`}
                                      title={inSequence ? 'Already in Failover Sequence' : 'Add to Failover Sequence'}
                                    >
                                      {inSequence ? 'In Seq' : '+Seq'}
                                    </button>

                                    <button
                                      type="button"
                                      onClick={() => handleRemoveModelFromKey(prof.id, m)}
                                      className="p-0.5 text-gray-500 hover:text-red-400 cursor-pointer"
                                      title="Remove model from this key"
                                    >
                                      <X size={11} />
                                    </button>
                                  </div>
                                )
                              })}
                            </div>

                            {/* Quick Add Preset or Custom Model ID */}
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                              <select
                                value=""
                                onChange={(e) => {
                                  if (e.target.value) {
                                    handleAddModelToKey(prof.id, e.target.value)
                                  }
                                }}
                                className="bg-gray-950/90 border border-gray-800 rounded-lg px-2 py-1.5 text-[11px] text-gray-300 focus:outline-none focus:border-violet-500 font-mono cursor-pointer"
                              >
                                <option value="">+ Quick-add {meta.name} preset...</option>
                                {meta.defaultModels.map((preset) => (
                                  <option key={preset} value={preset}>
                                    {preset}
                                  </option>
                                ))}
                              </select>

                              <div className="flex items-center gap-1">
                                <input
                                  type="text"
                                  value={draftModel}
                                  onChange={(e) =>
                                    setNewModelInputs((prev) => ({ ...prev, [prof.id]: e.target.value }))
                                  }
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      e.preventDefault()
                                      handleAddModelToKey(prof.id, draftModel)
                                    }
                                  }}
                                  placeholder="Custom model ID (e.g. hydrogen)"
                                  className="flex-1 min-w-0 bg-gray-950/90 border border-gray-800 rounded-lg px-2.5 py-1.5 text-[11px] text-white focus:outline-none focus:border-violet-500 font-mono"
                                />
                                <button
                                  type="button"
                                  onClick={() => handleAddModelToKey(prof.id, draftModel)}
                                  className="px-2.5 py-1.5 rounded-lg bg-gray-800 hover:bg-violet-600/30 border border-gray-700 text-xs font-semibold text-gray-200 cursor-pointer transition flex-shrink-0"
                                >
                                  Add
                                </button>
                              </div>
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )
          })()}
        </div>

        {/* Card 2: Ordered Auto-Failover Model Sequence */}
        <div className="bg-[#111827]/90 border border-violet-900/40 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <ListOrdered size={16} className="text-violet-400" />
              <div>
                <h2 className="text-sm font-bold text-white">Model Failover Sequence</h2>
                <p className="text-[11px] text-gray-400">
                  Instant sequential fallback across keys &amp; providers on any AI error.
                </p>
              </div>
            </div>
            <span className="text-[10px] font-mono text-violet-300 bg-violet-950/60 border border-violet-700/40 px-2 py-0.5 rounded-full">
              {failoverSequence.filter((s) => s.enabled !== false).length} active steps
            </span>
          </div>

          <p className="text-xs text-gray-400 leading-relaxed">
            Build your ordered backup chain from any API key &amp; model added on the left. If a model fails, rate-limits, or errors, SAM immediately switches to the next enabled entry below and updates the status bar live.
          </p>

          {/* Picker to Add Any (Key + Model) Pair to Sequence */}
          {(() => {
            const allOptions = keyProfiles.flatMap((kp) =>
              kp.models.map((m) => ({
                value: `${kp.id}:::${kp.provider}:::${m}`,
                label: `[${PROVIDER_META[kp.provider].name} · ${kp.label || kp.id}] ${m}${
                  kp.apiKey.trim() ? '' : ' (no API key yet)'
                }`,
                keyId: kp.id,
                provider: kp.provider,
                model: m,
              }))
            )

            return (
              <div className="flex items-center gap-2">
                <select
                  value={pendingSeqTarget}
                  onChange={(e) => setPendingSeqTarget(e.target.value)}
                  className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-white focus:outline-none focus:border-violet-500 font-mono cursor-pointer"
                >
                  <option value="">Select added Key + Model to append...</option>
                  {allOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => {
                    if (!pendingSeqTarget) return
                    const [kId, provStr, ...rest] = pendingSeqTarget.split(':::')
                    const mod = rest.join(':::')
                    handleAddToSequence(kId, (provStr as AIProviderId) || 'gemini', mod)
                    setPendingSeqTarget('')
                  }}
                  disabled={!pendingSeqTarget}
                  className="px-3 py-2 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-40 text-white text-xs font-bold transition cursor-pointer flex items-center gap-1 flex-shrink-0"
                >
                  <Plus size={14} />
                  <span>Add</span>
                </button>
              </div>
            )
          })()}

          {/* Ordered Sequence List */}
          {failoverSequence.length === 0 ? (
            <div className="rounded-xl border border-dashed border-gray-700 bg-gray-900/40 p-5 text-center space-y-1.5">
              <p className="text-xs text-gray-300 font-medium">
                No failover sequence configured yet.
              </p>
              <p className="text-[11px] text-gray-500">
                Click <span className="font-mono text-violet-300">+Seq</span> on any model chip or choose from the dropdown above to define your failover order.
              </p>
            </div>
          ) : (
            <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
              {failoverSequence.map((entry, idx) => {
                const prof = keyProfiles.find((k) => k.id === entry.keyId)
                const meta = PROVIDER_META[entry.provider]
                const hasValidKey = Boolean(prof?.apiKey?.trim())
                const isEnabled = entry.enabled !== false

                return (
                  <div
                    key={entry.id}
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 transition ${
                      isEnabled
                        ? 'bg-gray-900/90 border-gray-700/80'
                        : 'bg-gray-950/60 border-gray-800/60 opacity-55'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0 flex-1">
                      <span className="w-6 h-6 rounded-md bg-violet-600/20 border border-violet-500/40 text-violet-300 text-[11px] font-bold font-mono flex items-center justify-center flex-shrink-0">
                        {idx + 1}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs">{meta.badge}</span>
                          <span className="text-xs font-bold text-white font-mono truncate">
                            {entry.model}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 text-[10px] text-gray-400 truncate">
                          <span>{meta.name}</span>
                          <span>•</span>
                          <span className="text-gray-300">{prof?.label || 'Missing key profile'}</span>
                          {!hasValidKey && (
                            <span className="text-amber-400 font-semibold">(Key empty)</span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 flex-shrink-0">
                      <button
                        type="button"
                        onClick={() => handleToggleSequenceItem(entry.id)}
                        className={`px-2 py-1 rounded-md text-[10px] font-bold border cursor-pointer transition ${
                          isEnabled
                            ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                            : 'bg-gray-800 border-gray-700 text-gray-400'
                        }`}
                        title={isEnabled ? 'Disable step' : 'Enable step'}
                      >
                        {isEnabled ? 'ON' : 'OFF'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleMoveSequenceItem(idx, -1)}
                        disabled={idx === 0}
                        className="p-1 rounded-md text-gray-400 hover:text-white hover:bg-gray-800 disabled:opacity-30 cursor-pointer transition"
                        title="Move Up"
                      >
                        <ArrowUp size={13} />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleMoveSequenceItem(idx, 1)}
                        disabled={idx === failoverSequence.length - 1}
                        className="p-1 rounded-md text-gray-400 hover:text-white hover:bg-gray-800 disabled:opacity-30 cursor-pointer transition"
                        title="Move Down"
                      >
                        <ArrowDown size={13} />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleRemoveSequenceItem(entry.id)}
                        className="p-1 rounded-md text-gray-500 hover:text-red-400 hover:bg-red-500/10 cursor-pointer transition"
                        title="Remove from sequence"
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        {/* Card 3: AI Nodes (SAM Automations) Default API Key & Per-Node Models */}
        <div className="bg-[#111827]/90 border border-emerald-900/40 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <Sparkles size={16} className="text-emerald-400" />
              <div>
                <h2 className="text-sm font-bold text-white">AI Nodes Key &amp; Models (SAM Automations)</h2>
                <p className="text-[11px] text-gray-400">
                  Dedicated API key profile &amp; default models for AI_Scrap, AI_Mind &amp; Gemini Decision nodes.
                </p>
              </div>
            </div>
          </div>

          <div className="space-y-3">
            <div>
              <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Default API Key for AI Nodes
              </label>
              <select
                value={aiNodesKeyId}
                onChange={(e) => setAiNodesKeyId(e.target.value)}
                className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500 cursor-pointer"
              >
                <option value="">Follow Active Chat Key Profile</option>
                {keyProfiles.map((kp) => (
                  <option key={kp.id} value={kp.id}>
                    [{PROVIDER_META[kp.provider].name}] {kp.label || kp.id}
                    {kp.apiKey.trim() ? '' : ' (no API key yet)'}
                  </option>
                ))}
              </select>
            </div>

            {(() => {
              const allKeyModelOptions = [
                ...keyProfiles.flatMap((kp) =>
                  kp.models.map((m) => ({
                    value: `${kp.id}:::${kp.provider}:::${m}`,
                    label: `[${PROVIDER_META[kp.provider].name} · ${kp.label || kp.id}] ${m}`,
                  }))
                ),
                ...localLlmModels.map((lm) => ({
                  value: `:::local_gguf:::${lm.id}`,
                  label: `[Local GGUF · ${lm.quant}] ${lm.label}`,
                })),
              ]
              const scrapModelOptions = [
                ...allKeyModelOptions,
                ...localExtractorModels.map((em) => ({
                  value: `:::local_gliner:::${em.id}`,
                  label: `[GLiNER Extractor] ${em.label}`,
                })),
              ]
              return (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                      Default AI_Scrap Model (Fast Scraping)
                    </label>
                    <select
                      value={aiScrapModel}
                      onChange={(e) => setAiScrapModel(e.target.value)}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-white font-mono focus:outline-none focus:border-emerald-500 cursor-pointer"
                    >
                      <option value="">Use AI Nodes Key Default</option>
                      {scrapModelOptions.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                      Default AI_Mind Model (Deep Agent)
                    </label>
                    <select
                      value={aiMindModel}
                      onChange={(e) => setAiMindModel(e.target.value)}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-white font-mono focus:outline-none focus:border-emerald-500 cursor-pointer"
                    >
                      <option value="">Use AI Nodes Key Default</option>
                      {allKeyModelOptions.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              )
            })()}
          </div>
        </div>

        {/* Card: Local Model Configuration (Embedded llama.cpp · GGUF + Hugging Face Downloader) */}
        <div className="lg:col-span-2">
          <LocalModelConfigurationCard
            activeProvider={provider}
            activeLocalModel={localModel}
            onUseLocalLlmForChat={handleUseLocalLlmForChat}
            onModelsChanged={(llms, _decs, exts) => {
              setLocalLlmModels(llms)
              setLocalExtractorModels(exts)
            }}
          />
        </div>

        {/* Card: Skill Creation Engine (create_tool_skill) */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <Wrench size={16} className="text-cyan-400" />
              <h2 className="text-sm font-bold text-white">Skill Creation Engine (create_tool_skill)</h2>
            </div>
            <span className="text-[10px] text-cyan-400 font-bold bg-cyan-950/60 px-2.5 py-0.5 rounded-full border border-cyan-800/50">
              Auto SKILL.md
            </span>
          </div>

          <p className="text-xs text-gray-400">
            Select the model used by <code className="text-cyan-300">create_tool_skill [skill_name, tool_name]</code> to synthesize CLI tool schemas (<code className="text-gray-300">--help</code>) and web research into production <code className="text-gray-300">SKILL.md</code> files.
          </p>

          {/* Provider Selection */}
          <div>
            <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1.5">
              Synthesis Provider
            </label>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {[
                { id: 'gemini', label: 'Gemini', icon: '🟣' },
                { id: 'nvidia', label: 'NVIDIA NIM', icon: '🟢' },
                { id: 'openrouter', label: 'OpenRouter', icon: '🌐' },
                { id: 'agentrouter', label: 'AgentRouter', icon: '⚡' },
              ].map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    const prov = p.id as 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter'
                    setSkillCreationProvider(prov)
                    if (prov === 'gemini') setSkillCreationModel('gemini-2.5-flash')
                    else if (prov === 'nvidia') setSkillCreationModel('meta/llama-3.3-70b-instruct')
                    else if (prov === 'openrouter') setSkillCreationModel('anthropic/claude-3.5-sonnet')
                    else if (prov === 'agentrouter') setSkillCreationModel('gpt-6.1-sol')
                  }}
                  className={`flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-xs font-bold transition cursor-pointer border ${
                    skillCreationProvider === p.id
                      ? 'bg-cyan-600/20 text-cyan-300 border-cyan-500 shadow-xs'
                      : 'bg-gray-800/40 text-gray-400 border-gray-800 hover:text-gray-200'
                  }`}
                >
                  <span>{p.icon}</span>
                  <span>{p.label}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Model Selection */}
          <div>
            <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
              Synthesis Model
            </label>
            <select
              value={skillCreationModel}
              onChange={(e) => setSkillCreationModel(e.target.value)}
              className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono mb-2"
            >
              {(skillCreationProvider === 'gemini'
                ? GEMINI_MODELS
                : skillCreationProvider === 'nvidia'
                ? NVIDIA_MODELS
                : skillCreationProvider === 'openrouter'
                ? OPENROUTER_MODELS
                : AGENTROUTER_MODELS
              ).map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={skillCreationModel}
              onChange={(e) => setSkillCreationModel(e.target.value)}
              placeholder="Or enter custom model ID..."
              className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-300 focus:outline-none focus:border-cyan-500 font-mono"
            />
          </div>
        </div>

        {/* Card 2: Context Window & Token Threshold */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <SlidersHorizontal size={16} className="text-cyan-400" />
              <h2 className="text-sm font-bold text-white">Context Window & Auto-Compaction</h2>
            </div>
            <span className="text-xs font-mono font-bold text-cyan-400 bg-cyan-950/60 px-2 py-0.5 rounded-md border border-cyan-800/50">
              {contextWindowLimit.toLocaleString()} tokens
            </span>
          </div>

          <p className="text-xs text-gray-400">
            Defines the maximum token threshold for SAM's active context window before background AI compaction automatically synthesizes prior execution steps.
          </p>

          {/* Quick Presets */}
          <div className="grid grid-cols-4 gap-2 pt-1">
            {[
              { label: '20K', val: 20000, desc: 'Fast' },
              { label: '40K', val: 40000, desc: 'Default' },
              { label: '70K', val: 70000, desc: 'Deep' },
              { label: '100K', val: 100000, desc: 'Ultra' },
            ].map((preset) => (
              <button
                key={preset.val}
                type="button"
                onClick={() => setContextWindowLimit(preset.val)}
                className={`py-2 px-2 rounded-lg text-center cursor-pointer transition border ${
                  contextWindowLimit === preset.val
                    ? 'bg-cyan-600/20 text-cyan-300 border-cyan-500 shadow-xs font-bold'
                    : 'bg-gray-800/40 text-gray-400 border-gray-800 hover:bg-gray-800 hover:text-gray-200'
                }`}
              >
                <div className="text-xs">{preset.label}</div>
                <div className="text-[10px] opacity-70">{preset.desc}</div>
              </button>
            ))}
          </div>

          {/* Range Slider */}
          <div className="pt-2">
            <input
              type="range"
              min={20000}
              max={100000}
              step={5000}
              value={contextWindowLimit}
              onChange={(e) => setContextWindowLimit(Number(e.target.value))}
              className="w-full accent-cyan-500 cursor-pointer"
            />
            <div className="flex justify-between text-[10px] text-gray-500 mt-1 font-mono">
              <span>20,000 (Lean)</span>
              <span>60,000</span>
              <span>100,000 (Maximum Depth)</span>
            </div>
          </div>

          <div className="p-3 bg-gray-900/60 border border-gray-800 rounded-lg text-[11px] text-gray-400 flex items-start gap-2">
            <ShieldCheck size={14} className="text-cyan-400 flex-shrink-0 mt-0.5" />
            <span>
              Compacted contexts preserve all discovered facts, terminal commands, and execution summaries while keeping response latencies ultra-low.
            </span>
          </div>
        </div>

        {/* Card 3: Persistent User Instructions */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4 lg:col-span-2">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <FileText size={16} className="text-amber-400" />
              <h2 className="text-sm font-bold text-white">Persistent User Instructions (Core Rules)</h2>
            </div>
            <span className="text-[10px] text-amber-400 font-bold bg-amber-950/60 px-2.5 py-0.5 rounded-full border border-amber-800/50">
              Always Injected in context.md
            </span>
          </div>

          <p className="text-xs text-gray-400">
            Three dedicated instruction slots that SAM permanently includes in its reasoning prompt on every turn.
          </p>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Instruction Slot 1 (Role & Personality)
              </span>
              <textarea
                value={instructions[0]}
                onChange={(e) => setInstructions([e.target.value, instructions[1], instructions[2]])}
                rows={4}
                placeholder="e.g. Speak concisely, lead with actionable results, never use passive filler words."
                className="w-full bg-gray-900 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500 font-sans"
              />
            </div>

            <div>
              <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Instruction Slot 2 (Workflows & Execution)
              </span>
              <textarea
                value={instructions[1]}
                onChange={(e) => setInstructions([instructions[0], e.target.value, instructions[2]])}
                rows={4}
                placeholder="e.g. Always check package.json or requirements.txt first before scaffolding."
                className="w-full bg-gray-900 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500 font-sans"
              />
            </div>

            <div>
              <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Instruction Slot 3 (Safety & Boundaries)
              </span>
              <textarea
                value={instructions[2]}
                onChange={(e) => setInstructions([instructions[0], instructions[1], e.target.value])}
                rows={4}
                placeholder="e.g. Always ask for permission via ask_user before running destructive terminal commands."
                className="w-full bg-gray-900 border border-gray-800 rounded-lg p-2.5 text-xs text-gray-200 focus:outline-none focus:border-amber-500 font-sans"
              />
            </div>
          </div>
        </div>

        {/* Card: Media Generation Models (Image, Video, Lyria Music, Audio/TTS) */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4 lg:col-span-2">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <Sparkles size={16} className="text-fuchsia-400" />
              <h2 className="text-sm font-bold text-white">Media Generation Models (Image · Video · Lyria Music · Audio/TTS)</h2>
            </div>
            <span className="text-[10px] text-fuchsia-300 font-bold bg-fuchsia-950/60 px-2.5 py-0.5 rounded-full border border-fuchsia-800/50">
              Gemini &amp; OpenRouter
            </span>
          </div>

          <p className="text-xs text-gray-400">
            Choose separate generation models for Image, Video, Music (including <code className="text-fuchsia-300">lyria-3.5</code> / <code className="text-fuchsia-300">lyria-3</code>), and Audio/Voiceover (<code className="text-fuchsia-300">TTS</code>). Uses your configured Gemini or OpenRouter API keys.
          </p>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {[
              {
                key: 'image',
                title: 'Image Generation',
                icon: <Image size={14} className="text-sky-400" />,
                provider: imageGenProvider,
                setProvider: (p: 'gemini' | 'openrouter') => {
                  setImageGenProvider(p)
                  setImageGenModel(IMAGE_GEN_MODELS[p][0])
                },
                model: imageGenModel,
                setModel: setImageGenModel,
                presets: IMAGE_GEN_MODELS,
              },
              {
                key: 'video',
                title: 'Video Generation (Veo / Omni)',
                icon: <Video size={14} className="text-emerald-400" />,
                provider: videoGenProvider,
                setProvider: (p: 'gemini' | 'openrouter') => {
                  setVideoGenProvider(p)
                  setVideoGenModel(VIDEO_GEN_MODELS[p][0])
                },
                model: videoGenModel,
                setModel: setVideoGenModel,
                presets: VIDEO_GEN_MODELS,
              },
              {
                key: 'music',
                title: 'Music Generation (Lyria)',
                icon: <Music size={14} className="text-fuchsia-400" />,
                provider: musicGenProvider,
                setProvider: (p: 'gemini' | 'openrouter') => {
                  setMusicGenProvider(p)
                  setMusicGenModel(MUSIC_GEN_MODELS[p][0])
                },
                model: musicGenModel,
                setModel: setMusicGenModel,
                presets: MUSIC_GEN_MODELS,
              },
              {
                key: 'audio',
                title: 'Audio / Speech (TTS)',
                icon: <Mic size={14} className="text-amber-400" />,
                provider: audioGenProvider,
                setProvider: (p: 'gemini' | 'openrouter') => {
                  setAudioGenProvider(p)
                  setAudioGenModel(AUDIO_GEN_MODELS[p][0])
                },
                model: audioGenModel,
                setModel: setAudioGenModel,
                presets: AUDIO_GEN_MODELS,
              },
            ].map((slot) => (
              <div key={slot.key} className="bg-gray-900/70 border border-gray-800 rounded-xl p-3.5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-white">
                    {slot.icon}
                    <span>{slot.title}</span>
                  </div>
                  <div className="flex items-center gap-1">
                    {(['gemini', 'openrouter'] as const).map((p) => (
                      <button
                        key={p}
                        type="button"
                        onClick={() => slot.setProvider(p)}
                        className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase cursor-pointer border transition ${
                          slot.provider === p
                            ? 'bg-fuchsia-600/25 text-fuchsia-300 border-fuchsia-500/60'
                            : 'bg-gray-800/70 text-gray-400 border-gray-700 hover:text-gray-200'
                        }`}
                      >
                        {p === 'gemini' ? 'Gemini' : 'OpenRouter'}
                      </button>
                    ))}
                  </div>
                </div>

                <select
                  value={slot.presets[slot.provider].includes(slot.model) ? slot.model : '__custom__'}
                  onChange={(e) => {
                    if (e.target.value !== '__custom__') {
                      slot.setModel(e.target.value)
                    }
                  }}
                  className="w-full bg-gray-950 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-fuchsia-500"
                >
                  {slot.presets[slot.provider].map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                  {!slot.presets[slot.provider].includes(slot.model) && (
                    <option value="__custom__">Custom: {slot.model}</option>
                  )}
                </select>

                <input
                  type="text"
                  value={slot.model}
                  onChange={(e) => slot.setModel(e.target.value)}
                  placeholder="Or type custom model ID..."
                  className="w-full bg-gray-950/70 border border-gray-800 rounded-lg px-2.5 py-1 text-[11px] text-gray-300 font-mono focus:outline-none focus:border-fuchsia-500"
                />
              </div>
            ))}
          </div>
        </div>

        {/* Card 4: Gemini Live Voice Bridge */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <Volume2 size={16} className="text-pink-400" />
              <h2 className="text-sm font-bold text-white">Gemini Live Voice Mode (WebSocket &amp; WebRTC)</h2>
            </div>
            <span className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border ${
              WEBRTC_LIVE_MODEL_SET.has(geminiLiveModel.trim().toLowerCase())
                ? 'text-cyan-300 bg-cyan-950/60 border-cyan-700/50'
                : 'text-pink-400 bg-pink-950/60 border-pink-800/50'
            }`}>
              {WEBRTC_LIVE_MODEL_SET.has(geminiLiveModel.trim().toLowerCase())
                ? 'Realtime WebRTC'
                : 'Realtime WebSockets'}
            </span>
          </div>

          <div className="space-y-3">
            <div>
              <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Live Voice Model
              </label>
              <select
                value={LIVE_VOICE_MODELS.includes(geminiLiveModel) ? geminiLiveModel : '__custom__'}
                onChange={(e) => {
                  if (e.target.value !== '__custom__') setGeminiLiveModel(e.target.value)
                }}
                className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500 font-mono mb-1.5"
              >
                {LIVE_VOICE_MODELS.map((m) => (
                  <option key={m} value={m}>
                    {m === 'gemini-4-live'
                      ? 'gemini-4-live (Gemini 4 Live · WebSocket · Affective + Thinking)'
                      : m === 'gemini-3.8-live'
                      ? 'gemini-3.8-live (Gemini 3.8 Live · WebSocket)'
                      : m === 'gemini-live-1'
                      ? 'gemini-live-1 (Gemini Live 1 · WebRTC Interactions API)'
                      : m === 'gemini-live-duplex-1'
                      ? 'gemini-live-duplex-1 (Gemini Live Duplex 1 · WebRTC Full-Duplex)'
                      : m}
                  </option>
                ))}
                {!LIVE_VOICE_MODELS.includes(geminiLiveModel) && (
                  <option value="__custom__">Custom: {geminiLiveModel}</option>
                )}
              </select>
              <input
                type="text"
                value={geminiLiveModel}
                onChange={(e) => setGeminiLiveModel(e.target.value)}
                placeholder="gemini-4-live, gemini-live-1, or gemini-live-duplex-1"
                className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1 text-[11px] text-gray-300 focus:outline-none focus:border-pink-500 font-mono"
              />
            </div>

            <div>
              <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Live Thinking Level (Gemini 4 / 3.8 Live)
              </label>
              <select
                value={geminiLiveThinkingLevel}
                onChange={(e) => setGeminiLiveThinkingLevel(e.target.value)}
                className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500"
              >
                <option value="minimal">minimal (Lowest Latency, Recommended)</option>
                <option value="low">low (Balanced)</option>
                <option value="medium">medium (Deeper Reasoning)</option>
                <option value="high">high (Max Reasoning)</option>
                <option value="off">off (Disable ThinkingConfig)</option>
              </select>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider">
                  Live API Key (Optional Override)
                </label>
                <button
                  type="button"
                  onClick={() => setShowGeminiLiveKey(!showGeminiLiveKey)}
                  className="text-[11px] text-gray-400 hover:text-gray-200 flex items-center gap-1"
                >
                  {showGeminiLiveKey ? <EyeOff size={12} /> : <Eye size={12} />}
                  <span>{showGeminiLiveKey ? 'Hide' : 'Show'}</span>
                </button>
              </div>
              <input
                type={showGeminiLiveKey ? 'text' : 'password'}
                value={geminiLiveApiKey}
                onChange={(e) => setGeminiLiveApiKey(e.target.value)}
                placeholder="Separate key for Live voice (or uses Gemini key)"
                className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500 font-mono"
              />
            </div>

            <div>
              <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                Live Voice Synthesis
              </label>
              <select
                value={geminiLiveVoice}
                onChange={(e) => setGeminiLiveVoice(e.target.value)}
                className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500"
              >
                {['Aoede', 'Puck', 'Charon', 'Kore', 'Fenrir'].map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div className="pt-2 border-t border-gray-800/80 space-y-2.5">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-[11px] font-bold text-gray-300">
                    Hands-Free Voice Wake Word (&quot;Wake up SAM&quot;)
                  </div>
                  <div className="text-[10px] text-gray-400">
                    Automatically opens inline Live Mode with chime when active key profile is ready
                  </div>
                </div>
                <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-gray-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={wakeWordEnabled}
                    onChange={(e) => setWakeWordEnabled(e.target.checked)}
                    className="rounded accent-pink-500"
                  />
                  <span>{wakeWordEnabled ? 'Enabled' : 'Disabled'}</span>
                </label>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider">
                    Voice Wake Sensitivity
                  </label>
                  <span className="text-[11px] font-mono font-bold text-pink-400">{wakeWordSensitivity}%</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={wakeWordSensitivity}
                  onChange={(e) => setWakeWordSensitivity(Number(e.target.value))}
                  className="w-full accent-pink-500 cursor-pointer"
                />
                <div className="flex justify-between text-[10px] text-gray-500 mt-0.5">
                  <span>0% (Noisy room / louder voice)</span>
                  <span>65% Default</span>
                  <span>100% (Whisper / quiet room)</span>
                </div>
              </div>

              <div>
                <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                  Wake Phrases (comma-separated)
                </label>
                <input
                  type="text"
                  value={wakeWordPhrasesText}
                  onChange={(e) => setWakeWordPhrasesText(e.target.value)}
                  placeholder="wake up sam, hey sam"
                  className="w-full bg-gray-900 border border-gray-800 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-pink-500 font-mono"
                />
              </div>

              <div className="text-[10px] text-pink-200/80 bg-pink-950/30 border border-pink-900/40 rounded-lg px-2.5 py-2 leading-relaxed">
                Uses your active Gemini Key Profile (<code>keyProfiles</code> / <code>activeKeyId</code>) automatically with fallback across <code>gemini-3.8-live</code>, <code>gemini-3.1-flash-live-preview</code>, and <code>gemini-2.5-flash-native-audio-latest</code>. Leave Live API Key blank to use your active Gemini key profile.
              </div>
            </div>
          </div>
        </div>

        {/* Card 5: Custom Connected Skills & Tools */}
        <div className="bg-[#111827]/90 border border-gray-800 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-gray-800">
            <div className="flex items-center gap-2">
              <BookOpen size={16} className="text-blue-400" />
              <h2 className="text-sm font-bold text-white">Skills & Dynamic Tool Registry</h2>
            </div>
            <span className="text-[10px] text-blue-400 font-bold bg-blue-950/60 px-2 py-0.5 rounded-full border border-blue-800/50">
              {connectedSkills.length} Skills / {customConnectedTools.length} Tools
            </span>
          </div>

          <p className="text-xs text-gray-400">
            Connected skills and custom tools loaded dynamically on demand when requested by SAM via <code className="text-blue-300">load_skill</code> or written via <code className="text-blue-300">write_skill</code>.
          </p>

          {/* Connected Skills List */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-gray-300">Saved Skills</span>
              <button
                type="button"
                onClick={() => setShowAddSkill(!showAddSkill)}
                className="text-xs text-blue-400 hover:text-blue-300 flex items-center gap-1 font-semibold"
              >
                <Plus size={13} />
                <span>Add Skill</span>
              </button>
            </div>

            {showAddSkill && (
              <div className="p-3 bg-gray-900 border border-blue-900/60 rounded-lg space-y-2">
                <input
                  type="text"
                  placeholder="Skill Name (e.g. deploy_nextjs)"
                  value={newSkillName}
                  onChange={(e) => setNewSkillName(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2.5 py-1 text-xs text-white"
                />
                <input
                  type="text"
                  placeholder="Description (short)"
                  value={newSkillDesc}
                  onChange={(e) => setNewSkillDesc(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2.5 py-1 text-xs text-white"
                />
                <textarea
                  placeholder="Skill procedure / instructions..."
                  value={newSkillContent}
                  onChange={(e) => setNewSkillContent(e.target.value)}
                  rows={3}
                  className="w-full bg-gray-800 border border-gray-700 rounded px-2.5 py-1 text-xs text-white font-mono"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowAddSkill(false)}
                    className="px-2.5 py-1 text-xs text-gray-400 hover:text-gray-200"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={handleAddConnectedSkill}
                    className="px-3 py-1 bg-blue-600 hover:bg-blue-500 text-white rounded text-xs font-bold"
                  >
                    Save Skill
                  </button>
                </div>
              </div>
            )}

            {connectedSkills.length === 0 ? (
              <div className="p-3 bg-gray-900/40 rounded-lg text-center text-xs text-gray-500">
                No custom connected skills registered yet.
              </div>
            ) : (
              <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                {connectedSkills.map((s, idx) => (
                  <div
                    key={idx}
                    className="p-2 bg-gray-900 border border-gray-800 rounded-lg flex items-center justify-between text-xs"
                  >
                    <div className="flex flex-col truncate pr-2">
                      <span className="font-bold text-blue-300 font-mono">{s.name}</span>
                      <span className="text-[10px] text-gray-400 truncate">{s.description || 'No description'}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeleteConnectedSkill(idx)}
                      className="text-gray-500 hover:text-rose-400 p-1"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Computer Use: vercel-labs/agent-desktop */}
      {(() => {
        const hostOsKey = agentDesktopStatus?.os_key || 'linux'
        const osProfiles = agentDesktopStatus?.os_profiles || {
          windows: {
            id: 'windows',
            label: 'Windows',
            methods: [
              { id: 'npm', label: 'npm (Recommended)', command: 'npm install -g agent-desktop' },
              { id: 'npm_rebuild', label: 'npm + Rebuild Native Helper', command: 'npm install -g agent-desktop && npm rebuild -g agent-desktop' },
              { id: 'manual', label: 'GitHub Releases (.zip)', command: 'https://github.com/vercel-labs/agent-desktop/releases' },
            ],
            prereqs: 'Node.js (npm) on PATH. Uses Windows UI Automation.',
            verify_command: 'agent-desktop status',
            permissions_command: 'agent-desktop permissions --guide',
            notes: 'Ensure %APPDATA%\\npm is in your Windows PATH.',
          },
          linux: {
            id: 'linux',
            label: 'Linux',
            methods: [
              { id: 'npm', label: 'npm (Recommended)', command: 'npm install -g agent-desktop' },
              { id: 'brew', label: 'Homebrew (Linuxbrew)', command: 'brew install agent-desktop' },
              { id: 'manual', label: 'GitHub Releases (.tar.gz)', command: 'https://github.com/vercel-labs/agent-desktop/releases' },
            ],
            prereqs: 'Node.js (npm) or Homebrew, plus libatspi2.0-0.',
            verify_command: 'agent-desktop status',
            permissions_command: 'agent-desktop permissions --guide',
            notes: 'On Ubuntu/Debian, install libatspi2.0-0 if snapshots return empty windows.',
          },
          macos: {
            id: 'macos',
            label: 'macOS',
            methods: [
              { id: 'brew', label: 'Homebrew (Recommended)', command: 'brew install agent-desktop' },
              { id: 'npm', label: 'npm Global', command: 'npm install -g agent-desktop' },
              { id: 'manual', label: 'GitHub Releases (.tar.gz)', command: 'https://github.com/vercel-labs/agent-desktop/releases' },
            ],
            prereqs: 'Homebrew or Node.js (npm), plus Accessibility permission.',
            verify_command: 'agent-desktop status',
            permissions_command: 'agent-desktop permissions --guide',
            notes: 'Run agent-desktop permissions --guide once to enable Accessibility access.',
          },
        }
        const selectedProfile = osProfiles[agentDesktopOs] || osProfiles[hostOsKey] || osProfiles.linux
        const methods = selectedProfile?.methods || []
        const selectedMethodObj =
          methods.find((m) => m.id === agentDesktopMethod) || methods[0]
        const isCurrentHost = agentDesktopOs === hostOsKey

        return (
          <div className="bg-[#111827]/90 rounded-xl border border-gray-800 p-5 space-y-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-gray-800">
              <div className="flex items-center gap-2.5">
                <div className="w-7 h-7 rounded-lg bg-cyan-500/20 text-cyan-300 flex items-center justify-center">
                  <Terminal size={15} />
                </div>
                <div>
                  <h2 className="text-sm font-bold text-white">Computer Use (vercel-labs/agent-desktop)</h2>
                  <p className="text-[11px] text-gray-400">
                    Cross-platform accessibility-tree desktop CLI for Windows, Linux, and macOS (detected host: <span className="font-mono text-cyan-300">{osProfiles[hostOsKey]?.label || hostOsKey}</span>).
                  </p>
                </div>
              </div>
              <span
                className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border flex items-center gap-1 ${
                  agentDesktopStatus?.installed
                    ? 'bg-emerald-950/70 text-emerald-300 border-emerald-700/60'
                    : 'bg-amber-950/70 text-amber-300 border-amber-700/60'
                }`}
              >
                {agentDesktopStatus?.installed ? (
                  <>
                    <CheckCircle2 size={11} />
                    <span>Installed {agentDesktopStatus.version ? `(${agentDesktopStatus.version})` : ''}</span>
                  </>
                ) : (
                  <>
                    <AlertTriangle size={11} />
                    <span>{agentDesktopLoading ? 'Checking...' : 'Not Installed'}</span>
                  </>
                )}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                  Target Operating System
                </label>
                <div className="flex gap-1.5">
                  {(['windows', 'linux', 'macos'] as const).map((osId) => (
                    <button
                      key={osId}
                      type="button"
                      onClick={() => {
                        setAgentDesktopOs(osId)
                        setAgentDesktopMethod('auto')
                        setAgentDesktopFeedback(null)
                      }}
                      className={`flex-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                        agentDesktopOs === osId
                          ? 'bg-cyan-600/30 border-cyan-500 text-cyan-200'
                          : 'bg-gray-900 border-gray-800 text-gray-400 hover:text-gray-200'
                      }`}
                    >
                      {osProfiles[osId]?.label || osId}
                      {osId === hostOsKey ? ' •' : ''}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="text-[11px] font-bold text-gray-400 uppercase tracking-wider block mb-1">
                  Install Method
                </label>
                <select
                  value={agentDesktopMethod}
                  onChange={(e) => setAgentDesktopMethod(e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-cyan-500"
                >
                  <option value="auto">Auto (Recommended for {selectedProfile.label})</option>
                  {methods.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-gray-900/70 p-4 rounded-lg border border-gray-800">
              <div className="text-xs text-gray-300 space-y-1.5 min-w-0">
                <div className="font-mono text-[11px] text-cyan-200 bg-gray-950/80 border border-gray-800 rounded px-2.5 py-1.5 break-all">
                  {selectedMethodObj?.command || 'npm install -g agent-desktop'}
                </div>
                <div className="text-[11px] text-gray-400">
                  <span className="font-semibold text-gray-300">Prerequisites:</span> {selectedProfile.prereqs}
                </div>
                <div className="text-[10px] text-gray-500">
                  {selectedProfile.notes} Verify: <code className="font-mono">{selectedProfile.verify_command}</code> · Permissions: <code className="font-mono">{selectedProfile.permissions_command}</code>
                </div>
                {agentDesktopStatus?.installed && (
                  <div className="text-[10px] font-mono text-emerald-300 truncate">
                    Active path: {agentDesktopStatus.path}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2 flex-shrink-0">
                <button
                  type="button"
                  onClick={() => loadAgentDesktopStatus(true)}
                  disabled={agentDesktopLoading || agentDesktopInstalling}
                  className="px-3 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 text-xs font-semibold transition flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw size={13} className={agentDesktopLoading ? 'animate-spin' : ''} />
                  <span>Refresh</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (!isCurrentHost || agentDesktopMethod === 'manual') {
                      navigator.clipboard?.writeText(selectedMethodObj?.command || 'npm install -g agent-desktop').catch(() => {})
                      setAgentDesktopFeedback({
                        type: 'ok',
                        text: `Copied ${selectedProfile.label} command: ${selectedMethodObj?.command || 'npm install -g agent-desktop'}`,
                      })
                      return
                    }
                    handleInstallAgentDesktop(agentDesktopMethod, agentDesktopOs)
                  }}
                  disabled={agentDesktopInstalling}
                  className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white font-bold text-xs shadow-md shadow-cyan-900/40 transition flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <Download size={13} />
                  <span>
                    {agentDesktopInstalling
                      ? 'Installing...'
                      : !isCurrentHost || agentDesktopMethod === 'manual'
                      ? `Copy ${selectedProfile.label} Command`
                      : agentDesktopStatus?.installed
                      ? `Reinstall (${selectedProfile.label})`
                      : `Install on ${selectedProfile.label}`}
                  </span>
                </button>
              </div>
            </div>

            {agentDesktopFeedback && (
              <div
                className={`text-xs px-3 py-2 rounded-lg border font-mono break-all ${
                  agentDesktopFeedback.type === 'ok'
                    ? 'bg-emerald-950/50 border-emerald-700/50 text-emerald-300'
                    : 'bg-red-950/50 border-red-700/50 text-red-300'
                }`}
              >
                {agentDesktopFeedback.text}
              </div>
            )}
          </div>
        )
      })()}

      {/* Danger Zone: Complete Chat & HippoGraph Memory Wipe */}
      <div className="bg-red-950/20 rounded-xl border border-red-900/50 p-5 space-y-4 shadow-lg">
        <div className="flex items-center justify-between pb-3 border-b border-red-900/40">
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg bg-red-500/20 text-red-400 flex items-center justify-center font-bold">
              <Trash2 size={16} />
            </div>
            <div>
              <h2 className="text-sm font-bold text-red-300">Danger Zone: Complete Memory & Chat Wipe</h2>
              <p className="text-[11px] text-red-400/80">Completely clear all active session chats, history files, and HippoGraph episodic graph memories.</p>
            </div>
          </div>
          <span className="text-[10px] text-red-400 font-bold bg-red-950/80 px-2.5 py-0.5 rounded-full border border-red-800/60">
            IRREVERSIBLE
          </span>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-red-950/30 p-4 rounded-lg border border-red-900/30">
          <div className="text-xs text-red-200/90 space-y-1">
            <div className="font-semibold text-red-200">Wipe Chat History & HippoGraph Memory</div>
            <div className="text-[11px] text-red-300/70">
              Resets active <code className="bg-red-950/60 px-1 py-0.5 rounded font-mono">context.md</code>, <code className="bg-red-950/60 px-1 py-0.5 rounded font-mono">chats.json</code>, all 3 rotation history files, and deletes all episodic graph nodes, edges, and chat messages in SQLite.
            </div>
          </div>
          <button
            onClick={() => setClearConfirmModal(true)}
            disabled={clearingMemory}
            className="flex-shrink-0 px-4 py-2.5 rounded-lg bg-red-600 hover:bg-red-500 text-white font-bold text-xs shadow-md shadow-red-900/40 transition flex items-center gap-2 cursor-pointer disabled:opacity-50"
          >
            <Trash2 size={14} />
            <span>{clearingMemory ? 'Wiping Everything...' : 'Clear All Chat & HippoGraph Memory'}</span>
          </button>
        </div>
      </div>

      {/* Confirmation Modal for Clearing Memory & Chat */}
      {clearConfirmModal && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#111827] border border-red-700/60 rounded-2xl max-w-md w-full p-6 shadow-2xl space-y-4 animate-in fade-in zoom-in duration-200">
            <div className="flex items-center justify-between pb-3 border-b border-gray-800">
              <div className="flex items-center gap-2.5 text-red-400">
                <AlertTriangle size={20} />
                <h3 className="font-bold text-sm text-white">Confirm Complete Memory Wipe</h3>
              </div>
              <button
                onClick={() => setClearConfirmModal(false)}
                className="text-gray-400 hover:text-white p-1 rounded-lg"
              >
                <X size={16} />
              </button>
            </div>

            <p className="text-xs text-gray-300 leading-relaxed">
              Are you sure you want to permanently clear <strong className="text-red-400">all chat history</strong> and <strong className="text-red-400">HippoGraph memory</strong>?
            </p>

            <ul className="text-[11px] text-gray-400 space-y-1 bg-gray-900/80 p-3 rounded-lg border border-gray-800 font-mono">
              <li>• context.md and 3 rotation history files will be wiped</li>
              <li>• chats.json and feed.json will be reset</li>
              <li>• All episodic graph nodes, episodes & edges will be dropped</li>
              <li>• Procedural memories will be cleared</li>
            </ul>

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setClearConfirmModal(false)}
                disabled={clearingMemory}
                className="px-4 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 text-xs font-semibold transition"
              >
                Cancel
              </button>
              <button
                onClick={handleClearAllChatAndMemory}
                disabled={clearingMemory}
                className="px-4 py-2 rounded-lg bg-red-600 hover:bg-red-500 text-white text-xs font-bold shadow-lg shadow-red-900/50 transition flex items-center gap-1.5"
              >
                <Trash2 size={13} />
                <span>{clearingMemory ? 'Wiping...' : 'Yes, Wipe Everything'}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
