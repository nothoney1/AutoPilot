import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../services/api'
import { useAuthStore } from '../store/useAuthStore'
import { GlassButton, GlassCard } from '../components/glass/GlassControls'
import { PageTransition } from '../components/glass/motion'

export default function Login() {
  const navigate = useNavigate()
  const { user, loginRequired, refresh } = useAuthStore()
  const [mode, setMode] = useState('login') // 'login' | 'bootstrap'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const { data: status } = useQuery({
    queryKey: ['auth-status'],
    queryFn: () => api.authStatus(),
  })

  useEffect(() => {
    if (status && !status.login_enabled) setMode('bootstrap')
    else setMode('login')
  }, [status])

  useEffect(() => {
    if (user) navigate('/', { replace: true })
  }, [user, navigate])

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      const store = useAuthStore.getState()
      if (mode === 'bootstrap') {
        await store.bootstrap(username.trim(), password, displayName.trim())
      } else {
        await store.login(username.trim(), password)
      }
      await refresh()
      navigate('/', { replace: true })
    } catch (err) {
      setError(err?.message || 'Authentication failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <PageTransition className="flex items-center justify-center min-h-[60vh]">
      <GlassCard className="w-full max-w-md space-y-4">
        <div>
          <h1 className="text-xl font-semibold text-white">
            {mode === 'bootstrap' ? 'Create owner account' : 'Sign in'}
          </h1>
          <p className="text-xs text-white/60 mt-0.5">
            {mode === 'bootstrap'
              ? 'First run: create the owner account for this AutoPilot instance.'
              : 'Enter your AutoPilot account credentials.'}
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="block text-[11px] text-white/60 mb-1" htmlFor="login-username">Username</label>
            <input
              id="login-username"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
              autoComplete="username"
            />
          </div>
          {mode === 'bootstrap' && (
            <div>
              <label className="block text-[11px] text-white/60 mb-1" htmlFor="login-display">Display name</label>
              <input
                id="login-display"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
              />
            </div>
          )}
          <div>
            <label className="block text-[11px] text-white/60 mb-1" htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
              autoComplete={mode === 'bootstrap' ? 'new-password' : 'current-password'}
            />
          </div>

          {error && <div className="text-xs text-rose-300">{error}</div>}

          <div className="flex justify-end">
            <GlassButton type="submit" size="sm" variant="primary" loading={submitting}>
              {mode === 'bootstrap' ? 'Create owner' : 'Sign in'}
            </GlassButton>
          </div>
        </form>

        {mode === 'login' && (
          <div className="text-[11px] text-white/45">
            No account yet? Log in as the owner from localhost to bootstrap, or ask your administrator.
          </div>
        )}
      </GlassCard>
    </PageTransition>
  )
}