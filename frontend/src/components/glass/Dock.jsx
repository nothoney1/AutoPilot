import React from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { motion, AnimatePresence } from 'framer-motion'
import {
  MessageSquare,
  GitBranch,
  Wrench,
  Bell,
  Settings,
  X,
} from 'lucide-react'
import { api } from '../../services/api'
import { prefetchRoute } from '../../routes/prefetch'
import { useUIStore } from '../../store/useUIStore'
import { GLASS_SPRING } from './motion'

export const NAV_ITEMS = [
  { path: '/', label: 'Chat', icon: MessageSquare },
  { path: '/automations', label: 'Automations', icon: GitBranch },
  { path: '/tools', label: 'Tools', icon: Wrench },
  { path: '/activity', label: 'Activity', icon: Bell, badgeKey: 'unread' },
  { path: '/settings', label: 'Settings', icon: Settings },
]

function SidebarNavContent({ onNavigate }) {
  const location = useLocation()
  const navigate = useNavigate()
  const closeAllPopovers = useUIStore((s) => s.closeAllPopovers)

  const { data: eventsData } = useQuery({
    queryKey: ['events', 'badge'],
    queryFn: () => api.events.list({ limit: 1, unread_only: true }),
    staleTime: 15000,
  })

  const unreadCount = eventsData?.unread_count || 0

  const go = (path) => {
    closeAllPopovers()
    navigate(path)
    onNavigate?.()
  }

  return (
    <nav
      aria-label="Primary navigation"
      className="glass-pill rounded-[28px] p-2 flex flex-col gap-1 w-44"
    >
      <div className="flex items-center gap-2.5 px-3 py-2 mb-1">
        <span
          aria-hidden="true"
          className="h-5 w-5 rounded-full shrink-0 shadow-[0_0_14px_rgba(var(--accent-rgb),0.55)]"
          style={{
            background:
              'radial-gradient(circle at 30% 30%, #93c5fd 0%, rgb(var(--accent-rgb)) 52%, #ec4899 100%)',
          }}
        />
        <span className="text-xs font-semibold tracking-tight text-white">AutoPilot</span>
      </div>

      {NAV_ITEMS.map((item) => {
        const Icon = item.icon
        const active =
          item.path === '/'
            ? location.pathname === '/' || location.pathname === '/chat'
            : location.pathname.startsWith(item.path)
        const showBadge = item.badgeKey === 'unread' && unreadCount > 0

        return (
          <button
            key={item.path}
            type="button"
            onMouseEnter={() => prefetchRoute(item.path)}
            onClick={() => go(item.path)}
            aria-label={item.label}
            aria-current={active ? 'page' : undefined}
            className={`relative w-full rounded-2xl px-3 py-2.5 flex items-center justify-between gap-2 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
              active ? 'text-white' : 'text-white/65 hover:text-white hover:bg-white/[0.08]'
            }`}
          >
            {active && (
              <motion.span
                layoutId="dock-active-pill"
                transition={GLASS_SPRING}
                className="absolute inset-0 rounded-2xl bg-white/[0.16] border border-white/20 shadow-sm"
              />
            )}
            <span className="relative z-10 flex items-center gap-2.5">
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </span>
            {showBadge && (
              <span className="relative z-10 min-w-[18px] h-4 px-1.5 rounded-full bg-rose-500 text-[10px] font-semibold text-white flex items-center justify-center tabular-nums">
                {unreadCount > 99 ? '99+' : unreadCount}
              </span>
            )}
          </button>
        )
      })}
    </nav>
  )
}

export function Dock() {
  const mobileDockOpen = useUIStore((s) => s.mobileDockOpen)
  const setMobileDockOpen = useUIStore((s) => s.setMobileDockOpen)

  return (
    <>
      <div className="hidden md:flex items-center shrink-0 z-30">
        <SidebarNavContent />
      </div>

      <AnimatePresence>
        {mobileDockOpen && (
          <div className="fixed inset-0 z-50 md:hidden flex items-center pl-4">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setMobileDockOpen(false)}
              className="fixed inset-0 bg-black/55 backdrop-blur-sm"
            />
            <motion.div
              initial={{ opacity: 0, x: -24 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -24 }}
              transition={GLASS_SPRING}
              className="relative z-10 flex flex-col items-end gap-2"
            >
              <button
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMobileDockOpen(false)}
                className="glass-pill h-8 w-8 rounded-full flex items-center justify-center text-white/80"
              >
                <X className="h-4 w-4" />
              </button>
              <SidebarNavContent onNavigate={() => setMobileDockOpen(false)} />
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </>
  )
}
