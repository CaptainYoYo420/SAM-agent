import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { AskUserPromptRequest, ImplementationPlan, LiveNotepadSnapshot, SubagentPreviewDraft } from '../types'
import { useWakeWord, WakeWordState } from '../hooks/useWakeWord'

export interface ActiveDelegationState {
  taskId: string
  chatId: string
  task: string
  status: 'running' | 'completed' | 'failed' | 'stopped'
  latestStep: string
  stepsCount: number
  startedAt: number
}

export interface LiveToolActivity {
  name: string
  args: Record<string, any>
  status: 'running' | 'success' | 'failed'
  result?: string
}

export interface LiveCaption {
  sender: 'dev' | 'sam' | 'tool'
  text: string
  timestamp: number
}

export interface LiveTurnPayload {
  userText: string
  modelText: string
  tools: LiveToolActivity[]
}

export interface LiveVoiceContextValue {
  pageRole: string
  isLiveOpen: boolean
  isSessionOwner: boolean
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'error'
  activeModel: string
  activeKeyLabel: string
  isMuted: boolean
  isSpeaking: boolean
  visionEnabled: boolean
  chromeVisionEnabled: boolean
  volumeLevel: number
  listenAndNote: boolean
  activeTool: LiveToolActivity | null
  activeDelegation: ActiveDelegationState | null
  caption: LiveCaption | null
  errorMessage: string | null
  activePlan: ImplementationPlan | null
  activeSubagentDraft: SubagentPreviewDraft | null
  activeNotepad: LiveNotepadSnapshot | null
  pendingAskPrompts: AskUserPromptRequest[]
  wakeWordState: WakeWordState
  wakeWordEnabled: boolean
  wakeWordSensitivity: number
  setWakeWordEnabledLocal: (enabled: boolean) => void
  toggleWakeWordEnabled: () => Promise<void>
  updateWakeWordSensitivity: (sensitivity: number) => void
  startLive: (options?: { listenAndNote?: boolean; initialText?: string; wakePhrase?: string }) => void
  stopLive: () => void
  toggleLive: () => void
  toggleMute: () => void
  toggleVision: () => void
  toggleChromeVision: () => void
  toggleListenAndNote: (forced?: boolean) => Promise<void>
  openNotepadWindow: () => Promise<void>
  sendLiveText: (text: string) => void
  updateUiContext: (patch: Record<string, any>) => void
  notifyPlanUpdated: (plan: ImplementationPlan, editedByUser?: boolean) => void
  refreshActivePlan: (chatId?: string) => Promise<void>
  setActivePlan: React.Dispatch<React.SetStateAction<ImplementationPlan | null>>
  setActiveSubagentDraft: React.Dispatch<React.SetStateAction<SubagentPreviewDraft | null>>
  resolveAskPromptLocally: (requestId: string) => void
  subscribeEvents: (cb: (evt: any) => void) => () => void
  subscribeTurns: (cb: (turn: LiveTurnPayload) => void) => () => void
}

const API_BASE = 'http://127.0.0.1:8765'
const WS_URL = 'ws://127.0.0.1:8765/live/ws'

const LiveVoiceContext = createContext<LiveVoiceContextValue | null>(null)

export function useLiveVoice(): LiveVoiceContextValue {
  const ctx = useContext(LiveVoiceContext)
  if (!ctx) {
    throw new Error('useLiveVoice must be used inside <LiveVoiceProvider>')
  }
  return ctx
}

export function useOptionalLiveVoice(): LiveVoiceContextValue | null {
  return useContext(LiveVoiceContext)
}

export const LiveVoiceProvider: React.FC<{
  pageRole?: string
  enableWakeWord?: boolean
  children: React.ReactNode
}> = ({ pageRole = 'chat', enableWakeWord = false, children }) => {
  const [isLiveOpen, setIsLiveOpen] = useState(false)
  const [isSessionOwner, setIsSessionOwner] = useState(false)
  const [connectionStatus, setConnectionStatus] = useState<
    'disconnected' | 'connecting' | 'connected' | 'error'
  >('disconnected')
  const [activeModel, setActiveModel] = useState('Gemini 3.8 Live')
  const [activeKeyLabel, setActiveKeyLabel] = useState('')
  const [isMuted, setIsMuted] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [visionEnabled, setVisionEnabled] = useState(false)
  const [chromeVisionEnabled, setChromeVisionEnabled] = useState(false)
  const [volumeLevel, setVolumeLevel] = useState(0)
  const [listenAndNote, setListenAndNote] = useState(false)
  const [activeTool, setActiveTool] = useState<LiveToolActivity | null>(null)
  const [activeDelegation, setActiveDelegation] = useState<ActiveDelegationState | null>(null)
  const [caption, setCaption] = useState<LiveCaption | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [activePlan, setActivePlan] = useState<ImplementationPlan | null>(null)
  const [activeSubagentDraft, setActiveSubagentDraft] = useState<SubagentPreviewDraft | null>(null)
  const [activeNotepad, setActiveNotepad] = useState<LiveNotepadSnapshot | null>(null)
  const [pendingAskPrompts, setPendingAskPrompts] = useState<AskUserPromptRequest[]>([])
  const [wakeWordEnabled, setWakeWordEnabled] = useState(true)
  const [wakeWordPhrases, setWakeWordPhrases] = useState<string[]>(['wake up sam', 'hey sam'])
  const [wakeWordSensitivity, setWakeWordSensitivity] = useState(65)
  const wakeSensSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Refs for WebSocket & Web Audio
  const wsRef = useRef<WebSocket | null>(null)
  // Refs for WebRTC Live Interactions API (gemini-live-1 & gemini-live-duplex-1)
  const transportRef = useRef<'websocket' | 'webrtc'>('websocket')
  const rtcPcRef = useRef<RTCPeerConnection | null>(null)
  const rtcDataChannelRef = useRef<RTCDataChannel | null>(null)
  const rtcRemoteAudioRef = useRef<HTMLAudioElement | null>(null)
  const rtcInteractionIdRef = useRef<string>('')
  const rtcSupportsTextInputRef = useRef<boolean>(true)
  const rtcActiveModelRef = useRef<string>('gemini-live-1')
  const rtcTranscriptSourcesRef = useRef<Map<string, 'sam' | 'dev'>>(new Map())
  const rtcHandledCallIdsRef = useRef<Set<string>>(new Set())
  const rtcAnalyserTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const rtcAudioCtxRef = useRef<AudioContext | null>(null)
  const rtcVideoSenderRef = useRef<RTCRtpSender | null>(null)
  const audioContextRef = useRef<AudioContext | null>(null)
  const playbackContextRef = useRef<AudioContext | null>(null)
  const compressorRef = useRef<DynamicsCompressorNode | null>(null)
  const micStreamRef = useRef<MediaStream | null>(null)
  const scriptProcessorRef = useRef<ScriptProcessorNode | null>(null)
  const nextPlayTimeRef = useRef<number>(0)
  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const visionStreamRef = useRef<MediaStream | null>(null)
  const visionTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const isMutedRef = useRef(false)
  const isSessionOwnerRef = useRef(false)
  const turnToolsRef = useRef<LiveToolActivity[]>([])
  const turnUserTextRef = useRef('')
  const turnModelTextRef = useRef('')
  const pendingInitialTextRef = useRef<string | null>(null)
  const pendingListenNoteRef = useRef<boolean | null>(null)
  const lastNotepadOpenTsRef = useRef(0)

  const bcRef = useRef<BroadcastChannel | null>(null)
  const eventSubscribersRef = useRef<Set<(evt: any) => void>>(new Set())
  const turnSubscribersRef = useRef<Set<(turn: LiveTurnPayload) => void>>(new Set())

  isMutedRef.current = isMuted
  isSessionOwnerRef.current = isSessionOwner

  const notifyEventSubscribers = useCallback((evt: any) => {
    eventSubscribersRef.current.forEach((cb) => {
      try {
        cb(evt)
      } catch {}
    })
  }, [])

  const subscribeEvents = useCallback((cb: (evt: any) => void) => {
    eventSubscribersRef.current.add(cb)
    return () => {
      eventSubscribersRef.current.delete(cb)
    }
  }, [])

  const subscribeTurns = useCallback((cb: (turn: LiveTurnPayload) => void) => {
    turnSubscribersRef.current.add(cb)
    return () => {
      turnSubscribersRef.current.delete(cb)
    }
  }, [])

  const broadcastState = useCallback(
    (patch: Record<string, any>) => {
      try {
        bcRef.current?.postMessage({ kind: 'state', from: pageRole, ...patch })
      } catch {}
    },
    [pageRole]
  )

  const triggerOpenNotepadWindowOnce = useCallback(() => {
    const now = Date.now()
    if (now - lastNotepadOpenTsRef.current < 1500) return
    lastNotepadOpenTsRef.current = now
    if (pageRole === 'chat' || isSessionOwnerRef.current) {
      window.samAPI?.openNotepadWindow?.().catch?.(() => {})
    }
  }, [pageRole])

  // Load initial Live config (wakeWord settings, plans, notepad state)
  useEffect(() => {
    const loadInitial = async () => {
      try {
        const res = await fetch(`${API_BASE}/live/config`)
        if (res.ok) {
          const cfg = await res.json()
          if (typeof cfg.wake_word_enabled === 'boolean') {
            setWakeWordEnabled(cfg.wake_word_enabled)
          }
          if (Array.isArray(cfg.wake_word_phrases) && cfg.wake_word_phrases.length > 0) {
            setWakeWordPhrases(cfg.wake_word_phrases)
          }
          if (typeof cfg.wake_word_sensitivity === 'number') {
            setWakeWordSensitivity(Math.max(0, Math.min(100, Math.round(cfg.wake_word_sensitivity))))
          }
        }
      } catch {}

      try {
        const pRes = await fetch(`${API_BASE}/plans`)
        if (pRes.ok) {
          const pd = await pRes.json()
          const plan = pd.active_plan || null
          const pStatus = String(plan?.status || '').toLowerCase()
          if (plan && !plan.dismissed && !['completed', 'archived', 'rejected'].includes(pStatus)) {
            setActivePlan(plan)
          } else {
            setActivePlan(null)
          }
        }
      } catch {}

      try {
        const nRes = await fetch(`${API_BASE}/notepad/state`)
        if (nRes.ok) {
          const nd = await nRes.json()
          setActiveNotepad(nd)
          if (typeof nd.listen_and_note === 'boolean') {
            setListenAndNote(nd.listen_and_note)
          }
        }
      } catch {}
    }
    loadInitial()

    const unsubCfg = window.samAPI?.onConfigUpdated?.((cfg: any) => {
      if (cfg && typeof cfg.wakeWordEnabled === 'boolean') {
        setWakeWordEnabled(cfg.wakeWordEnabled)
      }
      if (Array.isArray(cfg?.wakeWordPhrases) && cfg.wakeWordPhrases.length > 0) {
        setWakeWordPhrases(cfg.wakeWordPhrases)
      }
      const nextSens = cfg?.wakeWordSensitivity ?? cfg?.wake_word_sensitivity
      if (typeof nextSens === 'number' && !Number.isNaN(nextSens)) {
        setWakeWordSensitivity(Math.max(0, Math.min(100, Math.round(nextSens))))
      }
    })
    return () => {
      unsubCfg?.()
    }
  }, [])

  const resolveAskPromptLocally = useCallback((requestId: string) => {
    setPendingAskPrompts((prev) => prev.filter((p) => p.request_id !== requestId))
  }, [])

  // Subscribe to backend /live/events SSE so non-owner windows receive real-time events too
  useEffect(() => {
    let es: EventSource | null = null
    let cancelled = false

    const hydratePendingPrompts = async () => {
      try {
        const res = await fetch(`${API_BASE}/api/ask-user/pending`)
        if (!res.ok || cancelled) return
        const data = await res.json()
        if (Array.isArray(data?.prompts)) {
          setPendingAskPrompts(data.prompts.filter((p: any) => p && p.request_id && p.status === 'pending'))
        }
      } catch {}
    }

    const connectSse = () => {
      if (cancelled) return
      try {
        hydratePendingPrompts()
        es = new EventSource(`${API_BASE}/live/events`)
        es.onopen = () => {
          hydratePendingPrompts()
        }
        const handleIncoming = (raw: string) => {
          try {
            const evt = JSON.parse(raw)
            if (evt.type === 'ping' || evt.type === 'ready') return
            if (evt.type === 'notepad_updated' && evt.notepad) {
              setActiveNotepad(evt.notepad)
              if (typeof evt.notepad.listen_and_note === 'boolean') {
                setListenAndNote(evt.notepad.listen_and_note)
              }
            } else if (evt.type === 'open_notepad_window') {
              if (evt.notepad) setActiveNotepad(evt.notepad)
              triggerOpenNotepadWindowOnce()
            } else if (evt.type === 'listen_and_note_changed') {
              setListenAndNote(Boolean(evt.listen_and_note))
            } else if (evt.type === 'plan_updated' && evt.plan) {
              setActivePlan(evt.plan.dismissed ? null : evt.plan)
            } else if (evt.type === 'plan_deleted') {
              setActivePlan((prev) => (prev?.plan_id === evt.plan_id ? null : prev))
            } else if (evt.type === 'subagent_preview_updated') {
              if (evt.approved || evt.dismissed) {
                setActiveSubagentDraft(null)
              } else if (evt.draft) {
                setActiveSubagentDraft(evt.draft)
              }
            } else if (evt.type === 'ask_user_requested' && evt.prompt?.request_id) {
              setPendingAskPrompts((prev) => {
                const next = prev.filter((p) => p.request_id !== evt.prompt.request_id)
                return evt.prompt.status === 'pending' ? [...next, evt.prompt] : next
              })
            } else if (evt.type === 'ask_user_resolved' && evt.request_id) {
              setPendingAskPrompts((prev) => prev.filter((p) => p.request_id !== evt.request_id))
            } else if (evt.type === 'chat_delegation_started') {
              const delState: ActiveDelegationState = {
                taskId: String(evt.task_id || ''),
                chatId: String(evt.chat_id || ''),
                task: String(evt.task || 'Delegated task'),
                status: 'running',
                latestStep: 'Main SAM started working in Chat Mode...',
                stepsCount: 0,
                startedAt: Number(evt.timestamp_ms || Date.now()),
              }
              setActiveDelegation(delState)
              broadcastState({ activeDelegation: delState })
            } else if (evt.type === 'chat_delegation_step') {
              const inner = evt.event || {}
              const innerType = String(inner.type || '')
              setActiveDelegation((prev) => {
                if (!prev || (evt.task_id && prev.taskId && prev.taskId !== evt.task_id)) return prev
                const next: ActiveDelegationState = { ...prev }
                if (innerType === 'status') {
                  const st = String(inner.data || inner.message || '').trim()
                  if (st) next.latestStep = st
                } else if (innerType === 'step') {
                  next.stepsCount += 1
                  const sObj = inner.step || inner
                  const act = String(sObj.action || sObj.command || '').trim()
                  if (act) next.latestStep = act
                }
                broadcastState({ activeDelegation: next })
                return next
              })
            } else if (evt.type === 'chat_delegation_complete') {
              setActiveDelegation((prev) => {
                if (!prev) return null
                const doneStatus = evt.status === 'failed' ? 'failed' : (evt.status === 'stopped' ? 'stopped' : 'completed')
                const finished: ActiveDelegationState = {
                  ...prev,
                  status: doneStatus,
                  latestStep: doneStatus === 'completed' ? 'Completed — see Chat Window.' : String(evt.final_text || doneStatus),
                  stepsCount: Array.isArray(evt.steps) ? evt.steps.length : prev.stepsCount,
                }
                broadcastState({ activeDelegation: finished })
                setTimeout(() => {
                  setActiveDelegation((cur) => (cur?.taskId === finished.taskId && cur.status !== 'running' ? null : cur))
                }, 4000)
                return finished
              })
            } else if (evt.type === 'webrtc_delegation_complete' && evt.note) {
              const dc = rtcDataChannelRef.current
              if (transportRef.current === 'webrtc' && dc && dc.readyState === 'open') {
                if (rtcSupportsTextInputRef.current) {
                  try {
                    dc.send(
                      JSON.stringify({
                        event_type: 'input',
                        content: [{ type: 'text', text: String(evt.note) }],
                      })
                    )
                  } catch {}
                } else {
                  // Full-duplex models reject discrete text inputs (1007); surface result in caption only.
                  const cap: LiveCaption = {
                    sender: 'sam',
                    text: 'Main SAM finished the delegated task — see Chat Window.',
                    timestamp: Date.now(),
                  }
                  setCaption(cap)
                  broadcastState({ caption: cap })
                }
              }
            }
            notifyEventSubscribers(evt)
          } catch {}
        }

        es.onmessage = (e) => handleIncoming(e.data)
        ;[
          'notepad_updated',
          'open_notepad_window',
          'listen_and_note_changed',
          'plan_updated',
          'plan_deleted',
          'addons_updated',
          'workflow_updated',
          'ui_context_updated',
          'subagent_preview_updated',
          'subagents_updated',
          'team_room_message',
          'team_room_status',
          'team_room_handoff_to_sam',
          'ask_user_requested',
          'ask_user_resolved',
          'chat_delegation_started',
          'chat_delegation_step',
          'chat_delegation_complete',
          'webrtc_delegation_complete',
        ].forEach((evName) => {
          es?.addEventListener(evName, (e: any) => handleIncoming(e.data))
        })
      } catch {}
    }

    connectSse()
    return () => {
      cancelled = true
      try {
        es?.close()
      } catch {}
    }
  }, [notifyEventSubscribers, triggerOpenNotepadWindowOnce])

  const stopAllPlayback = useCallback(() => {
    activeSourcesRef.current.forEach((src) => {
      try {
        src.stop()
        src.disconnect()
      } catch {}
    })
    activeSourcesRef.current = []
    if (playbackContextRef.current) {
      nextPlayTimeRef.current = playbackContextRef.current.currentTime
    }
    setIsSpeaking(false)
  }, [])

  const stopVisionCapture = useCallback(() => {
    if (visionTimerRef.current) {
      clearInterval(visionTimerRef.current)
      visionTimerRef.current = null
    }
    if (visionStreamRef.current) {
      visionStreamRef.current.getTracks().forEach((t) => t.stop())
      visionStreamRef.current = null
    }
    setVisionEnabled(false)
    broadcastState({ visionEnabled: false })
  }, [broadcastState])

  const stopAudio = useCallback(() => {
    if (scriptProcessorRef.current) {
      try {
        scriptProcessorRef.current.disconnect()
      } catch {}
      scriptProcessorRef.current = null
    }
    if (audioContextRef.current) {
      try {
        audioContextRef.current.close()
      } catch {}
      audioContextRef.current = null
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((t) => t.stop())
      micStreamRef.current = null
    }
    stopAllPlayback()
    if (playbackContextRef.current) {
      try {
        playbackContextRef.current.close()
      } catch {}
      playbackContextRef.current = null
      compressorRef.current = null
    }
    nextPlayTimeRef.current = 0
    setVolumeLevel(0)
  }, [stopAllPlayback])

  const playPcmChunk = useCallback(async (base64Data: string, mimeType?: string) => {
    try {
      if (!playbackContextRef.current || playbackContextRef.current.state === 'closed') {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
        playbackContextRef.current = new AudioCtx()
        compressorRef.current = null
        nextPlayTimeRef.current = 0
      }
      const ctx = playbackContextRef.current
      if (ctx.state === 'suspended') {
        await ctx.resume().catch(() => {})
      }

      if (!compressorRef.current) {
        try {
          const comp = ctx.createDynamicsCompressor()
          comp.threshold.setValueAtTime(-24, ctx.currentTime)
          comp.knee.setValueAtTime(25, ctx.currentTime)
          comp.ratio.setValueAtTime(3, ctx.currentTime)
          comp.attack.setValueAtTime(0.003, ctx.currentTime)
          comp.release.setValueAtTime(0.25, ctx.currentTime)
          comp.connect(ctx.destination)
          compressorRef.current = comp
        } catch {
          compressorRef.current = null
        }
      }

      const binaryStr = window.atob(base64Data)
      const len = binaryStr.length
      if (len < 2) return
      const bytes = new Uint8Array(len)
      for (let i = 0; i < len; i++) {
        bytes[i] = binaryStr.charCodeAt(i)
      }
      const sampleCount = Math.floor(len / 2)
      if (sampleCount === 0) return

      const float32 = new Float32Array(sampleCount)
      const view = new DataView(bytes.buffer, bytes.byteOffset, sampleCount * 2)
      for (let i = 0; i < sampleCount; i++) {
        float32[i] = view.getInt16(i * 2, true) / 32768.0
      }

      const rateMatch = /rate=(\d+)/i.exec(String(mimeType || ''))
      const sampleRate = rateMatch ? Math.max(8000, Math.min(48000, Number(rateMatch[1]) || 24000)) : 24000
      const audioBuffer = ctx.createBuffer(1, sampleCount, sampleRate)
      audioBuffer.getChannelData(0).set(float32)

      const source = ctx.createBufferSource()
      source.buffer = audioBuffer
      if (compressorRef.current) {
        source.connect(compressorRef.current)
      } else {
        source.connect(ctx.destination)
      }

      const now = ctx.currentTime
      const JITTER_BUFFER_SEC = 0.06
      // Guard against stale future schedule offsets across reconnects or long silence
      if (nextPlayTimeRef.current < now || nextPlayTimeRef.current - now > 10.0) {
        nextPlayTimeRef.current = now + JITTER_BUFFER_SEC
      }

      source.start(nextPlayTimeRef.current)
      nextPlayTimeRef.current += audioBuffer.duration

      activeSourcesRef.current.push(source)
      setIsSpeaking(true)

      source.onended = () => {
        const idx = activeSourcesRef.current.indexOf(source)
        if (idx >= 0) activeSourcesRef.current.splice(idx, 1)
        if (activeSourcesRef.current.length === 0) {
          setIsSpeaking(false)
        }
      }
    } catch (err) {
      console.error('[LiveVoice] Playback error:', err)
    }
  }, [])

  const startMic = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
      micStreamRef.current = stream

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const audioCtx = new AudioCtx({ sampleRate: 16000 })
      await audioCtx.resume().catch(() => {})
      audioContextRef.current = audioCtx

      const source = audioCtx.createMediaStreamSource(stream)
      const processor = audioCtx.createScriptProcessor(2048, 1, 1)
      const silentGain = audioCtx.createGain()
      silentGain.gain.value = 0
      scriptProcessorRef.current = processor

      processor.onaudioprocess = (e) => {
        if (isMutedRef.current || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
          setVolumeLevel(0)
          return
        }

        const inputData = e.inputBuffer.getChannelData(0)
        let sumSquares = 0
        const pcm16 = new Int16Array(inputData.length)
        for (let i = 0; i < inputData.length; i++) {
          const s = Math.max(-1, Math.min(1, inputData[i]))
          sumSquares += s * s
          pcm16[i] = s < 0 ? s * 32768 : s * 32767
        }

        const rms = Math.sqrt(sumSquares / inputData.length)
        const scaled = Math.min(1, rms * 4.5)
        setVolumeLevel((prev) => (Math.abs(scaled - prev) > 0.04 ? scaled : prev))

        const bytes = new Uint8Array(pcm16.buffer)
        let binary = ''
        for (let i = 0; i < bytes.byteLength; i++) {
          binary += String.fromCharCode(bytes[i])
        }
        const b64 = window.btoa(binary)

        try {
          wsRef.current.send(JSON.stringify({ type: 'audio', data: b64 }))
        } catch {}
      }

      source.connect(processor)
      processor.connect(silentGain)
      silentGain.connect(audioCtx.destination)
    } catch (err: any) {
      console.error('[LiveVoice] Microphone error:', err)
      setErrorMessage(`Microphone access denied: ${err?.message || err}`)
    }
  }, [])

  const cleanupWebRTC = useCallback(() => {
    if (rtcAnalyserTimerRef.current) {
      clearInterval(rtcAnalyserTimerRef.current)
      rtcAnalyserTimerRef.current = null
    }
    if (rtcAudioCtxRef.current) {
      try {
        rtcAudioCtxRef.current.close()
      } catch {}
      rtcAudioCtxRef.current = null
    }
    if (rtcDataChannelRef.current) {
      try {
        rtcDataChannelRef.current.close()
      } catch {}
      rtcDataChannelRef.current = null
    }
    rtcVideoSenderRef.current = null
    if (rtcPcRef.current) {
      try {
        rtcPcRef.current.getSenders().forEach((s) => {
          try {
            s.track?.stop()
          } catch {}
        })
        rtcPcRef.current.close()
      } catch {}
      rtcPcRef.current = null
    }
    if (rtcRemoteAudioRef.current) {
      try {
        rtcRemoteAudioRef.current.pause()
        rtcRemoteAudioRef.current.srcObject = null
        rtcRemoteAudioRef.current.remove()
      } catch {}
      rtcRemoteAudioRef.current = null
    }
    if (rtcInteractionIdRef.current) {
      const iid = rtcInteractionIdRef.current
      rtcInteractionIdRef.current = ''
      fetch(`${API_BASE}/live/webrtc/close`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ interaction_id: iid }),
      }).catch(() => {})
    }
    rtcTranscriptSourcesRef.current.clear()
    rtcHandledCallIdsRef.current.clear()
    rtcSupportsTextInputRef.current = true
  }, [])

  const disconnectLive = useCallback(() => {
    stopAudio()
    stopVisionCapture()
    cleanupWebRTC()
    setChromeVisionEnabled(false)
    if (wsRef.current) {
      try {
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: 'chrome_vision', enabled: false }))
        }
        wsRef.current.close()
      } catch {}
      wsRef.current = null
    }
    transportRef.current = 'websocket'
    setIsSessionOwner(false)
    isSessionOwnerRef.current = false
    setIsLiveOpen(false)
    setConnectionStatus('disconnected')
    setIsSpeaking(false)
    setActiveTool(null)
    turnToolsRef.current = []
    turnUserTextRef.current = ''
    turnModelTextRef.current = ''
    broadcastState({
      isLiveOpen: false,
      connectionStatus: 'disconnected',
      isSpeaking: false,
      chromeVisionEnabled: false,
      activeTool: null,
      volumeLevel: 0,
    })
  }, [broadcastState, cleanupWebRTC, stopAudio, stopVisionCapture])

  const sendWebRTCTextEvent = useCallback((text: string, _turnComplete = true) => {
    const dc = rtcDataChannelRef.current
    if (!dc || dc.readyState !== 'open') return
    // gemini-live-duplex-1 closes the session (1007) if given discrete text input.
    if (!rtcSupportsTextInputRef.current) return
    try {
      dc.send(
        JSON.stringify({
          event_type: 'input',
          content: [{ type: 'text', text }],
        })
      )
    } catch {}
  }, [])

  const flushWebRTCTurn = useCallback(() => {
    const u = turnUserTextRef.current.trim()
    const m = turnModelTextRef.current.trim()
    const tools = [...turnToolsRef.current]
    if (!u && !m && tools.length === 0) return
    turnUserTextRef.current = ''
    turnModelTextRef.current = ''
    turnToolsRef.current = []
    if (u || m) {
      fetch(`${API_BASE}/live/webrtc/turn`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_text: u, model_text: m }),
      }).catch(() => {})
    }
    const turnPayload: LiveTurnPayload = { userText: u, modelText: m, tools }
    turnSubscribersRef.current.forEach((cb) => {
      try {
        cb(turnPayload)
      } catch {}
    })
  }, [])

  const handleWebRTCDataMessage = useCallback(
    async (raw: string) => {
      try {
        const evt = JSON.parse(raw)
        const evType = String(evt.event_type || evt.type || '').toLowerCase()

        // Track transcript_id -> speaker source ('sam' | 'dev') for Live Interactions API
        if (evType === 'output.transcript.start' || evType === 'input.transcript.start') {
          const tid = String(evt.transcript_id || '')
          const srcRaw = String(evt.source || (evType.startsWith('input.') ? 'user' : 'model')).toLowerCase()
          const speaker: 'sam' | 'dev' = srcRaw === 'user' || srcRaw === 'human' || srcRaw === 'dev' ? 'dev' : 'sam'
          if (tid) rtcTranscriptSourcesRef.current.set(tid, speaker)
          if (speaker === 'sam') {
            setIsSpeaking(true)
            broadcastState({ isSpeaking: true })
          }
          return
        }

        if (evType === 'output.transcript.delta' || evType === 'input.transcript.delta') {
          const tid = String(evt.transcript_id || '')
          const mapped = tid ? rtcTranscriptSourcesRef.current.get(tid) : undefined
          const inlineSrc = String(evt.source || '').toLowerCase()
          const speaker: 'sam' | 'dev' =
            mapped ||
            (inlineSrc === 'user' || inlineSrc === 'human' || inlineSrc === 'dev'
              ? 'dev'
              : inlineSrc === 'model' || inlineSrc === 'assistant' || inlineSrc === 'sam'
              ? 'sam'
              : evType.startsWith('input.')
              ? 'dev'
              : 'sam')
          const chunk = String(evt.text || evt.delta?.text || '')
          if (chunk) {
            if (speaker === 'dev') {
              turnUserTextRef.current = `${turnUserTextRef.current}${chunk}`.replace(/\s+/g, ' ').trimStart()
            } else {
              turnModelTextRef.current = `${turnModelTextRef.current}${chunk}`.replace(/\s+/g, ' ').trimStart()
            }
            const cap: LiveCaption = {
              sender: speaker,
              text: speaker === 'dev' ? turnUserTextRef.current.trim() : turnModelTextRef.current.trim(),
              timestamp: Date.now(),
            }
            setCaption(cap)
            broadcastState({ caption: cap })
          }
          return
        }

        if (evType === 'output.transcript.stop' || evType === 'input.transcript.stop') {
          const tid = String(evt.transcript_id || '')
          const mapped = tid ? rtcTranscriptSourcesRef.current.get(tid) : undefined
          if (tid) rtcTranscriptSourcesRef.current.delete(tid)
          const isSam = mapped === 'sam' || (!mapped && evType === 'output.transcript.stop')
          if (isSam) {
            setIsSpeaking(false)
            broadcastState({ isSpeaking: false })
            flushWebRTCTurn()
          }
          return
        }

        // Legacy/alternate transcript shapes
        const inTr = evt.input_transcription?.text || evt.server_content?.input_transcription?.text
        if (inTr) {
          turnUserTextRef.current = `${turnUserTextRef.current} ${String(inTr)}`.trim()
          const cap: LiveCaption = { sender: 'dev', text: turnUserTextRef.current, timestamp: Date.now() }
          setCaption(cap)
          broadcastState({ caption: cap })
        }
        const outTr =
          evt.output_transcription?.text ||
          evt.server_content?.output_transcription?.text ||
          (evType === 'content.delta' && evt.delta?.type === 'text' ? evt.delta?.text : '')
        if (outTr) {
          turnModelTextRef.current = `${turnModelTextRef.current} ${String(outTr)}`.trim()
          const cap: LiveCaption = { sender: 'sam', text: turnModelTextRef.current, timestamp: Date.now() }
          setCaption(cap)
          broadcastState({ caption: cap })
        }

        // Audio activity & interruption signals
        if (evType === 'output.audio.start') {
          setIsSpeaking(true)
          broadcastState({ isSpeaking: true })
          return
        }
        if (evType === 'output.audio.stop') {
          setIsSpeaking(false)
          broadcastState({ isSpeaking: false })
          return
        }
        if (evType === 'output.interrupted' || evType === 'interrupted' || evt.server_content?.interrupted) {
          setIsSpeaking(false)
          broadcastState({ isSpeaking: false })
          return
        }

        // Tool / Function calls (exact Live Interactions API format: event_type='function_call', call_id, name, arguments)
        const toolCalls: Array<{ id: string; name: string; args: Record<string, any> }> = []
        const parseArgs = (rawArgs: any): Record<string, any> => {
          if (!rawArgs) return {}
          if (typeof rawArgs === 'string') {
            try {
              const p = JSON.parse(rawArgs)
              return p && typeof p === 'object' ? p : {}
            } catch {
              return {}
            }
          }
          return typeof rawArgs === 'object' ? rawArgs : {}
        }

        if (evType === 'function_call' || evType === 'tool_call') {
          if (evt.name) {
            toolCalls.push({
              id: String(evt.call_id || evt.id || ''),
              name: String(evt.name),
              args: parseArgs(evt.arguments ?? evt.args),
            })
          } else if (Array.isArray(evt.function_calls)) {
            for (const c of evt.function_calls) {
              toolCalls.push({
                id: String(c.call_id || c.id || ''),
                name: String(c.name || ''),
                args: parseArgs(c.arguments ?? c.args),
              })
            }
          }
        } else if (Array.isArray(evt.tool_call?.function_calls)) {
          for (const c of evt.tool_call.function_calls) {
            toolCalls.push({
              id: String(c.call_id || c.id || ''),
              name: String(c.name || ''),
              args: parseArgs(c.arguments ?? c.args),
            })
          }
        }

        if (toolCalls.length > 0) {
          for (const tc of toolCalls) {
            if (!tc.name) continue
            if (tc.id && rtcHandledCallIdsRef.current.has(tc.id)) continue
            if (tc.id) rtcHandledCallIdsRef.current.add(tc.id)

            const startObj: LiveToolActivity = { name: tc.name, args: tc.args, status: 'running' }
            setActiveTool(startObj)
            broadcastState({ activeTool: startObj })

            let callResult = 'Completed'
            let callIdOut = tc.id
            try {
              const res = await fetch(`${API_BASE}/live/webrtc/tool`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: tc.name, args: tc.args, id: tc.id }),
              })
              const data = await res.json()
              callResult = String(data.result || 'Completed')
              const uiSummary = String(data.remarks || callResult).slice(0, 500)
              callIdOut = String(data.id || tc.id)
              const isDelegated = data.status === 'delegated'
              const finished: LiveToolActivity = {
                name: tc.name,
                args: {},
                status: isDelegated ? 'running' : (data.status === 'success' ? 'success' : 'failed'),
                result: uiSummary,
              }
              turnToolsRef.current.push(finished)
              setActiveTool(finished)
              broadcastState({ activeTool: finished })
              if (!isDelegated) {
                setTimeout(() => {
                  setActiveTool((cur) => (cur?.name === finished.name && cur.status !== 'running' ? null : cur))
                }, 2600)
              }
            } catch (toolErr: any) {
              callResult = `Error executing ${tc.name}: ${toolErr?.message || toolErr}`
              const failed: LiveToolActivity = {
                name: tc.name,
                args: {},
                status: 'failed',
                result: callResult,
              }
              turnToolsRef.current.push(failed)
              setActiveTool(failed)
              broadcastState({ activeTool: failed })
            }

            // Send exact Live Interactions API function_result event back over DataChannel
            const dc = rtcDataChannelRef.current
            if (dc && dc.readyState === 'open') {
              try {
                dc.send(
                  JSON.stringify({
                    event_type: 'function_result',
                    call_id: callIdOut,
                    name: tc.name,
                    result: callResult,
                  })
                )
              } catch (sendErr) {
                console.warn('[LiveVoice WebRTC] failed sending function_result:', sendErr)
              }
            }
          }
          return
        }

        // Turn completion (Live Interactions API sends interaction.status_update status='idle')
        if (
          (evType === 'interaction.status_update' && String(evt.status || '').toLowerCase() === 'idle') ||
          evType === 'turn_complete' ||
          evType === 'interaction.complete' ||
          evt.server_content?.turn_complete
        ) {
          setIsSpeaking(false)
          broadcastState({ isSpeaking: false })
          flushWebRTCTurn()
          return
        }

        if (evType === 'error' && evt.error) {
          const msg = String(evt.error?.message || evt.message || 'WebRTC Live error')
          console.error('[LiveVoice WebRTC] server error:', evt)
          setErrorMessage(msg)
          broadcastState({ errorMessage: msg })
        }
      } catch (e) {
        console.debug('[LiveVoice WebRTC] event parse error:', e)
      }
    },
    [broadcastState, flushWebRTCTurn]
  )

  const startWebRTCLive = useCallback(
    async (requestedModel?: string) => {
      transportRef.current = 'webrtc'
      try {
        // 1. Create interaction & mint ephemeral auth_token on backend (includes all 78 tools + agent-desktop prompt)
        const sessRes = await fetch(`${API_BASE}/live/webrtc/session`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ model: requestedModel || undefined }),
        })
        if (!sessRes.ok) {
          const errBody = await sessRes.text()
          throw new Error(`WebRTC session creation failed (${sessRes.status}): ${errBody}`)
        }
        const sess = await sessRes.json()
        const interactionId = String(sess.interaction_id || '')
        const authToken = String(sess.auth_token || '')
        const mdl = String(sess.model || requestedModel || 'gemini-live-1')
        rtcInteractionIdRef.current = interactionId
        rtcActiveModelRef.current = mdl
        rtcSupportsTextInputRef.current =
          typeof sess.supports_text_input === 'boolean'
            ? sess.supports_text_input
            : mdl !== 'gemini-live-duplex-1'
        rtcTranscriptSourcesRef.current.clear()
        rtcHandledCallIdsRef.current.clear()

        // 2. Initialize WebRTC PeerConnection & attach local mic
        const pc = new RTCPeerConnection({
          iceServers: [{ urls: 'stun:stun.l.google.com:19302' }],
        })
        rtcPcRef.current = pc

        const remoteAudio = document.createElement('audio')
        remoteAudio.autoplay = true
        remoteAudio.style.display = 'none'
        document.body.appendChild(remoteAudio)
        rtcRemoteAudioRef.current = remoteAudio

        pc.ontrack = (event) => {
          const [remoteStream] = event.streams
          if (remoteStream && remoteAudio) {
            remoteAudio.srcObject = remoteStream
            remoteAudio.play().catch(() => {})
            setIsSpeaking(true)
            broadcastState({ isSpeaking: true })
          }
        }

        const utf8Decoder = new TextDecoder('utf-8')

        const wireDataChannel = (dc: RTCDataChannel) => {
          try {
            dc.binaryType = 'arraybuffer'
          } catch {}
          if (!rtcDataChannelRef.current || rtcDataChannelRef.current.readyState !== 'open') {
            rtcDataChannelRef.current = dc
          }
          dc.onopen = () => {
            console.log('[LiveVoice WebRTC] DataChannel open:', dc.label)
            rtcDataChannelRef.current = dc
            if (pendingListenNoteRef.current !== null) {
              const flag = pendingListenNoteRef.current
              pendingListenNoteRef.current = null
              fetch(`${API_BASE}/notepad/action`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'set_listen_and_note', listen_and_note: flag }),
              }).catch(() => {})
            }
            if (rtcSupportsTextInputRef.current && pendingInitialTextRef.current) {
              const initTxt = pendingInitialTextRef.current
              pendingInitialTextRef.current = null
              sendWebRTCTextEvent(initTxt, true)
            } else {
              pendingInitialTextRef.current = null
            }
          }
          dc.onmessage = (ev) => {
            const payload = ev.data
            if (typeof payload === 'string') {
              handleWebRTCDataMessage(payload)
            } else if (payload instanceof ArrayBuffer) {
              const decoded = utf8Decoder.decode(payload)
              handleWebRTCDataMessage(decoded)
            } else if (ArrayBuffer.isView(payload)) {
              const decoded = utf8Decoder.decode(
                new Uint8Array(payload.buffer, payload.byteOffset, payload.byteLength)
              )
              handleWebRTCDataMessage(decoded)
            } else if (typeof Blob !== 'undefined' && payload instanceof Blob) {
              payload
                .text()
                .then((txt) => handleWebRTCDataMessage(txt))
                .catch(() => {})
            }
          }
          dc.onerror = (err) => {
            console.error('[LiveVoice WebRTC] DataChannel error:', dc.label, err)
          }
          dc.onclose = () => {
            console.log('[LiveVoice WebRTC] DataChannel closed:', dc.label)
          }
        }

        const eventsDc = pc.createDataChannel('events')
        wireDataChannel(eventsDc)
        pc.ondatachannel = (ev) => {
          console.log('[LiveVoice WebRTC] Remote DataChannel:', ev.channel.label)
          if (ev.channel.label === 'events' || !rtcDataChannelRef.current) {
            wireDataChannel(ev.channel)
          }
        }

        // Capture microphone stream for WebRTC uplink
        const micStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        })
        micStreamRef.current = micStream
        micStream.getAudioTracks().forEach((track) => {
          track.enabled = !isMutedRef.current
          pc.addTrack(track, micStream)
        })

        // Drive wave animation volumeLevel from mic AudioContext analyser
        try {
          const AudioCtx =
            window.AudioContext ||
            (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
          const aCtx = new AudioCtx()
          rtcAudioCtxRef.current = aCtx
          const src = aCtx.createMediaStreamSource(micStream)
          const analyser = aCtx.createAnalyser()
          analyser.fftSize = 256
          src.connect(analyser)
          const buf = new Uint8Array(analyser.frequencyBinCount)
          rtcAnalyserTimerRef.current = setInterval(() => {
            if (isMutedRef.current) {
              setVolumeLevel(0)
              return
            }
            analyser.getByteTimeDomainData(buf)
            let sum = 0
            for (let i = 0; i < buf.length; i++) {
              const v = (buf[i] - 128) / 128
              sum += v * v
            }
            const rms = Math.sqrt(sum / buf.length)
            setVolumeLevel(Math.min(1, rms * 4.5))
          }, 90)
        } catch {}

        pc.onconnectionstatechange = () => {
          if (rtcPcRef.current !== pc) return
          if (pc.connectionState === 'connected') {
            setConnectionStatus('connected')
            setActiveModel(mdl)
            setActiveKeyLabel(String(sess.key_label || ''))
            if (sess.notepad) setActiveNotepad(sess.notepad)
            if (sess.active_plan) setActivePlan(sess.active_plan)
            if (typeof sess.listen_and_note === 'boolean') setListenAndNote(sess.listen_and_note)
            const cap: LiveCaption = { sender: 'sam', text: `Connected (${mdl} · WebRTC)`, timestamp: Date.now() }
            setCaption(cap)
            broadcastState({
              isLiveOpen: true,
              connectionStatus: 'connected',
              activeModel: mdl,
              activeKeyLabel: String(sess.key_label || ''),
              caption: cap,
            })
          } else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
            if (pc.connectionState === 'failed') {
              setConnectionStatus('error')
              setErrorMessage('WebRTC peer connection failed.')
              broadcastState({ connectionStatus: 'error', errorMessage: 'WebRTC peer connection failed.' })
            } else {
              disconnectLive()
            }
          }
        }

        // 3. Create SDP offer, wait briefly for ICE gathering, and exchange with backend proxy (/live/webrtc/offer)
        const offer = await pc.createOffer()
        await pc.setLocalDescription(offer)

        if (pc.iceGatheringState !== 'complete') {
          await new Promise<void>((resolve) => {
            let done = false
            const finish = () => {
              if (done) return
              done = true
              pc.removeEventListener('icegatheringstatechange', onIce)
              resolve()
            }
            const onIce = () => {
              if (pc.iceGatheringState === 'complete') finish()
            }
            pc.addEventListener('icegatheringstatechange', onIce)
            setTimeout(finish, 1500)
          })
        }

        const finalOfferSdp = pc.localDescription?.sdp || offer.sdp || ''

        const offerRes = await fetch(`${API_BASE}/live/webrtc/offer`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            interaction_id: interactionId,
            auth_token: authToken,
            offer_sdp: finalOfferSdp,
          }),
        })
        if (!offerRes.ok) {
          const detail = await offerRes.text()
          throw new Error(`WebRTC SDP negotiation failed (${offerRes.status}): ${detail}`)
        }
        const offerData = await offerRes.json()
        const answerSdp = String(offerData.answer_sdp || '')
        if (!answerSdp) {
          throw new Error('Server did not return an SDP answer.')
        }
        await pc.setRemoteDescription({ type: 'answer', sdp: answerSdp })

        // Mark connected right after SDP answer succeeds (connectionstatechange confirms media)
        setActiveModel(mdl)
        setActiveKeyLabel(String(sess.key_label || ''))
        if (sess.notepad) setActiveNotepad(sess.notepad)
        if (sess.active_plan) setActivePlan(sess.active_plan)
        if (typeof sess.listen_and_note === 'boolean') setListenAndNote(sess.listen_and_note)
        setConnectionStatus('connected')
        const cap: LiveCaption = { sender: 'sam', text: `Connected (${mdl} · WebRTC)`, timestamp: Date.now() }
        setCaption(cap)
        broadcastState({
          isLiveOpen: true,
          connectionStatus: 'connected',
          activeModel: mdl,
          activeKeyLabel: String(sess.key_label || ''),
          caption: cap,
        })
      } catch (err: any) {
        cleanupWebRTC()
        setConnectionStatus('error')
        const errMsg = `WebRTC Live error: ${err?.message || err}`
        setErrorMessage(errMsg)
        broadcastState({ connectionStatus: 'error', errorMessage: errMsg })
      }
    },
    [broadcastState, cleanupWebRTC, disconnectLive, handleWebRTCDataMessage, pageRole, sendWebRTCTextEvent]
  )

  const startLive = useCallback(
    async (options?: { listenAndNote?: boolean; initialText?: string; wakePhrase?: string }) => {
      if (options?.initialText) {
        pendingInitialTextRef.current = options.initialText
      } else {
        const phrase = options?.wakePhrase || 'Wake up SAM'
        pendingInitialTextRef.current = `[SYSTEM WAKE GREETING: Dev just woke you up ("${phrase}"). Respond verbally right away in 1 warm, natural sentence letting Dev know you are awake and listening.]`
      }
      if (options?.listenAndNote !== undefined) {
        pendingListenNoteRef.current = options.listenAndNote
      }

      // If already connected (WebSocket or WebRTC), just show overlay cleanly
      if (
        (wsRef.current &&
          (wsRef.current.readyState === WebSocket.OPEN ||
            wsRef.current.readyState === WebSocket.CONNECTING)) ||
        rtcPcRef.current
      ) {
        setIsLiveOpen(true)
        broadcastState({ isLiveOpen: true })
        return
      }

      nextPlayTimeRef.current = 0
      try {
        if (!playbackContextRef.current || playbackContextRef.current.state === 'closed') {
          const AudioCtx =
            window.AudioContext ||
            (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
          playbackContextRef.current = new AudioCtx()
          compressorRef.current = null
        }
        if (playbackContextRef.current.state === 'suspended') {
          playbackContextRef.current.resume().catch(() => {})
        }
      } catch {}

      setIsSessionOwner(true)
      isSessionOwnerRef.current = true
      setIsLiveOpen(true)
      setConnectionStatus('connecting')
      setErrorMessage(null)
      setActiveTool(null)
      turnToolsRef.current = []
      turnUserTextRef.current = ''
      turnModelTextRef.current = ''

      broadcastState({
        isLiveOpen: true,
        connectionStatus: 'connecting',
        errorMessage: null,
      })

      // Check configured transport: WebRTC (gemini-live-1 / gemini-live-duplex-1) vs WebSocket (gemini-4-live / 3.8-live / etc.)
      try {
        const cfgRes = await fetch(`${API_BASE}/live/config`)
        if (cfgRes.ok) {
          const cfgData = await cfgRes.json()
          if (cfgData?.transport === 'webrtc') {
            await startWebRTCLive(String(cfgData.model || 'gemini-live-1'))
            return
          }
        }
      } catch {}

      transportRef.current = 'websocket'
      try {
        const ws = new WebSocket(WS_URL)
        wsRef.current = ws

        ws.onopen = () => {
          startMic()
          ws.send(
            JSON.stringify({
              type: 'ui_context',
              context: { page: pageRole },
            })
          )
        }

        ws.onmessage = (event) => {
          try {
            const msg = JSON.parse(event.data)
            const msgType = msg.type

            if (msgType === 'status') {
              if (msg.status === 'connected') {
                setConnectionStatus('connected')
                const mdl = String(msg.model || 'Gemini 3.8 Live')
                setActiveModel(mdl)
                setActiveKeyLabel(String(msg.key_label || ''))
                if (msg.notepad) setActiveNotepad(msg.notepad)
                if (msg.active_plan) setActivePlan(msg.active_plan)
                if (typeof msg.listen_and_note === 'boolean') setListenAndNote(msg.listen_and_note)

                const cap: LiveCaption = {
                  sender: 'sam',
                  text: `Connected (${mdl})`,
                  timestamp: Date.now(),
                }
                setCaption(cap)
                broadcastState({
                  isLiveOpen: true,
                  connectionStatus: 'connected',
                  activeModel: mdl,
                  activeKeyLabel: String(msg.key_label || ''),
                  caption: cap,
                })

                if (pendingListenNoteRef.current !== null) {
                  const flag = pendingListenNoteRef.current
                  pendingListenNoteRef.current = null
                  ws.send(JSON.stringify({ type: 'listen_and_note', enabled: flag }))
                }
                if (pendingInitialTextRef.current) {
                  const initTxt = pendingInitialTextRef.current
                  pendingInitialTextRef.current = null
                  ws.send(JSON.stringify({ type: 'text', text: initTxt }))
                }
              } else if (msg.status === 'connecting') {
                setConnectionStatus('connecting')
                broadcastState({ connectionStatus: 'connecting' })
              }
            } else if (msgType === 'audio') {
              playPcmChunk(msg.data, msg.mime_type)
            } else if (msgType === 'chrome_vision_status') {
              const en = Boolean(msg.enabled)
              setChromeVisionEnabled(en)
              broadcastState({ chromeVisionEnabled: en })
              if (msg.connected === false && msg.message) {
                setErrorMessage(String(msg.message))
                setTimeout(() => {
                  setErrorMessage((cur) => (cur === msg.message ? null : cur))
                }, 4000)
              }
            } else if (msgType === 'transcript') {
              const sender = msg.sender === 'sam' ? 'sam' : 'dev'
              const chunk = String(msg.text || '')
              if (sender === 'sam') {
                turnModelTextRef.current = `${turnModelTextRef.current} ${chunk}`.trim()
              } else {
                turnUserTextRef.current = `${turnUserTextRef.current} ${chunk}`.trim()
              }
              const cap: LiveCaption = {
                sender,
                text: sender === 'sam' ? turnModelTextRef.current : turnUserTextRef.current,
                timestamp: Date.now(),
              }
              setCaption(cap)
              broadcastState({ caption: cap })
            } else if (msgType === 'interrupted') {
              stopAllPlayback()
            } else if (msgType === 'tool_start') {
              const toolObj: LiveToolActivity = {
                name: String(msg.name || 'tool'),
                args: msg.args || {},
                status: 'running',
              }
              setActiveTool(toolObj)
              broadcastState({ activeTool: toolObj })
            } else if (msgType === 'tool_end') {
              const isDelegated = msg.status === 'delegated'
              const finished: LiveToolActivity = {
                name: String(msg.name || 'tool'),
                args: {},
                status: isDelegated ? 'running' : (msg.status === 'success' ? 'success' : 'failed'),
                result: String(msg.result || ''),
              }
              turnToolsRef.current.push(finished)
              setActiveTool(finished)
              broadcastState({ activeTool: finished })
              if (!isDelegated) {
                setTimeout(() => {
                  setActiveTool((cur) => (cur?.name === finished.name && cur.status !== 'running' ? null : cur))
                }, 2600)
              }
            } else if (msgType === 'turn_complete') {
              const u = String(msg.user_text || turnUserTextRef.current).trim()
              const m = String(msg.model_text || turnModelTextRef.current).trim()
              const tools = [...turnToolsRef.current]
              turnUserTextRef.current = ''
              turnModelTextRef.current = ''
              turnToolsRef.current = []
              if (u || m || tools.length > 0) {
                const turnPayload: LiveTurnPayload = { userText: u, modelText: m, tools }
                turnSubscribersRef.current.forEach((cb) => {
                  try {
                    cb(turnPayload)
                  } catch {}
                })
              }
            } else if (msgType === 'open_notepad_window') {
              if (msg.notepad) setActiveNotepad(msg.notepad)
              triggerOpenNotepadWindowOnce()
              notifyEventSubscribers(msg)
            } else if (msgType === 'notepad_updated' && msg.notepad) {
              setActiveNotepad(msg.notepad)
              notifyEventSubscribers(msg)
            } else if (msgType === 'plan_updated' && msg.plan) {
              setActivePlan(msg.plan.dismissed ? null : msg.plan)
              notifyEventSubscribers(msg)
            } else if (msgType === 'listen_and_note_changed') {
              setListenAndNote(Boolean(msg.listen_and_note))
              broadcastState({ listenAndNote: Boolean(msg.listen_and_note) })
              notifyEventSubscribers(msg)
            } else if (msgType === 'addons_updated' || msgType === 'workflow_updated') {
              notifyEventSubscribers(msg)
            } else if (msgType === 'error') {
              setConnectionStatus('error')
              const errMsg = String(msg.message || 'Error communicating with Gemini Live')
              setErrorMessage(errMsg)
              broadcastState({ connectionStatus: 'error', errorMessage: errMsg })
            }
          } catch (err) {
            console.error('[LiveVoice WS] parse error:', err)
          }
        }

        ws.onerror = () => {
          if (wsRef.current !== ws) return
          setConnectionStatus('error')
          const errMsg = 'Could not connect to SAM Live sidecar. Verify Gemini key in Settings.'
          setErrorMessage(errMsg)
          broadcastState({ connectionStatus: 'error', errorMessage: errMsg })
        }

        ws.onclose = () => {
          if (wsRef.current !== ws) return
          wsRef.current = null
          stopAudio()
          stopVisionCapture()
          setConnectionStatus('disconnected')
          setIsSessionOwner(false)
          isSessionOwnerRef.current = false
          broadcastState({ connectionStatus: 'disconnected', isLiveOpen: false })
        }
      } catch (err: any) {
        setConnectionStatus('error')
        setErrorMessage(`WebSocket initialization error: ${err?.message || err}`)
      }
    },
    [
      broadcastState,
      notifyEventSubscribers,
      pageRole,
      playPcmChunk,
      startMic,
      startWebRTCLive,
      stopAllPlayback,
      stopAudio,
      stopVisionCapture,
      triggerOpenNotepadWindowOnce,
    ]
  )

  const toggleMute = useCallback(() => {
    if (!isSessionOwnerRef.current) {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'toggleMute' })
      return
    }
    setIsMuted((prev) => {
      const next = !prev
      isMutedRef.current = next
      if (micStreamRef.current) {
        micStreamRef.current.getAudioTracks().forEach((t) => {
          t.enabled = !next
        })
      }
      broadcastState({ isMuted: next })
      return next
    })
  }, [broadcastState])

  const toggleChromeVision = useCallback(() => {
    if (!isSessionOwnerRef.current) {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'toggleChromeVision' })
      return
    }
    setChromeVisionEnabled((prev) => {
      const next = !prev
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        try {
          wsRef.current.send(JSON.stringify({ type: 'chrome_vision', enabled: next }))
        } catch {}
      }
      broadcastState({ chromeVisionEnabled: next })
      return next
    })
  }, [broadcastState])

  const toggleVision = useCallback(async () => {
    if (!isSessionOwnerRef.current) {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'toggleVision' })
      return
    }
    if (visionStreamRef.current) {
      stopVisionCapture()
      return
    }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 1 },
        audio: false,
      })
      visionStreamRef.current = stream
      setVisionEnabled(true)
      broadcastState({ visionEnabled: true })

      const video = document.createElement('video')
      video.srcObject = stream
      video.muted = true
      await video.play()
      const canvas = document.createElement('canvas')
      const ctx2d = canvas.getContext('2d')

      stream.getVideoTracks()[0]?.addEventListener('ended', () => {
        stopVisionCapture()
      })

      if (transportRef.current === 'webrtc' && rtcPcRef.current) {
        const vTrack = stream.getVideoTracks()[0]
        if (vTrack) {
          if (rtcVideoSenderRef.current) {
            await rtcVideoSenderRef.current.replaceTrack(vTrack)
          } else {
            rtcVideoSenderRef.current = rtcPcRef.current.addTrack(vTrack, stream)
          }
        }
        return
      }

      visionTimerRef.current = setInterval(() => {
        if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
        if (!video.videoWidth || !video.videoHeight || !ctx2d) return
        const targetW = Math.min(1024, video.videoWidth)
        const targetH = Math.round((video.videoHeight / video.videoWidth) * targetW)
        canvas.width = targetW
        canvas.height = targetH
        ctx2d.drawImage(video, 0, 0, targetW, targetH)
        const dataUrl = canvas.toDataURL('image/jpeg', 0.68)
        const b64 = dataUrl.split(',')[1]
        if (b64) {
          try {
            wsRef.current.send(JSON.stringify({ type: 'image', data: b64 }))
          } catch {}
        }
      }, 2000)
    } catch (err: any) {
      setVisionEnabled(false)
      const msg = `Screen vision unavailable: ${err?.message || 'permission denied or no capture source found'}`
      setErrorMessage(msg)
      broadcastState({ visionEnabled: false, errorMessage: msg })
      setTimeout(() => {
        setErrorMessage((cur) => (cur === msg ? null : cur))
      }, 4500)
    }
  }, [broadcastState, stopVisionCapture])

  const openNotepadWindow = useCallback(async () => {
    try {
      await fetch(`${API_BASE}/notepad/action`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'open' }),
      })
    } catch {}
    await window.samAPI?.openNotepadWindow?.()
  }, [])

  const toggleListenAndNote = useCallback(
    async (forced?: boolean) => {
      const next = forced !== undefined ? forced : !listenAndNote
      setListenAndNote(next)
      if (next) {
        await window.samAPI?.openNotepadWindow?.()
      }
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'listen_and_note', enabled: next }))
      } else if (!isSessionOwnerRef.current && isLiveOpen) {
        bcRef.current?.postMessage({ kind: 'cmd', action: 'listenAndNote', payload: next })
      } else {
        try {
          const res = await fetch(`${API_BASE}/notepad/action`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'set_listen_and_note', listen_and_note: next }),
          })
          if (res.ok) {
            const snap = await res.json()
            setActiveNotepad(snap)
          }
        } catch {}
      }
    },
    [isLiveOpen, listenAndNote]
  )

  const sendLiveText = useCallback((text: string) => {
    const clean = text.trim()
    if (!clean) return
    if (transportRef.current === 'webrtc' && rtcDataChannelRef.current?.readyState === 'open') {
      sendWebRTCTextEvent(clean, true)
    } else if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'text', text: clean }))
    } else {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'sendLiveText', payload: clean })
    }
  }, [sendWebRTCTextEvent])

  const updateUiContext = useCallback((patch: Record<string, any>) => {
    fetch(`${API_BASE}/live/context`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }).catch(() => {})
    if (transportRef.current === 'webrtc') {
      // Live Interactions API updates UI context via backend state without injecting an unprompted text turn.
      return
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      try {
        wsRef.current.send(JSON.stringify({ type: 'ui_context', context: patch }))
      } catch {}
    } else {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'uiContext', payload: patch })
    }
  }, [])

  const refreshActivePlan = useCallback(async (chatId?: string) => {
    try {
      const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : ''
      const pRes = await fetch(`${API_BASE}/plans${qs}`)
      if (pRes.ok) {
        const pd = await pRes.json()
        const plan = pd.active_plan || null
        const pStatus = String(plan?.status || '').toLowerCase()
        if (plan && !plan.dismissed && !['completed', 'archived', 'rejected'].includes(pStatus)) {
          setActivePlan(plan)
        } else {
          setActivePlan(null)
        }
      }
    } catch {}
  }, [])

  const notifyPlanUpdated = useCallback((plan: ImplementationPlan, editedByUser = true) => {
    setActivePlan(plan)
    if (editedByUser) {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        try {
          wsRef.current.send(JSON.stringify({ type: 'plan_edited_by_user', plan }))
        } catch {}
      } else {
        bcRef.current?.postMessage({ kind: 'cmd', action: 'planEdited', payload: plan })
      }
    }
  }, [])

  const stopLive = useCallback(() => {
    if (!isSessionOwnerRef.current) {
      bcRef.current?.postMessage({ kind: 'cmd', action: 'stopLive' })
      setIsLiveOpen(false)
      return
    }
    disconnectLive()
  }, [disconnectLive])

  const toggleLive = useCallback(() => {
    if (isLiveOpen) {
      stopLive()
    } else {
      startLive()
    }
  }, [isLiveOpen, startLive, stopLive])

  // BroadcastChannel setup across Electron windows
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return
    const bc = new BroadcastChannel('sam-live-sync')
    bcRef.current = bc

    bc.onmessage = (ev) => {
      const msg = ev.data || {}
      if (msg.kind === 'state' && msg.from !== pageRole && !isSessionOwnerRef.current) {
        if (typeof msg.isLiveOpen === 'boolean') setIsLiveOpen(msg.isLiveOpen)
        if (msg.connectionStatus) setConnectionStatus(msg.connectionStatus)
        if (msg.activeModel) setActiveModel(msg.activeModel)
        if (msg.activeKeyLabel !== undefined) setActiveKeyLabel(msg.activeKeyLabel)
        if (typeof msg.isMuted === 'boolean') setIsMuted(msg.isMuted)
        if (typeof msg.isSpeaking === 'boolean') setIsSpeaking(msg.isSpeaking)
        if (typeof msg.visionEnabled === 'boolean') setVisionEnabled(msg.visionEnabled)
        if (typeof msg.chromeVisionEnabled === 'boolean') setChromeVisionEnabled(msg.chromeVisionEnabled)
        if (typeof msg.listenAndNote === 'boolean') setListenAndNote(msg.listenAndNote)
        if ('activeTool' in msg) setActiveTool(msg.activeTool)
        if ('activeDelegation' in msg) setActiveDelegation(msg.activeDelegation)
        if (msg.caption) setCaption(msg.caption)
        if ('errorMessage' in msg) setErrorMessage(msg.errorMessage)
      } else if (msg.kind === 'cmd' && isSessionOwnerRef.current) {
        if (msg.action === 'stopLive') disconnectLive()
        else if (msg.action === 'toggleMute') toggleMute()
        else if (msg.action === 'toggleVision') toggleVision()
        else if (msg.action === 'toggleChromeVision') toggleChromeVision()
        else if (msg.action === 'listenAndNote') toggleListenAndNote(Boolean(msg.payload))
        else if (msg.action === 'sendLiveText') sendLiveText(String(msg.payload || ''))
        else if (msg.action === 'uiContext' && msg.payload) {
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: 'ui_context', context: msg.payload }))
          }
        } else if (msg.action === 'planEdited' && msg.payload) {
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: 'plan_edited_by_user', plan: msg.payload }))
          }
        }
      }
    }

    return () => {
      bc.close()
      bcRef.current = null
    }
  }, [disconnectLive, pageRole, sendLiveText, toggleChromeVision, toggleListenAndNote, toggleMute, toggleVision])

  const toggleWakeWordEnabled = useCallback(async () => {
    const next = !wakeWordEnabled
    setWakeWordEnabled(next)
    try {
      if (window.samAPI?.updateConfig) {
        await window.samAPI.updateConfig({ wakeWordEnabled: next })
      } else {
        await fetch(`${API_BASE}/config`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ wakeWordEnabled: next }),
        })
      }
    } catch {}
  }, [wakeWordEnabled])

  const updateWakeWordSensitivity = useCallback((sensitivity: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(Number(sensitivity) || 0)))
    setWakeWordSensitivity(clamped)
    if (wakeSensSaveTimerRef.current) clearTimeout(wakeSensSaveTimerRef.current)
    wakeSensSaveTimerRef.current = setTimeout(async () => {
      try {
        if (window.samAPI?.updateConfig) {
          await window.samAPI.updateConfig({ wakeWordSensitivity: clamped })
        } else {
          await fetch(`${API_BASE}/config`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ wakeWordSensitivity: clamped }),
          })
        }
      } catch {}
    }, 300)
  }, [])

  // "Wake up SAM" listener active only on primary window while Live Voice is closed
  const wakeWordState = useWakeWord({
    enabled: enableWakeWord && wakeWordEnabled,
    paused: isLiveOpen || connectionStatus === 'connected' || connectionStatus === 'connecting',
    phrases: wakeWordPhrases,
    sensitivity: wakeWordSensitivity,
    apiBase: API_BASE,
    onWake: (matchedPhrase) => {
      startLive({ wakePhrase: matchedPhrase })
    },
  })

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (isSessionOwnerRef.current) {
        disconnectLive()
      }
    }
  }, [disconnectLive])

  const ctxValue = useMemo<LiveVoiceContextValue>(
    () => ({
      pageRole,
      isLiveOpen,
      isSessionOwner,
      connectionStatus,
      activeModel,
      activeKeyLabel,
      isMuted,
      isSpeaking,
      visionEnabled,
      chromeVisionEnabled,
      volumeLevel,
      listenAndNote,
      activeTool,
      activeDelegation,
      caption,
      errorMessage,
      activePlan,
      activeSubagentDraft,
      activeNotepad,
      pendingAskPrompts,
      wakeWordState,
      wakeWordEnabled,
      wakeWordSensitivity,
      setWakeWordEnabledLocal: setWakeWordEnabled,
      toggleWakeWordEnabled,
      updateWakeWordSensitivity,
      startLive,
      stopLive,
      toggleLive,
      toggleMute,
      toggleVision,
      toggleChromeVision,
      toggleListenAndNote,
      openNotepadWindow,
      sendLiveText,
      updateUiContext,
      notifyPlanUpdated,
      refreshActivePlan,
      setActivePlan,
      setActiveSubagentDraft,
      resolveAskPromptLocally,
      subscribeEvents,
      subscribeTurns,
    }),
    [
      pageRole,
      isLiveOpen,
      isSessionOwner,
      connectionStatus,
      activeModel,
      activeKeyLabel,
      isMuted,
      isSpeaking,
      visionEnabled,
      chromeVisionEnabled,
      volumeLevel,
      listenAndNote,
      activeTool,
      activeDelegation,
      caption,
      errorMessage,
      activePlan,
      activeSubagentDraft,
      activeNotepad,
      pendingAskPrompts,
      wakeWordState,
      wakeWordEnabled,
      wakeWordSensitivity,
      toggleWakeWordEnabled,
      updateWakeWordSensitivity,
      startLive,
      stopLive,
      toggleLive,
      toggleMute,
      toggleVision,
      toggleChromeVision,
      toggleListenAndNote,
      openNotepadWindow,
      sendLiveText,
      updateUiContext,
      notifyPlanUpdated,
      refreshActivePlan,
      resolveAskPromptLocally,
      subscribeEvents,
      subscribeTurns,
    ]
  )

  return <LiveVoiceContext.Provider value={ctxValue}>{children}</LiveVoiceContext.Provider>
}
