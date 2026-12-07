import React, { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Save,
  Upload,
  Plus,
  Trash2,
  ArrowUp,
  ArrowDown,
  Zap,
  AlertTriangle,
  CheckCircle2,
  Image as ImageIcon,
  RefreshCw,
  Shield,
} from 'lucide-react'
import { api } from '../services/api'
import { useAuthStore } from '../store/useAuthStore'
import { ACCENTS, WALLPAPER_PRESETS, useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import {
  Badge,
  GlassButton,
  GlassCard,
  Segmented,
  Toggle,
} from '../components/glass/GlassControls'
import { MemoryPanel } from '../components/settings/MemoryPanel'

const SETTINGS_TABS = [
  { value: 'models', label: 'Models' },
  { value: 'accounts', label: 'Accounts' },
  { value: 'memory', label: 'Memory' },
  { value: 'preferences', label: 'Preferences' },
]

export default function Settings() {
  const [searchParams, setSearchParams] = useSearchParams()
  const rawTab = searchParams.get('tab') || 'models'
  const tab = SETTINGS_TABS.some((t) => t.value === rawTab) ? rawTab : 'models'

  const queryClient = useQueryClient()
  const currentUser = useAuthStore((s) => s.user)
  const isOwner = currentUser?.role === 'owner'
  const accent = useUIStore((s) => s.accent)
  const setAccent = useUIStore((s) => s.setAccent)
  const density = useUIStore((s) => s.density)
  const setDensity = useUIStore((s) => s.setDensity)
  const wallpaper = useUIStore((s) => s.wallpaper)
  const setWallpaper = useUIStore((s) => s.setWallpaper)
  const notificationPrefs = useUIStore((s) => s.notificationPrefs)
  const setNotificationPref = useUIStore((s) => s.setNotificationPref)
  const pushToast = useUIStore((s) => s.pushToast)
  const resetLocalPrefs = useUIStore((s) => s.resetLocalPrefs)

  const [profileForm, setProfileForm] = useState({ name: '', role: '', workspace: '', avatar_initial: 'O' })
  const [savingProfile, setSavingProfile] = useState(false)

  const [n8nUrl, setN8nUrl] = useState('')
  const [n8nKey, setN8nKey] = useState('')
  const [savingInt, setSavingInt] = useState(false)
  const [apiTokenInput, setApiTokenInput] = useState(() => {
    try {
      return localStorage.getItem('autopilot_api_token') || ''
    } catch {
      return ''
    }
  })

  const [providerEdits, setProviderEdits] = useState({})
  const [testingProv, setTestingProv] = useState(null)
  const [testingAll, setTestingAll] = useState(false)
  const [testResults, setTestResults] = useState({})
  const [showAddProv, setShowAddProv] = useState(false)
  const [newProv, setNewProv] = useState({ name: '', display_name: '', base_url: '', model: '', api_key: '' })

  const [resetText, setResetText] = useState('')
  const [resetHistory, setResetHistory] = useState(false)
  const [resetting, setResetting] = useState(false)

  const [newUser, setNewUser] = useState({ username: '', password: '', role: 'user', display_name: '' })
  const [creatingUser, setCreatingUser] = useState(false)
  const [pwForm, setPwForm] = useState({ current: '', next: '' })
  const [savingPw, setSavingPw] = useState(false)

  const wallInputRef = useRef(null)

  const { data: profile } = useQuery({
    queryKey: ['profile'],
    queryFn: () => api.settings.profile(),
  })

  const { data: authInfo } = useQuery({
    queryKey: ['auth-status'],
    queryFn: () => api.authStatus(),
  })

  const { data: providers = [], refetch: refetchProviders } = useQuery({
    queryKey: ['providers'],
    queryFn: () => api.providers.list(),
  })

  const { data: sysSettings } = useQuery({
    queryKey: ['settings-sys'],
    queryFn: () => api.settings.get(),
  })

  const { data: appSettings } = useQuery({
    queryKey: ['settings-app'],
    queryFn: () => api.settings.app(),
  })

  const { data: users = [], refetch: refetchUsers } = useQuery({
    queryKey: ['users'],
    queryFn: () => api.users.list(),
    enabled: isOwner,
  })

  const handleCreateUser = async (e) => {
    e.preventDefault()
    setCreatingUser(true)
    try {
      await api.users.create({ ...newUser })
      setNewUser({ username: '', password: '', role: 'user', display_name: '' })
      await refetchUsers()
      pushToast({ title: 'Account created', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Create failed', detail: err.message, severity: 'error' })
    } finally {
      setCreatingUser(false)
    }
  }

  useEffect(() => {
    if (profile) setProfileForm(profile)
  }, [profile])

  useEffect(() => {
    if (sysSettings?.config?.N8N_URL) setN8nUrl(sysSettings.config.N8N_URL)
  }, [sysSettings])

  useEffect(() => {
    if (appSettings?.integrations?.n8n_url) setN8nUrl(appSettings.integrations.n8n_url)
  }, [appSettings])

  const selectTab = (val) => {
    setSearchParams({ tab: val }, { replace: true })
  }

  const saveProfile = async (e) => {
    e.preventDefault()
    setSavingProfile(true)
    try {
      await api.settings.updateProfile(profileForm)
      queryClient.invalidateQueries({ queryKey: ['profile'] })
      pushToast({ title: 'Profile updated', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Failed to save profile', detail: err.message, severity: 'error' })
    } finally {
      setSavingProfile(false)
    }
  }

  const handleWallpaperUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const res = await api.uploads.send(file, 'wallpaper')
      setWallpaper({ mode: 'custom', id: 'custom', url: res.url })
      pushToast({ title: 'Wallpaper uploaded', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Upload failed', detail: err.message, severity: 'error' })
    } finally {
      if (wallInputRef.current) wallInputRef.current.value = ''
    }
  }

  const saveProviderRow = async (p, overrides = {}) => {
    const draft = providerEdits[p.name] || {}
    const payload = {
      model: draft.model ?? p.model,
      base_url: draft.base_url ?? p.base_url,
      ...(draft.api_key !== undefined && draft.api_key !== '' ? { api_key: draft.api_key } : {}),
      ...overrides,
    }
    try {
      await api.providers.update(p.name, payload)
      setProviderEdits((prev) => ({ ...prev, [p.name]: { ...prev[p.name], api_key: '' } }))
      await refetchProviders()
      pushToast({ title: `${p.display_name} saved`, severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Model update failed', detail: err.message, severity: 'error' })
    }
  }

  const testProvider = async (name) => {
    setTestingProv(name)
    try {
      const res = await api.providers.test(name)
      setTestResults((prev) => ({ ...prev, [name]: res }))
      await refetchProviders()
      pushToast({
        title: res.ok ? `${name} connected (${res.latency_ms}ms)` : `${name} test failed`,
        detail: res.error || '',
        severity: res.ok ? 'success' : 'error',
      })
    } catch (err) {
      pushToast({ title: 'Test failed', detail: err.message, severity: 'error' })
    } finally {
      setTestingProv(null)
    }
  }

  const testAllProviders = async () => {
    setTestingAll(true)
    try {
      await api.providers.health(true)
      await refetchProviders()
      pushToast({ title: 'Tested all enabled models', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Probe failed', detail: err.message, severity: 'error' })
    } finally {
      setTestingAll(false)
    }
  }

  const movePriority = async (idx, dir) => {
    const targetIdx = idx + dir
    if (targetIdx < 0 || targetIdx >= providers.length) return
    const cur = providers[idx]
    const swap = providers[targetIdx]
    await Promise.all([
      api.providers.update(cur.name, { priority: targetIdx + 1 }),
      api.providers.update(swap.name, { priority: idx + 1 }),
    ])
    await refetchProviders()
  }

  const addCustomProvider = async (e) => {
    e.preventDefault()
    try {
      await api.providers.create({ ...newProv, priority: providers.length + 1 })
      setNewProv({ name: '', display_name: '', base_url: '', model: '', api_key: '' })
      setShowAddProv(false)
      await refetchProviders()
      pushToast({ title: 'Model provider added', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Could not add model', detail: err.message, severity: 'error' })
    }
  }

  const saveIntegrations = async (e) => {
    e.preventDefault()
    setSavingInt(true)
    try {
      await api.settings.updateApp({
        integrations: {
          n8n_url: n8nUrl,
          ...(n8nKey ? { n8n_api_key: n8nKey } : {}),
        },
      })
      setN8nKey('')
      queryClient.invalidateQueries({ queryKey: ['n8n-status'] })
      pushToast({ title: 'Integrations updated', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Save failed', detail: err.message, severity: 'error' })
    } finally {
      setSavingInt(false)
    }
  }

  const saveApiToken = (e) => {
    e.preventDefault()
    try {
      if (apiTokenInput.trim()) {
        localStorage.setItem('autopilot_api_token', apiTokenInput.trim())
        pushToast({ title: 'API token saved in browser', severity: 'success' })
      } else {
        localStorage.removeItem('autopilot_api_token')
        pushToast({ title: 'API token cleared from browser', severity: 'info' })
      }
    } catch {
      pushToast({ title: 'Storage unavailable', severity: 'error' })
    }
  }

  const handleReset = async (e) => {
    e.preventDefault()
    if (resetText.trim().toUpperCase() !== 'RESET') return
    setResetting(true)
    try {
      await api.settings.reset('RESET', resetHistory)
      resetLocalPrefs()
      setResetText('')
      queryClient.invalidateQueries()
      pushToast({ title: 'Settings reset complete', severity: 'warning' })
    } catch (err) {
      pushToast({ title: 'Reset failed', detail: err.message, severity: 'error' })
    } finally {
      setResetting(false)
    }
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Settings</h1>
          <p className="text-xs text-white/60 mt-0.5">
            Models, memory, appearance, and workspace preferences
          </p>
        </div>

        <Segmented
          layoutId="settings-main-tabs"
          value={tab}
          onChange={selectTab}
          options={SETTINGS_TABS}
        />
      </div>

      {/* Tab 1: Models */}
      {tab === 'models' && (
        <div className="space-y-4">
          <GlassCard className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-white">Models &amp; Failover Order</h2>
                <p className="text-[11px] text-white/55">
                  AutoPilot tries enabled models from top (#1) to bottom. Keys are masked after saving.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <GlassButton size="sm" variant="secondary" loading={testingAll} onClick={testAllProviders}>
                  <RefreshCw className="h-3.5 w-3.5" />
                  Test All
                </GlassButton>
                <GlassButton size="sm" variant="primary" onClick={() => setShowAddProv(!showAddProv)}>
                  <Plus className="h-3.5 w-3.5" />
                  Add Model
                </GlassButton>
              </div>
            </div>

            {showAddProv && (
              <form
                onSubmit={addCustomProvider}
                className="rounded-2xl bg-white/[0.05] border border-white/[0.14] p-4 grid grid-cols-1 sm:grid-cols-5 gap-2.5"
              >
                <input
                  required
                  placeholder="Name (e.g. together)"
                  value={newProv.name}
                  onChange={(e) => setNewProv({ ...newProv, name: e.target.value })}
                  className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                />
                <input
                  required
                  placeholder="Base URL (https://.../v1)"
                  value={newProv.base_url}
                  onChange={(e) => setNewProv({ ...newProv, base_url: e.target.value })}
                  className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                />
                <input
                  required
                  placeholder="Model ID"
                  value={newProv.model}
                  onChange={(e) => setNewProv({ ...newProv, model: e.target.value })}
                  className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                />
                <input
                  type="password"
                  placeholder="API key"
                  value={newProv.api_key}
                  onChange={(e) => setNewProv({ ...newProv, api_key: e.target.value })}
                  className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                />
                <GlassButton type="submit" size="sm" variant="primary">
                  Create
                </GlassButton>
              </form>
            )}

            <div className="space-y-2.5">
              {providers.map((p, idx) => {
                const draft = providerEdits[p.name] || {}
                const tr = testResults[p.name]
                const successRate = p.requests_count
                  ? Math.round(((p.requests_count - p.failures_count) / p.requests_count) * 100)
                  : null
                return (
                  <div
                    key={p.name}
                    className="rounded-2xl bg-white/[0.04] border border-white/[0.10] p-3.5 flex flex-col xl:flex-row xl:items-center justify-between gap-3"
                  >
                    <div className="flex items-center gap-3 min-w-[220px]">
                      <div className="flex flex-col gap-0.5">
                        <button
                          type="button"
                          aria-label={`Move ${p.name} up`}
                          disabled={idx === 0}
                          onClick={() => movePriority(idx, -1)}
                          className="text-white/50 hover:text-white disabled:opacity-25"
                        >
                          <ArrowUp className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Move ${p.name} down`}
                          disabled={idx === providers.length - 1}
                          onClick={() => movePriority(idx, 1)}
                          className="text-white/50 hover:text-white disabled:opacity-25"
                        >
                          <ArrowDown className="h-3 w-3" />
                        </button>
                      </div>
                      <Toggle
                        id={`prov-en-${p.name}`}
                        checked={p.enabled}
                        onChange={(val) => saveProviderRow(p, { enabled: val })}
                      />
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-white">{p.display_name}</span>
                          <Badge
                            tone={
                              p.last_status === 'online'
                                ? 'success'
                                : p.last_status === 'degraded'
                                ? 'warning'
                                : 'neutral'
                            }
                          >
                            #{p.priority} · {p.last_status}
                          </Badge>
                        </div>
                        <div className="text-[11px] text-white/50 font-mono tabular-nums">
                          {p.has_key ? `key ${p.masked_key || 'local'}` : 'no key'} · {p.latency_ms}ms · {p.requests_count} req
                          {successRate !== null ? ` (${successRate}% ok)` : ''}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 flex-1 justify-end">
                      <input
                        aria-label={`${p.name} model`}
                        value={draft.model ?? p.model}
                        onChange={(e) =>
                          setProviderEdits((prev) => ({
                            ...prev,
                            [p.name]: { ...prev[p.name], model: e.target.value },
                          }))
                        }
                        placeholder="Model ID"
                        className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white font-mono w-48"
                      />
                      {p.kind !== 'ollama' && (
                        <input
                          aria-label={`${p.name} API key`}
                          type="password"
                          value={draft.api_key ?? ''}
                          onChange={(e) =>
                            setProviderEdits((prev) => ({
                              ...prev,
                              [p.name]: { ...prev[p.name], api_key: e.target.value },
                            }))
                          }
                          placeholder={p.masked_key ? `${p.masked_key} (replace key)` : 'Enter API key'}
                          className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white font-mono w-44"
                        />
                      )}
                      <GlassButton size="xs" variant="secondary" onClick={() => saveProviderRow(p)}>
                        Save
                      </GlassButton>
                      <GlassButton
                        size="xs"
                        variant="primary"
                        loading={testingProv === p.name}
                        onClick={() => testProvider(p.name)}
                      >
                        <Zap className="h-3 w-3" />
                        Test
                      </GlassButton>
                      {p.is_custom && (
                        <GlassButton
                          size="xs"
                          variant="danger"
                          aria-label={`Delete custom provider ${p.name}`}
                          onClick={async () => {
                            await api.providers.remove(p.name)
                            await refetchProviders()
                          }}
                        >
                          <Trash2 className="h-3 w-3" />
                        </GlassButton>
                      )}
                    </div>

                    {tr && (
                      <div className="text-[11px] flex items-center gap-1 text-white/75 xl:max-w-[200px] truncate">
                        {tr.ok ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                        ) : (
                          <AlertTriangle className="h-3.5 w-3.5 text-rose-400 shrink-0" />
                        )}
                        <span className="truncate">{tr.ok ? `${tr.latency_ms}ms OK` : tr.error}</span>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </GlassCard>
        </div>
      )}

      {/* Tab: Accounts */}
      {tab === 'accounts' && (
        <div className="space-y-4">
          {!isOwner ? (
            <GlassCard>
              <p className="text-xs text-white/60">
                Account management is available to the owner only. You are signed in as{' '}
                <span className="text-white">{currentUser?.username}</span> ({currentUser?.role}).
              </p>
            </GlassCard>
          ) : (
            <>
              <GlassCard className="space-y-3">
                <h2 className="text-sm font-semibold text-white">Create account</h2>
                <form onSubmit={handleCreateUser} className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                  <input
                    required
                    placeholder="Username"
                    value={newUser.username}
                    onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
                    className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                  />
                  <input
                    required
                    type="password"
                    placeholder="Password"
                    value={newUser.password}
                    onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
                    className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                  />
                  <input
                    placeholder="Display name"
                    value={newUser.display_name}
                    onChange={(e) => setNewUser({ ...newUser, display_name: e.target.value })}
                    className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                  />
                  <div className="flex gap-2">
                    <select
                      value={newUser.role}
                      onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}
                      className="flex-1 rounded-xl bg-white/[0.08] border border-white/[0.14] px-2 py-1.5 text-xs text-white"
                    >
                      <option value="user">User</option>
                      <option value="admin">Admin</option>
                    </select>
                    <GlassButton type="submit" size="sm" variant="primary" loading={creatingUser}>
                      Add
                    </GlassButton>
                  </div>
                </form>
              </GlassCard>

              <GlassCard className="space-y-2.5">
                <h2 className="text-sm font-semibold text-white">Accounts</h2>
                <div className="space-y-2">
                  {users.map((u) => (
                    <div
                      key={u.id}
                      className="rounded-2xl bg-white/[0.04] border border-white/[0.10] p-3 flex flex-wrap items-center justify-between gap-2"
                    >
                      <div>
                        <div className="text-xs font-semibold text-white flex items-center gap-2">
                          {u.display_name}
                          <span className="text-[10px] px-2 py-0.5 rounded-full bg-white/[0.08] text-white/70">{u.role}</span>
                          {u.disabled && <span className="text-[10px] text-rose-300">disabled</span>}
                        </div>
                        <div className="text-[11px] text-white/50 font-mono">{u.username}</div>
                      </div>
                      <div className="flex gap-2">
                        <GlassButton
                          size="xs"
                          variant="secondary"
                          onClick={async () => {
                            const next = u.disabled ? false : true
                            await api.users.update(u.id, { disabled: next })
                            await refetchUsers()
                          }}
                        >
                          {u.disabled ? 'Enable' : 'Disable'}
                        </GlassButton>
                        {u.role !== 'owner' && (
                          <GlassButton
                            size="xs"
                            variant="danger"
                            onClick={async () => {
                              if (!window.confirm(`Delete account ${u.username}?`)) return
                              await api.users.remove(u.id)
                              await refetchUsers()
                            }}
                          >
                            Delete
                          </GlassButton>
                        )}
                      </div>
                    </div>
                  ))}
                  {users.length === 0 && (
                    <div className="text-xs text-white/50">No accounts yet. Bootstrap an owner first.</div>
                  )}
                </div>
              </GlassCard>
            </>
          )}
        </div>
      )}

      {/* Tab 2: Memory */}
      {tab === 'memory' && <MemoryPanel />}

      {/* Tab 3: Preferences */}
      {tab === 'preferences' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-[var(--grid-gap)]">
            <GlassCard>
              <h2 className="text-sm font-semibold text-white mb-3">Profile</h2>
              <form onSubmit={saveProfile} className="space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="prof-name">Display Name</label>
                    <input
                      id="prof-name"
                      type="text"
                      value={profileForm.name}
                      onChange={(e) => setProfileForm({ ...profileForm, name: e.target.value })}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="prof-role">Role</label>
                    <input
                      id="prof-role"
                      type="text"
                      value={profileForm.role}
                      onChange={(e) => setProfileForm({ ...profileForm, role: e.target.value })}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="prof-ws">Label</label>
                    <input
                      id="prof-ws"
                      type="text"
                      value={profileForm.workspace}
                      onChange={(e) => setProfileForm({ ...profileForm, workspace: e.target.value })}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="prof-init">Initial</label>
                    <input
                      id="prof-init"
                      type="text"
                      maxLength={2}
                      value={profileForm.avatar_initial}
                      onChange={(e) => setProfileForm({ ...profileForm, avatar_initial: e.target.value })}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
                    />
                  </div>
                </div>
                <div className="flex justify-end">
                  <GlassButton type="submit" size="sm" variant="primary" loading={savingProfile}>
                    <Save className="h-3.5 w-3.5" />
                    Save Profile
                  </GlassButton>
                </div>
              </form>
            </GlassCard>

            <GlassCard className="space-y-4">
              <h2 className="text-sm font-semibold text-white">Appearance</h2>
              <div>
                <div className="text-xs text-white/65 mb-2">Accent Color</div>
                <div className="flex flex-wrap items-center gap-2.5">
                  {Object.values(ACCENTS).map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      aria-label={`Select accent ${a.label}`}
                      onClick={() => {
                        setAccent(a.id)
                        api.settings.updateApp({ appearance: { accent: a.id } }).catch(() => {})
                      }}
                      className={`flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs transition ${
                        accent === a.id
                          ? 'border-white bg-white/[0.16] text-white'
                          : 'border-white/[0.14] bg-white/[0.06] text-white/70 hover:text-white'
                      }`}
                    >
                      <span className="h-3.5 w-3.5 rounded-full" style={{ backgroundColor: a.hex }} />
                      {a.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs text-white/65">Interface Density</span>
                <Segmented
                  layoutId="settings-density-seg"
                  value={density}
                  onChange={(d) => {
                    setDensity(d)
                    api.settings.updateApp({ appearance: { density: d } }).catch(() => {})
                  }}
                  options={[
                    { value: 'comfortable', label: 'Comfortable' },
                    { value: 'compact', label: 'Compact' },
                  ]}
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs text-white/65">Background</span>
                  <div>
                    <input
                      ref={wallInputRef}
                      type="file"
                      accept="image/*"
                      onChange={handleWallpaperUpload}
                      className="hidden"
                    />
                    <GlassButton size="xs" variant="secondary" onClick={() => wallInputRef.current?.click()}>
                      <Upload className="h-3 w-3" />
                      Upload Image
                    </GlassButton>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {WALLPAPER_PRESETS.map((w) => (
                    <button
                      key={w.id}
                      type="button"
                      onClick={() => setWallpaper({ mode: 'preset', id: w.id, url: '' })}
                      className={`flex items-center gap-2 rounded-full border px-3 py-1 text-xs transition ${
                        wallpaper?.mode === 'preset' && wallpaper?.id === w.id
                          ? 'border-white bg-white/[0.16] text-white'
                          : 'border-white/[0.12] bg-white/[0.05] text-white/70 hover:text-white'
                      }`}
                    >
                      <span className="h-3 w-3 rounded-full" style={{ backgroundColor: w.preview }} />
                      {w.label}
                    </button>
                  ))}
                  {wallpaper?.mode === 'custom' && wallpaper?.url && (
                    <Badge tone="accent">
                      <ImageIcon className="h-3 w-3" />
                      Custom active
                    </Badge>
                  )}
                </div>
              </div>
            </GlassCard>

            <GlassCard className="space-y-3">
              <h2 className="text-sm font-semibold text-white mb-1">Notifications</h2>
              <Toggle
                id="notif-task"
                checked={notificationPrefs.taskComplete}
                onChange={(v) => setNotificationPref('taskComplete', v)}
                label="Task completions & errors"
                description="Show popup notification when background runs finish"
              />
              <Toggle
                id="notif-failover"
                checked={notificationPrefs.providerFailover}
                onChange={(v) => setNotificationPref('providerFailover', v)}
                label="Model fallback alerts"
                description="Alert when router switches to backup model"
              />
              <Toggle
                id="notif-wf"
                checked={notificationPrefs.workflowFailure}
                onChange={(v) => setNotificationPref('workflowFailure', v)}
                label="Workflow failures"
                description="Notify when workflow steps fail"
              />
              <Toggle
                id="notif-sched"
                checked={notificationPrefs.scheduleReminder}
                onChange={(v) => setNotificationPref('scheduleReminder', v)}
                label="Schedule runs"
                description="Show banner when scheduled jobs trigger"
              />
            </GlassCard>

            <GlassCard className="space-y-4">
              <div>
                <h2 className="text-sm font-semibold text-white mb-2">Integrations &amp; Access</h2>
                <form onSubmit={saveIntegrations} className="space-y-2.5">
                  <div>
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="int-n8n-url">n8n URL</label>
                    <input
                      id="int-n8n-url"
                      type="url"
                      value={n8nUrl}
                      onChange={(e) => setN8nUrl(e.target.value)}
                      placeholder="http://127.0.0.1:5678"
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-white/60 mb-1" htmlFor="int-n8n-key">n8n API Key</label>
                    <input
                      id="int-n8n-key"
                      type="password"
                      value={n8nKey}
                      onChange={(e) => setN8nKey(e.target.value)}
                      placeholder={appSettings?.integrations?.has_n8n_api_key ? '•••• configured' : 'Optional X-N8N-API-KEY'}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white font-mono"
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <div className="flex flex-wrap gap-1.5">
                      {Object.entries(sysSettings?.integrations || {}).map(([k, ok]) => (
                        <Badge key={k} tone={ok ? 'success' : 'neutral'}>
                          {k}: {ok ? 'ready' : 'unset'}
                        </Badge>
                      ))}
                    </div>
                    <GlassButton type="submit" size="xs" variant="primary" loading={savingInt}>
                      Save
                    </GlassButton>
                  </div>
                </form>
              </div>

              <div className="pt-3 border-t border-white/[0.1]">
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-medium text-white flex items-center gap-1.5">
                    <Shield className="h-3.5 w-3.5 text-accent" />
                    API Access Token
                  </span>
                  <Badge tone={authInfo?.auth_required ? 'warning' : 'success'}>
                    {authInfo?.auth_required ? 'Token required' : 'Localhost open'}
                  </Badge>
                </div>
                <form onSubmit={saveApiToken} className="flex gap-2">
                  <input
                    type="password"
                    value={apiTokenInput}
                    onChange={(e) => setApiTokenInput(e.target.value)}
                    placeholder="Bearer token (matches AUTOPILOT_API_TOKEN)"
                    className="flex-1 rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white font-mono"
                  />
                  <GlassButton type="submit" size="xs" variant="secondary">
                    Store
                  </GlassButton>
                </form>
              </div>
            </GlassCard>
          </div>

          {/* Account password */}
          <GlassCard className="space-y-3">
            <h2 className="text-sm font-semibold text-white">Account</h2>
            <form
              onSubmit={async (e) => {
                e.preventDefault()
                setSavingPw(true)
                try {
                  await api.account.update({
                    current_password: pwForm.current,
                    new_password: pwForm.next,
                  })
                  setPwForm({ current: '', next: '' })
                  pushToast({ title: 'Password updated', severity: 'success' })
                } catch (err) {
                  pushToast({ title: 'Password update failed', detail: err.message, severity: 'error' })
                } finally {
                  setSavingPw(false)
                }
              }}
              className="grid grid-cols-1 sm:grid-cols-3 gap-2.5"
            >
              <input
                type="password"
                placeholder="Current password"
                value={pwForm.current}
                onChange={(e) => setPwForm({ ...pwForm, current: e.target.value })}
                className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
              />
              <input
                type="password"
                placeholder="New password (min 6)"
                value={pwForm.next}
                onChange={(e) => setPwForm({ ...pwForm, next: e.target.value })}
                className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
              />
              <GlassButton type="submit" size="sm" variant="primary" loading={savingPw}>
                Change password
              </GlassButton>
            </form>
          </GlassCard>

          {/* Danger Zone */}
          <GlassCard className="border-rose-400/25">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-rose-200 flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-rose-400" />
                  Danger Zone — Reset Settings
                </h2>
                <p className="text-xs text-white/60 mt-0.5">
                  Type <code className="font-mono text-white">RESET</code> to clear saved preferences (and optionally run history).
                </p>
              </div>
              <form onSubmit={handleReset} className="flex flex-wrap items-center gap-2.5">
                <label className="flex items-center gap-1.5 text-xs text-white/75 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={resetHistory}
                    onChange={(e) => setResetHistory(e.target.checked)}
                    className="rounded border-white/30 bg-white/10"
                  />
                  Clear task &amp; memory DB
                </label>
                <input
                  type="text"
                  value={resetText}
                  onChange={(e) => setResetText(e.target.value)}
                  placeholder="Type RESET"
                  aria-label="Reset confirmation input"
                  className="rounded-xl bg-white/[0.08] border border-rose-400/30 px-3 py-1.5 text-xs text-white font-mono w-32"
                />
                <GlassButton
                  type="submit"
                  size="sm"
                  variant="danger"
                  loading={resetting}
                  disabled={resetText.trim().toUpperCase() !== 'RESET'}
                >
                  Reset
                </GlassButton>
              </form>
            </div>
          </GlassCard>
        </div>
      )}
    </PageTransition>
  )
}
