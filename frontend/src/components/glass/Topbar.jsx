import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Search,
  Mic,
  MicOff,
  SlidersHorizontal,
  Menu,
  ArrowRight,
  Cpu,
  Settings,
  LogIn,
  LogOut,
  Wrench,
  GitBranch,
  CheckSquare,
  Sparkles,
} from 'lucide-react'
import { api } from '../../services/api'
import { useUIStore } from '../../store/useUIStore'
import { useAuthStore } from '../../store/useAuthStore'
import { NAV_ITEMS } from './Dock'
import { GLASS_SPRING } from './motion'

export function Topbar() {
  const navigate = useNavigate()
  const inputRef = useRef(null)
  const recognitionRef = useRef(null)

  const density = useUIStore((s) => s.density)
  const toggleDensity = useUIStore((s) => s.toggleDensity)
  const omniboxQuery = useUIStore((s) => s.omniboxQuery)
  const setOmniboxQuery = useUIStore((s) => s.setOmniboxQuery)
  const omniboxOpen = useUIStore((s) => s.omniboxOpen)
  const setOmniboxOpen = useUIStore((s) => s.setOmniboxOpen)
  const profileMenuOpen = useUIStore((s) => s.profileMenuOpen)
  const setProfileMenuOpen = useUIStore((s) => s.setProfileMenuOpen)
  const authUser = useAuthStore((s) => s.user)
  const authLogout = useAuthStore((s) => s.logout)
  const setMobileDockOpen = useUIStore((s) => s.setMobileDockOpen)
  const pushToast = useUIStore((s) => s.pushToast)

  const [listening, setListening] = useState(false)

  const { data: profile } = useQuery({
    queryKey: ['profile'],
    queryFn: () => api.settings.profile(),
    staleTime: 60000,
  })
  const { data: tools = [] } = useQuery({
    queryKey: ['tools'],
    queryFn: () => api.tools.list(),
    staleTime: 60000,
    enabled: omniboxOpen,
  })
  const { data: workflows = [] } = useQuery({
    queryKey: ['workflows'],
    queryFn: () => api.workflows.list(),
    staleTime: 30000,
    enabled: omniboxOpen,
  })
  const { data: tasksRes } = useQuery({
    queryKey: ['tasks', 'omni'],
    queryFn: () => api.tasks.list(30, 0),
    staleTime: 30000,
    enabled: omniboxOpen,
  })

  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOmniboxOpen(true)
        setTimeout(() => inputRef.current?.focus(), 10)
      } else if (e.key === 'Escape') {
        setOmniboxOpen(false)
        setProfileMenuOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setOmniboxOpen, setProfileMenuOpen])

  const results = useMemo(() => {
    const q = omniboxQuery.trim().toLowerCase()
    const pages = NAV_ITEMS.filter((p) => !q || p.label.toLowerCase().includes(q))

    const matchedTools = (tools || [])
      .filter((t) => q && (t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q)))
      .slice(0, 3)

    const matchedWorkflows = (workflows || [])
      .filter((w) => q && w.name.toLowerCase().includes(q))
      .slice(0, 3)

    const matchedTasks = (tasksRes?.tasks || [])
      .filter((t) => q && (t.request || t.query || '').toLowerCase().includes(q))
      .slice(0, 3)

    return { pages, matchedTools, matchedWorkflows, matchedTasks }
  }, [omniboxQuery, tools, workflows, tasksRes])

  const handleAskInChat = (promptText) => {
    const clean = promptText.trim()
    if (!clean) return
    setOmniboxOpen(false)
    setOmniboxQuery('')
    navigate(`/?q=${encodeURIComponent(clean)}`)
  }

  const handleMic = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SR) {
      pushToast({
        title: 'Voice dictation unavailable',
        detail: 'Web Speech API is not supported in this browser.',
        severity: 'warning',
      })
      return
    }
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop()
      setListening(false)
      return
    }
    try {
      const rec = new SR()
      rec.lang = 'en-US'
      rec.interimResults = false
      rec.maxAlternatives = 1
      rec.onresult = (ev) => {
        const transcript = ev.results?.[0]?.[0]?.transcript || ''
        if (transcript) {
          setOmniboxQuery(transcript)
          setOmniboxOpen(true)
          inputRef.current?.focus()
        }
      }
      rec.onerror = (ev) => {
        pushToast({ title: 'Microphone error', detail: ev.error || 'Could not listen', severity: 'error' })
        setListening(false)
      }
      rec.onend = () => setListening(false)
      recognitionRef.current = rec
      setListening(true)
      rec.start()
    } catch (err) {
      setListening(false)
      pushToast({ title: 'Microphone unavailable', detail: err.message, severity: 'error' })
    }
  }

  const initials = (profile?.avatar_initial || profile?.name || 'O').trim().charAt(0).toUpperCase() || 'O'

  return (
    <header className="relative z-40 flex items-center justify-between gap-3 px-4 sm:px-6 pt-4 pb-2 shrink-0">
      <button
        type="button"
        onClick={() => setMobileDockOpen(true)}
        aria-label="Open navigation menu"
        className="md:hidden h-10 w-10 rounded-full bg-white/[0.10] border border-white/[0.16] flex items-center justify-center text-white/85 shrink-0"
      >
        <Menu className="h-4 w-4" />
      </button>

      {/* Global Search Bar */}
      <div className="relative flex-1 max-w-2xl mx-auto">
        <div
          className={`flex items-center gap-2.5 rounded-full bg-white/[0.10] hover:bg-white/[0.13] border transition-colors px-3.5 py-1.5 shadow-glass-pill ${
            omniboxOpen ? 'border-white/30 bg-white/[0.14]' : 'border-white/[0.15]'
          }`}
        >
          <Search className="h-3.5 w-3.5 text-white/50 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={omniboxQuery}
            onFocus={() => setOmniboxOpen(true)}
            onChange={(e) => {
              setOmniboxQuery(e.target.value)
              setOmniboxOpen(true)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && omniboxQuery.trim()) {
                handleAskInChat(omniboxQuery)
              }
            }}
            aria-label="Search AutoPilot"
            placeholder="Search tools, history, or ask in Chat..."
            className="w-full bg-transparent text-xs sm:text-sm text-white placeholder:text-white/45 focus:outline-none"
          />
          <kbd className="hidden lg:inline-flex items-center rounded-full bg-white/[0.08] border border-white/[0.12] px-2 py-0.5 text-[10px] font-mono text-white/55 shrink-0">
            ⌘K
          </kbd>
          <button
            type="button"
            onClick={handleMic}
            aria-label={listening ? 'Stop voice dictation' : 'Voice dictation'}
            className={`h-7 w-7 rounded-full flex items-center justify-center transition shrink-0 ${
              listening
                ? 'bg-rose-500 text-white animate-pulse'
                : 'text-white/65 hover:text-white hover:bg-white/[0.10]'
            }`}
          >
            {listening ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
          </button>
        </div>

        <AnimatePresence>
          {omniboxOpen && (
            <>
              <div className="fixed inset-0 z-30" onClick={() => setOmniboxOpen(false)} />
              <motion.div
                initial={{ opacity: 0, y: 6, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 4, scale: 0.98 }}
                transition={GLASS_SPRING}
                className="absolute left-0 right-0 top-full mt-2 z-40 rounded-[24px] bg-[#211d1c]/95 backdrop-blur-2xl border border-white/[0.18] shadow-glass-window p-3 max-h-[65vh] overflow-y-auto glass-scroll"
              >
                {omniboxQuery.trim() && (
                  <button
                    type="button"
                    onClick={() => handleAskInChat(omniboxQuery)}
                    className="w-full flex items-center justify-between gap-2 rounded-2xl bg-accent/20 hover:bg-accent/30 border border-accent/40 px-3.5 py-2.5 text-left text-xs text-white mb-2 transition"
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <Sparkles className="h-4 w-4 text-accent shrink-0" />
                      <span className="truncate font-medium">Ask in Chat: “{omniboxQuery.trim()}”</span>
                    </span>
                    <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                  </button>
                )}

                {results.pages.length > 0 && (
                  <div className="mb-2">
                    <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-white/45">
                      Screens
                    </div>
                    {results.pages.map((p) => {
                      const PIcon = p.icon
                      return (
                        <button
                          key={p.path}
                          type="button"
                          onClick={() => {
                            setOmniboxOpen(false)
                            navigate(p.path)
                          }}
                          className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] hover:text-white transition"
                        >
                          <PIcon className="h-3.5 w-3.5 text-white/60" />
                          <span>{p.label}</span>
                        </button>
                      )
                    })}
                  </div>
                )}

                {results.matchedWorkflows.length > 0 && (
                  <div className="mb-2">
                    <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-white/45">
                      Workflows
                    </div>
                    {results.matchedWorkflows.map((w) => (
                      <button
                        key={w.id}
                        type="button"
                        onClick={() => {
                          setOmniboxOpen(false)
                          navigate(`/automations?tab=workflows&id=${encodeURIComponent(w.id)}`)
                        }}
                        className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                      >
                        <GitBranch className="h-3.5 w-3.5 text-accent" />
                        <span className="truncate">{w.name}</span>
                      </button>
                    ))}
                  </div>
                )}

                {results.matchedTools.length > 0 && (
                  <div className="mb-2">
                    <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-white/45">
                      Tools
                    </div>
                    {results.matchedTools.map((t) => (
                      <button
                        key={t.name}
                        type="button"
                        onClick={() => {
                          setOmniboxOpen(false)
                          navigate(`/tools?q=${encodeURIComponent(t.name)}`)
                        }}
                        className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                      >
                        <Wrench className="h-3.5 w-3.5 text-emerald-300" />
                        <span className="font-mono text-[11px]">{t.name}</span>
                      </button>
                    ))}
                  </div>
                )}

                {results.matchedTasks.length > 0 && (
                  <div>
                    <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-white/45">
                      Recent History
                    </div>
                    {results.matchedTasks.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => {
                          setOmniboxOpen(false)
                          navigate(`/automations?tab=history&inspect=${encodeURIComponent(t.id)}`)
                        }}
                        className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                      >
                        <CheckSquare className="h-3.5 w-3.5 text-sky-300 shrink-0" />
                        <span className="truncate">{t.request || t.query}</span>
                      </button>
                    ))}
                  </div>
                )}
              </motion.div>
            </>
          )}
        </AnimatePresence>
      </div>

      {/* Density + Profile Shortcut */}
      <div className="flex items-center gap-2 shrink-0 relative">
        <button
          type="button"
          onClick={toggleDensity}
          aria-label={`Switch density (current: ${density})`}
          title={`Layout density: ${density}`}
          className={`h-9 w-9 rounded-full border flex items-center justify-center transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
            density === 'compact'
              ? 'bg-accent/25 border-accent/50 text-white'
              : 'bg-white/[0.10] hover:bg-white/[0.18] border-white/[0.16] text-white/80'
          }`}
        >
          <SlidersHorizontal className="h-4 w-4" />
        </button>

        <button
          type="button"
          onClick={() => setProfileMenuOpen(!profileMenuOpen)}
          aria-label="Open settings menu"
          aria-expanded={profileMenuOpen}
          className="h-9 w-9 rounded-full bg-gradient-to-br from-amber-300/80 to-orange-500/80 border border-white/25 text-xs font-semibold text-black flex items-center justify-center shadow hover:brightness-105 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {initials}
        </button>

        <AnimatePresence>
          {profileMenuOpen && (
            <>
              <div className="fixed inset-0 z-30" onClick={() => setProfileMenuOpen(false)} />
              <motion.div
                initial={{ opacity: 0, y: 6, scale: 0.96 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 4, scale: 0.96 }}
                transition={GLASS_SPRING}
                className="absolute right-0 top-full mt-2 w-56 rounded-[24px] bg-[#211d1c]/95 backdrop-blur-2xl border border-white/[0.18] shadow-glass-window p-3 z-40"
              >
                <div className="px-2.5 py-2 border-b border-white/[0.1] mb-1.5">
                  <div className="text-xs font-semibold text-white">
                    {authUser?.display_name || profile?.name || 'Operator'}
                  </div>
                  <div className="text-[11px] text-white/55">
                    {authUser ? `${authUser.username} · ${authUser.role}` : profile?.role || 'Automation Lead'}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setProfileMenuOpen(false)
                    navigate('/settings?tab=models')
                  }}
                  className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                >
                  <Cpu className="h-3.5 w-3.5 text-accent" />
                  Models
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProfileMenuOpen(false)
                    navigate('/settings?tab=preferences')
                  }}
                  className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                >
                  <Settings className="h-3.5 w-3.5 text-white/70" />
                  Preferences
                </button>
                {authUser ? (
                  <button
                    type="button"
                    onClick={async () => {
                      setProfileMenuOpen(false)
                      await authLogout()
                    }}
                    className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-rose-200 hover:bg-rose-500/10 transition"
                  >
                    <LogOut className="h-3.5 w-3.5 text-rose-300" />
                    Sign out
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      setProfileMenuOpen(false)
                      navigate('/login')
                    }}
                    className="w-full flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-white/85 hover:bg-white/[0.10] transition"
                  >
                    <LogIn className="h-3.5 w-3.5 text-accent" />
                    Sign in / Create owner
                  </button>
                )}
              </motion.div>
            </>
          )}
        </AnimatePresence>
      </div>
    </header>
  )
}
