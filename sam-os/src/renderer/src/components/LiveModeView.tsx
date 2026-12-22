import React, { useState, useEffect, useRef, useCallback } from 'react'
import {
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Eye,
  EyeOff,
  Sparkles,
  Terminal,
  RotateCcw,
  Settings,
  ArrowLeft,
  Activity,
  AlertCircle,
  AudioLines,
  Globe,
} from 'lucide-react'
import { LiveFluidWaveCanvas, LiveWaveMode } from './LiveFluidWaveCanvas'

interface LiveModeViewProps {
  onBackToChat: () => void
  onOpenConfig: () => void
}

interface TranscriptEntry {
  id: string
  sender: 'dev' | 'sam' | 'tool'
  text: string
  timestamp: string
}

export const LiveModeView: React.FC<LiveModeViewProps> = ({ onBackToChat, onOpenConfig }) => {
  const [connectionStatus, setConnectionStatus] = useState<
    'disconnected' | 'connecting' | 'connected' | 'error'
  >('connecting')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [activeModel, setActiveModel] = useState<string>('Gemini 3.8 Live')
  const [isMuted, setIsMuted] = useState(false)
  const [visionEnabled, setVisionEnabled] = useState(false)
  const [chromeVisionEnabled, setChromeVisionEnabled] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [activeTool, setActiveTool] = useState<{ name: string; args: any; status: string } | null>(
    null
  )
  const [transcripts, setTranscripts] = useState<TranscriptEntry[]>([])
  const [volumeLevel, setVolumeLevel] = useState(0)

  // Refs for WebSockets, Web Audio API and media streams
  const wsRef = useRef<WebSocket | null>(null)
  const audioContextRef = useRef<AudioContext | null>(null)
  const playbackContextRef = useRef<AudioContext | null>(null)
  const compressorRef = useRef<DynamicsCompressorNode | null>(null)
  const micStreamRef = useRef<MediaStream | null>(null)
  const scriptProcessorRef = useRef<ScriptProcessorNode | null>(null)
  const visionStreamRef = useRef<MediaStream | null>(null)
  const visionTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const nextPlayTimeRef = useRef<number>(0)
  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const isMutedRef = useRef(false)
  const transcriptBottomRef = useRef<HTMLDivElement | null>(null)

  isMutedRef.current = isMuted

  const addTranscript = (sender: 'dev' | 'sam' | 'tool', text: string) => {
    if (!text.trim()) return
    const now = new Date()
    const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
    setTranscripts((prev) => [
      ...prev.slice(-30),
      {
        id: `tr-${Date.now()}-${Math.random()}`,
        sender,
        text,
        timestamp: timeStr,
      },
    ])
  }

  // Auto-scroll transcripts
  useEffect(() => {
    transcriptBottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [transcripts, activeTool])

  // Clear audio playback queue on interruption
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

  // Play incoming 24kHz PCM linear audio chunks from Gemini Live with jitter buffering & vocal warmth
  const playPcmChunk = useCallback(async (base64Data: string) => {
    try {
      // Recreate closed AudioContext on reconnect so audio playback never silently dies
      if (!playbackContextRef.current || playbackContextRef.current.state === 'closed') {
        playbackContextRef.current = new (window.AudioContext || (window as any).webkitAudioContext)()
        compressorRef.current = null
        nextPlayTimeRef.current = 0
      }
      const ctx = playbackContextRef.current
      if (ctx.state === 'suspended') {
        await ctx.resume().catch(() => {})
      }

      // Initialize warm vocal dynamics compressor to smooth vocal peaks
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

      // Safe DataView extraction of 16-bit signed PCM little-endian
      const sampleCount = Math.floor(len / 2)
      if (sampleCount === 0) return

      const float32 = new Float32Array(sampleCount)
      const view = new DataView(bytes.buffer, bytes.byteOffset, sampleCount * 2)
      for (let i = 0; i < sampleCount; i++) {
        float32[i] = view.getInt16(i * 2, true) / 32768.0
      }

      // Buffer declared at Gemini Live's native 24kHz.
      // Web Audio API sinc-interpolator resamples up to 48kHz hardware cleanly with zero metallic aliasing.
      const audioBuffer = ctx.createBuffer(1, sampleCount, 24000)
      audioBuffer.getChannelData(0).set(float32)

      const source = ctx.createBufferSource()
      source.buffer = audioBuffer

      if (compressorRef.current) {
        source.connect(compressorRef.current)
      } else {
        source.connect(ctx.destination)
      }

      const now = ctx.currentTime
      // Jitter buffer cushion (60ms): Prevents audio buffer underruns, clicks, and robotic stuttering
      const JITTER_BUFFER_SEC = 0.06
      if (nextPlayTimeRef.current < now || nextPlayTimeRef.current - now > 10) {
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
      console.error('[Live] Error playing audio chunk:', err)
    }
  }, [])

  // Start microphone capture at 16kHz PCM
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

      const audioCtx = new (window.AudioContext || (window as any).webkitAudioContext)({
        sampleRate: 16000,
      })
      audioContextRef.current = audioCtx

      if (audioCtx.state === 'suspended') {
        await audioCtx.resume().catch(() => {})
      }
      const source = audioCtx.createMediaStreamSource(stream)
      // Process raw audio in 2048-sample chunks
      const processor = audioCtx.createScriptProcessor(2048, 1, 1)
      scriptProcessorRef.current = processor
      const silentGain = audioCtx.createGain()
      silentGain.gain.value = 0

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

        // Compute volume level for animated orb (0 to 1)
        const rms = Math.sqrt(sumSquares / inputData.length)
        setVolumeLevel(Math.min(1, rms * 4))

        // Convert PCM Int16 to base64
        const bytes = new Uint8Array(pcm16.buffer)
        let binary = ''
        for (let i = 0; i < bytes.byteLength; i++) {
          binary += String.fromCharCode(bytes[i])
        }
        const b64 = window.btoa(binary)

        // Send to backend live WebSocket
        try {
          wsRef.current.send(
            JSON.stringify({
              type: 'audio',
              data: b64,
            })
          )
        } catch {}
      }

      source.connect(processor)
      processor.connect(silentGain)
      silentGain.connect(audioCtx.destination)
    } catch (err: any) {
      console.error('[Live] Microphone access error:', err)
      setErrorMessage(`Microphone access denied: ${err?.message || err}`)
    }
  }, [])

  // Stop mic and audio contexts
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
    if (visionTimerRef.current) {
      clearInterval(visionTimerRef.current)
      visionTimerRef.current = null
    }
    if (visionStreamRef.current) {
      visionStreamRef.current.getTracks().forEach((t) => t.stop())
      visionStreamRef.current = null
    }
    setVisionEnabled(false)
    setChromeVisionEnabled(false)
    nextPlayTimeRef.current = 0
    setVolumeLevel(0)
  }, [stopAllPlayback])

  const toggleChromeVision = useCallback(() => {
    setChromeVisionEnabled((prev) => {
      const next = !prev
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        try {
          wsRef.current.send(JSON.stringify({ type: 'chrome_vision', enabled: next }))
        } catch {}
      }
      return next
    })
  }, [])

  const toggleScreenVision = useCallback(async () => {
    if (visionStreamRef.current) {
      if (visionTimerRef.current) {
        clearInterval(visionTimerRef.current)
        visionTimerRef.current = null
      }
      visionStreamRef.current.getTracks().forEach((t) => t.stop())
      visionStreamRef.current = null
      setVisionEnabled(false)
      return
    }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 1 },
        audio: false,
      })
      visionStreamRef.current = stream
      setVisionEnabled(true)
      const video = document.createElement('video')
      video.srcObject = stream
      video.muted = true
      await video.play()
      const canvas = document.createElement('canvas')
      const ctx2d = canvas.getContext('2d')
      stream.getVideoTracks()[0]?.addEventListener('ended', () => {
        if (visionTimerRef.current) clearInterval(visionTimerRef.current)
        visionTimerRef.current = null
        visionStreamRef.current = null
        setVisionEnabled(false)
      })
      visionTimerRef.current = setInterval(() => {
        if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
        if (!video.videoWidth || !video.videoHeight || !ctx2d) return
        const targetW = Math.min(1024, video.videoWidth)
        const targetH = Math.round((video.videoHeight / video.videoWidth) * targetW)
        canvas.width = targetW
        canvas.height = targetH
        ctx2d.drawImage(video, 0, 0, targetW, targetH)
        const b64 = canvas.toDataURL('image/jpeg', 0.68).split(',')[1]
        if (b64) {
          try {
            wsRef.current.send(JSON.stringify({ type: 'image', data: b64 }))
          } catch {}
        }
      }, 2000)
    } catch {
      setVisionEnabled(false)
    }
  }, [])

  // Establish Live session connection
  const connectLive = useCallback(() => {
    // If already connected or connecting, skip
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return
    }

    nextPlayTimeRef.current = 0
    // Pre-initialize and resume audio playback context inside user click gesture
    try {
      if (!playbackContextRef.current || playbackContextRef.current.state === 'closed') {
        playbackContextRef.current = new (window.AudioContext || (window as any).webkitAudioContext)()
        compressorRef.current = null
      }
      if (playbackContextRef.current.state === 'suspended') {
        playbackContextRef.current.resume().catch(() => {})
      }
    } catch {}

    setConnectionStatus('connecting')
    setErrorMessage(null)
    setActiveTool(null)

    try {
      const ws = new WebSocket('ws://127.0.0.1:8765/live/ws')
      wsRef.current = ws

      ws.onopen = () => {
        startMic()
      }

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data)
          const type = msg.type

          if (type === 'status') {
            if (msg.status === 'connected') {
              setConnectionStatus('connected')
              const modelLabel =
                msg.model === 'gemini-3.8-live'
                  ? 'Gemini 3.8 Live'
                  : msg.model === 'gemini-3.1-flash-live'
                  ? 'Gemini 3.1 Flash Live'
                  : msg.model === 'gemini-2.5-flash-live'
                  ? 'Gemini 2.5 Flash Live'
                  : msg.model || 'Gemini 3.8 Live'
              setActiveModel(modelLabel)
              addTranscript('sam', `Connected to SAM Live (${modelLabel})`)
            } else if (msg.status === 'connecting') {
              setConnectionStatus('connecting')
            }
          } else if (type === 'audio') {
            playPcmChunk(msg.data)
          } else if (type === 'transcript') {
            const sender = msg.sender === 'sam' ? 'sam' : 'dev'
            addTranscript(sender, msg.text)
          } else if (type === 'interrupted') {
            stopAllPlayback()
          } else if (type === 'tool_start') {
            setActiveTool({
              name: msg.name,
              args: msg.args,
              status: 'running',
            })
            addTranscript('tool', `Invoking tool: ${msg.name}`)
          } else if (type === 'tool_end') {
            setActiveTool((prev) => (prev ? { ...prev, status: msg.status } : null))
            addTranscript(
              'tool',
              `Tool ${msg.name} finished: ${String(msg.result || '').slice(0, 120)}`
            )
            setTimeout(() => setActiveTool(null), 3000)
          } else if (type === 'error') {
            setConnectionStatus('error')
            setErrorMessage(msg.message || 'Error communicating with Gemini Live')
          }
        } catch (err) {
          console.error('[Live WS] Parsing error:', err)
        }
      }

      ws.onerror = (e) => {
        console.error('[Live WS] Connection error:', e)
        setConnectionStatus('error')
        setErrorMessage(
          'Could not connect to SAM Live sidecar. Make sure the backend server is running and your Gemini Live API key is configured in Settings.'
        )
      }

      ws.onclose = () => {
        setConnectionStatus('disconnected')
        stopAudio()
      }
    } catch (err: any) {
      setConnectionStatus('error')
      setErrorMessage(`WebSocket initialization error: ${err?.message || err}`)
    }
  }, [playPcmChunk, startMic, stopAudio, stopAllPlayback])

  const disconnectLive = useCallback(() => {
    stopAudio()
    if (wsRef.current) {
      try {
        wsRef.current.close()
      } catch {}
      wsRef.current = null
    }
    setConnectionStatus('disconnected')
    setIsSpeaking(false)
    setActiveTool(null)
  }, [stopAudio])

  // Mount effect: Connect on view load, cleanup on exit
  useEffect(() => {
    connectLive()
    return () => {
      disconnectLive()
    }
  }, []) // Empty deps so re-renders don't drop the connection

  const waveMode: LiveWaveMode =
    connectionStatus === 'error'
      ? 'error'
      : connectionStatus === 'connecting'
      ? 'connecting'
      : isSpeaking
      ? 'speaking'
      : isMuted
      ? 'muted'
      : 'listening'

  const stageEnergy =
    connectionStatus === 'error'
      ? 0.28
      : isSpeaking
      ? 0.9
      : isMuted
      ? 0.04
      : Math.max(0.18, volumeLevel * 1.45)

  return (
    <div className="flex-1 flex flex-col bg-[#06091A] text-slate-100 overflow-hidden relative select-none">
      {/* Top Header Bar */}
      <div className="px-5 py-3 flex items-center justify-between border-b border-white/10 bg-[#080D1F]/90 backdrop-blur-md z-10">
        <div className="flex items-center gap-3">
          <button
            onClick={() => {
              disconnectLive()
              onBackToChat()
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-semibold text-cyan-200 transition cursor-pointer border border-white/10 btn-tactile"
          >
            <ArrowLeft size={13} />
            <span>Chat Mode</span>
          </button>

          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-sm ${
                connectionStatus === 'connected'
                  ? 'bg-emerald-400 animate-pulse'
                  : connectionStatus === 'connecting'
                  ? 'bg-amber-400 animate-pulse'
                  : 'bg-rose-500'
              }`}
            />
            <span className="font-bold text-sm tracking-wide text-white">{activeModel}</span>
            <span
              className={`text-[0.6875rem] uppercase font-mono px-2 py-0.5 rounded-lg border ${
                connectionStatus === 'connected'
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
                  : connectionStatus === 'connecting'
                  ? 'bg-amber-500/15 text-amber-300 border-amber-500/35'
                  : 'bg-rose-500/15 text-rose-300 border-rose-500/35'
              }`}
            >
              {connectionStatus}
            </span>

            {connectionStatus !== 'connected' && connectionStatus !== 'connecting' && (
              <button
                onClick={connectLive}
                className="flex items-center gap-1 px-2.5 py-0.5 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-200 border border-cyan-400/40 text-[0.6875rem] font-semibold transition cursor-pointer"
                title="Connect Live Call"
              >
                <PhoneCall size={11} />
                <span>Connect</span>
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onOpenConfig}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-medium text-slate-200 transition cursor-pointer border border-white/10 btn-tactile"
            title="Configure Gemini Live API Key, Model & Voice"
          >
            <Settings size={13} />
            <span>Live Settings</span>
          </button>
        </div>
      </div>

      {/* Main Non-Circular Panoramic Stage */}
      <div className="flex-1 flex flex-col items-center justify-center p-5 sm:p-8 gap-5 relative overflow-y-auto">
        {connectionStatus === 'error' && (
          <div className="max-w-lg w-full bg-rose-950/75 border border-rose-500/50 rounded-2xl p-4 text-center space-y-2 backdrop-blur-md shadow-xl sam-card-enter z-20">
            <div className="flex items-center justify-center gap-2 text-rose-300 font-bold text-sm">
              <AlertCircle size={16} />
              <span>Connection Failed</span>
            </div>
            <p className="text-xs text-rose-200/90 leading-relaxed">
              {errorMessage ||
                'Please set your dedicated Gemini Live API key in Settings to activate real-time voice mode.'}
            </p>
            <div className="flex justify-center gap-2 pt-1">
              <button
                onClick={onOpenConfig}
                className="px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold text-xs transition cursor-pointer"
              >
                Open Settings
              </button>
              <button
                onClick={connectLive}
                className="px-3.5 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-white font-semibold text-xs transition cursor-pointer flex items-center gap-1.5"
              >
                <RotateCcw size={12} />
                <span>Retry</span>
              </button>
            </div>
          </div>
        )}

        {/* Non-Circular 3D Particle-Mesh Aurora Ribbon Card */}
        <div
          onClick={() => {
            if (connectionStatus !== 'connected' && connectionStatus !== 'connecting') {
              connectLive()
            }
          }}
          className={`relative w-full max-w-3xl h-64 rounded-2xl border border-cyan-500/35 bg-[#050818] overflow-hidden shadow-[0_20px_60px_rgba(6,182,212,0.16)] ${
            connectionStatus !== 'connected' && connectionStatus !== 'connecting' ? 'cursor-pointer group' : ''
          }`}
          title={connectionStatus !== 'connected' ? 'Click to start live session' : undefined}
        >
          <LiveFluidWaveCanvas mode={waveMode} energy={stageEnergy} variant="stage" />

          <div className="absolute top-3 left-3.5 right-3.5 flex items-center justify-between pointer-events-none z-10">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#06091A]/75 border border-white/15 backdrop-blur-md text-[0.6875rem] font-mono font-semibold text-cyan-200">
              {connectionStatus === 'connecting' ? (
                <RotateCcw size={12} className="animate-spin text-cyan-300" />
              ) : (
                <AudioLines size={12} className={isSpeaking ? 'text-cyan-300 animate-pulse' : 'text-indigo-300'} />
              )}
              <span>
                {connectionStatus === 'connecting'
                  ? 'Connecting...'
                  : connectionStatus === 'connected'
                  ? isSpeaking
                    ? 'SAM Speaking'
                    : activeTool
                    ? `Running ${activeTool.name}`
                    : isMuted
                    ? 'Mic Muted'
                    : 'Listening'
                  : 'Click to Start Live Session'}
              </span>
            </div>

            {activeTool && (
              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-500/15 border border-amber-400/40 text-amber-200 text-[0.6875rem] font-mono backdrop-blur-md">
                <Terminal size={11} className="animate-spin" />
                <span>{activeTool.name}</span>
              </div>
            )}
          </div>
        </div>

        {/* Spoken Transcripts Drawer */}
        <div className="w-full max-w-3xl h-44 bg-[#0F141B]/90 border border-slate-800 rounded-2xl p-3.5 flex flex-col justify-end backdrop-blur-md overflow-hidden shadow-inner">
          <div className="text-[0.6875rem] font-mono text-cyan-300/90 uppercase tracking-widest border-b border-white/10 pb-1.5 mb-2 flex items-center justify-between">
            <span>Live Audio Transcript</span>
            <Activity size={12} className={connectionStatus === 'connected' ? 'animate-pulse text-cyan-400' : 'text-slate-500'} />
          </div>

          <div className="flex-1 overflow-y-auto space-y-2 pr-1 text-xs">
            {transcripts.length === 0 ? (
              <div className="text-center text-slate-400 py-8 italic">
                {connectionStatus === 'connected'
                  ? 'Say something like "SAM, what windows are open right now?" or "Check my system stats"'
                  : 'Start live session to speak with SAM in real-time'}
              </div>
            ) : (
              transcripts.map((t) => (
                <div
                  key={t.id}
                  className={`flex gap-2 leading-relaxed ${
                    t.sender === 'sam'
                      ? 'text-cyan-200'
                      : t.sender === 'dev'
                      ? 'text-indigo-200'
                      : 'text-amber-300 font-mono text-[0.6875rem]'
                  }`}
                >
                  <span className="font-bold opacity-75 font-mono">
                    {t.sender === 'sam' ? 'SAM:' : t.sender === 'dev' ? 'You:' : 'Tool:'}
                  </span>
                  <span>{t.text}</span>
                </div>
              ))
            )}
            <div ref={transcriptBottomRef} />
          </div>
        </div>
      </div>

      {/* Bottom Floating Control Dock (rounded-xl buttons, zero circles) */}
      <div className="p-4 flex items-center justify-center gap-3 bg-[#080D1F]/90 border-t border-white/10 backdrop-blur-md z-10">
        <button
          onClick={() => setIsMuted(!isMuted)}
          disabled={connectionStatus !== 'connected'}
          className={`h-10 px-4 rounded-xl flex items-center gap-2 text-xs font-semibold transition shadow-sm ${
            connectionStatus !== 'connected'
              ? 'bg-white/5 text-slate-600 cursor-not-allowed border border-white/5'
              : isMuted
              ? 'bg-rose-600 hover:bg-rose-500 text-white cursor-pointer'
              : 'bg-white/10 hover:bg-white/20 text-white border border-white/15 cursor-pointer'
          }`}
          title={isMuted ? 'Unmute Microphone' : 'Mute Microphone'}
        >
          {isMuted ? <MicOff size={15} /> : <Mic size={15} />}
          <span>{isMuted ? 'Unmute' : 'Mute'}</span>
        </button>

        {connectionStatus === 'connected' ? (
          <button
            onClick={disconnectLive}
            className="h-10 px-6 rounded-xl bg-rose-600 hover:bg-rose-500 text-white font-bold text-xs flex items-center gap-2 shadow-lg shadow-rose-600/25 transition cursor-pointer"
          >
            <PhoneOff size={15} />
            <span>End Live Session</span>
          </button>
        ) : connectionStatus === 'connecting' ? (
          <button
            disabled
            className="h-10 px-6 rounded-xl bg-indigo-950/70 text-indigo-200 font-bold text-xs flex items-center gap-2 border border-indigo-500/30 cursor-wait"
          >
            <RotateCcw size={15} className="animate-spin text-cyan-300" />
            <span>Connecting Live...</span>
          </button>
        ) : (
          <button
            onClick={connectLive}
            className="h-10 px-6 rounded-xl bg-gradient-to-r from-[#06b6d4] to-[#6366f1] hover:opacity-95 text-white font-bold text-xs flex items-center gap-2 shadow-lg shadow-cyan-500/25 transition cursor-pointer"
          >
            <PhoneCall size={15} />
            <span>Start Live Call</span>
          </button>
        )}

        <button
          onClick={toggleChromeVision}
          disabled={connectionStatus !== 'connected'}
          className={`h-10 px-4 rounded-xl flex items-center gap-2 text-xs font-semibold transition shadow-sm ${
            connectionStatus !== 'connected'
              ? 'bg-white/5 text-slate-600 cursor-not-allowed border border-white/5'
              : chromeVisionEnabled
              ? 'bg-emerald-600/90 hover:bg-emerald-500 text-white border border-emerald-400/50 cursor-pointer'
              : 'bg-white/10 hover:bg-white/20 text-slate-300 border border-white/15 cursor-pointer'
          }`}
          title={chromeVisionEnabled ? 'Chrome Tab Stream Active' : 'Stream Active Chrome Tab directly to SAM Live'}
        >
          <Globe size={15} />
          <span>{chromeVisionEnabled ? 'Chrome ON' : 'Chrome'}</span>
        </button>

        <button
          onClick={toggleScreenVision}
          disabled={connectionStatus !== 'connected'}
          className={`h-10 px-4 rounded-xl flex items-center gap-2 text-xs font-semibold transition shadow-sm ${
            connectionStatus !== 'connected'
              ? 'bg-white/5 text-slate-600 cursor-not-allowed border border-white/5'
              : visionEnabled
              ? 'bg-cyan-600/90 hover:bg-cyan-500 text-white border border-cyan-400/50 cursor-pointer'
              : 'bg-white/10 hover:bg-white/20 text-slate-300 border border-white/15 cursor-pointer'
          }`}
          title={visionEnabled ? 'Screen Vision Active' : 'Enable Screen Vision'}
        >
          {visionEnabled ? <Eye size={15} /> : <EyeOff size={15} />}
          <span>{visionEnabled ? 'Vision ON' : 'Vision'}</span>
        </button>
      </div>
    </div>
  )
}

export default LiveModeView
