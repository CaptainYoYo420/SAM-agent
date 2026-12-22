import React, { useEffect, useRef, useState } from 'react'
import {
  KeyRound,
  Plus,
  Trash2,
  Globe,
  CheckCircle2,
  AlertTriangle,
  Clock,
  Save,
  Loader2,
  ExternalLink,
  RefreshCw,
} from 'lucide-react'
import { AUTOMATIONS_API } from './types'

interface AuthProfileItem {
  id: string
  label: string
  login_url: string
  domain: string
  auth_type: string
  header_name: string
  token_prefix: string
  token_preview: string
  has_token: boolean
  has_cookies: boolean
  cookie_count?: number
  has_headers?: boolean
  header_keys?: string[]
  expires_at?: number | null
  status: 'valid' | 'expiring_soon' | 'expired' | 'missing'
  expires_in_sec?: number | null
  notes?: string
}

function formatExpiry(sec?: number | null, status?: string): string {
  if (status === 'missing') return 'No token saved'
  if (status === 'expired') return 'Expired — refresh needed'
  if (sec === null || sec === undefined) return 'Active'
  if (sec < 60) return `${sec}s left`
  if (sec < 3600) return `${Math.round(sec / 60)}m left`
  return `${(sec / 3600).toFixed(1)}h left`
}

export const AuthVaultPanel: React.FC = () => {
  const [profiles, setProfiles] = useState<AuthProfileItem[]>([])
  const [loading, setLoading] = useState(false)
  const [manualEdits, setManualEdits] = useState<Record<string, string>>({})
  const [capturingId, setCapturingId] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null)

  // New Profile form
  const [newLabel, setNewLabel] = useState('')
  const [newLoginUrl, setNewLoginUrl] = useState('')
  const [newAuthType, setNewAuthType] = useState<'jwt_bearer' | 'basic' | 'session_cookie' | 'api_key' | 'custom_header'>('jwt_bearer')
  const [newToken, setNewToken] = useState('')

  const pollTimerRef = useRef<number | null>(null)

  const loadProfiles = async () => {
    setLoading(true)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/auth-profiles`)
      const data = await res.json()
      setProfiles(data.profiles || [])
    } catch {
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadProfiles()
    return () => {
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current)
    }
  }, [])

  const handleCreateProfile = async () => {
    if (!newLabel.trim() && !newLoginUrl.trim()) return
    setNotice(null)
    const res = await fetch(`${AUTOMATIONS_API}/auth-profiles`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        label: newLabel.trim() || newLoginUrl.trim(),
        login_url: newLoginUrl.trim(),
        auth_type: newAuthType,
        token: newToken.trim(),
      }),
    })
    if (res.ok) {
      setNewLabel('')
      setNewLoginUrl('')
      setNewToken('')
      setNotice({ ok: true, text: 'Auth profile saved to Auth Vault.' })
      loadProfiles()
    }
  }

  const handleManualUpdate = async (prof: AuthProfileItem) => {
    const val = (manualEdits[prof.id] || '').trim()
    if (!val) return
    setNotice(null)
    const payload =
      prof.auth_type === 'session_cookie'
        ? { id: prof.id, cookies: val }
        : { id: prof.id, token: val }
    const res = await fetch(`${AUTOMATIONS_API}/auth-profiles`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (res.ok) {
      setManualEdits((p) => ({ ...p, [prof.id]: '' }))
      setNotice({ ok: true, text: `Manually updated token for '${prof.label}'.` })
      loadProfiles()
    }
  }

  const stopCapturePolling = () => {
    if (pollTimerRef.current) {
      window.clearInterval(pollTimerRef.current)
      pollTimerRef.current = null
    }
    setCapturingId(null)
  }

  const handleLoginAndCapture = async (prof: AuthProfileItem) => {
    stopCapturePolling()
    setNotice(null)
    try {
      const startRes = await fetch(`${AUTOMATIONS_API}/auth-profiles/${prof.id}/capture/start`, {
        method: 'POST',
      })
      const startData = await startRes.json()
      if (!startRes.ok) {
        setNotice({ ok: false, text: startData.detail || 'Could not open login tab.' })
        return
      }
      const sid = startData.session_id
      setCapturingId(prof.id)
      setNotice({
        ok: true,
        text: `Opened ${prof.login_url} in Chrome. Log in to capture token automatically...`,
      })

      let ticks = 0
      pollTimerRef.current = window.setInterval(async () => {
        ticks += 1
        if (ticks > 90) {
          stopCapturePolling()
          setNotice({ ok: false, text: 'Login & Capture timed out after 3 minutes.' })
          return
        }
        try {
      const pRes = await fetch(
            `${AUTOMATIONS_API}/auth-profiles/${prof.id}/capture/poll?session_id=${encodeURIComponent(sid)}`
          )
          const pData = await pRes.json()
          if (pData.captured) {
            stopCapturePolling()
            setNotice({ ok: true, text: `Captured & saved fresh credentials for '${prof.label}'!` })
            loadProfiles()
          } else if (pData.status === 'waiting') {
            const bits: string[] = []
            if (pData.tab_url) bits.push(`Tab: ${String(pData.tab_url).slice(0, 60)}`)
            if (typeof pData.http_only_count === 'number') bits.push(`HttpOnly cookies: ${pData.http_only_count}`)
            if (typeof pData.header_count === 'number') bits.push(`Headers: ${pData.header_count}`)
            setNotice({
              ok: true,
              text: `Waiting for portal auth on ${prof.login_url}... (${bits.join(' • ') || 'log in inside Chrome'})`,
            })
          }
        } catch {}
      }, 2000)
    } catch (err: any) {
      setNotice({ ok: false, text: err?.message || 'Login & Capture failed.' })
    }
  }

  const handleCaptureNow = async (prof: AuthProfileItem) => {
    stopCapturePolling()
    setNotice(null)
    try {
      const res = await fetch(`${AUTOMATIONS_API}/auth-profiles/${prof.id}/capture/now`, {
        method: 'POST',
      })
      const data = await res.json()
      if (!res.ok || !data.captured) {
        setNotice({ ok: false, text: data.detail || data.error || 'No open logged-in tab found for this portal.' })
        return
      }
      setNotice({ ok: true, text: `Captured session & headers from open Chrome tab for '${prof.label}'!` })
      loadProfiles()
    } catch (err: any) {
      setNotice({ ok: false, text: err?.message || 'Capture from Open Tab failed.' })
    }
  }

  const handleDelete = async (id: string) => {
    await fetch(`${AUTOMATIONS_API}/auth-profiles/${id}`, { method: 'DELETE' })
    loadProfiles()
  }

  return (
    <div className="flex-1 overflow-y-auto bg-[#080C14] p-6">
      <div className="max-w-5xl mx-auto space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-amber-500/20 border border-amber-500/40 flex items-center justify-center text-amber-300">
              <KeyRound size={18} />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Auth Config Vault (JWT / Session / API Keys)</h2>
              <p className="text-xs text-gray-400">
                API nodes read credentials dynamically from here. Refresh expired JWTs via Manual Update or one-click Login &amp; Capture.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={loadProfiles}
            className="px-3 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 border border-gray-700 text-xs text-gray-300 flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} /> Refresh
          </button>
        </div>

        {notice && (
          <div
            className={`px-3.5 py-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 ${
              notice.ok
                ? 'bg-emerald-950/40 border-emerald-500/40 text-emerald-300'
                : 'bg-rose-950/40 border-rose-500/40 text-rose-300'
            }`}
          >
            <div className="flex items-center gap-2">
              {notice.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
              <span>{notice.text}</span>
            </div>
            {capturingId && (
              <button
                type="button"
                onClick={stopCapturePolling}
                className="text-[11px] font-bold underline cursor-pointer"
              >
                Cancel Capture
              </button>
            )}
          </div>
        )}

        {/* Create New Auth Profile */}
        <div className="rounded-2xl border border-gray-800 bg-[#0F172A] p-4 space-y-3">
          <div className="text-xs font-bold text-gray-200 uppercase tracking-wider">
            Add Portal / API Auth Profile
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5">
            <input
              type="text"
              value={newLabel}
              onChange={(e) => setNewLabel(e.target.value)}
              placeholder="Portal Name (e.g. CRM Portal)"
              className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500"
            />
            <input
              type="text"
              value={newLoginUrl}
              onChange={(e) => setNewLoginUrl(e.target.value)}
              placeholder="Login URL (https://app.site.com/login)"
              className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-amber-500"
            />
            <select
              value={newAuthType}
              onChange={(e) => setNewAuthType(e.target.value as any)}
              className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white cursor-pointer"
            >
              <option value="jwt_bearer">JWT Bearer Token</option>
              <option value="basic">Basic Auth (API Key / User:Pass)</option>
              <option value="session_cookie">Session Cookie / ID</option>
              <option value="api_key">Static API Key</option>
              <option value="custom_header">Custom Auth Header</option>
            </select>
            <div className="flex gap-2">
              <input
                type="password"
                value={newToken}
                onChange={(e) => setNewToken(e.target.value)}
                placeholder="Initial token (optional)"
                className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-amber-500"
              />
              <button
                type="button"
                onClick={handleCreateProfile}
                className="px-3.5 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
              >
                <Plus size={13} /> Add
              </button>
            </div>
          </div>
        </div>

        {/* Auth Profiles List */}
        {profiles.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-gray-800 p-10 text-center text-xs text-gray-500">
            No auth profiles saved yet. Add one above or ask SAM to capture a portal API — SAM automatically registers its login URL here.
          </div>
        ) : (
          <div className="space-y-3">
            {profiles.map((prof) => {
              const isCapturing = capturingId === prof.id
              const badgeCls =
                prof.status === 'valid'
                  ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300'
                  : prof.status === 'expiring_soon'
                  ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                  : 'bg-rose-500/20 border-rose-500/40 text-rose-300'

              return (
                <div
                  key={prof.id}
                  className="rounded-2xl border border-gray-800 bg-[#0F172A] p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-bold text-white">{prof.label}</span>
                        <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-gray-800 text-gray-300">
                          {prof.id} • {prof.auth_type}
                        </span>
                        <span className={`text-[10px] font-bold px-2 py-0.5 rounded border flex items-center gap-1 ${badgeCls}`}>
                          <Clock size={10} /> {formatExpiry(prof.expires_in_sec, prof.status)}
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-gray-400 flex flex-wrap items-center gap-2">
                        <Globe size={11} className="text-cyan-400 flex-shrink-0" />
                        <span className="truncate max-w-md">{prof.login_url || prof.domain || 'No login URL set'}</span>
                        {prof.token_preview && (
                          <span className="text-gray-500">• Token: {prof.token_preview}</span>
                        )}
                        {prof.has_cookies && (
                          <span className="text-emerald-400/90">• Cookies{prof.cookie_count ? ` (${prof.cookie_count})` : ''}</span>
                        )}
                        {prof.has_headers && (prof.header_keys?.length || 0) > 0 && (
                          <span className="text-cyan-400/90">• Headers: {prof.header_keys!.join(', ')}</span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={isCapturing}
                        onClick={() => handleCaptureNow(prof)}
                        className="px-2.5 py-1.5 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 disabled:opacity-60 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
                        title="Harvest cookies, HttpOnly session & API headers from an already-open Chrome tab without reopening login"
                      >
                        <KeyRound size={12} /> Capture Open Tab
                      </button>
                      {prof.login_url && (
                        <button
                          type="button"
                          disabled={isCapturing}
                          onClick={() => handleLoginAndCapture(prof)}
                          className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-60 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer shadow"
                        >
                          {isCapturing ? (
                            <>
                              <Loader2 size={12} className="animate-spin" /> Waiting for Login...
                            </>
                          ) : (
                            <>
                              <ExternalLink size={12} /> Login &amp; Capture
                            </>
                          )}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleDelete(prof.id)}
                        className="p-1.5 rounded-lg text-gray-500 hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer"
                        title="Delete auth profile"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>

                  {/* Option 1: Manual Token / Session Update */}
                  <div className="flex items-center gap-2 pt-1 border-t border-gray-800/80">
                    <input
                      type="password"
                      value={manualEdits[prof.id] || ''}
                      onChange={(e) =>
                        setManualEdits((p) => ({ ...p, [prof.id]: e.target.value }))
                      }
                      placeholder={
                        prof.auth_type === 'session_cookie'
                          ? 'Paste updated session cookie string manually...'
                          : 'Paste updated JWT / API token manually...'
                      }
                      className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-amber-500"
                    />
                    <button
                      type="button"
                      onClick={() => handleManualUpdate(prof)}
                      className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-semibold text-gray-200 flex items-center gap-1 cursor-pointer"
                    >
                      <Save size={12} /> Update Manually
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
