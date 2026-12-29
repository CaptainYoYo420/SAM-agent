import React, { useCallback, useEffect, useState } from 'react'
import {
  Webhook,
  MessageSquare,
  QrCode,
  Plus,
  Trash2,
  Play,
  Square,
  Copy,
  Check,
  Shield,
  Users,
  Send,
  RefreshCw,
  Radio,
  Globe,
  AlertTriangle,
  CheckCircle2,
  LogOut,
} from 'lucide-react'
import { SubagentTemplate } from '../../types'
import { AUTOMATIONS_API, SamscriptWorkflow, SUBAGENTS_API, TRIGGERS_API } from './types'

type ChannelType = 'whatsapp_qr' | 'whatsapp_cloud' | 'telegram' | 'instagram' | 'webhook'
type RoutingMode = 'subagent_multiuser' | 'hybrid_owner_and_subagent' | 'main_sam_owner_only' | 'samscript_workflow'

interface SenderRouteRule {
  target_id: string
  target_type: 'contact' | 'group'
  label?: string
  subagent_handle: string
  require_mention?: boolean | null
}

interface TriggerBindingItem {
  id: string
  name: string
  channel: ChannelType
  enabled: boolean
  routing_mode: RoutingMode
  subagent_handle: string
  workflow_id: string
  start_node_id: string
  owner_sender_id: string
  allow_self_chat: boolean
  unauthorized_policy: 'ignore' | 'fixed_reply' | 'subagent' | 'chatbot'
  unauthorized_reply_text: string
  allowlist_only: boolean
  allowed_senders: string[]
  allowed_groups: string[]
  blocked_senders: string[]
  allow_groups: boolean
  require_mention_in_groups: boolean
  mention_keywords: string[]
  mention_case_sensitive: boolean
  sender_routes: SenderRouteRule[]
  debounce_ms: number
  rate_limit_per_min: number
  max_concurrent_users: number
  telegram_mode: 'polling' | 'webhook'
  whatsapp_phone_number_id: string
  instagram_page_id: string
  public_webhook_base_url: string
  extra_config?: Record<string, any>
  secrets_meta?: Record<string, any>
  runtime?: {
    running?: boolean
    state?: string
    last_error?: string
    qr_data_url?: string
    phone?: string
    account_name?: string
    bot_username?: string
    bridge_installed?: boolean
  }
  webhook_url?: string
}

const CHANNEL_BADGES: Record<ChannelType, { label: string; color: string }> = {
  whatsapp_qr: { label: 'WhatsApp Personal (QR)', color: 'bg-emerald-950/70 border-emerald-500/40 text-emerald-300' },
  whatsapp_cloud: { label: 'WhatsApp Business API', color: 'bg-green-950/70 border-green-500/40 text-green-300' },
  telegram: { label: 'Telegram Bot', color: 'bg-sky-950/70 border-sky-500/40 text-sky-300' },
  instagram: { label: 'Instagram DM API', color: 'bg-pink-950/70 border-pink-500/40 text-pink-300' },
  webhook: { label: 'HTTP Webhook', color: 'bg-amber-950/70 border-amber-500/40 text-amber-300' },
}

export const ChannelsWebhooksPanel: React.FC<{ onOpenChats?: () => void }> = ({ onOpenChats }) => {
  const [triggers, setTriggers] = useState<TriggerBindingItem[]>([])
  const [subagents, setSubagents] = useState<SubagentTemplate[]>([])
  const [workflows, setWorkflows] = useState<SamscriptWorkflow[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [tunnelInfo, setTunnelInfo] = useState<any>({ installed: false, status: 'stopped', public_url: '' })
  const [traffic, setTraffic] = useState<any[]>([])

  // Editor state
  const [draft, setDraft] = useState<TriggerBindingItem | null>(null)
  const [secretsInput, setSecretsInput] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [statusMsg, setStatusMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [copiedUrl, setCopiedUrl] = useState(false)

  // Simulator state
  const [simSender, setSimSender] = useState('+919800000001')
  const [simName, setSimName] = useState('Customer A')
  const [simText, setSimText] = useState('Hi! What warranty do you offer and what is your return policy?')
  const [simRunning, setSimRunning] = useState(false)
  const [simResult, setSimResult] = useState<any>(null)
  const [allowInput, setAllowInput] = useState('')
  const [groupInput, setGroupInput] = useState('')
  const [blockInput, setBlockInput] = useState('')
  const [joinedGroups, setJoinedGroups] = useState<Array<{ id: string; subject: string; size: number }>>([])
  const [loadingGroups, setLoadingGroups] = useState(false)
  const [groupsError, setGroupsError] = useState<string>('')
  const [keywordsDraft, setKeywordsDraft] = useState('@Sam')

  const loadAll = useCallback(async () => {
    try {
      const [trRes, subRes, wfRes, tfRes] = await Promise.all([
        fetch(TRIGGERS_API).then((r) => r.json()),
        fetch(SUBAGENTS_API).then((r) => r.json()),
        fetch(`${AUTOMATIONS_API}/workflows`).then((r) => r.json()),
        fetch(`${TRIGGERS_API}/traffic?limit=50`).then((r) => r.json()),
      ])
      const tList: TriggerBindingItem[] = trRes.triggers || []
      setTriggers(tList)
      if (trRes.tunnel) setTunnelInfo(trRes.tunnel)
      setSubagents(subRes.subagents || [])
      setWorkflows(wfRes.workflows || [])
      setTraffic(tfRes.traffic || [])
      if (!selectedId && tList.length > 0) {
        setSelectedId(tList[0].id)
      }
    } catch {}
  }, [selectedId])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  // Keep selected item synced with draft unless user hasn't picked one
  useEffect(() => {
    const found = triggers.find((t) => t.id === selectedId)
    if (found) {
      setDraft({
        ...found,
        allowed_groups: found.allowed_groups || [],
        require_mention_in_groups: found.require_mention_in_groups ?? true,
        mention_keywords: Array.isArray(found.mention_keywords) && found.mention_keywords.length > 0 ? found.mention_keywords : ['@Sam'],
        mention_case_sensitive: found.mention_case_sensitive ?? true,
        sender_routes: found.sender_routes || [],
      })
      setKeywordsDraft(
        (Array.isArray(found.mention_keywords) && found.mention_keywords.length > 0 ? found.mention_keywords : ['@Sam']).join(', ')
      )
      setSecretsInput({})
      setJoinedGroups([])
      setGroupsError('')
    }
  }, [selectedId, triggers])

  // Poll QR / runtime status & traffic every 3s while WhatsApp QR is connecting
  useEffect(() => {
    if (!draft) return
    const needsQrPoll = draft.channel === 'whatsapp_qr' && draft.enabled && draft.runtime?.state !== 'connected'
    const timer = setInterval(async () => {
      try {
        const tf = await fetch(`${TRIGGERS_API}/traffic?limit=50`).then((r) => r.json())
        if (Array.isArray(tf.traffic)) setTraffic(tf.traffic)
        if (needsQrPoll) {
          const qrRes = await fetch(`${TRIGGERS_API}/${encodeURIComponent(draft.id)}/qr`).then((r) => r.json())
          if (qrRes.runtime) {
            setTriggers((prev) =>
              prev.map((item) => (item.id === draft.id ? { ...item, runtime: qrRes.runtime } : item))
            )
          }
        }
      } catch {}
    }, 3000)
    return () => clearInterval(timer)
  }, [draft?.id, draft?.channel, draft?.enabled, draft?.runtime?.state])

  const handleNewTrigger = (channel: ChannelType) => {
    const defaultSub = subagents[0]?.handle || ''
    const blank: TriggerBindingItem = {
      id: `${channel}_${Math.random().toString(36).slice(2, 7)}`,
      name: `${CHANNEL_BADGES[channel].label}`,
      channel,
      enabled: true,
      routing_mode: 'subagent_multiuser',
      subagent_handle: defaultSub,
      workflow_id: '',
      start_node_id: '',
      owner_sender_id: '',
      allow_self_chat: false,
      unauthorized_policy: 'ignore',
      unauthorized_reply_text: 'This assistant is restricted to its authorized owner.',
      allowlist_only: true,
      allowed_senders: [],
      allowed_groups: [],
      blocked_senders: [],
      allow_groups: false,
      require_mention_in_groups: true,
      mention_keywords: ['@Sam'],
      mention_case_sensitive: true,
      sender_routes: [],
      debounce_ms: 1200,
      rate_limit_per_min: 20,
      max_concurrent_users: 8,
      telegram_mode: 'polling',
      whatsapp_phone_number_id: '',
      instagram_page_id: '',
      public_webhook_base_url: '',
      extra_config: {},
    }
    setSelectedId('')
    setDraft(blank)
    setKeywordsDraft('@Sam')
    setJoinedGroups([])
    setGroupsError('')
    setSecretsInput({})
    setSimResult(null)
    setStatusMsg(null)
  }

  const upsertRouteRule = (
    targetId: string,
    targetType: 'contact' | 'group',
    patch: Partial<SenderRouteRule>
  ) => {
    if (!draft) return
    const routes = [...(draft.sender_routes || [])]
    const normMatch = targetId.trim().toLowerCase()
    const idx = routes.findIndex((r) => r.target_id.trim().toLowerCase() === normMatch)
    if (idx >= 0) {
      routes[idx] = { ...routes[idx], ...patch, target_id: targetId.trim(), target_type: targetType }
    } else {
      routes.push({
        target_id: targetId.trim(),
        target_type: targetType,
        label: patch.label || '',
        subagent_handle: patch.subagent_handle || '',
        require_mention: patch.require_mention ?? null,
      })
    }
    setDraft({ ...draft, sender_routes: routes })
  }

  const getRouteRule = (targetId: string): SenderRouteRule | undefined => {
    const normMatch = targetId.trim().toLowerCase()
    return (draft?.sender_routes || []).find((r) => r.target_id.trim().toLowerCase() === normMatch)
  }

  const handleAddAllowedNumbers = (rawText: string) => {
    if (!draft) return
    const items = rawText
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (items.length === 0) return
    const existing = new Set((draft.allowed_senders || []).map((x) => x.trim()))
    const merged = [...(draft.allowed_senders || [])]
    for (const it of items) {
      if (!existing.has(it)) {
        existing.add(it)
        merged.push(it)
      }
    }
    setDraft({ ...draft, allowed_senders: merged })
    setAllowInput('')
  }

  const handleRemoveAllowedNumber = (val: string) => {
    if (!draft) return
    setDraft({
      ...draft,
      allowed_senders: (draft.allowed_senders || []).filter((x) => x !== val),
      sender_routes: (draft.sender_routes || []).filter((r) => r.target_id.trim().toLowerCase() !== val.trim().toLowerCase()),
    })
  }

  const handleAddAllowedGroup = (rawId: string, label?: string) => {
    if (!draft) return
    const clean = rawId.trim()
    if (!clean) return
    const items = clean
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    const existing = new Set((draft.allowed_groups || []).map((x) => x.trim().toLowerCase()))
    const merged = [...(draft.allowed_groups || [])]
    const routes = [...(draft.sender_routes || [])]
    for (const gid of items) {
      const gidLower = gid.toLowerCase()
      if (!existing.has(gidLower)) {
        existing.add(gidLower)
        merged.push(gid)
      }
      if (label && !routes.some((r) => r.target_id.trim().toLowerCase() === gidLower)) {
        routes.push({
          target_id: gid,
          target_type: 'group',
          label,
          subagent_handle: '',
          require_mention: null,
        })
      }
    }
    setDraft({
      ...draft,
      allow_groups: true,
      allowed_groups: merged,
      sender_routes: routes,
    })
    if (!label) setGroupInput('')
  }

  const handleRemoveAllowedGroup = (gid: string) => {
    if (!draft) return
    const gidLower = gid.trim().toLowerCase()
    setDraft({
      ...draft,
      allowed_groups: (draft.allowed_groups || []).filter((x) => x.trim().toLowerCase() !== gidLower),
      sender_routes: (draft.sender_routes || []).filter((r) => r.target_id.trim().toLowerCase() !== gidLower),
    })
  }

  const handleLoadJoinedGroups = async () => {
    if (!draft?.id) {
      setGroupsError('Save & Activate the WhatsApp QR trigger first to load joined groups.')
      return
    }
    setLoadingGroups(true)
    setGroupsError('')
    try {
      const res = await fetch(`${TRIGGERS_API}/${encodeURIComponent(draft.id)}/whatsapp-groups`).then((r) => r.json())
      if (res.ok && Array.isArray(res.groups)) {
        setJoinedGroups(res.groups)
        if (res.groups.length === 0) setGroupsError('No joined WhatsApp groups found on this account.')
      } else {
        setGroupsError(res.error || 'Could not load WhatsApp groups. Ensure QR status is connected.')
      }
    } catch (e: any) {
      setGroupsError(e?.message || 'Failed to load WhatsApp groups.')
    } finally {
      setLoadingGroups(false)
    }
  }

  const handleAddBlockedNumbers = (rawText: string) => {
    if (!draft) return
    const items = rawText
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (items.length === 0) return
    const existing = new Set((draft.blocked_senders || []).map((x) => x.trim()))
    const merged = [...(draft.blocked_senders || [])]
    for (const it of items) {
      if (!existing.has(it)) {
        existing.add(it)
        merged.push(it)
      }
    }
    setDraft({ ...draft, blocked_senders: merged })
    setBlockInput('')
  }

  const handleRemoveBlockedNumber = (val: string) => {
    if (!draft) return
    setDraft({
      ...draft,
      blocked_senders: (draft.blocked_senders || []).filter((x) => x !== val),
    })
  }

  const handleSave = async () => {
    if (!draft) return
    if (!draft.allowlist_only && draft.routing_mode === 'subagent_multiuser' && !draft.subagent_handle.trim()) {
      setStatusMsg({
        ok: false,
        text: 'When "Answer Every Incoming Message" is ON, please assign a default Target Subagent for all incoming chats.',
      })
      return
    }
    setSaving(true)
    setStatusMsg(null)
    try {
      const cleanSecrets: Record<string, string> = {}
      Object.entries(secretsInput).forEach(([k, v]) => {
        if (String(v || '').trim()) cleanSecrets[k] = String(v).trim()
      })
      const parsedKeywords = keywordsDraft
        .split(/[,;\n]+/)
        .map((s) => s.trim())
        .filter(Boolean)
      const payload = {
        ...draft,
        mention_keywords: parsedKeywords.length > 0 ? parsedKeywords : ['@Sam'],
        secrets: cleanSecrets,
      }
      const res = await fetch(TRIGGERS_API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const data = await res.json()
      if (!res.ok) {
        setStatusMsg({ ok: false, text: data?.detail || 'Failed to save trigger configuration.' })
      } else {
        setStatusMsg({ ok: true, text: `Saved & synced '${data.trigger?.name}' (${data.trigger?.runtime?.state || 'ok'}).` })
        await loadAll()
        if (data.trigger?.id) setSelectedId(data.trigger.id)
      }
    } catch (e: any) {
      setStatusMsg({ ok: false, text: e?.message || 'Save error' })
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async (id: string) => {
    await fetch(`${TRIGGERS_API}/${encodeURIComponent(id)}`, { method: 'DELETE' })
    if (selectedId === id) setSelectedId('')
    setDraft(null)
    await loadAll()
  }

  const handleToggleStartStop = async (item: TriggerBindingItem) => {
    const ep = item.enabled ? 'stop' : 'start'
    await fetch(`${TRIGGERS_API}/${encodeURIComponent(item.id)}/${ep}`, { method: 'POST' })
    await loadAll()
  }

  const handleLogoutQr = async (id: string) => {
    await fetch(`${TRIGGERS_API}/${encodeURIComponent(id)}/logout`, { method: 'POST' })
    await loadAll()
  }

  const handleToggleTunnel = async () => {
    const ep = tunnelInfo.status === 'running' ? 'tunnel/stop' : 'tunnel/start'
    const res = await fetch(`${TRIGGERS_API}/${ep}`, { method: 'POST' }).then((r) => r.json())
    if (res.tunnel) setTunnelInfo(res.tunnel)
    await loadAll()
  }

  const handleSimulate = async () => {
    if (!draft?.id || !simText.trim()) return
    setSimRunning(true)
    setSimResult(null)
    try {
      const res = await fetch(`${TRIGGERS_API}/${encodeURIComponent(draft.id)}/simulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sender_id: simSender, sender_name: simName, text: simText }),
      })
      const data = await res.json()
      setSimResult(data)
      await loadAll()
    } catch (e: any) {
      setSimResult({ status: 'failed', error: e?.message || 'Simulation failed' })
    } finally {
      setSimRunning(false)
    }
  }

  return (
    <div className="flex-1 flex overflow-hidden bg-[#060913] text-white">
      {/* Left Sidebar: Connections & Quick Templates */}
      <div className="w-80 border-r border-gray-800 bg-[#0B0F19] flex flex-col">
        <div className="p-3 border-b border-gray-800 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-emerald-300 flex items-center gap-1.5">
              <Radio size={14} /> Connected Channels ({triggers.length})
            </span>
            <button
              type="button"
              onClick={loadAll}
              className="p-1 rounded bg-gray-900 hover:bg-gray-800 border border-gray-700 text-gray-300 cursor-pointer"
              title="Refresh statuses"
            >
              <RefreshCw size={12} />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            {(
              [
                ['whatsapp_qr', 'WhatsApp QR', QrCode],
                ['whatsapp_cloud', 'WA Business', MessageSquare],
                ['telegram', 'Telegram', Send],
                ['webhook', 'Webhook', Webhook],
                ['instagram', 'Instagram', Globe],
              ] as Array<[ChannelType, string, any]>
            ).map(([ch, lbl, Icon]) => (
              <button
                key={ch}
                type="button"
                onClick={() => handleNewTrigger(ch)}
                className="px-2 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 border border-gray-700/80 text-[11px] font-semibold flex items-center gap-1.5 cursor-pointer text-gray-200"
              >
                <Plus size={11} className="text-emerald-400" />
                <Icon size={11} />
                <span className="truncate">{lbl}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Tunnel Bar */}
        <div className="p-2.5 border-b border-gray-800 bg-slate-950/60 flex items-center justify-between gap-2 text-[11px]">
          <div className="min-w-0">
            <div className="font-bold text-gray-300 flex items-center gap-1">
              <Globe size={11} className={tunnelInfo.status === 'running' ? 'text-emerald-400' : 'text-gray-500'} />
              <span>Public HTTPS Tunnel</span>
            </div>
            <div className="text-[10px] text-gray-400 truncate">
              {tunnelInfo.public_url || (tunnelInfo.installed ? 'cloudflared ready' : 'cloudflared not on PATH')}
            </div>
          </div>
          {tunnelInfo.installed && (
            <button
              type="button"
              onClick={handleToggleTunnel}
              className={`px-2 py-1 rounded text-[10px] font-bold cursor-pointer ${
                tunnelInfo.status === 'running' ? 'bg-rose-700 text-white' : 'bg-emerald-700 text-white'
              }`}
            >
              {tunnelInfo.status === 'running' ? 'Stop' : 'Start'}
            </button>
          )}
        </div>

        {/* Channel Cards */}
        <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
          {triggers.length === 0 ? (
            <div className="text-center text-xs text-gray-500 p-4 border border-dashed border-gray-800 rounded-xl">
              No channels or webhooks configured yet. Pick a connector above to link WhatsApp, Telegram, Instagram, or an HTTP Webhook.
            </div>
          ) : (
            triggers.map((t) => {
              const badge = CHANNEL_BADGES[t.channel] || CHANNEL_BADGES.webhook
              const st = t.runtime?.state || 'stopped'
              const isSel = selectedId === t.id && draft?.id === t.id
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(t.id)
                    setStatusMsg(null)
                    setSimResult(null)
                  }}
                  className={`w-full text-left p-2.5 rounded-xl border transition cursor-pointer space-y-1 ${
                    isSel
                      ? 'bg-emerald-950/35 border-emerald-500/60'
                      : 'bg-gray-900/60 border-gray-800 hover:border-gray-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-white truncate">{t.name}</span>
                    <span
                      className={`text-[10px] px-1.5 py-0.5 rounded font-mono ${
                        st === 'connected' || st === 'webhook_ready'
                          ? 'bg-emerald-900/60 text-emerald-300'
                          : st === 'qr_ready'
                          ? 'bg-amber-900/60 text-amber-300'
                          : 'bg-gray-800 text-gray-400'
                      }`}
                    >
                      {st}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1 text-[10px]">
                    <span className={`px-1.5 py-0.5 rounded border ${badge.color}`}>{badge.label}</span>
                    <span className="text-gray-400 font-mono truncate">
                      {t.routing_mode === 'main_sam_owner_only'
                        ? 'Owner Main SAM'
                        : t.routing_mode === 'hybrid_owner_and_subagent'
                        ? `Hybrid -> @${t.subagent_handle}`
                        : t.subagent_handle
                        ? `@${t.subagent_handle}`
                        : t.workflow_id || 'workflow'}
                    </span>
                  </div>
                </button>
              )
            })
          )}
        </div>
      </div>

      {/* Main Content Area: Configuration + QR + Simulator + Live Feed */}
      <div className="flex-1 overflow-y-auto p-5 space-y-5">
        {!draft ? (
          <div className="h-full flex flex-col items-center justify-center text-gray-500 space-y-2">
            <Webhook size={36} className="text-emerald-500/40" />
            <p className="text-sm font-semibold">Select a channel trigger or create a new WhatsApp / Telegram / Webhook integration</p>
            <p className="text-xs max-w-lg text-center">
              Main SAM control is strictly locked to 1 verified owner ID. Connect multi-user support numbers to a Subagent with 2-Scope HippoGraph memory so dozens of customers can chat concurrently without leaking history.
            </p>
          </div>
        ) : (
          <div className="max-w-5xl mx-auto space-y-5">
            {/* Header Bar */}
            <div className="flex items-center justify-between gap-3 bg-[#0B0F19] border border-gray-800 rounded-2xl p-4">
              <div className="flex-1 min-w-0 space-y-1">
                <div className="flex items-center gap-2">
                  <span className={`text-[10px] px-2 py-0.5 rounded-full border font-bold ${CHANNEL_BADGES[draft.channel]?.color}`}>
                    {CHANNEL_BADGES[draft.channel]?.label}
                  </span>
                  <span className="text-[11px] font-mono text-gray-400">id: {draft.id}</span>
                </div>
                <input
                  value={draft.name}
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  className="w-full bg-transparent text-lg font-bold text-white focus:outline-none border-b border-transparent focus:border-emerald-500"
                  placeholder="Channel Trigger Name"
                />
              </div>
              <div className="flex items-center gap-2 flex-shrink-0">
                {triggers.some((t) => t.id === draft.id) && (
                  <>
                    <button
                      type="button"
                      onClick={() => handleToggleStartStop(draft)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1 cursor-pointer ${
                        draft.enabled ? 'bg-amber-700 hover:bg-amber-600' : 'bg-emerald-700 hover:bg-emerald-600'
                      }`}
                    >
                      {draft.enabled ? <Square size={12} /> : <Play size={12} />}
                      <span>{draft.enabled ? 'Pause' : 'Start'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDelete(draft.id)}
                      className="p-2 rounded-lg bg-rose-950/60 hover:bg-rose-900 border border-rose-500/40 text-rose-300 cursor-pointer"
                      title="Delete trigger"
                    >
                      <Trash2 size={14} />
                    </button>
                  </>
                )}
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleSave}
                  className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <Check size={14} />
                  <span>{saving ? 'Saving...' : 'Save & Activate'}</span>
                </button>
                {onOpenChats && (
                  <button
                    type="button"
                    onClick={onOpenChats}
                    className="px-3 py-1.5 rounded-lg bg-teal-600/80 hover:bg-teal-600 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                  >
                    <MessageSquare size={13} />
                    <span>Open Chats</span>
                  </button>
                )}
              </div>
            </div>

            {statusMsg && (
              <div
                className={`p-3 rounded-xl border text-xs flex items-center gap-2 ${
                  statusMsg.ok
                    ? 'bg-emerald-950/40 border-emerald-500/40 text-emerald-200'
                    : 'bg-rose-950/40 border-rose-500/40 text-rose-200'
                }`}
              >
                {statusMsg.ok ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
                <span>{statusMsg.text}</span>
              </div>
            )}

            {/* Routing Governance Panel */}
            <div className="bg-[#0B0F19] border border-gray-800 rounded-2xl p-4 space-y-4">
              <div className="text-xs font-bold text-emerald-300 flex items-center gap-1.5">
                <Shield size={14} /> Routing Mode & Access Governance
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[11px] font-bold text-gray-400 block mb-1">Routing Architecture</label>
                  <select
                    value={draft.routing_mode}
                    onChange={(e) => setDraft({ ...draft, routing_mode: e.target.value as RoutingMode })}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                  >
                    <option value="subagent_multiuser">Multi-User Bot (Subagent + 2-Scope HippoGraph)</option>
                    <option value="hybrid_owner_and_subagent">Same-Number Hybrid (Owner -&gt; Main SAM, Others -&gt; Subagent / Chatbot)</option>
                    <option value="main_sam_owner_only">Single-Owner Main SAM Control Only (1 Owner)</option>
                    <option value="samscript_workflow">Samscript Workflow Graph (Triggers -&gt; Subagent -&gt; Reply)</option>
                  </select>
                </div>

                {(draft.routing_mode === 'subagent_multiuser' ||
                  draft.routing_mode === 'hybrid_owner_and_subagent' ||
                  (draft.routing_mode === 'main_sam_owner_only' && draft.unauthorized_policy === 'subagent')) && (
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Target Subagent (Multi-User Handler)</label>
                    <select
                      value={draft.subagent_handle}
                      onChange={(e) => setDraft({ ...draft, subagent_handle: e.target.value })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                    >
                      <option value="">{draft.routing_mode === 'hybrid_owner_and_subagent' ? '-- Built-in Safe Chatbot (Default) --' : '-- Select Subagent --'}</option>
                      {subagents.map((s) => (
                        <option key={s.handle} value={s.handle}>
                          @{s.handle} — {s.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {draft.routing_mode === 'samscript_workflow' && (
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Target Samscript Workflow</label>
                    <select
                      value={draft.workflow_id}
                      onChange={(e) => setDraft({ ...draft, workflow_id: e.target.value })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                    >
                      <option value="">-- Select Samscript --</option>
                      {workflows.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.name} ({w.type})
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              {(draft.routing_mode === 'main_sam_owner_only' || draft.routing_mode === 'hybrid_owner_and_subagent') && (
                <div className="grid grid-cols-2 gap-3 pt-2 border-t border-gray-800/80">
                  <div>
                    <label className="text-[11px] font-bold text-amber-300 block mb-1">
                      Single Verified Owner ID (Phone / Telegram ID)
                    </label>
                    <input
                      value={draft.owner_sender_id}
                      onChange={(e) => setDraft({ ...draft, owner_sender_id: e.target.value })}
                      placeholder="+919876543210 or Telegram numeric ID"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs font-mono text-white"
                    />
                  </div>
                  {draft.routing_mode === 'main_sam_owner_only' && (
                    <div>
                      <label className="text-[11px] font-bold text-gray-400 block mb-1">When Someone Else Messages</label>
                      <select
                        value={draft.unauthorized_policy}
                        onChange={(e) =>
                          setDraft({ ...draft, unauthorized_policy: e.target.value as 'ignore' | 'fixed_reply' | 'subagent' | 'chatbot' })
                        }
                        className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                      >
                        <option value="ignore">Silently Ignore (Stealth)</option>
                        <option value="fixed_reply">Send Fixed Restricted Notice</option>
                        <option value="chatbot">Reply via Safe Chatbot (Built-in)</option>
                        <option value="subagent">Forward Non-Owners to Subagent</option>
                      </select>
                    </div>
                  )}
                </div>
              )}

              {draft.routing_mode === 'main_sam_owner_only' && draft.unauthorized_policy === 'fixed_reply' && (
                <div>
                  <label className="text-[11px] font-bold text-gray-400 block mb-1">Unauthorized Notice Text</label>
                  <input
                    value={draft.unauthorized_reply_text}
                    onChange={(e) => setDraft({ ...draft, unauthorized_reply_text: e.target.value })}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                  />
                </div>
              )}

              <div className="grid grid-cols-3 gap-3 text-xs pt-2 border-t border-gray-800/80">
                <div>
                  <label className="text-[11px] font-bold text-gray-400 block mb-1">Burst Debounce (ms)</label>
                  <input
                    type="number"
                    min={0}
                    max={10000}
                    value={draft.debounce_ms}
                    onChange={(e) => setDraft({ ...draft, debounce_ms: Number(e.target.value || 0) })}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-white"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-gray-400 block mb-1">Max Concurrent Callers</label>
                  <input
                    type="number"
                    min={1}
                    max={64}
                    disabled={draft.routing_mode === 'main_sam_owner_only'}
                    value={draft.max_concurrent_users}
                    onChange={(e) => setDraft({ ...draft, max_concurrent_users: Number(e.target.value || 8) })}
                    className="w-full bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-white disabled:opacity-50"
                  />
                </div>
                <div className="flex items-end pb-1.5">
                  <label className="flex items-center gap-2 text-[11px] text-gray-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={draft.allow_groups}
                      onChange={(e) => setDraft({ ...draft, allow_groups: e.target.checked })}
                      className="rounded border-gray-600"
                    />
                    <span>Allow Group Chats</span>
                  </label>
                </div>
              </div>

              {/* Reply-All Toggle + Per-Number / Per-Group Exclusive Subagent Routing */}
              <div className="pt-3 border-t border-gray-800/80 space-y-3">
                <div className="rounded-xl border border-gray-800 bg-gray-950/60 p-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-0.5">
                    <label className="flex items-center gap-2 text-xs font-bold text-amber-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={!draft.allowlist_only}
                        onChange={(e) => setDraft({ ...draft, allowlist_only: !e.target.checked })}
                        className="rounded border-gray-600"
                      />
                      <span>Answer Every Incoming Message (Reply-All Mode)</span>
                    </label>
                    <p className="text-[10px] text-gray-400">
                      {!draft.allowlist_only
                        ? 'ON: Every incoming chat uses the default Target Subagent above — except numbers/groups assigned a dedicated subagent below (ONLY that subagent replies on those chats).'
                        : `OFF (Allowlist Only): Ignores everyone except ${(draft.allowed_senders || []).length} allowed number(s) and ${(draft.allowed_groups || []).length} allowed group(s)${draft.owner_sender_id ? ' (+ Owner)' : ''}.`}
                    </p>
                  </div>
                  {!draft.allowlist_only && draft.routing_mode === 'subagent_multiuser' && !draft.subagent_handle.trim() && (
                    <span className="text-[10px] px-2 py-1 rounded bg-rose-950/70 border border-rose-500/40 text-rose-300 font-bold">
                      Select a default Subagent above
                    </span>
                  )}
                </div>

                {/* Group Mention Rules */}
                {draft.allow_groups && (
                  <div className="rounded-xl border border-sky-900/60 bg-sky-950/20 p-3 space-y-2 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="flex items-center gap-2 text-[11px] font-bold text-sky-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={draft.require_mention_in_groups}
                          onChange={(e) => setDraft({ ...draft, require_mention_in_groups: e.target.checked })}
                          className="rounded border-gray-600"
                        />
                        <span>Only reply in WhatsApp groups when mentioned (@&lt;bot&gt; or keyword)</span>
                      </label>
                      <label className="flex items-center gap-1.5 text-[10px] text-gray-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={draft.mention_case_sensitive}
                          onChange={(e) => setDraft({ ...draft, mention_case_sensitive: e.target.checked })}
                          className="rounded border-gray-600"
                        />
                        <span>Case-sensitive match</span>
                      </label>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] text-gray-400 whitespace-nowrap">Mention Keywords:</span>
                      <input
                        value={keywordsDraft}
                        onChange={(e) => setKeywordsDraft(e.target.value)}
                        placeholder="@Sam"
                        className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 font-mono text-[11px] text-white"
                      />
                    </div>
                    <div className="text-[10px] text-gray-400">
                      Strict default: replies only on native WhatsApp <code>@&lt;bot-number&gt;</code> mention or exact <code>@Sam</code> (case-sensitive).
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
                  {/* Allowed Numbers & Groups with Exclusive Subagent Assignment */}
                  <div className="rounded-xl border border-gray-800 bg-gray-950/70 p-3 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-emerald-300">
                        Allowed Numbers / IDs ({(draft.allowed_senders || []).length})
                      </span>
                      {draft.runtime?.phone && (
                        <button
                          type="button"
                          onClick={() => handleAddAllowedNumbers(`+${draft.runtime?.phone}`)}
                          className="text-[10px] px-2 py-0.5 rounded bg-emerald-950/70 border border-emerald-500/40 text-emerald-300 cursor-pointer"
                        >
                          + My Linked ({draft.runtime.phone})
                        </button>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <input
                        value={allowInput}
                        onChange={(e) => setAllowInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            handleAddAllowedNumbers(allowInput)
                          }
                        }}
                        placeholder="+919876543210 (comma-separated supported)"
                        className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-[11px] text-white"
                      />
                      <button
                        type="button"
                        onClick={() => handleAddAllowedNumbers(allowInput)}
                        className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold cursor-pointer"
                      >
                        Add
                      </button>
                    </div>
                    <div className="space-y-1.5 max-h-40 overflow-y-auto">
                      {(draft.allowed_senders || []).length === 0 ? (
                        <span className="text-[10px] text-gray-500 block">
                          {draft.allowlist_only
                            ? 'Allowlist is empty — add numbers above (everyone else is silently ignored).'
                            : 'Add specific numbers here to assign them a dedicated exclusive subagent.'}
                        </span>
                      ) : (
                        (draft.allowed_senders || []).map((num) => {
                          const rule = getRouteRule(num)
                          return (
                            <div
                              key={num}
                              className="flex items-center gap-1.5 px-2 py-1 rounded-lg bg-emerald-950/40 border border-emerald-500/30"
                            >
                              <span className="font-mono text-[10px] text-emerald-200 truncate flex-1 min-w-0" title={num}>
                                {num}
                              </span>
                              <select
                                value={rule?.subagent_handle || ''}
                                onChange={(e) =>
                                  upsertRouteRule(num, 'contact', { subagent_handle: e.target.value })
                                }
                                title="Exclusive subagent for this number"
                                className="bg-gray-900 border border-gray-700 rounded px-1.5 py-0.5 text-[10px] text-white max-w-[155px]"
                              >
                                <option value="">Trigger Default</option>
                                <option value="__main_sam__">Main SAM (Owner only)</option>
                                <option value="__chatbot__">Safe Chatbot</option>
                                {subagents.map((s) => (
                                  <option key={s.handle} value={s.handle}>
                                    @{s.handle}
                                  </option>
                                ))}
                              </select>
                              <button
                                type="button"
                                onClick={() => handleRemoveAllowedNumber(num)}
                                className="text-rose-400 hover:text-rose-300 cursor-pointer font-bold px-1"
                                title="Remove number"
                              >
                                ×
                              </button>
                            </div>
                          )
                        })
                      )}
                    </div>

                    {/* Allowed WhatsApp Groups Subsection */}
                    <div className="pt-2.5 border-t border-gray-800 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-bold text-sky-300">
                          Allowed WhatsApp Groups ({(draft.allowed_groups || []).length})
                        </span>
                        {draft.channel === 'whatsapp_qr' && (
                          <button
                            type="button"
                            disabled={loadingGroups}
                            onClick={handleLoadJoinedGroups}
                            className="text-[10px] px-2 py-0.5 rounded bg-sky-950/70 border border-sky-500/40 text-sky-300 cursor-pointer disabled:opacity-50"
                          >
                            {loadingGroups ? 'Loading...' : 'Load Joined Groups'}
                          </button>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        <input
                          value={groupInput}
                          onChange={(e) => setGroupInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              handleAddAllowedGroup(groupInput)
                            }
                          }}
                          placeholder="1203630...@g.us"
                          className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-[11px] text-white"
                        />
                        <button
                          type="button"
                          onClick={() => handleAddAllowedGroup(groupInput)}
                          className="px-2.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-bold cursor-pointer"
                        >
                          Add Group
                        </button>
                      </div>
                      {groupsError && <div className="text-[10px] text-amber-300">{groupsError}</div>}
                      {joinedGroups.length > 0 && (
                        <div className="max-h-28 overflow-y-auto space-y-1 p-1.5 rounded-lg bg-gray-900/70 border border-gray-800">
                          {joinedGroups.map((g) => {
                            const already = (draft.allowed_groups || []).some(
                              (x) => x.trim().toLowerCase() === g.id.toLowerCase()
                            )
                            return (
                              <div key={g.id} className="flex items-center justify-between gap-2 text-[10px]">
                                <span className="truncate text-gray-200" title={`${g.subject} (${g.id})`}>
                                  {g.subject} <span className="text-gray-500">({g.size})</span>
                                </span>
                                <button
                                  type="button"
                                  disabled={already}
                                  onClick={() => handleAddAllowedGroup(g.id, g.subject)}
                                  className="px-1.5 py-0.5 rounded bg-sky-700 hover:bg-sky-600 text-white cursor-pointer disabled:opacity-40"
                                >
                                  {already ? 'Added' : '+ Add'}
                                </button>
                              </div>
                            )
                          })}
                        </div>
                      )}
                      <div className="space-y-1.5 max-h-40 overflow-y-auto">
                        {(draft.allowed_groups || []).length === 0 ? (
                          <span className="text-[10px] text-gray-500 block">
                            No WhatsApp groups added yet. Groups require @&lt;bot&gt; or @Sam mention before replying.
                          </span>
                        ) : (
                          (draft.allowed_groups || []).map((gid) => {
                            const rule = getRouteRule(gid)
                            return (
                              <div
                                key={gid}
                                className="flex items-center gap-1.5 px-2 py-1 rounded-lg bg-sky-950/40 border border-sky-500/30"
                              >
                                <div className="flex-1 min-w-0">
                                  <div className="text-[10px] text-sky-200 font-semibold truncate" title={gid}>
                                    {rule?.label || gid}
                                  </div>
                                  <div className="text-[9px] font-mono text-sky-400/70 truncate">
                                    {rule?.label ? `${gid} · ` : ''}
                                    {(rule?.require_mention ?? draft.require_mention_in_groups) ? '@mention only' : 'all msgs'}
                                  </div>
                                </div>
                                <select
                                  value={rule?.subagent_handle || ''}
                                  onChange={(e) =>
                                    upsertRouteRule(gid, 'group', {
                                      label: rule?.label || '',
                                      subagent_handle: e.target.value,
                                      require_mention: rule?.require_mention ?? null,
                                    })
                                  }
                                  title="Exclusive subagent for this group"
                                  className="bg-gray-900 border border-gray-700 rounded px-1.5 py-0.5 text-[10px] text-white max-w-[140px]"
                                >
                                  <option value="">Trigger Default</option>
                                  <option value="__chatbot__">Safe Chatbot</option>
                                  {subagents.map((s) => (
                                    <option key={s.handle} value={s.handle}>
                                      @{s.handle}
                                    </option>
                                  ))}
                                </select>
                                <button
                                  type="button"
                                  onClick={() => handleRemoveAllowedGroup(gid)}
                                  className="text-rose-400 hover:text-rose-300 cursor-pointer font-bold px-1"
                                  title="Remove group"
                                >
                                  ×
                                </button>
                              </div>
                            )
                          })
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Blocked Numbers */}
                  <div className="rounded-xl border border-gray-800 bg-gray-950/70 p-3 space-y-2 h-fit">
                    <div className="text-[11px] font-bold text-rose-300">
                      Blocked Numbers / IDs ({(draft.blocked_senders || []).length})
                    </div>
                    <div className="flex items-center gap-1.5">
                      <input
                        value={blockInput}
                        onChange={(e) => setBlockInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            handleAddBlockedNumbers(blockInput)
                          }
                        }}
                        placeholder="+910000000000"
                        className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-[11px] text-white"
                      />
                      <button
                        type="button"
                        onClick={() => handleAddBlockedNumbers(blockInput)}
                        className="px-2.5 py-1.5 rounded-lg bg-rose-700 hover:bg-rose-600 text-white text-[11px] font-bold cursor-pointer"
                      >
                        Block
                      </button>
                    </div>
                    <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
                      {(draft.blocked_senders || []).length === 0 ? (
                        <span className="text-[10px] text-gray-500">No blocked senders.</span>
                      ) : (
                        (draft.blocked_senders || []).map((num) => (
                          <span
                            key={num}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-950/70 border border-rose-500/40 text-rose-200 font-mono text-[10px]"
                          >
                            {num}
                            <button
                              type="button"
                              onClick={() => handleRemoveBlockedNumber(num)}
                              className="text-gray-300 hover:text-white cursor-pointer font-bold"
                              title="Unblock"
                            >
                              ×
                            </button>
                          </span>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Channel Credentials / WhatsApp QR Pairing */}
            <div className="bg-[#0B0F19] border border-gray-800 rounded-2xl p-4 space-y-3">
              <div className="text-xs font-bold text-cyan-300 flex items-center justify-between">
                <span>Channel Transport &amp; Connection Details</span>
                {draft.webhook_url && (
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(draft.webhook_url || '')
                      setCopiedUrl(true)
                      setTimeout(() => setCopiedUrl(false), 1500)
                    }}
                    className="px-2 py-1 rounded bg-gray-900 border border-gray-700 text-[10px] font-mono text-cyan-200 flex items-center gap-1 cursor-pointer"
                  >
                    {copiedUrl ? <Check size={11} /> : <Copy size={11} />}
                    <span className="max-w-xs truncate">{draft.webhook_url}</span>
                  </button>
                )}
              </div>

              {draft.channel === 'whatsapp_qr' && (
                <div className="grid grid-cols-2 gap-4 items-center">
                  <div className="space-y-2 text-xs text-gray-300">
                    <p>
                      Connect a personal or small-team WhatsApp number via <b>Linked Devices -&gt; Link a Device</b> (no Meta Business API required).
                    </p>
                    <label className="flex items-center gap-2 text-[11px] text-gray-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={draft.allow_self_chat}
                        onChange={(e) => setDraft({ ...draft, allow_self_chat: e.target.checked })}
                        className="rounded border-gray-600"
                      />
                      <span>Allow Note-to-Self testing messages (`fromMe`)</span>
                    </label>
                    <div className="text-[11px] font-mono text-gray-400">
                      Status: <span className="text-emerald-300">{draft.runtime?.state || 'unsaved'}</span>
                      {draft.runtime?.phone && ` · Connected as +${draft.runtime.phone}`}
                    </div>
                    {draft.runtime?.last_error && (
                      <div className="text-[11px] text-rose-400">{draft.runtime.last_error}</div>
                    )}
                    {draft.runtime?.state === 'connected' && (
                      <button
                        type="button"
                        onClick={() => handleLogoutQr(draft.id)}
                        className="px-3 py-1.5 rounded-lg bg-rose-900/60 hover:bg-rose-800 border border-rose-500/40 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                      >
                        <LogOut size={12} /> Unlink WhatsApp Session
                      </button>
                    )}
                  </div>
                  <div className="flex flex-col items-center justify-center p-3 rounded-xl bg-gray-950 border border-gray-800 min-h-[190px]">
                    {draft.runtime?.qr_data_url ? (
                      <img src={draft.runtime.qr_data_url} alt="WhatsApp QR Code" className="w-44 h-44 rounded-lg bg-white p-1.5" />
                    ) : draft.runtime?.state === 'connected' ? (
                      <div className="text-center space-y-1 text-emerald-300">
                        <CheckCircle2 size={32} className="mx-auto" />
                        <div className="text-xs font-bold">WhatsApp Linked</div>
                        <div className="text-[11px] font-mono text-gray-400">+{draft.runtime.phone}</div>
                      </div>
                    ) : (
                      <div className="text-center space-y-1 text-gray-500 text-xs">
                        <QrCode size={28} className="mx-auto opacity-50" />
                        <div>Click &ldquo;Save &amp; Activate&rdquo; to generate QR code</div>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {draft.channel === 'telegram' && (
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">
                      Bot Token (@BotFather) {draft.secrets_meta?.has_bot_token && `(Saved: ${draft.secrets_meta.bot_token_masked})`}
                    </label>
                    <input
                      type="password"
                      value={secretsInput.bot_token || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, bot_token: e.target.value })}
                      placeholder={draft.secrets_meta?.has_bot_token ? 'Leave blank to keep existing token' : '123456789:AA...'}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Transport Mode</label>
                    <select
                      value={draft.telegram_mode}
                      onChange={(e) => setDraft({ ...draft, telegram_mode: e.target.value as 'polling' | 'webhook' })}
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-white"
                    >
                      <option value="polling">Long Polling (No Public URL Needed)</option>
                      <option value="webhook">HTTPS Webhook (Uses Tunnel/Domain)</option>
                    </select>
                  </div>
                </div>
              )}

              {draft.channel === 'whatsapp_cloud' && (
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Meta Phone Number ID</label>
                    <input
                      value={draft.whatsapp_phone_number_id}
                      onChange={(e) => setDraft({ ...draft, whatsapp_phone_number_id: e.target.value })}
                      placeholder="e.g. 429182736192837"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">
                      Verify Token {draft.secrets_meta?.has_verify_token && `(${draft.secrets_meta.verify_token_masked})`}
                    </label>
                    <input
                      value={secretsInput.verify_token || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, verify_token: e.target.value })}
                      placeholder="Custom string for Meta webhook handshake"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">
                      Meta Graph Access Token {draft.secrets_meta?.has_access_token && `(${draft.secrets_meta.access_token_masked})`}
                    </label>
                    <input
                      type="password"
                      value={secretsInput.access_token || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, access_token: e.target.value })}
                      placeholder="EAAG..."
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">
                      Meta App Secret (Optional HMAC) {draft.secrets_meta?.has_app_secret && `(${draft.secrets_meta.app_secret_masked})`}
                    </label>
                    <input
                      type="password"
                      value={secretsInput.app_secret || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, app_secret: e.target.value })}
                      placeholder="App Secret for X-Hub-Signature-256"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                </div>
              )}

              {draft.channel === 'instagram' && (
                <div className="grid grid-cols-3 gap-3 text-xs">
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Instagram / Page ID (or &lsquo;me&rsquo;)</label>
                    <input
                      value={draft.instagram_page_id}
                      onChange={(e) => setDraft({ ...draft, instagram_page_id: e.target.value })}
                      placeholder="me"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Page Access Token</label>
                    <input
                      type="password"
                      value={secretsInput.access_token || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, access_token: e.target.value })}
                      placeholder="Meta token"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Verify Token</label>
                    <input
                      value={secretsInput.verify_token || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, verify_token: e.target.value })}
                      placeholder="Webhook verify string"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                </div>
              )}

              {draft.channel === 'webhook' && (
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">
                      Bearer / HMAC Secret {draft.secrets_meta?.has_webhook_secret && `(${draft.secrets_meta.webhook_secret_masked})`}
                    </label>
                    <input
                      type="password"
                      value={secretsInput.webhook_secret || ''}
                      onChange={(e) => setSecretsInput({ ...secretsInput, webhook_secret: e.target.value })}
                      placeholder="Optional Authorization / X-Webhook-Secret"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-400 block mb-1">Outbound Reply Callback URL (Optional)</label>
                    <input
                      value={String(draft.extra_config?.callback_url || '')}
                      onChange={(e) =>
                        setDraft({ ...draft, extra_config: { ...(draft.extra_config || {}), callback_url: e.target.value } })
                      }
                      placeholder="https://your-app.com/sam-reply"
                      className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 font-mono text-white"
                    />
                  </div>
                </div>
              )}
            </div>

            {/* Simulator & Live Traffic Split */}
            <div className="grid grid-cols-2 gap-4">
              <div className="bg-[#0B0F19] border border-gray-800 rounded-2xl p-4 space-y-3">
                <div className="text-xs font-bold text-indigo-300 flex items-center gap-1.5">
                  <Users size={14} /> Concurrent Multi-User &amp; Owner Simulator
                </div>
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <input
                    value={simSender}
                    onChange={(e) => setSimSender(e.target.value)}
                    placeholder="Sender phone or ID"
                    className="bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 font-mono text-white"
                  />
                  <input
                    value={simName}
                    onChange={(e) => setSimName(e.target.value)}
                    placeholder="Caller Name"
                    className="bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                  />
                </div>
                <textarea
                  rows={3}
                  value={simText}
                  onChange={(e) => setSimText(e.target.value)}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white"
                />
                <button
                  type="button"
                  disabled={simRunning || !triggers.some((t) => t.id === draft.id)}
                  onClick={handleSimulate}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <Send size={12} /> {simRunning ? 'Running...' : 'Simulate Inbound Message'}
                </button>
                {simResult && (
                  <div className="p-3 rounded-xl bg-gray-950 border border-gray-800 text-xs space-y-1">
                    <div className="font-mono text-[10px] text-emerald-300">
                      status={simResult.status} | target={simResult.target || simResult.reason} | owner={String(Boolean(simResult.is_owner))}
                    </div>
                    <div className="text-gray-200 whitespace-pre-wrap">{simResult.reply || simResult.error}</div>
                  </div>
                )}
              </div>

              <div className="bg-[#0B0F19] border border-gray-800 rounded-2xl p-4 space-y-2">
                <div className="text-xs font-bold text-gray-300 flex items-center justify-between">
                  <span>Live Channel Traffic ({traffic.length})</span>
                </div>
                <div className="space-y-1.5 max-h-72 overflow-y-auto text-[11px]">
                  {traffic.length === 0 ? (
                    <p className="text-gray-500">No messages processed yet.</p>
                  ) : (
                    traffic.map((item) => (
                      <div key={item.id} className="p-2 rounded-lg bg-gray-950 border border-gray-800 space-y-0.5">
                        <div className="flex items-center justify-between font-mono text-[10px]">
                          <span
                            className={
                              item.direction === 'outbound'
                                ? 'text-emerald-400'
                                : item.direction === 'inbound'
                                ? 'text-cyan-400'
                                : 'text-amber-400'
                            }
                          >
                            {item.direction.toUpperCase()} · {item.sender_name || item.sender_id} {item.is_owner ? '(OWNER)' : ''}
                          </span>
                          <div className="flex items-center gap-1.5">
                            {draft && item.sender_id && item.direction === 'ignored_unlisted' && (
                              <button
                                type="button"
                                onClick={() => handleAddAllowedNumbers(item.sender_id)}
                                className="px-1.5 py-0.5 rounded bg-emerald-950/70 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-900 text-[9px] cursor-pointer"
                                title="Add number to allowlist draft (remember to click Save & Activate)"
                              >
                                + Allow
                              </button>
                            )}
                            <span className="text-gray-500">{item.target}</span>
                          </div>
                        </div>
                        <div className="text-gray-200 truncate">{item.text}</div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default ChannelsWebhooksPanel
