import React, { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../services/api'
import { useAuthStore } from '../store/useAuthStore'
import { GlassCard } from '../components/glass/GlassControls'
import { PageTransition } from '../components/glass/motion'

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47a5.54 5.54 0 0 1-2.4 3.63v3h3.86c2.26-2.09 3.56-5.17 3.56-8.87Z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09A12 12 0 0 0 12 24Z"
      />
      <path
        fill="#FBBC05"
        d="M5.27 14.29a7.2 7.2 0 0 1 0-4.58V6.62H1.29a12 12 0 0 0 0 10.76l3.98-3.09Z"
      />
      <path
        fill="#EA4335"
        d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.62l3.98 3.09C6.22 6.86 8.87 4.75 12 4.75Z"
      />
    </svg>
  )
}

export default function Login() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const { user, refresh, completeLogin } = useAuthStore()
  const [error, setError] = useState('')
  const [working, setWorking] = useState(false)
  const handled = useRef(false)

  const { data: config, isLoading } = useQuery({
    queryKey: ['auth-config'],
    queryFn: () => api.auth.config(),
  })

  useEffect(() => {
    if (handled.current) return
    const token = params.get('token')
    const err = params.get('error')
    const next = params.get('next') || '/'
    if (err) {
      handled.current = true
      setError(err)
      return
    }
    if (token) {
      handled.current = true
      setWorking(true)
      completeLogin(token)
        .then(async () => {
          await refresh()
          navigate(next.startsWith('/') ? next : '/', { replace: true })
        })
        .catch(() => setError('Sign-in succeeded but the session could not be loaded. Please try again.'))
        .finally(() => setWorking(false))
    }
  }, [params, completeLogin, refresh, navigate])

  useEffect(() => {
    if (user) navigate('/', { replace: true })
  }, [user, navigate])

  const startGoogle = () => {
    setError('')
    window.location.href = '/api/auth/google/start?next=/'
  }

  const googleEnabled = config?.google_enabled

  return (
    <PageTransition className="flex items-center justify-center min-h-[60vh]">
      <GlassCard className="w-full max-w-md space-y-4">
        <div>
          <h1 className="text-xl font-semibold text-white">Sign in</h1>
          <p className="text-xs text-white/60 mt-0.5">
            Use your Google account to access AutoPilot.
          </p>
        </div>

        {error && (
          <div className="rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        {isLoading ? (
          <div className="text-xs text-white/50">Checking sign-in configuration…</div>
        ) : googleEnabled ? (
          <button
            type="button"
            onClick={startGoogle}
            disabled={working}
            className="w-full flex items-center justify-center gap-2.5 rounded-xl bg-white px-4 py-2.5 text-sm font-medium text-[#1f1f1f] hover:bg-white/90 disabled:opacity-60 transition"
          >
            <GoogleMark />
            {working ? 'Signing you in…' : 'Continue with Google'}
          </button>
        ) : (
          <div className="space-y-2 rounded-xl border border-amber-300/25 bg-amber-400/10 px-3 py-3">
            <div className="text-xs font-semibold text-amber-100">Google sign-in is not configured</div>
            <p className="text-[11px] leading-relaxed text-amber-100/80">
              Add a Google OAuth client to <span className="font-mono">backend/.env</span>:
            </p>
            <pre className="overflow-x-auto rounded-lg bg-black/30 px-2.5 py-2 text-[10px] leading-relaxed text-amber-50/90">
{`GOOGLE_CLIENT_ID=...apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=...
OWNER_EMAIL=you@gmail.com`}
            </pre>
            <p className="text-[11px] leading-relaxed text-amber-100/80">
              Authorized redirect URI:{' '}
              <span className="font-mono">{config?.redirect_uri || 'http://127.0.0.1:8000/api/auth/google/callback'}</span>
              . Restart the backend afterwards.
            </p>
          </div>
        )}

        <div className="text-[11px] leading-relaxed text-white/45">
          The first account to sign in becomes the owner; the email in{' '}
          <span className="font-mono">OWNER_EMAIL</span> always signs in as owner.
        </div>
      </GlassCard>
    </PageTransition>
  )
}