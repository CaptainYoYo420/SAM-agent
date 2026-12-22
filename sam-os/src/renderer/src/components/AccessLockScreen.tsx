import React from 'react'
import { Lock, LogOut, RefreshCw, ShieldAlert, ShieldCheck, ExternalLink, WifiOff } from 'lucide-react'
import ThinkingLogo from './ThinkingLogo'

export interface AccessStateView {
  status: 'checking' | 'unlocked' | 'locked'
  reason?: string
  email?: string
  displayName?: string
  photoURL?: string
  role?: 'admin' | 'user'
  isAdmin?: boolean
  message?: string
}

interface AccessLockScreenProps {
  accessState: AccessStateView
  busy: boolean
  onSignInGoogle: () => void
  onRetryCheck: () => void
  onSignOut: () => void
  onOpenAdminPortal?: () => void
}

const AccessLockScreen: React.FC<AccessLockScreenProps> = ({
  accessState,
  busy,
  onSignInGoogle,
  onRetryCheck,
  onSignOut,
  onOpenAdminPortal,
}) => {
  const isChecking = accessState.status === 'checking'
  const reason = accessState.reason || 'unauthenticated'
  const isUnauthorized = reason === 'unauthorized' || reason === 'revoked' || reason === 'unverified_email'
  const isNetworkError = reason === 'network_error'

  return (
    <div className="h-full w-full flex flex-col items-center justify-center px-6 py-10 bg-slate-50 relative overflow-hidden select-none">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(ellipse 68% 54% at 50% 44%, rgba(56, 189, 248, 0.14), rgba(14, 116, 144, 0.06) 44%, transparent 74%)',
        }}
      />

      <div className="relative z-10 w-full max-w-md bg-white/95 backdrop-blur-md border border-slate-200/90 rounded-3xl shadow-[0_18px_50px_rgba(15,23,42,0.10)] p-8 text-center">
        <div className="w-14 h-14 mx-auto mb-5 rounded-2xl bg-gradient-to-br from-cyan-50 to-slate-100 border border-cyan-200/80 flex items-center justify-center shadow-2xs">
          {isChecking ? (
            <ThinkingLogo isThinking={true} size={30} />
          ) : isNetworkError ? (
            <WifiOff size={24} className="text-amber-600" />
          ) : isUnauthorized ? (
            <ShieldAlert size={24} className="text-rose-600" />
          ) : (
            <Lock size={24} className="text-[#0e7490]" />
          )}
        </div>

        <h1 className="text-xl font-bold text-slate-900 tracking-tight mb-2">
          {isChecking
            ? 'Verifying SAM OS Access'
            : isUnauthorized
            ? 'Access Not Authorized'
            : isNetworkError
            ? 'Connection Required'
            : 'Unlock SAM OS'}
        </h1>

        <p className="text-sm text-slate-600 leading-relaxed mb-6">
          {accessState.message ||
            'Sign in with an approved Google account to unlock and use SAM OS.'}
        </p>

        {accessState.email && !isChecking && (
          <div className="mb-5 px-3.5 py-2.5 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700 flex items-center justify-between gap-2">
            <span className="truncate font-mono">{accessState.email}</span>
            <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-rose-50 text-rose-700 border border-rose-200 flex-shrink-0">
              {reason === 'revoked' ? 'Locked' : reason === 'network_error' ? 'Unverified' : 'Not Listed'}
            </span>
          </div>
        )}

        {!isChecking && (
          <div className="flex flex-col gap-2.5">
            {isNetworkError || isUnauthorized ? (
              <button
                type="button"
                disabled={busy}
                onClick={onRetryCheck}
                className="w-full h-11 rounded-xl bg-[#0e7490] hover:bg-[#155e75] text-white font-semibold text-sm flex items-center justify-center gap-2 transition cursor-pointer disabled:opacity-55 shadow-xs sam-keep-white"
              >
                <RefreshCw size={15} className={busy ? 'animate-spin' : ''} />
                <span>{busy ? 'Checking Access...' : 'Re-check Access'}</span>
              </button>
            ) : null}

            <button
              type="button"
              disabled={busy}
              onClick={onSignInGoogle}
              className={`w-full h-11 rounded-xl font-semibold text-sm flex items-center justify-center gap-2 transition cursor-pointer disabled:opacity-55 ${
                isNetworkError || isUnauthorized
                  ? 'bg-white border border-slate-300 text-slate-700 hover:bg-slate-50'
                  : 'bg-[#0e7490] hover:bg-[#155e75] text-white shadow-xs sam-keep-white'
              }`}
            >
              <ShieldCheck size={16} />
              <span>
                {busy
                  ? 'Waiting for Google Sign-In...'
                  : accessState.email
                  ? 'Switch Google Account'
                  : 'Sign in with Google'}
              </span>
            </button>

            {accessState.email && (
              <button
                type="button"
                disabled={busy}
                onClick={onSignOut}
                className="w-full h-9 rounded-xl text-xs font-medium text-slate-500 hover:text-slate-800 hover:bg-slate-100 flex items-center justify-center gap-1.5 transition cursor-pointer"
              >
                <LogOut size={13} />
                <span>Sign Out</span>
              </button>
            )}

            {accessState.isAdmin && onOpenAdminPortal && (
              <button
                type="button"
                onClick={onOpenAdminPortal}
                className="w-full h-9 rounded-xl text-xs font-medium text-[#0e7490] hover:bg-cyan-50 flex items-center justify-center gap-1.5 transition cursor-pointer"
              >
                <ExternalLink size={13} />
                <span>Open Firebase Admin Portal</span>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default AccessLockScreen
