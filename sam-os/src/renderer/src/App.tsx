import React, { useState, useEffect, useCallback, useRef } from 'react'
import Header from './components/Header'
import ChatFeed from './components/ChatFeed'
import InputBar from './components/InputBar'
import HistoryDrawer from './components/HistoryDrawer'
import SchedulerBar from './components/SchedulerBar'
import ImplementationPlanCard from './components/ImplementationPlanCard'
import SubagentPreviewCard from './components/SubagentPreviewCard'
import { AskUserCard } from './components/AskUserCard'
import { SubagentTeamPanel } from './components/automations/SubagentTeamPanel'
import ThinkingLogo from './components/ThinkingLogo'
import { AccessStateView } from './components/AccessLockScreen'
import ArtifactViewerPanel, { ArtifactSelectionQuote } from './components/ArtifactViewerPanel'
import { LiveVoiceProvider, useLiveVoice } from './context/LiveVoiceContext'
import { ChatMessage, ExecutionStep, TimerItem, AlarmItem, SubagentLiveTrace } from './types'
import { cleanMessageText } from './utils/cleanMessage'
import { useSamTheme } from './utils/samTheme'

const WELCOME_PROMPTS = [
  'Where should we start?',
  'What would you like to automate today?',
  'Ready when you are.',
  'What are we building next?',
  'How can SAM help right now?',
  'Pick a task, workflow, or tab to begin.',
  'What should we tackle first?',
  "Let's get something done.",
]

const WELCOME_SUGGESTION_CHIPS = [
  'Search the web for something',
  'Summarize an open tab',
  'Open the Laboratory',
]

function normalizeUniqueMessages(list: ChatMessage[]): ChatMessage[] {
  const out: ChatMessage[] = []
  const seenIds = new Set<string>()
  for (let i = 0; i < list.length; i++) {
    const msg = list[i]
    if (!msg) continue
    const prev = out[out.length - 1]
    // Collapse consecutive duplicate stop cards (from prior duplicate-key bugs)
    if (
      prev &&
      msg.id === prev.id &&
      typeof msg.text === 'string' &&
      msg.text === prev.text &&
      (msg.steps?.length || 0) === (prev.steps?.length || 0)
    ) {
      continue
    }
    let nextId = msg.id || `msg-${i}-${Date.now()}`
    if (seenIds.has(nextId)) {
      nextId = `${nextId}-dup-${i}`
    }
    seenIds.add(nextId)
    out.push(nextId === msg.id ? msg : { ...msg, id: nextId })
  }
  return out
}

function appendUniqueMessage(prev: ChatMessage[], msg: ChatMessage): ChatMessage[] {
  if (prev.some((m) => m.id === msg.id)) {
    return prev
  }
  return [...prev, msg]
}

const AppInner: React.FC = () => {
  const live = useLiveVoice()
  const { theme, preference: themePreference, setTheme } = useSamTheme()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [welcomeSeed, setWelcomeSeed] = useState<number>(() =>
    Math.floor(Math.random() * WELCOME_PROMPTS.length)
  )
  const [accessState, setAccessState] = useState<AccessStateView>(() =>
    typeof window !== 'undefined' && window.samAPI?.getAccessState
      ? { status: 'checking', reason: 'checking', message: 'Verifying SAM OS access...' }
      : { status: 'unlocked' }
  )
  const [authActionBusy, setAuthActionBusy] = useState(false)
  const [isHistoryOpen, setIsHistoryOpen] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [currentStatus, setCurrentStatus] = useState<string | null>(null)
  const [liveStatusHistory, setLiveStatusHistory] = useState<string[]>([])
  const [liveModelThoughts, setLiveModelThoughts] = useState<string[]>([])
  const [liveSubagentTraces, setLiveSubagentTraces] = useState<SubagentLiveTrace[]>([])
  const [liveSteps, setLiveSteps] = useState<ExecutionStep[]>([])
  const [activeProvider, setActiveProvider] = useState<'gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'local_gguf'>('gemini')
  const [activeModel, setActiveModel] = useState<string>('gemini-2.5-flash')
  const [activeKeyLabel, setActiveKeyLabel] = useState<string>('')
  const [dismissedPlanKey, setDismissedPlanKey] = useState<string>('')
  const [dismissedDraftKey, setDismissedDraftKey] = useState<string>('')
  const [mainSection, setMainSection] = useState<'chat' | 'team_room'>('chat')
  const isLiveMode = live.isLiveOpen
  const [activeChatId, setActiveChatId] = useState<string>('')
  const [activeTimers, setActiveTimers] = useState<TimerItem[]>([])
  const [activeAlarms, setActiveAlarms] = useState<AlarmItem[]>([])
  const [openArtifactPath, setOpenArtifactPath] = useState<string>('')
  const [recentArtifacts, setRecentArtifacts] = useState<string[]>([])
  const [artifactQuote, setArtifactQuote] = useState<ArtifactSelectionQuote | null>(null)
  const hasLoadedChatRef = useRef<boolean>(false)
  const isSwitchingChatRef = useRef<boolean>(false)
  const messagesOwnerChatIdRef = useRef<string>('')
  const autoSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const chatEpochRef = useRef<number>(0)
  const activeStreamSeqRef = useRef<number>(0)
  const isStreamAbortedRef = useRef<boolean>(false)
  const isChatTransitioningRef = useRef<boolean>(false)
  const msgSeqRef = useRef<number>(0)
  const currentResponseIdRef = useRef<string>('')
  const currentStepsRef = useRef<ExecutionStep[]>([])
  const statusHistoryRef = useRef<string[]>([])
  const modelThoughtsRef = useRef<string[]>([])
  const subagentTracesRef = useRef<Record<string, SubagentLiveTrace>>({})
  const requestStartTimeRef = useRef<number>(0)
  const lastPromptRef = useRef<string>('')
  const isLoadingRef = useRef<boolean>(false)
  const stopRecordedRef = useRef<boolean>(false)
  const claimingWakeupsRef = useRef<boolean>(false)
  const handleSendMessageRef = useRef<
    (text: string, options?: { hideUserMessage?: boolean; backendPromptOverride?: string }) => void
  >(() => {})
  const refreshSchedulerRef = useRef<() => Promise<void>>(async () => {})

  const nextMsgId = useCallback((prefix: string): string => {
    msgSeqRef.current += 1
    return `${prefix}-${Date.now()}-${msgSeqRef.current}-${Math.random().toString(36).slice(2, 6)}`
  }, [])

  const cancelPendingAutoSave = useCallback(() => {
    if (autoSaveTimerRef.current) {
      clearTimeout(autoSaveTimerRef.current)
      autoSaveTimerRef.current = null
    }
  }, [])

  const applyConfigState = useCallback((cfg: any) => {
    if (!cfg || typeof cfg !== 'object') return
    let prov: 'gemini' | 'nvidia' | 'openrouter' | 'agentrouter' | 'local_gguf' = 'gemini'
    if (cfg.provider) {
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
    setActiveProvider(prov)

    const mdl =
      cfg.model ||
      (prov === 'nvidia'
        ? cfg.nvidiaModel || 'meta/llama-3.3-70b-instruct'
        : prov === 'openrouter'
        ? cfg.openrouterModel || 'anthropic/claude-3.5-sonnet'
        : prov === 'agentrouter'
        ? cfg.agentrouterModel || 'gpt-6.1-sol'
        : cfg.geminiModel || 'gemini-2.5-flash')
    setActiveModel(mdl)

    let kLabel = cfg.activeKeyLabel || ''
    if (!kLabel && cfg.activeKeyId && Array.isArray(cfg.keyProfiles)) {
      const match = cfg.keyProfiles.find((k: any) => k?.id === cfg.activeKeyId)
      if (match?.label) kLabel = match.label
    }
    setActiveKeyLabel(kLabel)
  }, [])

  const refreshConfig = useCallback(() => {
    if (window.samAPI?.getConfig) {
      window.samAPI
        .getConfig()
        .then((res: any) => {
          const cfg = res?.config || res || {}
          applyConfigState(cfg)
        })
        .catch(() => {})
    }
  }, [applyConfigState])

  const buildMessagesFromSession = useCallback((rawList: any[]): ChatMessage[] => {
    if (!Array.isArray(rawList) || rawList.length === 0) {
      return []
    }
    const loaded: ChatMessage[] = rawList
      .filter((c: any) => c && c.id !== 'greeting-1')
      .map((c: any, idx: number) => ({
        id: c.id || `hist-${idx}-${c.timestamp || Date.now()}`,
        role: c.role === 'user' ? ('user' as const) : ('sam' as const),
        text: cleanMessageText(c.text || ''),
        timestamp: new Date(c.timestamp || Date.now()),
        steps: c.steps || [],
        statusHistory: c.statusHistory || c.thought_history || undefined,
        thinkingDuration: c.thinkingDuration || c.duration || undefined,
        isError: Boolean(c.isError),
        retryable: Boolean(c.retryable),
        retryPrompt: c.retryPrompt,
      }))
    return normalizeUniqueMessages(loaded)
  }, [])

  const loadPreviousChats = useCallback(async () => {
    try {
      if (!window.samAPI?.callLabApi) return
      cancelPendingAutoSave()
      const res = await window.samAPI.callLabApi('/chats/history', 'GET')
      const nextCid = res?.data?.active_chat_id ? String(res.data.active_chat_id) : ''
      const chatList = res?.data?.chats || res?.data?.messages || res?.data?.history || []
      isSwitchingChatRef.current = true
      messagesOwnerChatIdRef.current = nextCid
      if (nextCid) {
        setActiveChatId(nextCid)
        live.refreshActivePlan(nextCid)
      } else {
        live.setActivePlan(null)
      }
      setMessages(buildMessagesFromSession(chatList))
      hasLoadedChatRef.current = true
    } catch (err) {
      console.error('Failed to load previous chats:', err)
      hasLoadedChatRef.current = true
    }
  }, [buildMessagesFromSession, cancelPendingAutoSave])

  // Persist active chat messages (preserving steps and reasoning timeline) once idle
  useEffect(() => {
    cancelPendingAutoSave()
    if (!hasLoadedChatRef.current || !activeChatId || isLoading) return
    // Never allow messages owned by another chat thread to overwrite activeChatId
    if (messagesOwnerChatIdRef.current !== activeChatId) return
    if (isSwitchingChatRef.current) {
      isSwitchingChatRef.current = false
      return
    }
    const saveTargetChatId = activeChatId
    const timer = setTimeout(() => {
      autoSaveTimerRef.current = null
      if (!window.samAPI?.callLabApi || !saveTargetChatId) return
      if (messagesOwnerChatIdRef.current !== saveTargetChatId) return
      const serializable = messages
        .filter((m) => m.id !== 'greeting-1')
        .map((m) => ({
          ...m,
          timestamp: m.timestamp instanceof Date ? m.timestamp.getTime() : m.timestamp,
        }))
      window.samAPI
        .callLabApi(`/chats/sessions/${encodeURIComponent(saveTargetChatId)}/messages`, 'POST', {
          messages: serializable,
        })
        .catch((err) => console.error('Failed to save chat messages:', err))
    }, 250)
    autoSaveTimerRef.current = timer
    return () => {
      clearTimeout(timer)
      if (autoSaveTimerRef.current === timer) {
        autoSaveTimerRef.current = null
      }
    }
  }, [messages, activeChatId, isLoading, cancelPendingAutoSave])

  const resetStreamingUiState = useCallback(() => {
    currentResponseIdRef.current = ''
    currentStepsRef.current = []
    statusHistoryRef.current = []
    modelThoughtsRef.current = []
    subagentTracesRef.current = {}
    requestStartTimeRef.current = 0
    isLoadingRef.current = false
    setIsLoading(false)
    setCurrentStatus(null)
    setLiveSteps([])
    setLiveStatusHistory([])
    setLiveModelThoughts([])
    setLiveSubagentTraces([])
  }, [])

  const handleNewChat = useCallback(async () => {
    if (isChatTransitioningRef.current) return
    isChatTransitioningRef.current = true
    try {
      const prevOwnerChatId = messagesOwnerChatIdRef.current || activeChatId
      const prevMessages = messages
      cancelPendingAutoSave()
      chatEpochRef.current += 1
      activeStreamSeqRef.current += 1
      isStreamAbortedRef.current = true
      stopRecordedRef.current = true

      if (isLoadingRef.current && window.samAPI?.stopGeneration) {
        await window.samAPI.stopGeneration(true)
      }
      if (
        window.samAPI?.callLabApi &&
        prevOwnerChatId &&
        prevMessages.some((m) => m.id !== 'greeting-1')
      ) {
        const serializable = prevMessages
          .filter((m) => m.id !== 'greeting-1')
          .map((m) => ({
            ...m,
            timestamp: m.timestamp instanceof Date ? m.timestamp.getTime() : m.timestamp,
          }))
        await window.samAPI
          .callLabApi(`/chats/sessions/${encodeURIComponent(prevOwnerChatId)}/messages`, 'POST', {
            messages: serializable,
          })
          .catch(() => {})
      }
      resetStreamingUiState()
      if (!window.samAPI?.callLabApi) {
        isSwitchingChatRef.current = true
        messagesOwnerChatIdRef.current = ''
        setWelcomeSeed((prev) => (prev + 1 + Math.floor(Math.random() * 3)) % WELCOME_PROMPTS.length)
        setMessages([])
        return
      }
      const res = await window.samAPI.callLabApi('/chats/sessions/new', 'POST', { title: 'New Chat' })
      const nextCid = res?.data?.active_chat_id ? String(res.data.active_chat_id) : ''
      cancelPendingAutoSave()
      isSwitchingChatRef.current = true
      hasLoadedChatRef.current = true
      messagesOwnerChatIdRef.current = nextCid
      if (nextCid) {
        setActiveChatId(nextCid)
      }
      setWelcomeSeed((prev) => (prev + 1 + Math.floor(Math.random() * 3)) % WELCOME_PROMPTS.length)
      setMessages([])
      live.setActivePlan(null)
    } catch (err) {
      console.error('Failed to start new chat:', err)
    } finally {
      isChatTransitioningRef.current = false
    }
  }, [activeChatId, cancelPendingAutoSave, messages, resetStreamingUiState])

  const handleSelectChatSession = useCallback(
    async (chatId: string) => {
      if (!chatId || !window.samAPI?.callLabApi) return
      if (isChatTransitioningRef.current) return
      isChatTransitioningRef.current = true
      try {
        const prevOwnerChatId = messagesOwnerChatIdRef.current || activeChatId
        const prevMessages = messages
        cancelPendingAutoSave()
        chatEpochRef.current += 1
        activeStreamSeqRef.current += 1
        isStreamAbortedRef.current = true
        stopRecordedRef.current = true

        if (isLoadingRef.current && window.samAPI?.stopGeneration) {
          await window.samAPI.stopGeneration(true)
        }
        if (
          prevOwnerChatId &&
          prevOwnerChatId !== chatId &&
          prevMessages.some((m) => m.id !== 'greeting-1')
        ) {
          const serializable = prevMessages
            .filter((m) => m.id !== 'greeting-1')
            .map((m) => ({
              ...m,
              timestamp: m.timestamp instanceof Date ? m.timestamp.getTime() : m.timestamp,
            }))
          await window.samAPI
            .callLabApi(`/chats/sessions/${encodeURIComponent(prevOwnerChatId)}/messages`, 'POST', {
              messages: serializable,
            })
            .catch(() => {})
        }
        resetStreamingUiState()
        const res = await window.samAPI.callLabApi(
          `/chats/sessions/${encodeURIComponent(chatId)}/activate`,
          'POST',
          {}
        )
        const nextCid = res?.data?.active_chat_id ? String(res.data.active_chat_id) : chatId
        cancelPendingAutoSave()
        isSwitchingChatRef.current = true
        hasLoadedChatRef.current = true
        messagesOwnerChatIdRef.current = nextCid
        setActiveChatId(nextCid)
        setMessages(buildMessagesFromSession(res?.data?.messages || []))
        live.refreshActivePlan(nextCid)
      } catch (err) {
        console.error('Failed to switch chat session:', err)
      } finally {
        isChatTransitioningRef.current = false
      }
    },
    [activeChatId, buildMessagesFromSession, cancelPendingAutoSave, messages, resetStreamingUiState]
  )

  const handleDeleteChatSession = useCallback(
    async (chatId: string) => {
      if (!chatId || !window.samAPI?.callLabApi) return
      try {
        const deletingActive = chatId === activeChatId || chatId === messagesOwnerChatIdRef.current
        if (deletingActive) {
          cancelPendingAutoSave()
          chatEpochRef.current += 1
          activeStreamSeqRef.current += 1
          isStreamAbortedRef.current = true
          stopRecordedRef.current = true
          if (isLoadingRef.current && window.samAPI?.stopGeneration) {
            await window.samAPI.stopGeneration(true)
          }
        }
        const res = await window.samAPI.callLabApi(
          `/chats/sessions/${encodeURIComponent(chatId)}`,
          'DELETE'
        )
        const nextCid = res?.data?.active_chat_id ? String(res.data.active_chat_id) : ''
        if (deletingActive) {
          resetStreamingUiState()
          cancelPendingAutoSave()
          isSwitchingChatRef.current = true
          hasLoadedChatRef.current = true
          messagesOwnerChatIdRef.current = nextCid
          if (nextCid) {
            setActiveChatId(nextCid)
            live.refreshActivePlan(nextCid)
          } else {
            live.setActivePlan(null)
          }
          setMessages(buildMessagesFromSession(res?.data?.messages || []))
        } else if (nextCid && nextCid !== activeChatId) {
          setActiveChatId(nextCid)
          live.refreshActivePlan(nextCid)
        }
      } catch (err) {
        console.error('Failed to delete chat session:', err)
      }
    },
    [activeChatId, buildMessagesFromSession, cancelPendingAutoSave, resetStreamingUiState]
  )

  const handleClearAllChatAndMemory = useCallback(async () => {
    if (
      !window.confirm(
        'Are you sure you want to completely clear all chat history and HippoGraph memory? This will reset all active chats, context.md, and permanent graph memories.'
      )
    ) {
      return
    }
    try {
      cancelPendingAutoSave()
      chatEpochRef.current += 1
      activeStreamSeqRef.current += 1
      isStreamAbortedRef.current = true
      stopRecordedRef.current = true
      if (isLoadingRef.current && window.samAPI?.stopGeneration) {
        await window.samAPI.stopGeneration(true)
      }
      if (window.samAPI?.clearAllChatAndMemory) {
        await window.samAPI.clearAllChatAndMemory()
      } else if (window.samAPI?.callLabApi) {
        await window.samAPI.callLabApi('/memory/clear-all', 'POST', {})
      }
      resetStreamingUiState()
      live.setActivePlan(null)
      setWelcomeSeed((prev) => (prev + 1 + Math.floor(Math.random() * 3)) % WELCOME_PROMPTS.length)
      await loadPreviousChats()
    } catch (err) {
      console.error('Failed to clear chat & memory:', err)
    }
  }, [cancelPendingAutoSave, loadPreviousChats, resetStreamingUiState])

  useEffect(() => {
    if (!window.samAPI?.getAccessState) return
    let mounted = true
    window.samAPI
      .getAccessState()
      .then((st: AccessStateView) => {
        if (mounted && st) setAccessState(st)
      })
      .catch(() => {})
    const unsub = window.samAPI.onAccessStateChanged?.((st: AccessStateView) => {
      if (mounted && st) setAccessState(st)
    })
    return () => {
      mounted = false
      unsub?.()
    }
  }, [])

  const handleSignInGoogle = useCallback(async () => {
    if (!window.samAPI?.signInWithGoogle) return
    setAuthActionBusy(true)
    try {
      const next = await window.samAPI.signInWithGoogle()
      if (next) setAccessState(next)
    } finally {
      setAuthActionBusy(false)
    }
  }, [])

  const handleRecheckAccess = useCallback(async () => {
    if (!window.samAPI?.recheckAccess) return
    setAuthActionBusy(true)
    try {
      const next = await window.samAPI.recheckAccess()
      if (next) setAccessState(next)
    } finally {
      setAuthActionBusy(false)
    }
  }, [])

  const handleSignOutAccess = useCallback(async () => {
    if (!window.samAPI?.signOutAccess) return
    setAuthActionBusy(true)
    try {
      const next = await window.samAPI.signOutAccess()
      if (next) setAccessState(next)
    } finally {
      setAuthActionBusy(false)
    }
  }, [])

  useEffect(() => {
    if (accessState.status !== 'unlocked') return
    refreshConfig()
    loadPreviousChats()
    let unsubConfig: (() => void) | undefined
    if (window.samAPI?.onConfigUpdated) {
      unsubConfig = window.samAPI.onConfigUpdated((cfg) => {
        applyConfigState(cfg)
      })
    }
    const handleFocus = () => {
      refreshConfig()
    }
    window.addEventListener('focus', handleFocus)
    return () => {
      unsubConfig?.()
      window.removeEventListener('focus', handleFocus)
    }
  }, [accessState.status, refreshConfig, applyConfigState, loadPreviousChats])

  useEffect(() => {
    if (!window.samAPI) return

    const unsubChunk = window.samAPI.onReceiveChunk((chunk: any) => {
      if (activeStreamSeqRef.current === 0 || isStreamAbortedRef.current) {
        return
      }
      const chunkType = chunk?.type
      const chunkId = chunk?.id || currentResponseIdRef.current
      if (!chunkId) {
        return
      }

      // Live model/provider status bar sync whenever backend reports active model or auto-failover
      if (
        chunk?.provider &&
        (chunk.provider === 'gemini' ||
          chunk.provider === 'nvidia' ||
          chunk.provider === 'openrouter' ||
          chunk.provider === 'agentrouter' ||
          chunk.provider === 'local_gguf')
      ) {
        setActiveProvider(chunk.provider)
      }
      if (chunk?.model && typeof chunk.model === 'string') {
        setActiveModel(chunk.model)
      }
      if (chunk?.key_label !== undefined) {
        setActiveKeyLabel(String(chunk.key_label || ''))
      }

      if (chunkType === 'model_switch') {
        const text =
          chunk?.data ||
          chunk?.message ||
          `Switched to ${chunk?.provider || ''} / ${chunk?.model || ''}`
        setCurrentStatus(text)
        if (!statusHistoryRef.current.includes(text)) {
          statusHistoryRef.current = [...statusHistoryRef.current, text]
          setLiveStatusHistory([...statusHistoryRef.current])
        }
        return
      }

      // Handle stopped event
      if (chunkType === 'stopped') {
        const capturedSteps = chunk.steps && chunk.steps.length > 0
          ? chunk.steps
          : [...currentStepsRef.current]
        setIsLoading(false)
        setCurrentStatus(null)
        setLiveSteps([])
        currentStepsRef.current = []
        if (stopRecordedRef.current) {
          return
        }
        stopRecordedRef.current = true
        isStreamAbortedRef.current = true
        const stopId = nextMsgId('stopped')
        setMessages((prev) =>
          appendUniqueMessage(prev, {
            id: stopId,
            role: 'sam' as const,
            text: `■ Execution stopped by Dev. (${capturedSteps.length} step(s) recorded prior to stop)`,
            steps: capturedSteps,
            timestamp: new Date(),
          })
        )
        return
      }

      if (chunkType === 'status') {
        const text = chunk?.data || chunk?.text || ''
        if (text) {
          setCurrentStatus(text)
          if (!statusHistoryRef.current.includes(text)) {
            statusHistoryRef.current = [...statusHistoryRef.current, text]
            setLiveStatusHistory([...statusHistoryRef.current])
          }
        }
        // Capture Main SAM native thoughts separately when present without a subagent handle
        if (chunk?.thought && !chunk?.subagent_handle) {
          const mt = String(chunk.thought).trim()
          if (mt && !modelThoughtsRef.current.includes(mt)) {
            modelThoughtsRef.current = [...modelThoughtsRef.current, mt]
            setLiveModelThoughts([...modelThoughtsRef.current])
          }
        }
        // Capture live subagent thoughts, model, turn, and step progress for Main Chat Rendering
        if (chunk?.subagent_handle) {
          const sh = String(chunk.subagent_handle)
          const existing = subagentTracesRef.current[sh] || {
            handle: sh,
            thoughts: [],
            steps: [],
          }
          const incomingThoughts: string[] = Array.isArray(chunk.subagent_thoughts)
            ? chunk.subagent_thoughts.map((t: any) => String(t || '').trim()).filter(Boolean)
            : [...existing.thoughts]
          if (chunk.subagent_thought) {
            const stxt = String(chunk.subagent_thought).trim()
            if (stxt && !incomingThoughts.includes(stxt)) {
              incomingThoughts.push(stxt)
            }
          }
          let mergedSteps = Array.isArray(chunk.subagent_steps)
            ? [...chunk.subagent_steps]
            : [...existing.steps]
          if (chunk.subagent_step && typeof chunk.subagent_step === 'object') {
            const actStep = chunk.subagent_step
            const snum = actStep.step_num
            const idx = mergedSteps.findIndex((x) => snum != null && x.step_num === snum)
            if (idx >= 0) {
              mergedSteps[idx] = { ...mergedSteps[idx], ...actStep }
            } else {
              mergedSteps = [...mergedSteps, actStep]
            }
          }
          subagentTracesRef.current[sh] = {
            ...existing,
            handle: sh,
            name: chunk.subagent_name || existing.name || sh,
            model: chunk.subagent_model || existing.model,
            provider: chunk.subagent_provider || existing.provider,
            turn: chunk.subagent_turn || existing.turn,
            stage: chunk.subagent_stage || existing.stage,
            message: text || existing.message,
            thoughts: incomingThoughts,
            steps: mergedSteps,
            elapsed_sec: chunk.subagent_elapsed ?? existing.elapsed_sec,
          }
          setLiveSubagentTraces(Object.values(subagentTracesRef.current))
        }
        if (chunk?.stage === 'running_command' && chunk?.code) {
          const livePendingStep: ExecutionStep = {
            step_num: currentStepsRef.current.length + 1,
            action: chunk.command ? `Executing ${chunk.command}` : 'Executing script',
            result: 'Awaiting execution response...',
            timestamp: chunk.timestamp || Date.now() / 1000,
            code: chunk.code,
            command: chunk.command || 'python3',
            success: true,
            stages: [
              {
                stage: 'running_command',
                label: 'Executing Command',
                timestamp: chunk.timestamp || Date.now() / 1000,
                code: chunk.code,
                command: chunk.command || 'python3',
              }
            ]
          }
          setLiveSteps([...currentStepsRef.current, livePendingStep])
        }
        return
      }

      // Live step streaming (Antigravity & Claude style)
      if (chunk?.timer || chunk?.alarm) {
        refreshSchedulerRef.current()
      }
      if (chunkType === 'step' || chunk?.step) {
        if (chunk?.step) {
          const step = chunk.step as ExecutionStep
          currentStepsRef.current = [...currentStepsRef.current, step]
          setLiveSteps([...currentStepsRef.current])
          if (step.subagent_trace?.handle) {
            const tr = step.subagent_trace
            subagentTracesRef.current[tr.handle] = {
              ...(subagentTracesRef.current[tr.handle] || { thoughts: [], steps: [] }),
              ...tr,
              thoughts: tr.thoughts || subagentTracesRef.current[tr.handle]?.thoughts || [],
              steps: tr.steps || subagentTracesRef.current[tr.handle]?.steps || [],
            }
            setLiveSubagentTraces(Object.values(subagentTracesRef.current))
          }
        }
        return
      }

      // Handle explicit error event
      if (chunkType === 'error') {
        const errorText = chunk?.error || chunk?.data || chunk?.text || 'An error occurred during execution.'
        const capturedSteps = chunk?.steps && Array.isArray(chunk.steps) && chunk.steps.length > 0
          ? (chunk.steps as ExecutionStep[])
          : [...currentStepsRef.current]

        const duration = requestStartTimeRef.current > 0
          ? (Date.now() - requestStartTimeRef.current) / 1000
          : undefined
        const capturedStatusHistory = [...statusHistoryRef.current]
        const capturedModelThoughts = [...modelThoughtsRef.current]
        const capturedSubagentTraces = Object.values(subagentTracesRef.current)

        setIsLoading(false)
        setCurrentStatus(null)
        setLiveSteps([])
        currentStepsRef.current = []
        setLiveStatusHistory([])
        statusHistoryRef.current = []
        setLiveModelThoughts([])
        modelThoughtsRef.current = []
        setLiveSubagentTraces([])
        subagentTracesRef.current = {}
        requestStartTimeRef.current = 0

        setMessages((prev) => {
          const existingIndex = prev.findIndex((m) => m.id === chunkId)
          if (existingIndex >= 0) {
            const updated = [...prev]
            updated[existingIndex] = {
              ...updated[existingIndex],
              text: updated[existingIndex].text ? `${updated[existingIndex].text}\n\n⚠️ ${errorText}` : `⚠️ ${errorText}`,
              steps: capturedSteps,
              statusHistory: capturedStatusHistory.length > 0 ? capturedStatusHistory : updated[existingIndex].statusHistory,
              modelThoughts: capturedModelThoughts.length > 0 ? capturedModelThoughts : updated[existingIndex].modelThoughts,
              subagentTraces: capturedSubagentTraces.length > 0 ? capturedSubagentTraces : updated[existingIndex].subagentTraces,
              thinkingDuration: duration ?? updated[existingIndex].thinkingDuration,
              isError: true,
              retryable: chunk?.retryable !== false,
              retryPrompt: lastPromptRef.current || updated[existingIndex].retryPrompt,
              hadPartialSteps: capturedSteps.length > 0,
              activeProviderUsed: chunk?.provider || updated[existingIndex].activeProviderUsed,
              activeModelUsed: chunk?.model || updated[existingIndex].activeModelUsed,
              activeKeyLabelUsed: chunk?.key_label || updated[existingIndex].activeKeyLabelUsed,
              failedAttempts: Array.isArray(chunk?.attempts) ? chunk.attempts : updated[existingIndex].failedAttempts,
            }
            return updated
          }
          return [
            ...prev,
            {
              id: chunkId,
              role: 'sam' as const,
              text: `⚠️ ${errorText}`,
              steps: capturedSteps,
              statusHistory: capturedStatusHistory,
              modelThoughts: capturedModelThoughts,
              subagentTraces: capturedSubagentTraces,
              thinkingDuration: duration,
              timestamp: new Date(),
              isError: true,
              retryable: chunk?.retryable !== false,
              retryPrompt: lastPromptRef.current,
              hadPartialSteps: capturedSteps.length > 0,
              activeProviderUsed: chunk?.provider,
              activeModelUsed: chunk?.model,
              activeKeyLabelUsed: chunk?.key_label,
              failedAttempts: Array.isArray(chunk?.attempts) ? chunk.attempts : undefined,
            },
          ]
        })
        return
      }

      const isDone = chunk?.done === true || chunkType === 'complete'

      if (isDone) {
        isLoadingRef.current = false
        setIsLoading(false)
        setCurrentStatus(null)
        const duration = requestStartTimeRef.current > 0
          ? (Date.now() - requestStartTimeRef.current) / 1000
          : undefined
        const capturedStatusHistory = [...statusHistoryRef.current]
        const capturedModelThoughts = [...modelThoughtsRef.current]
        const capturedSubagentTraces = Object.values(subagentTracesRef.current)

        const finishedSteps =
          chunk?.steps && Array.isArray(chunk.steps) && chunk.steps.length > 0
            ? (chunk.steps as ExecutionStep[])
            : [...currentStepsRef.current]

        const finalText = chunk?.text ?? chunk?.content ?? (chunk?.data && chunkType === 'complete' ? chunk.data : '')
        const cleanFinal = cleanMessageText(finalText)
        const hasChunkErr = Boolean(chunk?.error || chunk?.retryable || cleanFinal.trim().startsWith('⚠️'))
        const fallbackSummary =
          !cleanFinal && (finishedSteps.length > 0 || capturedSubagentTraces.length > 0)
            ? `Completed ${finishedSteps.length} action(s). Expand steps above to inspect full details.`
            : ''

        setMessages((prev) => {
          const existingIndex = prev.findIndex((m) => m.id === chunkId)
          if (existingIndex >= 0) {
            const updated = [...prev]
            const resolvedText = cleanFinal || cleanMessageText(updated[existingIndex].text) || fallbackSummary
            const msgIsError = Boolean(updated[existingIndex].isError || hasChunkErr)
            updated[existingIndex] = {
              ...updated[existingIndex],
              text: resolvedText,
              steps: finishedSteps.length > 0 ? finishedSteps : (updated[existingIndex].steps || []),
              statusHistory: capturedStatusHistory.length > 0 ? capturedStatusHistory : updated[existingIndex].statusHistory,
              modelThoughts: capturedModelThoughts.length > 0 ? capturedModelThoughts : updated[existingIndex].modelThoughts,
              subagentTraces: capturedSubagentTraces.length > 0 ? capturedSubagentTraces : updated[existingIndex].subagentTraces,
              thinkingDuration: duration ?? updated[existingIndex].thinkingDuration,
              isError: msgIsError,
              retryable: msgIsError ? (chunk?.retryable ?? updated[existingIndex].retryable ?? true) : false,
              retryPrompt: msgIsError ? (lastPromptRef.current || updated[existingIndex].retryPrompt) : updated[existingIndex].retryPrompt,
              hadPartialSteps: finishedSteps.length > 0,
              activeProviderUsed: chunk?.provider || updated[existingIndex].activeProviderUsed,
              activeModelUsed: chunk?.model || updated[existingIndex].activeModelUsed,
              activeKeyLabelUsed: chunk?.key_label || updated[existingIndex].activeKeyLabelUsed,
            }
            return updated
          } else if (
            cleanFinal ||
            finishedSteps.length > 0 ||
            capturedModelThoughts.length > 0 ||
            capturedSubagentTraces.length > 0
          ) {
            return [
              ...prev,
              {
                id: chunkId,
                role: 'sam' as const,
                text: cleanFinal || fallbackSummary,
                timestamp: new Date(),
                steps: finishedSteps,
                statusHistory: capturedStatusHistory,
                modelThoughts: capturedModelThoughts,
                subagentTraces: capturedSubagentTraces,
                thinkingDuration: duration,
                isError: hasChunkErr,
                retryable: hasChunkErr,
                retryPrompt: hasChunkErr ? lastPromptRef.current : undefined,
                hadPartialSteps: finishedSteps.length > 0,
                activeProviderUsed: chunk?.provider,
                activeModelUsed: chunk?.model,
                activeKeyLabelUsed: chunk?.key_label,
              },
            ]
          }
          return prev
        })
        setLiveSteps([])
        currentStepsRef.current = []
        setLiveStatusHistory([])
        statusHistoryRef.current = []
        setLiveModelThoughts([])
        modelThoughtsRef.current = []
        setLiveSubagentTraces([])
        subagentTracesRef.current = {}
        requestStartTimeRef.current = 0
        return
      }

      // Only append assistant text chunks
      const chunkText =
        chunkType === 'chunk'
          ? (chunk?.text ?? chunk?.content ?? chunk?.data ?? '')
          : (typeof chunk === 'string' ? chunk : (chunk?.text ?? chunk?.content ?? ''))

      if (!chunkText) return

      // Once actual text begins rendering, clear the thinking status
      setCurrentStatus(null)

      setMessages((prev) => {
        const existingIndex = prev.findIndex((m) => m.id === chunkId)
        if (existingIndex >= 0) {
          const updated = [...prev]
          const existingText = updated[existingIndex].text || ''
          const nextText = existingText.includes(chunkText) ? existingText : (existingText + chunkText)
          updated[existingIndex] = {
            ...updated[existingIndex],
            text: nextText,
            timestamp: new Date(),
            steps: currentStepsRef.current.length > 0 ? [...currentStepsRef.current] : updated[existingIndex].steps,
          }
          return updated
        } else {
          return [
            ...prev,
            {
              id: chunkId,
              role: 'sam' as const,
              text: chunkText,
              timestamp: new Date(),
              steps: [...currentStepsRef.current],
            },
          ]
        }
      })
    })

    const unsubStatus = window.samAPI.onTaskStatus((status: any) => {
      if (isStreamAbortedRef.current || !isLoadingRef.current) return
      const statusText =
        typeof status === 'string'
          ? status
          : status?.message ?? status?.data ?? status?.status ?? JSON.stringify(status)
      if (statusText) {
        setCurrentStatus(statusText)
        if (!statusHistoryRef.current.includes(statusText)) {
          statusHistoryRef.current = [...statusHistoryRef.current, statusText]
          setLiveStatusHistory([...statusHistoryRef.current])
        }
      }
    })

    return () => {
      unsubChunk()
      unsubStatus()
    }
  }, [nextMsgId])

  const handleStopGeneration = useCallback(async () => {
    if (stopRecordedRef.current) {
      return
    }
    stopRecordedRef.current = true
    isStreamAbortedRef.current = true
    activeStreamSeqRef.current += 1

    const capturedSteps = [...currentStepsRef.current]
    const duration = requestStartTimeRef.current > 0
      ? (Date.now() - requestStartTimeRef.current) / 1000
      : undefined
    const capturedStatusHistory = [...statusHistoryRef.current]
    const stopId = nextMsgId('stopped')

    currentResponseIdRef.current = ''
    isLoadingRef.current = false
    setIsLoading(false)
    setCurrentStatus(null)
    setLiveSteps([])
    currentStepsRef.current = []
    setLiveStatusHistory([])
    statusHistoryRef.current = []
    requestStartTimeRef.current = 0

    setMessages((prev) =>
      appendUniqueMessage(prev, {
        id: stopId,
        role: 'sam' as const,
        text: `■ Execution stopped by Dev. (${capturedSteps.length} step(s) recorded prior to stop)`,
        steps: capturedSteps,
        statusHistory: capturedStatusHistory,
        thinkingDuration: duration,
        timestamp: new Date(),
      })
    )

    if (window.samAPI?.stopGeneration) {
      await window.samAPI.stopGeneration(true)
    }
  }, [nextMsgId])

  const handleSendMessage = useCallback(
    async (text: string, options?: { hideUserMessage?: boolean; backendPromptOverride?: string }) => {
      // Shortcut to open laboratory window directly
      if (text.toLowerCase().includes('open the laboratory') || text.toLowerCase() === 'open laboratory') {
        if (window.samAPI?.openLabWindow) {
          await window.samAPI.openLabWindow()
          return
        }
      }

      const sendEpoch = chatEpochRef.current
      const myStreamSeq = activeStreamSeqRef.current + 1
      activeStreamSeqRef.current = myStreamSeq
      isStreamAbortedRef.current = false
      const targetChatId = messagesOwnerChatIdRef.current || activeChatId
      const dispatchPrompt = options?.backendPromptOverride || text

      const userMessage: ChatMessage = {
        id: nextMsgId('user'),
        role: 'user',
        text,
        timestamp: new Date(),
      }

      const streamId = nextMsgId('sam')
      currentResponseIdRef.current = streamId
      currentStepsRef.current = []
      stopRecordedRef.current = false
      lastPromptRef.current = text
      setLiveSteps([])
      statusHistoryRef.current = ['Working...']
      setLiveStatusHistory(['Working...'])
      modelThoughtsRef.current = []
      setLiveModelThoughts([])
      subagentTracesRef.current = {}
      setLiveSubagentTraces([])
      requestStartTimeRef.current = Date.now()

      if (!options?.hideUserMessage) {
        setMessages((prev) => appendUniqueMessage(prev, userMessage))
      }
      isLoadingRef.current = true
      setIsLoading(true)
      setCurrentStatus('Working...')

      if (window.samAPI?.sendMessage) {
        try {
          const response = await window.samAPI.sendMessage(dispatchPrompt, targetChatId || undefined)
          if (
            chatEpochRef.current !== sendEpoch ||
            activeStreamSeqRef.current !== myStreamSeq ||
            isStreamAbortedRef.current ||
            response?.stopped
          ) {
            return
          }
          isLoadingRef.current = false
          setIsLoading(false)
          setCurrentStatus(null)

          const duration = requestStartTimeRef.current > 0
            ? (Date.now() - requestStartTimeRef.current) / 1000
            : undefined
          const capturedStatusHistory = [...statusHistoryRef.current]
          const capturedModelThoughts = [...modelThoughtsRef.current]
          const capturedSubagentTraces = Object.values(subagentTracesRef.current)
          const capturedStepsSnapshot = [...currentStepsRef.current]

          // If IPC reported failure
          if (response && response.success === false) {
            setMessages((prev) => {
              const streamedMsg = prev.find((m) => m.id === streamId)
              if (!streamedMsg) {
                return appendUniqueMessage(prev, {
                  id: streamId,
                  role: 'sam' as const,
                  text: response.error
                    ? `⚠️ ${response.error}`
                    : '⚠️ Could not communicate with SAM AI Engine. Please check that the Python sidecar is running.',
                  timestamp: new Date(),
                  steps: capturedStepsSnapshot,
                  statusHistory: capturedStatusHistory,
                  modelThoughts: capturedModelThoughts,
                  subagentTraces: capturedSubagentTraces,
                  thinkingDuration: duration,
                  isError: true,
                  retryable: true,
                  retryPrompt: text,
                  hadPartialSteps: capturedStepsSnapshot.length > 0,
                })
              }
              return prev
            })
            setLiveSteps([])
            currentStepsRef.current = []
            setLiveModelThoughts([])
            modelThoughtsRef.current = []
            setLiveSubagentTraces([])
            subagentTracesRef.current = {}
            return
          }

          // If no chunks were streamed into streamId (or subagent ran silently and text is empty), fall back cleanly
          setMessages((prev) => {
            const streamedMsg = prev.find((m) => m.id === streamId)
            if (!streamedMsg && response) {
              const rawResText =
                typeof response === 'string'
                  ? response
                  : response?.response || response?.text || ''
              const resText = cleanMessageText(rawResText)
              if (
                resText ||
                capturedStepsSnapshot.length > 0 ||
                capturedModelThoughts.length > 0 ||
                capturedSubagentTraces.length > 0
              ) {
                const fallbackText =
                  resText ||
                  `Completed ${capturedStepsSnapshot.length} action(s). Expand steps above to inspect full details.`
                return appendUniqueMessage(prev, {
                  id: streamId,
                  role: 'sam' as const,
                  text: fallbackText,
                  timestamp: new Date(),
                  steps: capturedStepsSnapshot,
                  statusHistory: capturedStatusHistory,
                  modelThoughts: capturedModelThoughts,
                  subagentTraces: capturedSubagentTraces,
                  thinkingDuration: duration,
                  hadPartialSteps: capturedStepsSnapshot.length > 0,
                })
              }
            } else if (streamedMsg) {
              const updated = [...prev]
              const idx = updated.findIndex((m) => m.id === streamId)
              if (idx >= 0) {
                updated[idx] = {
                  ...updated[idx],
                  steps: capturedStepsSnapshot.length > 0 ? capturedStepsSnapshot : updated[idx].steps,
                  statusHistory: capturedStatusHistory.length > 0 ? capturedStatusHistory : updated[idx].statusHistory,
                  modelThoughts: capturedModelThoughts.length > 0 ? capturedModelThoughts : updated[idx].modelThoughts,
                  subagentTraces: capturedSubagentTraces.length > 0 ? capturedSubagentTraces : updated[idx].subagentTraces,
                  thinkingDuration: duration ?? updated[idx].thinkingDuration,
                }
                return updated
              }
            }
            return prev
          })
          setLiveSteps([])
          currentStepsRef.current = []
          setLiveModelThoughts([])
          modelThoughtsRef.current = []
          setLiveSubagentTraces([])
          subagentTracesRef.current = {}
        } catch (err) {
          if (
            chatEpochRef.current !== sendEpoch ||
            activeStreamSeqRef.current !== myStreamSeq ||
            isStreamAbortedRef.current
          ) {
            return
          }
          const capturedStepsOnErr = [...currentStepsRef.current]
          const capturedThoughtsOnErr = [...modelThoughtsRef.current]
          const capturedSubTracesOnErr = Object.values(subagentTracesRef.current)
          const capturedStatusOnErr = [...statusHistoryRef.current]
          isLoadingRef.current = false
          setIsLoading(false)
          setCurrentStatus(null)
          setLiveSteps([])
          currentStepsRef.current = []
          setLiveModelThoughts([])
          modelThoughtsRef.current = []
          setLiveSubagentTraces([])
          subagentTracesRef.current = {}
          setMessages((prev) =>
            appendUniqueMessage(prev, {
              id: nextMsgId('sam-error'),
              role: 'sam' as const,
              text: '⚠️ Sorry, something went wrong. Please check that the Python sidecar is running.',
              timestamp: new Date(),
              steps: capturedStepsOnErr,
              statusHistory: capturedStatusOnErr,
              modelThoughts: capturedThoughtsOnErr,
              subagentTraces: capturedSubTracesOnErr,
              hadPartialSteps: capturedStepsOnErr.length > 0,
              isError: true,
              retryable: true,
              retryPrompt: text,
            })
          )
        } finally {
          if (
            chatEpochRef.current === sendEpoch &&
            activeStreamSeqRef.current === myStreamSeq
          ) {
            isLoadingRef.current = false
            setIsLoading(false)
            setCurrentStatus(null)
            setLiveStatusHistory([])
            statusHistoryRef.current = []
            setLiveModelThoughts([])
            modelThoughtsRef.current = []
            setLiveSubagentTraces([])
            subagentTracesRef.current = {}
            requestStartTimeRef.current = 0
          }
        }
      } else {
        isLoadingRef.current = false
        setIsLoading(false)
        setCurrentStatus(null)
        setLiveStatusHistory([])
        statusHistoryRef.current = []
        requestStartTimeRef.current = 0
      }
    },
    [activeChatId, nextMsgId]
  )

  useEffect(() => {
    isLoadingRef.current = isLoading
    if (!isLoading) {
      refreshSchedulerRef.current()
    }
  }, [isLoading])

  useEffect(() => {
    handleSendMessageRef.current = handleSendMessage
  }, [handleSendMessage])

  const { subscribeTurns, subscribeEvents, updateUiContext, activeModel: liveActiveModel } = live

  const activeChatIdRef = useRef(activeChatId)
  activeChatIdRef.current = activeChatId

  // Sync delegated Main SAM tasks initiated by Live Voice into ChatFeed in real time
  useEffect(() => {
    return subscribeEvents((evt: any) => {
      if (!evt || typeof evt !== 'object') return
      const evType = String(evt.type || '')
      if (
        evType !== 'chat_delegation_started' &&
        evType !== 'chat_delegation_step' &&
        evType !== 'chat_delegation_complete'
      ) {
        return
      }
      const evChatId = String(evt.chat_id || '')
      const curChatId = messagesOwnerChatIdRef.current || activeChatIdRef.current
      if (evChatId && curChatId && evChatId !== curChatId) {
        if (evType === 'chat_delegation_started') {
          setMessages((prev) => [
            ...prev,
            {
              id: `dlg-notice-${String(evt.task_id || Date.now())}`,
              role: 'sam',
              text: `🎙️ **Main SAM started a delegated task** in chat \`${evChatId}\`: ${String(evt.task || '')}`,
              timestamp: new Date(),
              isDelegatedRunning: true,
              statusHistory: ['Running in another chat session...'],
            },
          ])
        }
        return
      }

      const userMsgId = String(evt.user_message_id || '')
      const samMsgId = String(evt.sam_message_id || '')
      if (!samMsgId) return

      if (evType === 'chat_delegation_started') {
        const now = Number(evt.timestamp_ms || Date.now())
        const rawTask = String(evt.task || '').trim()
        setIsLoading(true)
        setCurrentStatus('Main SAM took over from Live Voice...')
        setMessages((prev) => {
          const filtered = prev.filter((m) => m.id !== userMsgId && m.id !== samMsgId)
          const next: ChatMessage[] = [...filtered]
          if (userMsgId && rawTask) {
            next.push({
              id: userMsgId,
              role: 'user',
              text: `🎙️ ${rawTask}`,
              timestamp: new Date(now),
            })
          }
          next.push({
            id: samMsgId,
            role: 'sam',
            text: '',
            timestamp: new Date(now + 1),
            statusHistory: ['Main SAM took over from Live Voice...'],
            steps: [],
            isDelegatedRunning: true,
          })
          return normalizeUniqueMessages(next)
        })
      } else if (evType === 'chat_delegation_step') {
        const inner = evt.event || {}
        const innerType = String(inner.type || '')
        if (innerType === 'status') {
          const stLive = String(inner.data || inner.message || '').trim()
          if (stLive) setCurrentStatus(stLive)
        }
        setMessages((prev) => {
          const idx = prev.findIndex((m) => m.id === samMsgId)
          if (idx === -1) return prev
          const target = prev[idx]
          let nextMsg = target
          if (innerType === 'status') {
            const st = String(inner.data || inner.message || '').trim()
            if (st) {
              const hist = [...(target.statusHistory || [])]
              if (hist[hist.length - 1] !== st) hist.push(st)
              nextMsg = { ...target, statusHistory: hist.slice(-12), isDelegatedRunning: true }
            }
          } else if (innerType === 'step') {
            const stepObj = inner.step && typeof inner.step === 'object' ? inner.step : inner
            const existingSteps = [...(target.steps || [])]
            existingSteps.push(stepObj)
            nextMsg = { ...target, steps: existingSteps, isDelegatedRunning: true }
          }
          if (nextMsg === target) return prev
          const copy = [...prev]
          copy[idx] = nextMsg
          return copy
        })
      } else if (evType === 'chat_delegation_complete') {
        setIsLoading(false)
        setCurrentStatus('')
        const finalText = String(evt.final_text || 'Completed task.')
        const steps = Array.isArray(evt.steps) ? evt.steps : undefined
        const statusHistory = Array.isArray(evt.status_history) ? evt.status_history : undefined
        const thinkingDuration =
          typeof evt.thinking_duration === 'number' ? evt.thinking_duration : undefined
        const isError = evt.status === 'failed'
        setMessages((prev) => {
          const idx = prev.findIndex((m) => m.id === samMsgId)
          if (idx === -1) {
            return normalizeUniqueMessages([
              ...prev,
              {
                id: samMsgId,
                role: 'sam',
                text: finalText,
                timestamp: new Date(),
                steps: steps || [],
                statusHistory,
                thinkingDuration,
                isDelegatedRunning: false,
                isError,
              },
            ])
          }
          const copy = [...prev]
          copy[idx] = {
            ...copy[idx],
            text: finalText,
            steps: steps || copy[idx].steps || [],
            statusHistory: statusHistory || copy[idx].statusHistory,
            thinkingDuration: thinkingDuration ?? copy[idx].thinkingDuration,
            isDelegatedRunning: false,
            isError,
          }
          return normalizeUniqueMessages(copy)
        })
      }
    })
  }, [subscribeEvents])

  // Sync live voice conversation turns directly into ChatFeed timeline
  useEffect(() => {
    return subscribeTurns(({ userText, modelText, tools }) => {
      const additions: ChatMessage[] = []
      const now = Date.now()
      if (userText) {
        additions.push({
          id: nextMsgId('live-user'),
          role: 'user',
          text: userText,
          timestamp: new Date(now),
        })
      }
      if (modelText || tools.length > 0) {
        additions.push({
          id: nextMsgId('live-sam'),
          role: 'sam',
          text: modelText || 'Completed voice action.',
          timestamp: new Date(now + 1),
          activeModelUsed: liveActiveModel,
          steps: tools.map((t, idx) => ({
            step_num: idx + 1,
            action: t.name,
            result: t.result || (t.status === 'success' ? 'Completed' : (t.status === 'running' ? 'Running...' : 'Failed')),
            success: t.status !== 'failed',
          })),
        })
      }
      if (additions.length > 0) {
        setMessages((prev) => normalizeUniqueMessages([...prev, ...additions]))
      }
    })
  }, [subscribeTurns, liveActiveModel, nextMsgId])

  // Report current UI page context to Live Voice when main chat mounts/focuses
  useEffect(() => {
    const pushCtx = () => {
      updateUiContext({
        page: 'chat',
        section: 'chat',
        active_chat_id: activeChatId,
      })
    }
    pushCtx()
    window.addEventListener('focus', pushCtx)
    return () => window.removeEventListener('focus', pushCtx)
  }, [updateUiContext, activeChatId])

  const callSchedulerApi = useCallback(async (endpoint: string, method: string = 'GET', data?: any) => {
    if (window.samAPI?.callLabApi) {
      const res = await window.samAPI.callLabApi(endpoint, method, data)
      return res?.data ?? res
    }
    const apiParam = typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('api') : null
    const base = (apiParam || 'http://127.0.0.1:8765').replace(/\/+$/, '')
    const resp = await fetch(`${base}${endpoint}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: method !== 'GET' ? JSON.stringify(data ?? {}) : undefined,
    })
    return resp.json()
  }, [])

  const refreshSchedulerStatus = useCallback(async () => {
    try {
      const data = await callSchedulerApi('/scheduler/status')
      if (!data || typeof data !== 'object') return
      if (Array.isArray(data.active_timers)) setActiveTimers(data.active_timers)
      if (Array.isArray(data.active_alarms)) setActiveAlarms(data.active_alarms)

      const pendingCount = Number(data.pending_wakeup_count || 0)
      if (pendingCount > 0 && !isLoadingRef.current && !claimingWakeupsRef.current) {
        claimingWakeupsRef.current = true
        try {
          const claimRes = await callSchedulerApi('/scheduler/wakeups/claim', 'POST', {})
          const wakeups: any[] = Array.isArray(claimRes?.wakeups) ? claimRes.wakeups : []
          if (wakeups.length > 0) {
            const actionWakeups = wakeups.filter(
              (w) => Boolean(w?.requires_ai_action) && Boolean(String(w?.wakeup_prompt || '').trim())
            )
            const notifyWakeups = wakeups.filter(
              (w) => !(Boolean(w?.requires_ai_action) && Boolean(String(w?.wakeup_prompt || '').trim()))
            )

            if (notifyWakeups.length > 0) {
              const now = Date.now()
              const samAlerts: ChatMessage[] = notifyWakeups.map((w, idx) => {
                const isAlarm = w?.type === 'alarm'
                const fallbackText = isAlarm
                  ? `🔔 **Alarm (${w?.target_clock || 'Triggered'}):** ${w?.goal || w?.label || 'Scheduled Alarm'}`
                  : `⏳ **Timer Complete:** ${w?.goal || w?.label || 'Time is up!'}`
                return {
                  id: nextMsgId(`sched-${idx}`),
                  role: 'sam' as const,
                  text: String(w?.notification_message || fallbackText),
                  timestamp: new Date(now + idx),
                }
              })
              setMessages((prev) => normalizeUniqueMessages([...prev, ...samAlerts]))
            }

            if (actionWakeups.length > 0) {
              const combinedPrompt = actionWakeups
                .map((w) => String(w?.wakeup_prompt || '').trim())
                .filter(Boolean)
                .join('\n\n')
              if (combinedPrompt) {
                handleSendMessageRef.current(combinedPrompt, { hideUserMessage: true })
              }
            }
          }
        } finally {
          claimingWakeupsRef.current = false
        }
      }
    } catch {
      // Ignore transient scheduler poll failures while sidecar boots
    }
  }, [callSchedulerApi, nextMsgId])

  useEffect(() => {
    refreshSchedulerRef.current = refreshSchedulerStatus
  }, [refreshSchedulerStatus])

  useEffect(() => {
    const onOpenArtifact = (ev: Event) => {
      const detail = (ev as CustomEvent)?.detail
      const targetPath = String(detail?.path || '').trim()
      if (!targetPath) return
      setMainSection('chat')
      setOpenArtifactPath(targetPath)
      setRecentArtifacts((prev) => (prev.includes(targetPath) ? prev : [...prev, targetPath]))
    }
    window.addEventListener('sam:open-artifact', onOpenArtifact as EventListener)
    return () => window.removeEventListener('sam:open-artifact', onOpenArtifact as EventListener)
  }, [])

  useEffect(() => {
    refreshSchedulerStatus()
    const hasActive = activeTimers.length > 0 || activeAlarms.length > 0
    const interval = setInterval(refreshSchedulerStatus, hasActive ? 1000 : 2000)
    return () => clearInterval(interval)
  }, [refreshSchedulerStatus, activeTimers.length, activeAlarms.length])

  const handleCancelTimer = useCallback(
    async (id: string) => {
      try {
        await callSchedulerApi(`/scheduler/timer/${encodeURIComponent(id)}`, 'DELETE')
        setActiveTimers((prev) => prev.filter((t) => t.id !== id))
      } catch {}
    },
    [callSchedulerApi]
  )

  const handleCancelAlarm = useCallback(
    async (id: string) => {
      try {
        await callSchedulerApi(`/scheduler/alarm/${encodeURIComponent(id)}`, 'DELETE')
        setActiveAlarms((prev) => prev.filter((a) => a.id !== id))
      } catch {}
    },
    [callSchedulerApi]
  )

  const syncSessionMessagesToServer = useCallback(
    async (nextMsgs: ChatMessage[], syncRecentChats: boolean = true) => {
      const targetCid = messagesOwnerChatIdRef.current || activeChatId
      if (!targetCid || !window.samAPI?.callLabApi) return
      cancelPendingAutoSave()
      const serializable = nextMsgs
        .filter((m) => m.id !== 'greeting-1')
        .map((m) => ({
          ...m,
          timestamp: m.timestamp instanceof Date ? m.timestamp.getTime() : m.timestamp,
        }))
      try {
        await window.samAPI.callLabApi(
          `/chats/sessions/${encodeURIComponent(targetCid)}/messages`,
          'POST',
          { messages: serializable, sync_recent_chats: syncRecentChats }
        )
      } catch (err) {
        console.error('Failed to sync updated chat messages:', err)
      }
    },
    [activeChatId, cancelPendingAutoSave]
  )

  const handleRetryMessage = useCallback(
    async (failedMsg: ChatMessage, mode: 'retry' | 'continue') => {
      if (isLoading) return
      cancelPendingAutoSave()
      let promptToRun = failedMsg.retryPrompt?.trim() || ''
      const idx = messages.findIndex((m) => m.id === failedMsg.id)
      if (!promptToRun) {
        for (let i = (idx >= 0 ? idx : messages.length) - 1; i >= 0; i--) {
          if (messages[i]?.role === 'user' && messages[i].text.trim()) {
            promptToRun = messages[i].text.trim()
            break
          }
        }
      }
      if (!promptToRun) {
        promptToRun = 'Continue the previous incomplete task from current context.'
      }

      // Remove the failed SAM card so the original user message remains cleanly in place
      if (idx >= 0) {
        const nextMsgs = messages.filter((m) => m.id !== failedMsg.id)
        isSwitchingChatRef.current = true
        setMessages(nextMsgs)
        await syncSessionMessagesToServer(nextMsgs, true)
      }

      const backendPrompt =
        mode === 'continue'
          ? `Continue the previous task from where it stopped after the API error. Original request: ${promptToRun}`
          : promptToRun
      await handleSendMessage(promptToRun, {
        hideUserMessage: true,
        backendPromptOverride: backendPrompt,
      })
    },
    [cancelPendingAutoSave, handleSendMessage, isLoading, messages, syncSessionMessagesToServer]
  )

  const handleDeleteMessage = useCallback(
    async (msgId: string) => {
      if (isLoading || msgId === 'greeting-1') return
      cancelPendingAutoSave()
      const nextMsgs = messages.filter((m) => m.id !== msgId)
      isSwitchingChatRef.current = true
      setMessages(nextMsgs)
      await syncSessionMessagesToServer(nextMsgs, true)
    },
    [cancelPendingAutoSave, isLoading, messages, syncSessionMessagesToServer]
  )

  const handleEditMessage = useCallback(
    async (msgId: string, newText: string, resendAfterEdit: boolean = true) => {
      if (isLoading) return
      const trimmed = newText.trim()
      if (!trimmed) return
      const idx = messages.findIndex((m) => m.id === msgId)
      if (idx === -1) return
      cancelPendingAutoSave()

      if (resendAfterEdit) {
        const prefix = messages.slice(0, idx)
        isSwitchingChatRef.current = true
        setMessages(prefix)
        await syncSessionMessagesToServer(prefix, true)
        await handleSendMessage(trimmed)
        return
      }

      const updated = messages.map((m) =>
        m.id === msgId ? { ...m, text: trimmed } : m
      )
      isSwitchingChatRef.current = true
      setMessages(updated)
      await syncSessionMessagesToServer(updated, true)
    },
    [cancelPendingAutoSave, handleSendMessage, isLoading, messages, syncSessionMessagesToServer]
  )

  const handleResendMessage = useCallback(
    async (targetMsg: ChatMessage) => {
      if (isLoading) return
      const idx = messages.findIndex((m) => m.id === targetMsg.id)
      if (idx === -1) return
      cancelPendingAutoSave()

      let cutIdx = idx
      let promptToRun = ''

      if (targetMsg.role === 'user') {
        promptToRun = cleanMessageText(targetMsg.text).trim()
        cutIdx = idx
      } else {
        for (let i = idx - 1; i >= 0; i--) {
          if (messages[i]?.role === 'user' && cleanMessageText(messages[i].text).trim()) {
            promptToRun = cleanMessageText(messages[i].text).trim()
            cutIdx = i
            break
          }
        }
      }

      if (!promptToRun) return
      // Keep the existing user message intact at cutIdx instead of deleting & creating a duplicate
      const prefix = messages.slice(0, cutIdx + 1)
      isSwitchingChatRef.current = true
      setMessages(prefix)
      await syncSessionMessagesToServer(prefix, true)
      await handleSendMessage(promptToRun, { hideUserMessage: true })
    },
    [cancelPendingAutoSave, handleSendMessage, isLoading, messages, syncSessionMessagesToServer]
  )

  const mainAskPrompts = (live.pendingAskPrompts || []).filter((p) => p.scope !== 'team_room')
  const teamAskPrompts = (live.pendingAskPrompts || []).filter((p) => p.scope === 'team_room')
  const isDark = theme === 'dark'

  return (
    <div
      className={`h-full flex flex-col overflow-hidden transition-colors duration-200 ${
        isDark ? 'bg-[#070B12] text-slate-100' : 'bg-slate-50 text-slate-900'
      }`}
    >
      <div className="flex flex-col h-full transition-all duration-300 relative w-full">
        <div data-sam-theme={theme} className="sam-main-root flex-shrink-0">
          <Header
            onOpenLab={() => window.samAPI?.openLabWindow?.()}
            onOpenConfig={() => window.samAPI?.openLabWindow?.('configuration')}
            onConfigUpdated={applyConfigState}
            mainSection={mainSection}
            onChangeMainSection={setMainSection}
            chatAskCount={mainAskPrompts.length}
            teamAskCount={teamAskPrompts.length}
            activeProvider={activeProvider}
            activeModel={activeModel}
            activeKeyLabel={activeKeyLabel}
            isActive={isLoading}
            themePreference={themePreference}
            onChangeTheme={setTheme}
            isDark={theme === 'dark'}
            accessState={accessState}
            onSignOutAccess={handleSignOutAccess}
            onOpenAdminPortal={() => window.samAPI?.openAdminPortal?.()}
          />
          <SchedulerBar onSendMessage={handleSendMessage} />
        </div>

        {/* Section 1: SAM Chat */}
        <div
          data-sam-theme={theme}
          className={`sam-main-root flex-1 flex flex-row min-h-0 overflow-hidden bg-slate-50 ${
            mainSection === 'chat' ? 'sam-section-enter' : 'hidden'
          }`}
        >
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
        {messages.length === 0 &&
        !isLoading &&
        !live.activePlan &&
        !live.activeSubagentDraft &&
        mainAskPrompts.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center px-4 sm:px-8 pb-10 bg-slate-50 relative overflow-hidden">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0"
              style={{
                background:
                  'radial-gradient(ellipse 68% 54% at 50% 48%, rgba(56, 189, 248, 0.14), rgba(14, 116, 144, 0.06) 44%, transparent 74%)',
              }}
            />
            <div className="relative z-10 w-full max-w-2xl flex flex-col items-center gap-6 animate-classic-fade">
              <div className="flex flex-col items-center gap-3 text-center">
                <ThinkingLogo isThinking={false} size={34} />
                <h1 className="text-[26px] sm:text-[31px] font-medium tracking-tight text-slate-800">
                  {WELCOME_PROMPTS[welcomeSeed % WELCOME_PROMPTS.length]}
                </h1>
              </div>

              <InputBar
                centered={true}
                onSend={handleSendMessage}
                onStop={handleStopGeneration}
                isLoading={isLoading}
                onOpenDrawer={() => window.samAPI?.openLabWindow?.('configuration')}
                onNewChat={handleNewChat}
                onOpenHistory={() => setIsHistoryOpen(true)}
                onOpenLab={() => window.samAPI?.openLabWindow?.()}
                onOpenConfig={() => window.samAPI?.openLabWindow?.('configuration')}
                onToggleLive={live.toggleLive}
                onClearChatAndMemory={handleClearAllChatAndMemory}
                isLiveMode={isLiveMode}
                wakeWordEnabled={live.wakeWordEnabled}
                wakeWordListening={live.wakeWordState.isListening}
                wakeWordMode={live.wakeWordState.mode}
                wakeWordSensitivity={live.wakeWordSensitivity}
                wakeWordMicLevel={live.wakeWordState.micLevel}
                wakeWordLastTranscript={live.wakeWordState.lastTranscript}
                wakeWordError={live.wakeWordState.error}
                onToggleWakeWord={live.toggleWakeWordEnabled}
                onChangeWakeWordSensitivity={live.updateWakeWordSensitivity}
                onOpenNotepad={live.openNotepadWindow}
                activeTimers={activeTimers}
                activeAlarms={activeAlarms}
                onCancelTimer={handleCancelTimer}
                onCancelAlarm={handleCancelAlarm}
              />

              <div className="flex flex-wrap items-center justify-center gap-2">
                {WELCOME_SUGGESTION_CHIPS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => handleSendMessage(chip)}
                    className={`border text-xs font-medium px-3.5 py-1.5 rounded-full cursor-pointer transition shadow-2xs btn-tactile ${
                      isDark
                        ? 'bg-[#0F141B]/90 hover:bg-[#181C23] border-slate-700/80 text-slate-300 hover:text-cyan-300 hover:border-cyan-500/40'
                        : 'bg-white/85 hover:bg-white border-slate-200/90 text-slate-600 hover:text-[#0e7490] hover:border-cyan-300'
                    }`}
                  >
                    {chip}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <>
            <ChatFeed
              messages={messages}
              isLoading={isLoading}
              currentStatus={currentStatus}
              liveStatusHistory={liveStatusHistory}
              liveModelThoughts={liveModelThoughts}
              liveSubagentTraces={liveSubagentTraces}
              liveSteps={liveSteps}
              onSendMessage={handleSendMessage}
              onRetryMessage={handleRetryMessage}
              onEditMessage={handleEditMessage}
              onDeleteMessage={handleDeleteMessage}
              onResendMessage={handleResendMessage}
            />

            {mainAskPrompts.length > 0 && (
              <div className="px-4 pb-2 bg-slate-50">
                <div className="max-w-4xl mx-auto space-y-2">
                  {mainAskPrompts.map((prompt) => (
                    <AskUserCard
                      key={prompt.request_id}
                      prompt={prompt}
                      dark={theme === 'dark'}
                      onResolved={(reqId) => live.resolveAskPromptLocally(reqId)}
                    />
                  ))}
                </div>
              </div>
            )}

            {live.activePlan &&
              !live.activePlan.dismissed &&
              dismissedPlanKey !== `${live.activePlan.plan_id}:${live.activePlan.version}` && (
                <div className="px-4 pb-2 bg-slate-50">
                  <div className="max-w-4xl mx-auto">
                    <ImplementationPlanCard
                      plan={live.activePlan}
                      dark={theme === 'dark'}
                      isLiveOpen={isLiveMode}
                      onPlanUpdated={(updated, editedByUser) =>
                        live.notifyPlanUpdated(updated, editedByUser)
                      }
                      onSendVoiceEdit={(instruction) => {
                        if (isLiveMode) live.sendLiveText(instruction)
                        else handleSendMessage(instruction)
                      }}
                      onApproveAndBuild={(plan, resumedInTurn) => {
                        if (resumedInTurn) return
                        const remaining = (plan.steps || [])
                          .filter((s) => s.status !== 'done' && !s.done && s.status !== 'skipped')
                          .map((s) => `${s.index}. ${s.title}`)
                          .join('; ')
                        const msg = remaining
                          ? `Approved implementation plan "${plan.title}" (${plan.plan_id}). Continue from remaining steps: ${remaining}.`
                          : `Approved implementation plan "${plan.title}" (${plan.plan_id}). Proceed to verify and complete it.`
                        if (isLiveMode) live.sendLiveText(msg)
                        else handleSendMessage(msg)
                      }}
                      onDismiss={() => {
                        setDismissedPlanKey(
                          `${live.activePlan?.plan_id}:${live.activePlan?.version}`
                        )
                        live.setActivePlan(null)
                      }}
                    />
                  </div>
                </div>
              )}

            {live.activeSubagentDraft &&
              dismissedDraftKey !== `${live.activeSubagentDraft.draft_id}:${live.activeSubagentDraft.version}` && (
                <div className="px-4 pb-2 bg-slate-50">
                  <div className="max-w-4xl mx-auto">
                    <SubagentPreviewCard
                      draft={live.activeSubagentDraft}
                      onDraftUpdated={(d) => live.setActiveSubagentDraft(d)}
                      onApproved={(sub) => {
                        live.setActiveSubagentDraft(null)
                        const msg = `Approved and activated specialist subagent "@${sub.handle}" (${sub.name}).`
                        if (isLiveMode) live.sendLiveText(msg)
                        else handleSendMessage(msg)
                      }}
                      onAskSamEdit={(instruction) => {
                        if (isLiveMode) live.sendLiveText(instruction)
                        else handleSendMessage(instruction)
                      }}
                      onDismiss={() =>
                        setDismissedDraftKey(
                          `${live.activeSubagentDraft?.draft_id}:${live.activeSubagentDraft?.version}`
                        )
                      }
                    />
                  </div>
                </div>
              )}

            <InputBar
              onSend={handleSendMessage}
              onStop={handleStopGeneration}
              isLoading={isLoading}
              onOpenDrawer={() => window.samAPI?.openLabWindow?.('configuration')}
              onNewChat={handleNewChat}
              onOpenHistory={() => setIsHistoryOpen(true)}
              onOpenLab={() => window.samAPI?.openLabWindow?.()}
              onOpenConfig={() => window.samAPI?.openLabWindow?.('configuration')}
              onToggleLive={live.toggleLive}
              onClearChatAndMemory={handleClearAllChatAndMemory}
              isLiveMode={isLiveMode}
              wakeWordEnabled={live.wakeWordEnabled}
              wakeWordListening={live.wakeWordState.isListening}
              wakeWordMode={live.wakeWordState.mode}
              wakeWordSensitivity={live.wakeWordSensitivity}
              wakeWordMicLevel={live.wakeWordState.micLevel}
              wakeWordLastTranscript={live.wakeWordState.lastTranscript}
              wakeWordError={live.wakeWordState.error}
              onToggleWakeWord={live.toggleWakeWordEnabled}
              onChangeWakeWordSensitivity={live.updateWakeWordSensitivity}
              onOpenNotepad={live.openNotepadWindow}
              activeTimers={activeTimers}
              activeAlarms={activeAlarms}
              onCancelTimer={handleCancelTimer}
              onCancelAlarm={handleCancelAlarm}
              artifactQuote={artifactQuote}
              onClearArtifactQuote={() => setArtifactQuote(null)}
            />
          </>
        )}
        </div>
        {openArtifactPath && (
          <ArtifactViewerPanel
            artifactPath={openArtifactPath}
            recentArtifacts={recentArtifacts}
            onSelectArtifact={(p) => setOpenArtifactPath(p)}
            onClose={() => setOpenArtifactPath('')}
            onAskAboutSelection={(quote) => {
              setArtifactQuote(quote)
            }}
          />
        )}
        </div>

        {/* Section 2: Multi-Agent Collaboration Room (mounted alongside Chat for persistent live state) */}
        <div
          className={`flex-1 flex min-h-0 overflow-hidden ${
            mainSection === 'team_room' ? 'sam-section-enter' : 'hidden'
          }`}
        >
          <SubagentTeamPanel
            mode="rooms_only"
            onOpenAgentsBuilder={() =>
              window.samAPI?.openAutomationsWindow
                ? window.samAPI.openAutomationsWindow()
                : window.samAPI?.openLabWindow?.('automations')
            }
          />
        </div>
      </div>

      <div data-sam-theme={theme} className="sam-main-root">
        <HistoryDrawer
          isOpen={isHistoryOpen}
          onClose={() => setIsHistoryOpen(false)}
          onSelectPrompt={(prompt) => handleSendMessage(prompt)}
          activeChatId={activeChatId}
          onNewChat={handleNewChat}
          onSelectChatSession={handleSelectChatSession}
          onDeleteChatSession={handleDeleteChatSession}
        />
      </div>
    </div>
  )
}

const App: React.FC = () => (
  <LiveVoiceProvider pageRole="chat" enableWakeWord={true}>
    <AppInner />
  </LiveVoiceProvider>
)

export default App
