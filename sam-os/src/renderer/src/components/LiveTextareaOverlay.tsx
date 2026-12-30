import React, { useState } from 'react'
import {
  Mic,
  MicOff,
  Eye,
  EyeOff,
  NotebookPen,
  PhoneOff,
  RotateCcw,
  Terminal,
  ExternalLink,
  AlertCircle,
  Settings,
  Maximize2,
  Minimize2,
  AudioLines,
  Globe,
} from 'lucide-react'
import { useLiveVoice } from '../context/LiveVoiceContext'
import { LiveFluidWaveCanvas, LiveWaveMode } from './LiveFluidWaveCanvas'

interface LiveTextareaOverlayProps {
  compact?: boolean
  onOpenConfig?: () => void
  onRetry?: () => void
}

export const LiveTextareaOverlay: React.FC<LiveTextareaOverlayProps> = ({
  compact = false,
  onOpenConfig,
}) => {
  const {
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
    activeNotepad,
    startLive,
    stopLive,
    toggleMute,
    toggleVision,
    toggleChromeVision,
    toggleListenAndNote,
    openNotepadWindow,
  } = useLiveVoice()

  const [expandedStage, setExpandedStage] = useState(false)

  const energy =
    connectionStatus === 'error'
      ? 0.25
      : isSpeaking
      ? 0.88
      : isMuted
      ? 0.04
      : Math.max(0.16, volumeLevel * 1.4)

  const waveMode: LiveWaveMode =
    connectionStatus === 'error'
      ? 'error'
      : connectionStatus === 'connecting'
      ? 'connecting'
      : isSpeaking
      ? 'speaking'
      : listenAndNote
      ? 'noting'
      : isMuted
      ? 'muted'
      : 'listening'

  const statusBadgeText =
    connectionStatus === 'connecting'
      ? 'Connecting'
      : connectionStatus === 'error'
      ? 'Connection Error'
      : activeTool?.status === 'running'
      ? activeTool.name
      : isSpeaking
      ? 'SAM Speaking'
      : listenAndNote
      ? 'Listen & Note'
      : isMuted
      ? 'Mic Muted'
      : 'Listening'

  if (compact) {
    return (
      <div
        className={`sam-card-enter relative flex-1 overflow-hidden rounded-xl border transition-all duration-300 ${
          connectionStatus === 'error'
            ? 'border-rose-500/60 bg-[#1B0B14]'
            : 'border-cyan-500/45 bg-[#06091A] shadow-[0_6px_24px_rgba(6,182,212,0.18)]'
        }`}
      >
        {/* Full-bleed horizontal particle-mesh wave ribbon (non-circular) */}
        <div className="absolute inset-0 opacity-85">
          <LiveFluidWaveCanvas mode={waveMode} energy={energy} variant="compact" />
        </div>
        <div className="relative z-10 flex items-center justify-between gap-2.5 px-3 py-2 bg-[#06091A]/45 backdrop-blur-[2px]">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <div
              className={`h-7 px-2 rounded-lg border flex items-center gap-1.5 text-[0.6875rem] font-semibold flex-shrink-0 ${
                connectionStatus === 'error'
                  ? 'bg-rose-950/80 border-rose-400/50 text-rose-200'
                  : listenAndNote
                  ? 'bg-emerald-950/80 border-emerald-400/50 text-emerald-200'
                  : isSpeaking
                  ? 'bg-cyan-950/80 border-cyan-400/60 text-cyan-200'
                  : 'bg-[#0F1426]/90 border-indigo-400/40 text-indigo-100'
              }`}
            >
              {connectionStatus === 'connecting' ? (
                <RotateCcw size={12} className="animate-spin text-cyan-300" />
              ) : connectionStatus === 'error' ? (
                <AlertCircle size={12} className="text-rose-300" />
              ) : (
                <AudioLines size={12} className={isSpeaking ? 'text-cyan-300 animate-pulse' : 'text-indigo-300'} />
              )}
              <span>{statusBadgeText}</span>
            </div>

            <span className="text-[0.6875rem] font-mono text-cyan-200/90 hidden sm:inline flex-shrink-0">
              {activeModel}
            </span>

            <div className="text-xs text-slate-100 truncate min-w-0">
              {connectionStatus === 'error' ? (
                <span className="text-rose-200">{errorMessage || 'Live error'}</span>
              ) : caption?.text ? (
                <span>
                  <strong className={caption.sender === 'sam' ? 'text-cyan-300' : 'text-indigo-200'}>
                    {caption.sender === 'sam' ? 'SAM: ' : 'You: '}
                  </strong>
                  {caption.text}
                </span>
              ) : (
                <span className="text-slate-300/80 italic">Speak naturally with SAM Live...</span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-1.5 flex-shrink-0">
            {connectionStatus === 'error' ? (
              <button
                type="button"
                onClick={() => startLive()}
                className="h-7 px-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white sam-keep-white text-xs font-semibold flex items-center gap-1 cursor-pointer"
              >
                <RotateCcw size={11} /> Retry
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={toggleMute}
                  title={isMuted ? 'Unmute Mic' : 'Mute Mic'}
                  className={`w-7 h-7 rounded-lg border flex items-center justify-center cursor-pointer transition ${
                    isMuted
                      ? 'bg-rose-600 border-rose-400 text-white sam-keep-white'
                      : 'bg-[#0F162A]/85 border-cyan-400/30 text-cyan-100 hover:bg-cyan-950'
                  }`}
                >
                  {isMuted ? <MicOff size={13} /> : <Mic size={13} />}
                </button>
                <button
                  type="button"
                  onClick={() => toggleListenAndNote()}
                  title="Listen & Note"
                  className={`h-7 px-2 rounded-lg border text-[0.6875rem] font-semibold flex items-center gap-1 cursor-pointer transition ${
                    listenAndNote
                      ? 'bg-emerald-500/25 border-emerald-400/60 text-emerald-200'
                      : 'bg-[#0F162A]/85 border-cyan-400/30 text-cyan-100 hover:bg-cyan-950'
                  }`}
                >
                  <NotebookPen size={12} />
                  <span className="hidden md:inline">{listenAndNote ? 'Noting' : 'Note'}</span>
                </button>
                <button
                  type="button"
                  onClick={toggleChromeVision}
                  title={chromeVisionEnabled ? 'Stop Chrome Tab Stream' : 'Stream Active Chrome Tab directly to SAM Live'}
                  className={`w-7 h-7 rounded-lg border flex items-center justify-center cursor-pointer transition ${
                    chromeVisionEnabled
                      ? 'bg-emerald-500/30 border-emerald-300 text-white sam-keep-white'
                      : 'bg-[#0F162A]/85 border-cyan-400/30 text-emerald-200 hover:bg-emerald-950'
                  }`}
                >
                  <Globe size={13} />
                </button>
                <button
                  type="button"
                  onClick={toggleVision}
                  title="Toggle Screen Vision"
                  className={`w-7 h-7 rounded-lg border flex items-center justify-center cursor-pointer transition ${
                    visionEnabled
                      ? 'bg-cyan-500/30 border-cyan-300 text-white sam-keep-white'
                      : 'bg-[#0F162A]/85 border-cyan-400/30 text-cyan-200 hover:bg-cyan-950'
                  }`}
                >
                  {visionEnabled ? <Eye size={13} /> : <EyeOff size={13} />}
                </button>
              </>
            )}
            <button
              type="button"
              onClick={stopLive}
              title="End Live Voice Session"
              className="h-7 px-2.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white sam-keep-white text-[0.6875rem] font-semibold flex items-center gap-1 cursor-pointer"
            >
              <PhoneOff size={11} />
              <span className="hidden sm:inline">End</span>
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div
      className={`sam-card-enter w-full rounded-2xl border overflow-hidden transition-all duration-300 ${
        connectionStatus === 'error'
          ? 'border-rose-500/50 bg-[#140812] shadow-[0_12px_38px_rgba(244,63,94,0.16)]'
          : 'border-cyan-500/35 bg-[#06091A] shadow-[0_14px_42px_rgba(6,182,212,0.16)]'
      }`}
    >
      {/* Top Status Header */}
      <div className="px-3.5 py-2 border-b border-white/10 bg-[#080D1F]/95 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0 flex-wrap">
          <div
            className={`h-6 px-2.5 rounded-lg border flex items-center gap-1.5 text-[0.6875rem] font-semibold tracking-wide ${
              connectionStatus === 'error'
                ? 'bg-rose-500/20 border-rose-400/45 text-rose-200'
                : listenAndNote
                ? 'bg-emerald-500/20 border-emerald-400/45 text-emerald-200'
                : isSpeaking
                ? 'bg-cyan-500/20 border-cyan-400/50 text-cyan-200'
                : isMuted
                ? 'bg-slate-800 border-slate-600 text-slate-300'
                : 'bg-indigo-500/20 border-indigo-400/45 text-indigo-100'
            }`}
          >
            {connectionStatus === 'connecting' ? (
              <RotateCcw size={11} className="animate-spin text-cyan-300" />
            ) : connectionStatus === 'error' ? (
              <AlertCircle size={11} className="text-rose-300" />
            ) : (
              <AudioLines size={11} className={isSpeaking ? 'text-cyan-300 animate-pulse' : 'text-indigo-200'} />
            )}
            <span>{statusBadgeText}</span>
          </div>

          <span className="text-[0.6875rem] font-mono font-semibold text-cyan-200/95 truncate max-w-[180px]">
            {activeModel}
          </span>

          {activeKeyLabel && (
            <span className="hidden sm:inline-block text-[0.625rem] font-mono px-1.5 py-0.5 rounded-md bg-white/5 border border-white/10 text-slate-300 truncate max-w-[110px]">
              {activeKeyLabel}
            </span>
          )}

          {activeTool?.status === 'running' && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-500/15 border border-amber-400/40 text-amber-200 text-[0.6875rem] font-mono">
              <Terminal size={10} className="animate-spin" />
              <span>{activeTool.name}</span>
            </span>
          )}

          {activeDelegation && (
            <span
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md border text-[0.6875rem] font-mono max-w-[300px] truncate ${
                activeDelegation.status === 'running'
                  ? 'bg-cyan-500/20 border-cyan-400/50 text-cyan-200'
                  : activeDelegation.status === 'failed'
                  ? 'bg-rose-500/20 border-rose-400/40 text-rose-200'
                  : 'bg-emerald-500/20 border-emerald-400/40 text-emerald-200'
              }`}
              title={`${activeDelegation.task} — ${activeDelegation.latestStep}`}
            >
              <RotateCcw
                size={10}
                className={activeDelegation.status === 'running' ? 'animate-spin flex-shrink-0' : 'flex-shrink-0'}
              />
              <span className="truncate">
                {activeDelegation.status === 'running'
                  ? `Main SAM (${activeDelegation.stepsCount} steps): ${activeDelegation.latestStep}`
                  : activeDelegation.status === 'completed'
                  ? 'Main SAM finished'
                  : `Main SAM ${activeDelegation.status}`}
              </span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5 flex-shrink-0">
          <button
            type="button"
            onClick={() => setExpandedStage((v) => !v)}
            title={expandedStage ? 'Compact Live Stage' : 'Expand Panoramic Live Stage'}
            className="h-7 w-7 rounded-lg border border-white/10 bg-white/5 hover:bg-white/15 text-slate-300 flex items-center justify-center cursor-pointer transition btn-tactile"
          >
            {expandedStage ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
        </div>
      </div>

      {/* Panoramic Non-Circular 3D Particle-Mesh Aurora Stage */}
      <div className="p-2.5 sm:p-3">
        <div
          className={`relative w-full rounded-xl overflow-hidden border border-white/10 bg-[#050818] transition-all duration-300 ${
            expandedStage ? 'h-48' : 'h-28'
          }`}
        >
          <LiveFluidWaveCanvas mode={waveMode} energy={energy} variant="stage" />

          {/* Centered Floating Speech Subtitle Bar */}
          <div className="absolute inset-x-3 bottom-2.5 z-10 flex justify-center pointer-events-none">
            <div className="max-w-[94%] rounded-xl border border-white/12 bg-[#06091A]/75 backdrop-blur-md px-3.5 py-1.5 shadow-lg">
              <div className="text-xs sm:text-[0.8125rem] text-slate-100 text-center leading-snug line-clamp-2">
                {connectionStatus === 'error' ? (
                  <span className="text-rose-200">
                    {errorMessage || 'Live connection error — click Retry or check Gemini Live API key.'}
                  </span>
                ) : caption?.text ? (
                  <span>
                    <strong className={caption.sender === 'sam' ? 'text-cyan-300 font-semibold' : 'text-indigo-200 font-semibold'}>
                      {caption.sender === 'sam' ? 'SAM: ' : 'You: '}
                    </strong>
                    {caption.text}
                  </span>
                ) : (
                  <span className="text-slate-300/85 italic">
                    {listenAndNote
                      ? `Listening & auto-saving notes to ${activeNotepad?.active_file || 'notes'}...`
                      : 'Speak naturally — ask to search, build workflows, plan, or "listen and note"...'}
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Structured Control Dock */}
      <div className="px-3.5 py-2.5 border-t border-white/10 bg-[#080D1F]/95 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          {connectionStatus === 'error' ? (
            <>
              {onOpenConfig && (
                <button
                  type="button"
                  onClick={onOpenConfig}
                  className="h-8 px-3 rounded-xl border border-white/15 bg-white/10 hover:bg-white/20 text-xs font-semibold text-white sam-keep-white flex items-center gap-1.5 cursor-pointer transition btn-tactile"
                >
                  <Settings size={13} />
                  <span>Live Settings</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => startLive()}
                className="h-8 px-3.5 rounded-xl bg-[#0e7490] hover:bg-[#06b6d4] text-xs font-semibold text-white sam-keep-white flex items-center gap-1.5 cursor-pointer transition btn-tactile"
              >
                <RotateCcw size={13} />
                <span>Reconnect</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={toggleMute}
                title={isMuted ? 'Unmute Microphone' : 'Mute Microphone'}
                className={`h-8 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                  isMuted
                    ? 'bg-rose-600/90 border-rose-400/70 text-white sam-keep-white hover:bg-rose-500'
                    : 'bg-[#121933] border-white/15 text-slate-200 hover:bg-[#1B2447] hover:border-cyan-400/40'
                }`}
              >
                {isMuted ? <MicOff size={13} /> : <Mic size={13} className="text-cyan-300" />}
                <span>{isMuted ? 'Unmute' : 'Mute'}</span>
              </button>

              <button
                type="button"
                onClick={() => toggleListenAndNote()}
                title={
                  listenAndNote
                    ? 'Listen & Note active (auto-saving to ~/sam_workspace/notes/) — click to pause'
                    : 'Enable Listen & Note mode & open Live Notepad window'
                }
                className={`h-8 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                  listenAndNote
                    ? 'bg-emerald-500/20 border-emerald-400/60 text-emerald-200 hover:bg-emerald-500/30'
                    : 'bg-[#121933] border-white/15 text-slate-200 hover:bg-[#1B2447] hover:border-cyan-400/40'
                }`}
              >
                <NotebookPen size={13} className={listenAndNote ? 'text-emerald-300' : 'text-indigo-300'} />
                <span>{listenAndNote ? 'Noting ON' : 'Listen & Note'}</span>
              </button>

              <button
                type="button"
                onClick={() => openNotepadWindow()}
                title="Open Separate Live Notepad Window"
                className="h-8 px-2.5 rounded-xl border border-white/15 bg-[#121933] hover:bg-[#1B2447] hover:border-cyan-400/40 text-slate-200 text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile"
              >
                <ExternalLink size={13} className="text-cyan-300" />
                <span className="hidden md:inline">Notepad</span>
              </button>

              <button
                type="button"
                onClick={toggleChromeVision}
                title={chromeVisionEnabled ? 'Stop Direct Chrome Tab Vision Stream' : 'Stream Active Chrome Tab (~1 FPS via SamTools) directly to SAM Live'}
                className={`h-8 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                  chromeVisionEnabled
                    ? 'bg-emerald-500/25 border-emerald-400/65 text-emerald-100 hover:bg-emerald-500/35'
                    : 'bg-[#121933] border-white/15 text-slate-300 hover:bg-[#1B2447] hover:border-emerald-400/40'
                }`}
              >
                <Globe size={13} className={chromeVisionEnabled ? 'text-emerald-300' : ''} />
                <span className="hidden sm:inline">{chromeVisionEnabled ? 'Chrome ON' : 'Chrome'}</span>
              </button>

              <button
                type="button"
                onClick={toggleVision}
                title={visionEnabled ? 'Stop Screen Vision Share' : 'Share Screen Vision with SAM Live'}
                className={`h-8 px-3 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                  visionEnabled
                    ? 'bg-cyan-500/25 border-cyan-400/65 text-cyan-100 hover:bg-cyan-500/35'
                    : 'bg-[#121933] border-white/15 text-slate-300 hover:bg-[#1B2447] hover:border-cyan-400/40'
                }`}
              >
                {visionEnabled ? <Eye size={13} className="text-cyan-300" /> : <EyeOff size={13} />}
                <span className="hidden sm:inline">{visionEnabled ? 'Vision ON' : 'Vision'}</span>
              </button>
            </>
          )}
        </div>

        <button
          type="button"
          onClick={stopLive}
          title="End Live Voice Session and return to typing"
          className="h-8 px-3.5 rounded-xl bg-rose-600/90 hover:bg-rose-500 border border-rose-400/50 text-white sam-keep-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition btn-tactile shadow-sm"
        >
          <PhoneOff size={13} />
          <span>End Live</span>
        </button>
      </div>
    </div>
  )
}

export default LiveTextareaOverlay
