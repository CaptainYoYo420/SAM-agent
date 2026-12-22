import React, { useEffect, useMemo, useState } from 'react'
import {
  User,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
} from 'firebase/auth'
import {
  collection,
  deleteDoc,
  doc,
  getDoc,
  onSnapshot,
  orderBy,
  query,
  serverTimestamp,
  setDoc,
  updateDoc,
} from 'firebase/firestore'
import {
  CheckCircle2,
  Lock,
  LogOut,
  MailPlus,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  Trash2,
  Unlock,
  Users,
} from 'lucide-react'
import { ADMIN_EMAIL, auth, db, googleProvider } from './firebase'

interface AllowedUserRecord {
  id: string
  email: string
  active: boolean
  role: 'admin' | 'user'
  name?: string
  notes?: string
  createdAt?: any
  updatedAt?: any
  lastSeenAt?: any
  lastPlatform?: string
}

function formatTimestamp(val: any): string {
  if (!val) return 'Never'
  try {
    if (typeof val?.toDate === 'function') {
      return val.toDate().toLocaleString()
    }
    if (typeof val === 'number') {
      return new Date(val).toLocaleString()
    }
    if (typeof val === 'string') {
      return new Date(val).toLocaleString()
    }
  } catch {}
  return String(val)
}

const DesktopAuthBridge: React.FC = () => {
  const params = useMemo(() => new URLSearchParams(window.location.search), [])
  const callbackPort = Number(params.get('port') || '0')
  const stateToken = (params.get('state') || '').trim()

  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<'idle' | 'sent' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const [signedEmail, setSignedEmail] = useState('')

  const validRequest =
    Number.isInteger(callbackPort) && callbackPort >= 1024 && callbackPort <= 65535 && stateToken.length >= 8

  const deliverToElectron = async (user: User) => {
    const idToken = await user.getIdToken(true)
    const refreshToken = user.refreshToken
    const payload = {
      state: stateToken,
      idToken,
      refreshToken,
      uid: user.uid,
      email: (user.email || '').toLowerCase(),
      displayName: user.displayName || '',
      photoURL: user.photoURL || '',
    }

    const callbackUrl = `http://127.0.0.1:${callbackPort}/callback`
    try {
      const res = await fetch(callbackUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      if (!res.ok) {
        throw new Error(`SAM OS local callback returned HTTP ${res.status}`)
      }
      setSignedEmail(payload.email)
      setStatus('sent')
    } catch {
      const q = new URLSearchParams({
        state: payload.state,
        idToken: payload.idToken,
        refreshToken: payload.refreshToken,
        uid: payload.uid,
        email: payload.email,
        displayName: payload.displayName,
      })
      window.location.assign(`${callbackUrl}?${q.toString()}`)
    }
  }

  const handleGoogleSignIn = async () => {
    if (!validRequest) {
      setErrorMsg('Invalid desktop authentication request. Please click Sign In from SAM OS again.')
      setStatus('error')
      return
    }
    setBusy(true)
    setErrorMsg('')
    try {
      await signOut(auth).catch(() => {})
      const result = await signInWithPopup(auth, googleProvider)
      await deliverToElectron(result.user)
    } catch (err: any) {
      setErrorMsg(err?.message || 'Google Sign-In was cancelled or failed.')
      setStatus('error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
      <div className="card" style={{ width: '100%', maxWidth: 460, padding: 32, textAlign: 'center' }}>
        <div
          style={{
            width: 56,
            height: 56,
            borderRadius: 16,
            margin: '0 auto 18px',
            background: 'linear-gradient(135deg, rgba(6,182,212,0.22), rgba(14,116,144,0.35))',
            border: '1px solid rgba(34,211,238,0.4)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Shield size={26} color="#22d3ee" />
        </div>
        <h1 style={{ margin: '0 0 8px', fontSize: 22, fontWeight: 700, color: '#f8fafc' }}>
          Sign in to SAM OS Desktop
        </h1>
        <p style={{ margin: '0 0 24px', fontSize: 14, color: '#94a3b8', lineHeight: 1.5 }}>
          Authenticate with your approved Google account to unlock SAM OS on your computer.
        </p>

        {!validRequest ? (
          <div
            style={{
              padding: 14,
              borderRadius: 12,
              background: 'rgba(225,29,72,0.14)',
              border: '1px solid rgba(251,113,133,0.3)',
              color: '#fda4af',
              fontSize: 13,
            }}
          >
            Missing desktop callback session. Open SAM OS and click <strong>Sign in with Google</strong>.
          </div>
        ) : status === 'sent' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, alignItems: 'center' }}>
            <div
              style={{
                width: '100%',
                padding: 16,
                borderRadius: 12,
                background: 'rgba(16,185,129,0.14)',
                border: '1px solid rgba(52,211,153,0.35)',
                color: '#6ee7b7',
                fontSize: 14,
                lineHeight: 1.5,
              }}
            >
              <CheckCircle2 size={20} style={{ display: 'inline', verticalAlign: 'middle', marginRight: 6 }} />
              Signed in as <strong>{signedEmail}</strong>. You can close this browser tab and return to SAM OS.
            </div>
            <button type="button" className="btn-ghost" onClick={handleGoogleSignIn} disabled={busy}>
              Switch Google Account
            </button>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <button type="button" className="btn-primary" onClick={handleGoogleSignIn} disabled={busy} style={{ width: '100%', padding: '12px 20px' }}>
              {busy ? 'Opening Google Sign-In...' : 'Continue with Google'}
            </button>
            {status === 'error' && errorMsg && (
              <div
                style={{
                  padding: 12,
                  borderRadius: 10,
                  background: 'rgba(225,29,72,0.14)',
                  border: '1px solid rgba(251,113,133,0.3)',
                  color: '#fda4af',
                  fontSize: 13,
                }}
              >
                {errorMsg}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

const AdminPortal: React.FC = () => {
  const [authReady, setAuthReady] = useState(false)
  const [user, setUser] = useState<User | null>(null)
  const [users, setUsers] = useState<AllowedUserRecord[]>([])
  const [loadingList, setLoadingList] = useState(false)
  const [error, setError] = useState('')
  const [successMsg, setSuccessMsg] = useState('')
  const [search, setSearch] = useState('')

  // Add/update form
  const [newEmail, setNewEmail] = useState('')
  const [newName, setNewName] = useState('')
  const [newNotes, setNewNotes] = useState('')
  const [newRole, setNewRole] = useState<'user' | 'admin'>('user')
  const [saving, setSaving] = useState(false)

  const normalizedSignedEmail = (user?.email || '').trim().toLowerCase()
  const isAdmin = Boolean(user && user.emailVerified && normalizedSignedEmail === ADMIN_EMAIL)

  useEffect(() => {
    const unsub = onAuthStateChanged(auth, (u) => {
      setUser(u)
      setAuthReady(true)
    })
    return () => unsub()
  }, [])

  // Auto-seed admin allowlist record once signed in as admin, and stream all allowed_users live
  useEffect(() => {
    if (!isAdmin || !user) {
      setUsers([])
      return
    }
    setLoadingList(true)
    setError('')

    const adminRef = doc(db, 'allowed_users', ADMIN_EMAIL)
    getDoc(adminRef)
      .then((snap) => {
        if (!snap.exists()) {
          return setDoc(adminRef, {
            email: ADMIN_EMAIL,
            active: true,
            role: 'admin',
            name: (user.displayName || 'Devansh (Admin)').slice(0, 120),
            createdAt: serverTimestamp(),
            updatedAt: serverTimestamp(),
          })
        }
        return undefined
      })
      .catch(() => {})

    const q = query(collection(db, 'allowed_users'), orderBy('email'))
    const unsub = onSnapshot(
      q,
      (snap) => {
        const list: AllowedUserRecord[] = snap.docs.map((d) => {
          const data = d.data()
          return {
            id: d.id,
            email: String(data.email || d.id).toLowerCase(),
            active: Boolean(data.active),
            role: data.role === 'admin' ? 'admin' : 'user',
            name: typeof data.name === 'string' ? data.name : '',
            notes: typeof data.notes === 'string' ? data.notes : '',
            createdAt: data.createdAt,
            updatedAt: data.updatedAt,
            lastSeenAt: data.lastSeenAt,
            lastPlatform: typeof data.lastPlatform === 'string' ? data.lastPlatform : '',
          }
        })
        setUsers(list)
        setLoadingList(false)
      },
      (err) => {
        setError(err.message || 'Failed to subscribe to allowlist.')
        setLoadingList(false)
      }
    )

    return () => unsub()
  }, [isAdmin, user])

  const handleLogin = async () => {
    setError('')
    try {
      await signInWithPopup(auth, googleProvider)
    } catch (err: any) {
      setError(err?.message || 'Sign in failed.')
    }
  }

  const handleLogout = async () => {
    await signOut(auth)
  }

  const handleGrantAccess = async (e: React.FormEvent) => {
    e.preventDefault()
    const cleanEmail = newEmail.trim().toLowerCase()
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setError('Enter a valid Google email address.')
      return
    }
    setSaving(true)
    setError('')
    setSuccessMsg('')
    try {
      const targetRef = doc(db, 'allowed_users', cleanEmail)
      const existingSnap = await getDoc(targetRef)
      if (existingSnap.exists()) {
        await updateDoc(targetRef, {
          active: true,
          role: newRole,
          name: newName.trim().slice(0, 120),
          notes: newNotes.trim().slice(0, 500),
          updatedAt: serverTimestamp(),
        })
      } else {
        await setDoc(targetRef, {
          email: cleanEmail,
          active: true,
          role: newRole,
          name: newName.trim().slice(0, 120),
          notes: newNotes.trim().slice(0, 500),
          createdAt: serverTimestamp(),
          updatedAt: serverTimestamp(),
        })
      }
      setNewEmail('')
      setNewName('')
      setNewNotes('')
      setNewRole('user')
      setSuccessMsg(`Granted SAM OS access to ${cleanEmail}.`)
    } catch (err: any) {
      setError(err?.message || 'Failed to add user.')
    } finally {
      setSaving(false)
    }
  }

  const handleToggleActive = async (rec: AllowedUserRecord) => {
    if (rec.email === ADMIN_EMAIL && rec.active) {
      setError('Admin account cannot be locked out.')
      return
    }
    setError('')
    try {
      await updateDoc(doc(db, 'allowed_users', rec.id), {
        active: !rec.active,
        updatedAt: serverTimestamp(),
      })
    } catch (err: any) {
      setError(err?.message || 'Failed to update status.')
    }
  }

  const handleDeleteUser = async (rec: AllowedUserRecord) => {
    if (rec.email === ADMIN_EMAIL) {
      setError('Cannot delete primary admin record.')
      return
    }
    if (!window.confirm(`Remove ${rec.email} from SAM OS allowlist? They will be locked on next open.`)) {
      return
    }
    setError('')
    try {
      await deleteDoc(doc(db, 'allowed_users', rec.id))
    } catch (err: any) {
      setError(err?.message || 'Failed to remove user.')
    }
  }

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return users
    return users.filter(
      (u) =>
        u.email.includes(q) ||
        (u.name || '').toLowerCase().includes(q) ||
        (u.notes || '').toLowerCase().includes(q)
    )
  }, [search, users])

  const activeCount = users.filter((u) => u.active).length
  const lockedCount = users.length - activeCount

  if (!authReady) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <span style={{ color: '#94a3b8', fontSize: 14 }}>Loading Firebase Auth session...</span>
      </div>
    )
  }

  if (!user) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
        <div className="card" style={{ width: '100%', maxWidth: 440, padding: 34, textAlign: 'center' }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: 16,
              margin: '0 auto 18px',
              background: 'linear-gradient(135deg, rgba(6,182,212,0.22), rgba(14,116,144,0.35))',
              border: '1px solid rgba(34,211,238,0.4)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Shield size={26} color="#22d3ee" />
          </div>
          <h1 style={{ margin: '0 0 8px', fontSize: 22, fontWeight: 700, color: '#f8fafc' }}>
            SAM OS Access Admin
          </h1>
          <p style={{ margin: '0 0 24px', fontSize: 14, color: '#94a3b8', lineHeight: 1.5 }}>
            Sign in with your administrator Google account (<strong>{ADMIN_EMAIL}</strong>) to manage authorized desktop users.
          </p>
          <button type="button" className="btn-primary" style={{ width: '100%', padding: '12px 20px' }} onClick={handleLogin}>
            Sign in with Google
          </button>
          {error && (
            <div style={{ marginTop: 14, color: '#fda4af', fontSize: 13 }}>{error}</div>
          )}
        </div>
      </div>
    )
  }

  if (!isAdmin) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
        <div className="card" style={{ width: '100%', maxWidth: 460, padding: 34, textAlign: 'center' }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: 16,
              margin: '0 auto 18px',
              background: 'rgba(225,29,72,0.16)',
              border: '1px solid rgba(251,113,133,0.35)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <ShieldAlert size={26} color="#fb7185" />
          </div>
          <h1 style={{ margin: '0 0 8px', fontSize: 21, fontWeight: 700, color: '#f8fafc' }}>
            Admin Access Denied
          </h1>
          <p style={{ margin: '0 0 22px', fontSize: 14, color: '#94a3b8', lineHeight: 1.5 }}>
            Signed in as <strong>{user.email}</strong>, which is not authorized for the SAM OS Admin Console.
            Only <strong>{ADMIN_EMAIL}</strong> can manage allowlisted accounts.
          </p>
          <button type="button" className="btn-ghost" onClick={handleLogout}>
            <LogOut size={15} />
            Sign Out &amp; Switch Account
          </button>
        </div>
      </div>
    )
  }

  return (
    <div style={{ maxWidth: 1080, margin: '0 auto', padding: '28px 20px 60px' }}>
      {/* Header */}
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16, marginBottom: 24 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div
            style={{
              width: 44,
              height: 44,
              borderRadius: 12,
              background: 'linear-gradient(135deg, #06b6d4, #0e7490)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 6px 20px rgba(6,182,212,0.35)',
            }}
          >
            <Shield size={22} color="#fff" />
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, color: '#f8fafc' }}>
              SAM OS Access Control
            </h1>
            <div style={{ fontSize: 13, color: '#94a3b8', marginTop: 2 }}>
              Admin: <span style={{ color: '#22d3ee', fontWeight: 600 }}>{user.email}</span> · Project{' '}
              <code style={{ fontSize: 12, color: '#cbd5e1' }}>YOUR_FIREBASE_PROJECT_ID</code>
            </div>
          </div>
        </div>
        <button type="button" className="btn-ghost" onClick={handleLogout}>
          <LogOut size={15} />
          Sign Out
        </button>
      </div>

      {/* Stats */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 14, marginBottom: 22 }}>
        <div className="card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, color: '#94a3b8', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Users size={14} color="#38bdf8" /> Total Listed Emails
          </div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, color: '#f8fafc' }}>{users.length}</div>
        </div>
        <div className="card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, color: '#94a3b8', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Unlock size={14} color="#34d399" /> Active / Unlocked
          </div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, color: '#34d399' }}>{activeCount}</div>
        </div>
        <div className="card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, color: '#94a3b8', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Lock size={14} color="#fb7185" /> Paused / Locked
          </div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, color: '#fb7185' }}>{lockedCount}</div>
        </div>
      </div>

      {/* Add User Form */}
      <div className="card" style={{ padding: 22, marginBottom: 22 }}>
        <h2 style={{ margin: '0 0 14px', fontSize: 16, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
          <MailPlus size={18} color="#22d3ee" /> Authorize Google Email
        </h2>
        <form
          onSubmit={handleGrantAccess}
          style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 12, alignItems: 'end' }}
        >
          <div>
            <label style={{ display: 'block', fontSize: 12, color: '#94a3b8', marginBottom: 6 }}>Google Email *</label>
            <input
              type="email"
              required
              placeholder="user@gmail.com"
              value={newEmail}
              onChange={(e) => setNewEmail(e.target.value)}
              className="input-field"
            />
          </div>
          <div>
            <label style={{ display: 'block', fontSize: 12, color: '#94a3b8', marginBottom: 6 }}>Name (Optional)</label>
            <input
              type="text"
              placeholder="Team / Client name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              className="input-field"
            />
          </div>
          <div>
            <label style={{ display: 'block', fontSize: 12, color: '#94a3b8', marginBottom: 6 }}>Notes (Optional)</label>
            <input
              type="text"
              placeholder="Plan / device note"
              value={newNotes}
              onChange={(e) => setNewNotes(e.target.value)}
              className="input-field"
            />
          </div>
          <div>
            <label style={{ display: 'block', fontSize: 12, color: '#94a3b8', marginBottom: 6 }}>Role</label>
            <select value={newRole} onChange={(e) => setNewRole(e.target.value as 'user' | 'admin')} className="input-field">
              <option value="user">User</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <button type="submit" className="btn-primary" disabled={saving} style={{ height: 41 }}>
            <MailPlus size={16} />
            {saving ? 'Saving...' : 'Allow Email'}
          </button>
        </form>
        {error && (
          <div style={{ marginTop: 12, fontSize: 13, color: '#fda4af' }}>{error}</div>
        )}
        {successMsg && (
          <div style={{ marginTop: 12, fontSize: 13, color: '#6ee7b7' }}>{successMsg}</div>
        )}
      </div>

      {/* Users Table */}
      <div className="card" style={{ padding: 22 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 16 }}>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>Authorized Users</h2>
          <div style={{ position: 'relative', width: 280, maxWidth: '100%' }}>
            <Search size={14} style={{ position: 'absolute', left: 11, top: '50%', transform: 'translateY(-50%)', color: '#64748b' }} />
            <input
              type="text"
              placeholder="Search email, name, notes..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="input-field"
              style={{ paddingLeft: 32, paddingTop: 8, paddingBottom: 8 }}
            />
          </div>
        </div>

        {loadingList ? (
          <div style={{ padding: '24px 0', textAlign: 'center', color: '#94a3b8', fontSize: 14 }}>
            <RefreshCw size={16} style={{ verticalAlign: 'middle', marginRight: 6 }} />
            Loading authorized emails...
          </div>
        ) : filteredUsers.length === 0 ? (
          <div style={{ padding: '24px 0', textAlign: 'center', color: '#94a3b8', fontSize: 14 }}>
            No matching users found.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: 13 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid rgba(148,163,184,0.18)', color: '#94a3b8' }}>
                  <th style={{ padding: '10px 8px' }}>Email</th>
                  <th style={{ padding: '10px 8px' }}>Status</th>
                  <th style={{ padding: '10px 8px' }}>Name / Notes</th>
                  <th style={{ padding: '10px 8px' }}>Last Open / OS</th>
                  <th style={{ padding: '10px 8px', textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredUsers.map((rec) => (
                  <tr key={rec.id} style={{ borderBottom: '1px solid rgba(148,163,184,0.1)' }}>
                    <td style={{ padding: '12px 8px' }}>
                      <div style={{ fontWeight: 600, color: '#f8fafc' }}>{rec.email}</div>
                      <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>Role: {rec.role}</div>
                    </td>
                    <td style={{ padding: '12px 8px' }}>
                      {rec.active ? (
                        <span className="badge" style={{ background: 'rgba(16,185,129,0.16)', color: '#34d399', border: '1px solid rgba(52,211,153,0.3)' }}>
                          <Unlock size={12} /> Unlocked
                        </span>
                      ) : (
                        <span className="badge" style={{ background: 'rgba(244,63,94,0.16)', color: '#fb7185', border: '1px solid rgba(251,113,133,0.3)' }}>
                          <Lock size={12} /> Locked
                        </span>
                      )}
                    </td>
                    <td style={{ padding: '12px 8px', color: '#cbd5e1' }}>
                      <div>{rec.name || '—'}</div>
                      {rec.notes && <div style={{ fontSize: 11, color: '#94a3b8' }}>{rec.notes}</div>}
                    </td>
                    <td style={{ padding: '12px 8px', color: '#94a3b8', fontSize: 12 }}>
                      <div>{formatTimestamp(rec.lastSeenAt)}</div>
                      {rec.lastPlatform && <div style={{ fontSize: 11, color: '#64748b' }}>OS: {rec.lastPlatform}</div>}
                    </td>
                    <td style={{ padding: '12px 8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'inline-flex', gap: 8 }}>
                        <button
                          type="button"
                          className="btn-ghost"
                          onClick={() => handleToggleActive(rec)}
                          disabled={rec.email === ADMIN_EMAIL}
                          style={{ padding: '6px 10px', fontSize: 12 }}
                        >
                          {rec.active ? (
                            <>
                              <Lock size={13} color="#fb7185" /> Lock
                            </>
                          ) : (
                            <>
                              <Unlock size={13} color="#34d399" /> Unlock
                            </>
                          )}
                        </button>
                        <button
                          type="button"
                          className="btn-ghost"
                          onClick={() => handleDeleteUser(rec)}
                          disabled={rec.email === ADMIN_EMAIL}
                          style={{ padding: '6px 10px', fontSize: 12, color: '#fda4af' }}
                          title="Remove from allowlist"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

export default function App() {
  const isDesktopAuthRoute = window.location.pathname.startsWith('/desktop-auth')
  return isDesktopAuthRoute ? <DesktopAuthBridge /> : <AdminPortal />
}
