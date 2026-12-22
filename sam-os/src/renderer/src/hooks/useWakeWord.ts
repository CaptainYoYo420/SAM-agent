import { useEffect, useRef, useState, useCallback } from 'react'

export type WakeWordMode = 'off' | 'paused' | 'speech_api' | 'vad_fallback'

export interface UseWakeWordOptions {
  enabled: boolean
  paused: boolean
  phrases: string[]
  sensitivity?: number
  apiBase?: string
  onWake: (matchedPhrase: string) => void
}

export interface WakeWordState {
  mode: WakeWordMode
  isListening: boolean
  micLevel: number
  lastTranscript: string
  error: string | null
  triggerManualWake: () => void
}

export function sensitivityToRmsThreshold(sensitivity: number): number {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(sensitivity) ? sensitivity : 65))
  return 0.045 - (clamped / 100) * (0.045 - 0.004)
}

/** Plays a crisp two-tone chime using Web Audio API when SAM wakes up. */
export function playWakeChime(): void {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
    if (!AudioCtx) return
    const ctx = new AudioCtx()
    const now = ctx.currentTime

    const notes = [880, 1318.5] // A5 -> E6
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.setValueAtTime(freq, now + idx * 0.08)
      gain.gain.setValueAtTime(0.001, now + idx * 0.08)
      gain.gain.exponentialRampToValueAtTime(0.14, now + idx * 0.08 + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.08 + 0.24)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(now + idx * 0.08)
      osc.stop(now + idx * 0.08 + 0.25)
    })

    setTimeout(() => {
      ctx.close().catch(() => {})
    }, 600)
  } catch {
    // Ignore audio context errors when autoplay blocked
  }
}

function encodeMonoWavBase64(samples: Float32Array, sampleRate: number): string {
  const numSamples = samples.length
  const buffer = new ArrayBuffer(44 + numSamples * 2)
  const view = new DataView(buffer)

  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) {
      view.setUint8(offset + i, s.charCodeAt(i))
    }
  }

  writeStr(0, 'RIFF')
  view.setUint32(4, 36 + numSamples * 2, true)
  writeStr(8, 'WAVE')
  writeStr(12, 'fmt ')
  view.setUint32(16, 16, true) // PCM chunk size
  view.setUint16(20, 1, true) // PCM format
  view.setUint16(22, 1, true) // Mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  writeStr(36, 'data')
  view.setUint32(40, numSamples * 2, true)

  let offset = 44
  for (let i = 0; i < numSamples; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 32768 : s * 32767, true)
    offset += 2
  }

  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return window.btoa(binary)
}

function normalizePhraseText(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function matchWakePhrase(transcript: string, phrases: string[]): string | null {
  const norm = normalizePhraseText(transcript)
  if (!norm) return null

  const variants = new Set<string>()
  for (const ph of phrases) {
    const clean = normalizePhraseText(ph)
    if (clean) variants.add(clean)
  }
  // Common Web Speech phonetics for "wake up sam"
  variants.add('wake up sam')
  variants.add('wakeup sam')
  variants.add('wake up some')
  variants.add('hey sam')

  for (const v of variants) {
    if (norm.includes(v)) {
      return v
    }
  }
  return null
}

/**
 * Listens passively for "Wake up SAM" / "Hey SAM" when Live Voice is inactive.
 * Uses Web Speech API first, automatically falling back to local RMS VAD + backend
 * phrase verification when Electron Chromium blocks external Web Speech endpoints.
 */
export function useWakeWord({
  enabled,
  paused,
  phrases,
  sensitivity = 65,
  apiBase = 'http://127.0.0.1:8765',
  onWake,
}: UseWakeWordOptions): WakeWordState {
  const [mode, setMode] = useState<WakeWordMode>('off')
  const [isListening, setIsListening] = useState(false)
  const [micLevel, setMicLevel] = useState(0)
  const [lastTranscript, setLastTranscript] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [speechFailed, setSpeechFailed] = useState(false)

  const onWakeRef = useRef(onWake)
  onWakeRef.current = onWake
  const phrasesRef = useRef(phrases)
  phrasesRef.current = phrases
  const sensitivityRef = useRef(sensitivity)
  sensitivityRef.current = sensitivity
  const speechFailedRef = useRef(speechFailed)
  speechFailedRef.current = speechFailed
  const lastWakeTsRef = useRef(0)

  const fireWake = useCallback((phrase: string) => {
    const now = Date.now()
    if (now - lastWakeTsRef.current < 2500) return
    lastWakeTsRef.current = now
    playWakeChime()
    onWakeRef.current(phrase)
  }, [])

  const triggerManualWake = useCallback(() => {
    fireWake(phrasesRef.current[0] || 'wake up sam')
  }, [fireWake])

  // Keyboard shortcut Ctrl+Shift+S / Alt+S for hands-quick wake when mic idle
  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 's') || (e.altKey && e.key.toLowerCase() === 's')) {
        if (!paused) {
          e.preventDefault()
          triggerManualWake()
        }
      }
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [paused, triggerManualWake])

  useEffect(() => {
    if (!enabled) {
      setMode('off')
      setIsListening(false)
      setMicLevel(0)
      return
    }
    if (paused) {
      setMode('paused')
      setIsListening(false)
      setMicLevel(0)
      return
    }

    let cancelled = false

    const isElectronEnv =
      typeof navigator !== 'undefined' && /Electron/i.test(navigator.userAgent || '')
    const SpeechRecCtor =
      !isElectronEnv
        ? (window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any }).SpeechRecognition ||
          (window as unknown as { webkitSpeechRecognition?: any }).webkitSpeechRecognition
        : undefined

    // Strategy 1: Native Web Speech API (non-Electron browsers only)
    if (SpeechRecCtor && !speechFailed) {
      let recognition: any = null
      let restartTimer: ReturnType<typeof setTimeout> | null = null

      const startRecognition = () => {
        if (cancelled) return
        try {
          recognition = new SpeechRecCtor()
          recognition.continuous = true
          recognition.interimResults = true
          recognition.lang = 'en-US'

          recognition.onstart = () => {
            if (!cancelled) {
              setMode('speech_api')
              setIsListening(true)
              setError(null)
            }
          }

          recognition.onresult = (event: any) => {
            if (cancelled) return
            for (let i = event.resultIndex; i < event.results.length; i++) {
              const text = String(event.results[i]?.[0]?.transcript || '').trim()
              if (!text) continue
              setLastTranscript(text)
              const matched = matchWakePhrase(text, phrasesRef.current)
              if (matched) {
                try {
                  recognition.stop()
                } catch {}
                fireWake(matched)
                return
              }
            }
          }

          recognition.onerror = (ev: any) => {
            const errCode = String(ev?.error || 'unknown')
            if (errCode === 'network' || errCode === 'service-not-allowed' || errCode === 'language-not-supported') {
              speechFailedRef.current = true
              setSpeechFailed(true)
              try {
                recognition.abort()
              } catch {}
              return
            }
            if (errCode === 'not-allowed') {
              setError('Microphone permission required for wake word.')
              setIsListening(false)
            }
          }

          recognition.onend = () => {
            if (!cancelled && !speechFailedRef.current) {
              restartTimer = setTimeout(startRecognition, 400)
            }
          }

          recognition.start()
        } catch {
          speechFailedRef.current = true
          setSpeechFailed(true)
        }
      }

      startRecognition()

      return () => {
        cancelled = true
        if (restartTimer) clearTimeout(restartTimer)
        try {
          recognition?.abort()
        } catch {}
        setIsListening(false)
        setMicLevel(0)
      }
    }

    // Strategy 2: Local RMS Speech VAD + pre-roll buffer + WAV wake-phrase check
    let stream: MediaStream | null = null
    let audioCtx: AudioContext | null = null
    let source: MediaStreamAudioSourceNode | null = null
    let processor: ScriptProcessorNode | null = null
    let silentGain: GainNode | null = null
    let chunks: Float32Array[] = []
    let preRoll: Float32Array[] = []
    let speaking = false
    let silenceFrames = 0
    let speechSamples = 0
    let inFlightCheck = false
    let lastLevelTs = 0

    const startVadFallback = async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            sampleRate: 16000,
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        })
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }

        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
        audioCtx = new AudioCtx({ sampleRate: 16000 })
        await audioCtx.resume().catch(() => {})
        const actualSampleRate = audioCtx.sampleRate || 16000

        source = audioCtx.createMediaStreamSource(stream)
        processor = audioCtx.createScriptProcessor(2048, 1, 1)
        silentGain = audioCtx.createGain()
        silentGain.gain.value = 0

        setMode('vad_fallback')
        setIsListening(true)
        setError(null)

        processor.onaudioprocess = (ev) => {
          if (cancelled) return
          const input = ev.inputBuffer.getChannelData(0)
          let sumSq = 0
          for (let i = 0; i < input.length; i++) {
            sumSq += input[i] * input[i]
          }
          const rms = Math.sqrt(sumSq / input.length)

          const now = Date.now()
          if (now - lastLevelTs >= 120) {
            lastLevelTs = now
            const normLevel = Math.max(0, Math.min(100, Math.round((rms / 0.08) * 100)))
            setMicLevel(normLevel)
          }

          if (inFlightCheck) return

          const threshold = sensitivityToRmsThreshold(sensitivityRef.current)
          const frameCopy = new Float32Array(input)

          if (rms > threshold) {
            if (!speaking) {
              speaking = true
              silenceFrames = 0
              for (const pr of preRoll) {
                chunks.push(pr)
                speechSamples += pr.length
              }
              preRoll = []
            } else {
              silenceFrames = 0
            }
            chunks.push(frameCopy)
            speechSamples += frameCopy.length
          } else if (speaking) {
            silenceFrames += 1
            chunks.push(frameCopy)
            speechSamples += frameCopy.length
          } else {
            preRoll.push(frameCopy)
            if (preRoll.length > 4) {
              preRoll.shift()
            }
          }

          const durationSec = speechSamples / actualSampleRate
          const endOfSpeech = speaking && (silenceFrames >= 6 || durationSec >= 2.6)

          if (endOfSpeech) {
            const captured = chunks
            const totalLen = speechSamples
            chunks = []
            preRoll = []
            speaking = false
            silenceFrames = 0
            speechSamples = 0

            // Ignore brief clicks/coughs shorter than 0.35s
            if (totalLen < Math.floor(actualSampleRate * 0.35)) return

            const merged = new Float32Array(totalLen)
            let offset = 0
            for (const c of captured) {
              merged.set(c, offset)
              offset += c.length
            }

            const b64 = encodeMonoWavBase64(merged, actualSampleRate)
            inFlightCheck = true
            fetch(`${apiBase.replace(/\/+$/, '')}/live/wakeword/check`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                audio_b64: b64,
                mime_type: 'audio/wav',
                phrases: phrasesRef.current,
              }),
            })
              .then((r) => r.json())
              .then((res) => {
                if (cancelled) return
                if (res?.transcript) setLastTranscript(String(res.transcript))
                if (res?.woken) {
                  fireWake(String(res.phrase_matched || phrasesRef.current[0] || 'wake up sam'))
                }
              })
              .catch(() => {})
              .finally(() => {
                setTimeout(() => {
                  inFlightCheck = false
                }, 500)
              })
          }
        }

        source.connect(processor)
        processor.connect(silentGain)
        silentGain.connect(audioCtx.destination)
      } catch (err: any) {
        if (!cancelled) {
          setIsListening(false)
          setMicLevel(0)
          setError(err?.message || 'Wake-word mic unavailable')
        }
      }
    }

    startVadFallback()

    return () => {
      cancelled = true
      try {
        source?.disconnect()
      } catch {}
      try {
        processor?.disconnect()
      } catch {}
      try {
        silentGain?.disconnect()
      } catch {}
      try {
        audioCtx?.close()
      } catch {}
      if (stream) {
        stream.getTracks().forEach((t) => t.stop())
      }
      setIsListening(false)
      setMicLevel(0)
    }
  }, [enabled, paused, speechFailed, apiBase, fireWake])

  return {
    mode,
    isListening,
    micLevel,
    lastTranscript,
    error,
    triggerManualWake,
  }
}
