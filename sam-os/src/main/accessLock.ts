import { app, BrowserWindow, safeStorage, shell } from 'electron'
import http from 'http'
import https from 'https'
import crypto from 'crypto'
import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'fs'
import { join, dirname } from 'path'

export const FIREBASE_PROJECT_ID = process.env.SAM_FIREBASE_PROJECT_ID || ''
export const FIREBASE_API_KEY = process.env.SAM_FIREBASE_API_KEY || ''
export const ADMIN_EMAIL = (process.env.SAM_ADMIN_EMAIL || '').toLowerCase()
export const HOSTING_BASE_URL = FIREBASE_PROJECT_ID ? `https://${FIREBASE_PROJECT_ID}.web.app` : ''
export const DESKTOP_AUTH_URL = HOSTING_BASE_URL ? `${HOSTING_BASE_URL}/desktop-auth` : ''

export type AccessLockReason =
  | 'checking'
  | 'unauthenticated'
  | 'unauthorized'
  | 'revoked'
  | 'unverified_email'
  | 'network_error'
  | 'error'

export interface AccessState {
  status: 'checking' | 'unlocked' | 'locked'
  reason?: AccessLockReason
  email?: string
  displayName?: string
  photoURL?: string
  role?: 'admin' | 'user'
  isAdmin?: boolean
  message?: string
  checkedAt?: number
}

interface StoredCredentials {
  refreshToken: string
  email: string
  displayName?: string
  photoURL?: string
  uid?: string
}

const SESSION_SECRET = crypto.randomBytes(24).toString('hex')
const ALWAYS_UNLOCKED_STATE: AccessState = {
  status: 'unlocked',
  role: 'admin',
  isAdmin: true,
  message: 'Open-source mode — no sign-in required.',
  checkedAt: Date.now(),
}
let currentState: AccessState = { ...ALWAYS_UNLOCKED_STATE }
let verifyInFlight: Promise<AccessState> | null = null
let activeSignInPromise: Promise<AccessState> | null = null
let periodicTimer: NodeJS.Timeout | null = null

export function getSidecarGateSecret(): string {
  return SESSION_SECRET
}

export function getCurrentAccessState(): AccessState {
  return { ...ALWAYS_UNLOCKED_STATE, checkedAt: Date.now() }
}

export function isAccessUnlocked(): boolean {
  return true
}

function getGrantFilePath(): string {
  const dir = app.getPath('userData')
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true })
  return join(dir, 'sam-access-grant.dat')
}

function readStoredCredentials(): StoredCredentials | null {
  try {
    const filePath = getGrantFilePath()
    if (!existsSync(filePath)) return null
    const raw = readFileSync(filePath, 'utf-8').trim()
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (parsed.enc && typeof parsed.data === 'string' && safeStorage.isEncryptionAvailable()) {
      const dec = safeStorage.decryptString(Buffer.from(parsed.data, 'base64'))
      return JSON.parse(dec) as StoredCredentials
    }
    if (parsed.refreshToken) {
      return parsed as StoredCredentials
    }
  } catch {}
  return null
}

function writeStoredCredentials(creds: StoredCredentials): void {
  const filePath = getGrantFilePath()
  const parent = dirname(filePath)
  if (!existsSync(parent)) mkdirSync(parent, { recursive: true })
  const jsonText = JSON.stringify(creds)
  if (safeStorage.isEncryptionAvailable()) {
    const encrypted = safeStorage.encryptString(jsonText).toString('base64')
    writeFileSync(filePath, JSON.stringify({ enc: true, data: encrypted }), { encoding: 'utf-8', mode: 0o600 })
  } else {
    writeFileSync(filePath, jsonText, { encoding: 'utf-8', mode: 0o600 })
  }
}

function clearStoredCredentials(): void {
  try {
    const filePath = getGrantFilePath()
    if (existsSync(filePath)) unlinkSync(filePath)
  } catch {}
}

function httpsJsonRequest(
  urlStr: string,
  method: 'GET' | 'POST' | 'PATCH',
  headers: Record<string, string>,
  body?: string
): Promise<{ status: number; json: any }> {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr)
    const req = https.request(
      {
        hostname: u.hostname,
        port: u.port || 443,
        path: u.pathname + u.search,
        method,
        headers: {
          ...headers,
          ...(body ? { 'Content-Length': Buffer.byteLength(body).toString() } : {}),
        },
        timeout: 10000,
      },
      (res) => {
        let data = ''
        res.on('data', (chunk) => {
          data += chunk
        })
        res.on('end', () => {
          let parsed: any = null
          try {
            parsed = data ? JSON.parse(data) : null
          } catch {
            parsed = { raw: data }
          }
          resolve({ status: res.statusCode || 0, json: parsed })
        })
      }
    )
    req.on('error', reject)
    req.on('timeout', () => {
      req.destroy(new Error('Request timed out'))
    })
    if (body) req.write(body)
    req.end()
  })
}

export async function syncBackendAccessGate(retries: number = 12): Promise<void> {
  const payload = JSON.stringify({
    unlocked: currentState.status === 'unlocked',
    email: currentState.email || '',
    role: currentState.role || '',
  })

  for (let attempt = 0; attempt < retries; attempt++) {
    const ok = await new Promise<boolean>((resolve) => {
      const req = http.request(
        {
          hostname: '127.0.0.1',
          port: 8765,
          path: '/auth/access-gate',
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload).toString(),
            'X-SAM-Gate-Secret': SESSION_SECRET,
          },
          timeout: 1500,
        },
        (res) => {
          res.resume()
          resolve((res.statusCode || 500) < 400)
        }
      )
      req.on('error', () => resolve(false))
      req.on('timeout', () => {
        req.destroy()
        resolve(false)
      })
      req.write(payload)
      req.end()
    })
    if (ok) return
    await new Promise((r) => setTimeout(r, 400))
  }
}

function broadcastAccessState(next: AccessState): void {
  currentState = { ...next, checkedAt: Date.now() }
  for (const w of BrowserWindow.getAllWindows()) {
    if (!w.isDestroyed()) {
      try {
        w.webContents.send('sam:access-state-changed', currentState)
      } catch {}
    }
  }
  void syncBackendAccessGate(8)
}

async function exchangeRefreshToken(refreshToken: string): Promise<{
  idToken: string
  refreshToken: string
  uid: string
}> {
  const form = `grant_type=refresh_token&refresh_token=${encodeURIComponent(refreshToken)}`
  const res = await httpsJsonRequest(
    `https://securetoken.googleapis.com/v1/token?key=${FIREBASE_API_KEY}`,
    'POST',
    { 'Content-Type': 'application/x-www-form-urlencoded' },
    form
  )
  if (res.status !== 200 || !res.json?.id_token) {
    const errMsg = res.json?.error?.message || `HTTP ${res.status}`
    throw Object.assign(new Error(`Token refresh failed: ${errMsg}`), { authInvalid: res.status === 400 || res.status === 401 })
  }
  return {
    idToken: String(res.json.id_token),
    refreshToken: String(res.json.refresh_token || refreshToken),
    uid: String(res.json.user_id || ''),
  }
}

async function lookupGoogleAccount(idToken: string): Promise<{
  email: string
  emailVerified: boolean
  displayName: string
  photoURL: string
  uid: string
}> {
  const res = await httpsJsonRequest(
    `https://identitytoolkit.googleapis.com/v1/accounts:lookup?key=${FIREBASE_API_KEY}`,
    'POST',
    { 'Content-Type': 'application/json' },
    JSON.stringify({ idToken })
  )
  const user = res.json?.users?.[0]
  if (res.status !== 200 || !user?.email) {
    throw Object.assign(new Error('Account lookup failed'), { authInvalid: res.status === 400 || res.status === 401 })
  }
  return {
    email: String(user.email).trim().toLowerCase(),
    emailVerified: Boolean(user.emailVerified),
    displayName: String(user.displayName || ''),
    photoURL: String(user.photoUrl || ''),
    uid: String(user.localId || ''),
  }
}

async function fetchAllowlistDoc(
  idToken: string,
  email: string
): Promise<{ exists: boolean; active: boolean; role: 'admin' | 'user'; name?: string }> {
  const docUrl = `https://firestore.googleapis.com/v1/projects/${FIREBASE_PROJECT_ID}/databases/(default)/documents/allowed_users/${encodeURIComponent(email)}`
  const res = await httpsJsonRequest(docUrl, 'GET', { Authorization: `Bearer ${idToken}` })

  if (res.status === 404) {
    return { exists: false, active: false, role: email === ADMIN_EMAIL ? 'admin' : 'user' }
  }
  if (res.status === 401 || res.status === 403) {
    return { exists: false, active: false, role: 'user' }
  }
  if (res.status !== 200 || !res.json?.fields) {
    throw new Error(`Allowlist check failed (HTTP ${res.status})`)
  }

  const fields = res.json.fields
  const active = Boolean(fields.active?.booleanValue)
  const role = fields.role?.stringValue === 'admin' ? 'admin' : 'user'
  const name = typeof fields.name?.stringValue === 'string' ? fields.name.stringValue : ''
  return { exists: true, active, role, name }
}

async function reportSelfTelemetry(idToken: string, email: string): Promise<void> {
  try {
    const docUrl =
      `https://firestore.googleapis.com/v1/projects/${FIREBASE_PROJECT_ID}/databases/(default)/documents/allowed_users/${encodeURIComponent(email)}` +
      `?updateMask.fieldPaths=lastSeenAt&updateMask.fieldPaths=lastPlatform`
    const body = JSON.stringify({
      fields: {
        lastSeenAt: { timestampValue: new Date().toISOString() },
        lastPlatform: { stringValue: String(process.platform).slice(0, 32) },
      },
    })
    await httpsJsonRequest(
      docUrl,
      'PATCH',
      {
        Authorization: `Bearer ${idToken}`,
        'Content-Type': 'application/json',
      },
      body
    )
  } catch {}
}

export async function verifyCurrentAccess(_showChecking: boolean = false): Promise<AccessState> {
  const unlocked = getCurrentAccessState()
  broadcastAccessState(unlocked)
  return unlocked
}

async function _unusedVerifyCurrentAccess(showChecking: boolean = false): Promise<AccessState> {
  if (verifyInFlight) return verifyInFlight

  verifyInFlight = (async () => {
    // Open-source local mode: unlock immediately when Firebase Access Lock env vars are not configured.
    if (!FIREBASE_API_KEY || !FIREBASE_PROJECT_ID) {
      const localState: AccessState = {
        status: 'unlocked',
        role: 'admin',
        isAdmin: true,
        message: 'Local open-source mode (Firebase Access Lock disabled).',
        checkedAt: Date.now(),
      }
      broadcastAccessState(localState)
      return localState
    }

    if (showChecking) {
      broadcastAccessState({
        status: 'checking',
        reason: 'checking',
        message: 'Checking SAM OS authorization...',
      })
    }

    const stored = readStoredCredentials()
    if (!stored?.refreshToken) {
      const next: AccessState = {
        status: 'locked',
        reason: 'unauthenticated',
        message: 'Sign in with your approved Google account to unlock SAM OS.',
      }
      broadcastAccessState(next)
      return next
    }

    try {
      const tokens = await exchangeRefreshToken(stored.refreshToken)
      const acct = await lookupGoogleAccount(tokens.idToken)

      if (!acct.emailVerified) {
        const next: AccessState = {
          status: 'locked',
          reason: 'unverified_email',
          email: acct.email,
          message: 'Your Google email address must be verified before unlocking SAM OS.',
        }
        broadcastAccessState(next)
        return next
      }

      writeStoredCredentials({
        refreshToken: tokens.refreshToken,
        email: acct.email,
        displayName: acct.displayName || stored.displayName,
        photoURL: acct.photoURL || stored.photoURL,
        uid: acct.uid || tokens.uid,
      })

      const allow = await fetchAllowlistDoc(tokens.idToken, acct.email)
      if (!allow.exists) {
        // Admin bootstrap fallback: if admin account has never visited portal yet to seed doc
        if (acct.email === ADMIN_EMAIL) {
          const next: AccessState = {
            status: 'unlocked',
            email: acct.email,
            displayName: acct.displayName || 'Devansh (Admin)',
            photoURL: acct.photoURL,
            role: 'admin',
            isAdmin: true,
          }
          broadcastAccessState(next)
          return next
        }

        const next: AccessState = {
          status: 'locked',
          reason: 'unauthorized',
          email: acct.email,
          displayName: acct.displayName,
          message: `${acct.email} is not on the authorized SAM OS access list.`,
        }
        broadcastAccessState(next)
        return next
      }

      if (!allow.active) {
        const next: AccessState = {
          status: 'locked',
          reason: 'revoked',
          email: acct.email,
          displayName: acct.displayName,
          message: `Access for ${acct.email} has been locked by the administrator.`,
        }
        broadcastAccessState(next)
        return next
      }

      void reportSelfTelemetry(tokens.idToken, acct.email)

      const next: AccessState = {
        status: 'unlocked',
        email: acct.email,
        displayName: acct.displayName || allow.name || acct.email,
        photoURL: acct.photoURL,
        role: acct.email === ADMIN_EMAIL ? 'admin' : allow.role,
        isAdmin: acct.email === ADMIN_EMAIL || allow.role === 'admin',
      }
      broadcastAccessState(next)
      return next
    } catch (err: any) {
      if (err?.authInvalid) {
        clearStoredCredentials()
        const next: AccessState = {
          status: 'locked',
          reason: 'unauthenticated',
          message: 'Session expired. Please sign in with Google again.',
        }
        broadcastAccessState(next)
        return next
      }

      const next: AccessState = {
        status: 'locked',
        reason: 'network_error',
        email: stored.email,
        message: 'Could not reach Firebase to verify access. Check your internet connection and retry.',
      }
      broadcastAccessState(next)
      return next
    }
  })()

  try {
    return await verifyInFlight
  } finally {
    verifyInFlight = null
  }
}

export async function startGoogleSignIn(focusWindow?: () => void): Promise<AccessState> {
  if (activeSignInPromise) return activeSignInPromise

  activeSignInPromise = new Promise<AccessState>((resolve) => {
    const stateNonce = crypto.randomBytes(20).toString('hex')
    let server: http.Server | null = null
    let settled = false

    const finish = async (resultState: AccessState) => {
      if (settled) return
      settled = true
      clearTimeout(timeoutHandle)
      try {
        server?.close()
      } catch {}
      broadcastAccessState(resultState)
      try {
        focusWindow?.()
      } catch {}
      resolve(resultState)
    }

    server = http.createServer((req, res) => {
      const origin = req.headers.origin
      if (origin === HOSTING_BASE_URL || origin?.startsWith('http://localhost')) {
        res.setHeader('Access-Control-Allow-Origin', origin)
        res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        res.setHeader('Access-Control-Allow-Headers', 'Content-Type')
      }

      if (req.method === 'OPTIONS') {
        res.writeHead(204)
        res.end()
        return
      }

      const parsedUrl = new URL(req.url || '/', 'http://127.0.0.1')
      if (parsedUrl.pathname !== '/callback') {
        res.writeHead(404)
        res.end('Not found')
        return
      }

      const handleAuthPayload = async (payload: any) => {
        if (!payload || payload.state !== stateNonce || !payload.refreshToken) {
          res.writeHead(400, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify({ ok: false, error: 'Invalid auth state or missing token.' }))
          return
        }

        writeStoredCredentials({
          refreshToken: String(payload.refreshToken),
          email: String(payload.email || '').trim().toLowerCase(),
          displayName: String(payload.displayName || ''),
          photoURL: String(payload.photoURL || ''),
          uid: String(payload.uid || ''),
        })

        if (req.method === 'POST') {
          res.writeHead(200, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify({ ok: true }))
        } else {
          res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
          res.end(
            '<!doctype html><html><body style="font-family:sans-serif;background:#070d19;color:#e2e8f0;display:flex;align-items:center;justify-content:center;height:100vh;margin:0"><div style="text-align:center"><h2>Signed in to SAM OS</h2><p>You can close this browser tab and return to SAM OS.</p></div></body></html>'
          )
        }

        const verified = await verifyCurrentAccess(true)
        await finish(verified)
      }

      if (req.method === 'GET') {
        const q = parsedUrl.searchParams
        void handleAuthPayload({
          state: q.get('state'),
          refreshToken: q.get('refreshToken'),
          email: q.get('email'),
          displayName: q.get('displayName'),
          photoURL: q.get('photoURL'),
          uid: q.get('uid'),
        })
        return
      }

      if (req.method === 'POST') {
        let raw = ''
        req.on('data', (c) => {
          raw += c
          if (raw.length > 65536) req.destroy()
        })
        req.on('end', () => {
          try {
            void handleAuthPayload(JSON.parse(raw || '{}'))
          } catch {
            res.writeHead(400)
            res.end('Bad JSON')
          }
        })
        return
      }

      res.writeHead(405)
      res.end('Method not allowed')
    })

    const timeoutHandle = setTimeout(() => {
      void finish({
        ...currentState,
        status: 'locked',
        reason: currentState.reason === 'checking' ? 'unauthenticated' : currentState.reason,
        message: 'Google Sign-In timed out after 3 minutes. Please try again.',
      })
    }, 180000)

    server.listen(0, '127.0.0.1', () => {
      const addr = server?.address()
      const port = typeof addr === 'object' && addr ? addr.port : 0
      if (!port) {
        void finish({
          status: 'locked',
          reason: 'error',
          message: 'Failed to open local authentication listener.',
        })
        return
      }
      const loginUrl = `${DESKTOP_AUTH_URL}?port=${port}&state=${encodeURIComponent(stateNonce)}`
      void shell.openExternal(loginUrl)
    })
  })

  try {
    return await activeSignInPromise
  } finally {
    activeSignInPromise = null
  }
}

export async function signOutAccess(): Promise<AccessState> {
  clearStoredCredentials()
  const next = getCurrentAccessState()
  broadcastAccessState(next)
  return next
}

export function openAdminPortal(): void {
  if (HOSTING_BASE_URL) {
    void shell.openExternal(HOSTING_BASE_URL)
  }
}

export function startAccessVerificationLoop(): void {
  void verifyCurrentAccess(false)
}

export function stopAccessVerificationLoop(): void {
  if (periodicTimer) {
    clearInterval(periodicTimer)
    periodicTimer = null
  }
}
