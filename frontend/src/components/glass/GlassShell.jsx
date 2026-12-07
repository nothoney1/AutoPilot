import React, { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { applyThemeTokens, useUIStore } from '../../store/useUIStore'
import { subscribeActivityStream } from '../../services/ws'
import { Wallpaper } from './Wallpaper'
import { Dock } from './Dock'
import { Topbar } from './Topbar'
import { IslandToasts, LiveRunIsland } from './DynamicIsland'

export function GlassShell({ children }) {
  const queryClient = useQueryClient()

  const accent = useUIStore((s) => s.accent)
  const density = useUIStore((s) => s.density)
  const notificationPrefs = useUIStore((s) => s.notificationPrefs)
  const pushToast = useUIStore((s) => s.pushToast)

  useEffect(() => {
    applyThemeTokens(accent, density)
  }, [accent, density])

  useEffect(() => {
    const unsub = subscribeActivityStream((ev) => {
      queryClient.invalidateQueries({ queryKey: ['events'] })
      if (ev?.type?.startsWith('task.')) {
        queryClient.invalidateQueries({ queryKey: ['tasks'] })
        queryClient.invalidateQueries({ queryKey: ['analytics'] })
      } else if (ev?.type?.startsWith('workflow.')) {
        queryClient.invalidateQueries({ queryKey: ['workflows'] })
        queryClient.invalidateQueries({ queryKey: ['workflow-runs'] })
      } else if (ev?.type?.startsWith('provider.')) {
        queryClient.invalidateQueries({ queryKey: ['providers'] })
      } else if (ev?.type?.startsWith('schedule.')) {
        queryClient.invalidateQueries({ queryKey: ['schedules'] })
      }

      const prefs = useUIStore.getState().notificationPrefs
      if (ev.type === 'task.completed' && prefs.taskComplete) {
        pushToast({ title: ev.title, severity: 'success' })
      } else if (ev.type === 'task.failed' && prefs.taskComplete) {
        pushToast({ title: ev.title, detail: ev.message, severity: 'error' })
      } else if (ev.type === 'provider.failover' && prefs.providerFailover) {
        pushToast({ title: ev.title, detail: ev.message, severity: 'warning' })
      } else if (ev.type === 'workflow.failed' && prefs.workflowFailure) {
        pushToast({ title: ev.title, detail: ev.message, severity: 'error' })
      } else if (ev.type === 'schedule.executed' && prefs.scheduleReminder) {
        pushToast({ title: ev.title, severity: 'info' })
      }
    })
    return unsub
  }, [queryClient, pushToast, notificationPrefs])

  return (
    <div className="relative h-screen w-screen overflow-hidden flex items-center justify-center p-2 sm:p-4 md:p-6">
      <Wallpaper />
      <IslandToasts />
      <LiveRunIsland />

      <div className="w-full max-w-[1380px] h-full max-h-[860px] flex items-center justify-center gap-3 sm:gap-4 min-h-0">
        <Dock />

        <div className="glass-window flex-1 min-w-0 h-full rounded-[28px] sm:rounded-[38px] flex flex-col overflow-hidden relative">
          <Topbar />

          <main
            id="main-content"
            className="flex-1 min-h-0 overflow-y-auto glass-scroll px-4 sm:px-6 pb-6 pt-2"
          >
            {children}
          </main>
        </div>
      </div>
    </div>
  )
}
