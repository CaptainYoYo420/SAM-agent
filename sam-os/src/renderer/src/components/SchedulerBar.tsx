import React, { useState, useEffect, useRef } from 'react'
import { Timer, Bell, X, Check, Play, AlertCircle, Plus } from 'lucide-react'
import { TimerItem, AlarmItem } from '../types'

interface SchedulerBarProps {
  onSendMessage?: (text: string) => void
}

export const SchedulerBar: React.FC<SchedulerBarProps> = ({ onSendMessage }) => {
  const [timers, setTimers] = useState<TimerItem[]>([])
  const [alarms, setAlarms] = useState<AlarmItem[]>([])
  const [completedNotification, setCompletedNotification] = useState<{
    type: 'timer' | 'alarm'
    title: string
    prompt?: string
  } | null>(null)
  const [showAddModal, setShowAddModal] = useState<boolean>(false)
  const [newSeconds, setNewSeconds] = useState<string>('60')
  const [newTime, setNewTime] = useState<string>('15:00')
  const [newReason, setNewReason] = useState<string>('')
  const [activeTab, setActiveTab] = useState<'timer' | 'alarm'>('timer')

  const fetchStatus = async () => {
    try {
      if (window.samAPI?.callLabApi) {
        const res = await window.samAPI.callLabApi('/scheduler/status')
        const data = res?.data || res
        if (data && typeof data === 'object') {
          if (Array.isArray(data.active_timers)) {
            setTimers(data.active_timers)
          }
          if (Array.isArray(data.active_alarms)) {
            setAlarms(data.active_alarms)
          }
        }
      }
    } catch {
      // Ignore background poll errors
    }
  }

  // Poll scheduler status: 1s if schedules active, 4s otherwise
  useEffect(() => {
    fetchStatus()
    const intervalMs = timers.length > 0 || alarms.length > 0 ? 1000 : 4000
    const interval = setInterval(fetchStatus, intervalMs)
    return () => clearInterval(interval)
  }, [timers.length, alarms.length])

  // Listen to live chunks from SAM that create or trigger timers/alarms
  useEffect(() => {
    if (!window.samAPI?.onReceiveChunk) return

    const unsub = window.samAPI.onReceiveChunk((chunk: any) => {
      if (chunk?.timer) {
        fetchStatus()
      }
      if (chunk?.alarm) {
        fetchStatus()
      }
      if (chunk?.type === 'timer_expired' || chunk?.type === 'alarm_triggered') {
        const item = chunk?.timer || chunk?.alarm
        setCompletedNotification({
          type: chunk?.type === 'timer_expired' ? 'timer' : 'alarm',
          title: item?.label || 'Scheduled Task',
          prompt: item?.wakeup_prompt,
        })
        fetchStatus()
      }
    })

    return unsub
  }, [])

  const handleCancelTimer = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    try {
      await window.samAPI.callLabApi(`/scheduler/timer/${id}`, 'DELETE')
      setTimers((prev) => prev.filter((t) => t.id !== id))
    } catch {}
  }

  const handleCancelAlarm = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    try {
      await window.samAPI.callLabApi(`/scheduler/alarm/${id}`, 'DELETE')
      setAlarms((prev) => prev.filter((a) => a.id !== id))
    } catch {}
  }

  const handleCreate = async () => {
    try {
      if (activeTab === 'timer') {
        const sec = parseFloat(newSeconds) || 60
        await window.samAPI.callLabApi('/scheduler/timer', 'POST', {
          seconds: sec,
          reason: newReason || `Timer (${sec}s)`,
          auto_wakeup: true,
        })
      } else {
        await window.samAPI.callLabApi('/scheduler/alarm', 'POST', {
          time: newTime,
          reason: newReason || `Alarm (${newTime})`,
          auto_wakeup: true,
        })
      }
      setShowAddModal(false)
      setNewReason('')
      fetchStatus()
    } catch {}
  }

  const handleResumeTask = (prompt?: string) => {
    if (prompt && onSendMessage) {
      onSendMessage(prompt)
    }
    setCompletedNotification(null)
  }

  const hasItems = timers.length > 0 || alarms.length > 0

  return (
    <>
      {/* Completed Alert Banner (manual/non-auto-wakeup schedules only) */}
      {completedNotification && (
        <div className="bg-slate-900 border-b border-slate-800 text-white px-4 py-2 flex items-center justify-between text-xs font-semibold shadow-md animate-classic-fade">
          <div className="flex items-center gap-2">
            <span className="text-base">
              {completedNotification.type === 'timer' ? '⏳' : '🔔'}
            </span>
            <span>
              {completedNotification.type === 'timer' ? 'Timer Completed:' : 'Alarm Ringing:'}{' '}
              <strong className="text-cyan-300">
                {completedNotification.title}
              </strong>
            </span>
          </div>

          <div className="flex items-center gap-2">
            {completedNotification.prompt && onSendMessage && (
              <button
                onClick={() => handleResumeTask(completedNotification.prompt)}
                className="bg-[#0e7490] hover:bg-[#155e75] active:bg-[#164e63] text-white sam-keep-white px-2.5 py-1 rounded-lg text-[0.6875rem] font-semibold transition flex items-center gap-1 cursor-pointer btn-tactile shadow-xs"
              >
                <Play size={10} />
                <span>Resume SAM</span>
              </button>
            )}
            <button
              onClick={() => setCompletedNotification(null)}
              className="text-white/80 hover:text-white p-1 cursor-pointer"
            >
              <X size={14} />
            </button>
          </div>
        </div>
      )}

      {/* Manual Schedule Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-2xs flex items-center justify-center p-4 animate-classic-fade">
          <div className="sam-card-enter bg-white rounded-2xl shadow-xl border border-slate-200 max-w-sm w-full p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
                <span>⏱️ Set Timer or Alarm</span>
              </h3>
              <button
                onClick={() => setShowAddModal(false)}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>

            {/* Tabs */}
            <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs font-semibold">
              <button
                onClick={() => setActiveTab('timer')}
                className={`flex-1 py-1 rounded-md transition cursor-pointer flex items-center justify-center gap-1 btn-tactile ${
                  activeTab === 'timer' ? 'bg-white text-[#0e7490] shadow-2xs font-bold' : 'text-slate-600'
                }`}
              >
                <Timer size={12} />
                <span>Timer (Countdown)</span>
              </button>
              <button
                onClick={() => setActiveTab('alarm')}
                className={`flex-1 py-1 rounded-md transition cursor-pointer flex items-center justify-center gap-1 btn-tactile ${
                  activeTab === 'alarm' ? 'bg-white text-[#0e7490] shadow-2xs font-bold' : 'text-slate-600'
                }`}
              >
                <Bell size={12} />
                <span>Alarm (Clock)</span>
              </button>
            </div>

            {/* Inputs */}
            {activeTab === 'timer' ? (
              <div>
                <label className="text-[11px] font-bold text-slate-700 block mb-1">
                  Duration (seconds):
                </label>
                <input
                  type="number"
                  value={newSeconds}
                  onChange={(e) => setNewSeconds(e.target.value)}
                  className="w-full text-xs px-3 py-1.5 border border-slate-200 rounded-lg focus:outline-hidden focus:border-[#0e7490]"
                  placeholder="e.g. 60, 120"
                />
              </div>
            ) : (
              <div>
                <label className="text-[11px] font-bold text-slate-700 block mb-1">
                  Alarm Time (e.g. 14:30, 2:30 PM, or in 30 minutes):
                </label>
                <input
                  type="text"
                  value={newTime}
                  onChange={(e) => setNewTime(e.target.value)}
                  className="w-full text-xs px-3 py-1.5 border border-slate-200 rounded-lg focus:outline-hidden focus:border-[#0e7490]"
                  placeholder="e.g. 15:30 or in 10 minutes"
                />
              </div>
            )}

            <div>
              <label className="text-[11px] font-bold text-slate-700 block mb-1">
                Reason / Task Goal:
              </label>
              <input
                type="text"
                value={newReason}
                onChange={(e) => setNewReason(e.target.value)}
                className="w-full text-xs px-3 py-1.5 border border-slate-200 rounded-lg focus:outline-hidden focus:border-[#0e7490]"
                placeholder="e.g. Wait for export / Check status"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowAddModal(false)}
                className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg cursor-pointer btn-tactile"
              >
                Cancel
              </button>
              <button
                onClick={handleCreate}
                className="px-4 py-1.5 text-xs bg-[#0e7490] hover:bg-[#155e75] active:bg-[#164e63] text-white sam-keep-white font-bold rounded-lg transition cursor-pointer shadow-xs btn-tactile"
              >
                Set {activeTab === 'timer' ? 'Timer' : 'Alarm'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

export default SchedulerBar
