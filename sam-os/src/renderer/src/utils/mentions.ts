export interface MentionFile {
  name: string
  path: string
  isDirectory: boolean
  size?: number
}

export interface MentionSubagent {
  handle: string
  name: string
  role: string
  status: string
  allowed_nodes?: string[]
  allowed_tools?: string[]
}

export interface MentionToolGroup {
  name: string
  source: 'tool_group' | 'node_group'
  count: number
  items_preview?: string[]
}

export interface SlashAutomationItem {
  item_type: string
  id: string
  title: string
  group: string
  description: string
  inputs: string
}

export type MentionOption =
  | { kind: 'subagent'; subagent: MentionSubagent }
  | { kind: 'tool_group'; group: MentionToolGroup }
  | { kind: 'file'; file: MentionFile }

const API_BASE = 'http://127.0.0.1:8765'

/** Detect an active `@query` or `/query` token right before the cursor without triggering mid-word (e.g. emails). */
export function detectTriggerAtCursor(
  value: string,
  cursorPos: number,
  trigger: '@' | '/'
): { index: number; query: string } | null {
  const before = value.slice(0, cursorPos)
  const idx = before.lastIndexOf(trigger)
  if (idx === -1) return null
  if (idx > 0 && !/[\s(\["',]/.test(before[idx - 1])) {
    return null
  }
  const query = before.slice(idx + 1)
  if (query.includes(' ') || query.includes('\n')) {
    return null
  }
  return { index: idx, query }
}

/** Escape regex special characters cleanly. */
function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Replace an `@token` with a file path only on full token boundaries
 * (so `@api` never partially rewrites `@api_devtools`).
 */
export function replaceMentionToken(text: string, rawToken: string, replacement: string): string {
  const token = rawToken.startsWith('@') ? rawToken : `@${rawToken}`
  const pattern = new RegExp(`(^|[\\s(\\[\\"'\\,])${escapeRegExp(token)}(?=$|[\\s,.;:!?)\\]\\"'\\n])`, 'g')
  return text.replace(pattern, (_match, prefix: string) => `${prefix}${replacement}`)
}

/** Extract unique `@token` queries on token boundaries for unresolved file fallback lookup. */
export function extractUnresolvedAtTokens(text: string): string[] {
  const regex = /(?:^|[\s(\["',])@([a-zA-Z0-9_.\-]+)/g
  const seen = new Set<string>()
  const out: string[] = []
  let m: RegExpExecArray | null
  while ((m = regex.exec(text)) !== null) {
    const tok = m[1]
    if (tok && !seen.has(tok)) {
      seen.add(tok)
      out.push(tok)
    }
  }
  return out
}

/** Filter registered subagents matching a partial `@query`, prioritizing prefix handle matches. */
export function filterSubagentsForMention(
  subagents: MentionSubagent[],
  query: string,
  limit: number = 8
): MentionSubagent[] {
  const q = query.trim().toLowerCase()
  const ranked = subagents
    .filter((s) => Boolean(s?.handle))
    .map((s) => {
      const h = s.handle.toLowerCase()
      const n = (s.name || '').toLowerCase()
      const r = (s.role || '').toLowerCase()
      if (!q) return { s, score: 1 }
      if (h.startsWith(q)) return { s, score: 4 }
      if (h.includes(q)) return { s, score: 3 }
      if (n.includes(q)) return { s, score: 2 }
      if (r.includes(q)) return { s, score: 1 }
      return { s, score: 0 }
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score || a.s.handle.localeCompare(b.s.handle))
  return ranked.slice(0, limit).map((x) => x.s)
}

/** Fetch current subagent registry templates via IPC bridge or HTTP sidecar. */
export async function fetchMentionSubagents(): Promise<MentionSubagent[]> {
  try {
    if (window.samAPI?.callLabApi) {
      const res = await window.samAPI.callLabApi('/api/subagents', 'GET')
      const list = res?.data?.subagents
      if (Array.isArray(list)) return list
    }
    const resp = await fetch(`${API_BASE}/api/subagents`)
    if (resp.ok) {
      const data = await resp.json()
      if (Array.isArray(data?.subagents)) return data.subagents
    }
  } catch {
    // Ignore transient sidecar errors while typing
  }
  return []
}

/** Normalize a group name into an `@mention`-safe slug (e.g. "Browser Macros" -> "Browser_Macros"). */
export function normalizeGroupMentionToken(name: string): string {
  return String(name || '')
    .trim()
    .replace(/\s+/g, '_')
    .replace(/[^a-zA-Z0-9_-]/g, '')
}

/** Filter tool/node groups matching a partial `@query`. */
export function filterToolGroupsForMention(
  groups: MentionToolGroup[],
  query: string,
  limit: number = 8
): MentionToolGroup[] {
  const q = query.trim().toLowerCase()
  const ranked = groups
    .filter((g) => Boolean(g?.name))
    .map((g) => {
      const nm = g.name.toLowerCase()
      const slug = normalizeGroupMentionToken(g.name).toLowerCase()
      const preview = (g.items_preview || []).join(' ').toLowerCase()
      if (!q) return { g, score: 1 }
      if (nm.startsWith(q) || slug.startsWith(q)) return { g, score: 4 }
      if (nm.includes(q) || slug.includes(q)) return { g, score: 3 }
      if (preview.includes(q)) return { g, score: 2 }
      return { g, score: 0 }
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score || a.g.name.localeCompare(b.g.name))
  return ranked.slice(0, limit).map((x) => x.g)
}

/** Fetch available built-in tool groups and custom node groups for `@group` mentions. */
export async function fetchMentionToolGroups(): Promise<MentionToolGroup[]> {
  try {
    if (window.samAPI?.callLabApi) {
      const res = await window.samAPI.callLabApi('/lab/favorites/catalog', 'GET')
      const list = res?.data?.groups
      if (Array.isArray(list)) return list
    }
    const resp = await fetch(`${API_BASE}/lab/favorites/catalog`)
    if (resp.ok) {
      const data = await resp.json()
      if (Array.isArray(data?.groups)) return data.groups
    }
  } catch {
    // Ignore transient sidecar errors while typing
  }
  return []
}

/** Filter cached slash automation items while live backend search refreshes. */
export function filterSlashAutomationsForQuery(
  items: SlashAutomationItem[],
  query: string,
  limit: number = 25
): SlashAutomationItem[] {
  const q = query.trim().toLowerCase()
  const qSpace = q.replace(/_/g, ' ')
  const isSamscript = (it: SlashAutomationItem) =>
    it.item_type === 'm_samscript' || it.item_type === 'auto_samscript'

  if (!q) {
    const ordered = [...items].sort((a, b) => Number(isSamscript(b)) - Number(isSamscript(a)))
    return ordered.slice(0, limit)
  }

  const scored = items
    .map((it) => {
      const title = (it.title || '').toLowerCase()
      const slug = title.replace(/\s+/g, '_')
      const id = (it.id || '').toLowerCase()
      const blob = `${title} ${slug} ${id} ${it.group || ''} ${it.description || ''} ${it.inputs || ''}`.toLowerCase()
      let score = 0
      if (title === q || slug === q || id === q) score += 10
      else if (title.startsWith(q) || slug.startsWith(q) || id.startsWith(q)) score += 6
      else if (title.includes(q) || title.includes(qSpace) || slug.includes(q) || id.includes(q)) score += 4
      else if (blob.includes(q) || (qSpace && blob.includes(qSpace))) score += 1.5
      if (score > 0 && isSamscript(it)) score += 0.25
      return { it, score }
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)

  return scored.slice(0, limit).map((x) => x.it)
}

/** Fetch matching Samscripts & automation nodes via IPC bridge or HTTP sidecar. */
export async function fetchSlashAutomations(
  query: string = '',
  topK: number = 25
): Promise<SlashAutomationItem[]> {
  const path = `/lab/automations/search?query=${encodeURIComponent(query)}&top_k=${topK}`
  try {
    if (window.samAPI?.callLabApi) {
      const res = await window.samAPI.callLabApi(path, 'GET')
      const list = res?.data?.results
      if (Array.isArray(list)) return list
    }
    const resp = await fetch(`${API_BASE}${path}`)
    if (resp.ok) {
      const data = await resp.json()
      if (Array.isArray(data?.results)) return data.results
    }
  } catch {
    // Ignore transient sidecar errors while typing
  }
  return []
}
