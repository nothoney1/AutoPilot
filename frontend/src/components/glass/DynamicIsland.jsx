import React, { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Check, AlertTriangle, Info, X, Square, RefreshCw } from 'lucide-react'
import { useUIStore } from '../../store/useUIStore'
import { api } from '../../services/api'
import { DETENT_SPRING, GLASS_SPRING } from './motion'

export function IslandToasts() {
  const toasts = useUIStore((s) => s.toasts)
  const dismissToast = useUIStore((s) => s.dismissToast)

  return (
    <div
      aria-live="polite"
      className="fixed top-3 left-1/2 -translate-x-1/2 z-[60] flex flex-col items-center gap-2 pointer-events-none w-[92vw] max-w-md"
    >
      <AnimatePresence initial={false}>
        {toasts.slice(-2).map((t) => {
          const isOk = t.severity === 'success'
          const isErr = t.severity === 'error'
          const isWarn = t.severity === 'warning'
          return (
            <motion.div
              key={t.id}
              layout
              initial={{ opacity: 0, y: -18, scale: 0.92 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -12, scale: 0.94 }}
              transition={DETENT_SPRING}
              className="pointer-events-auto flex items-center gap-2.5 rounded-full bg-[#1b1918]/88 backdrop-blur-2xl border border-white/[0.16] shadow-glass-pill px-3.5 py-2 text-xs text-white max-w-full"
            >
              <span
                className={`h-5 w-5 rounded-full flex items-center justify-center shrink-0 ${
                  isOk
                    ? 'bg-emerald-500 text-white'
                    : isErr
                    ? 'bg-rose-500 text-white'
                    : isWarn
                    ? 'bg-amber-500 text-black'
                    : 'bg-accent text-white'
                }`}
              >
                {isOk ? (
                  <Check className="h-3 w-3" />
                ) : isErr || isWarn ? (
                  <AlertTriangle className="h-3 w-3" />
                ) : (
                  <Info className="h-3 w-3" />
                )}
              </span>
              <div className="min-w-0 flex-1">
                <span className="font-medium truncate block">{t.title}</span>
                {t.detail && <span className="text-[11px] text-white/60 truncate block">{t.detail}</span>}
              </div>
              {typeof t.retry === 'function' && (
                <button
                  type="button"
                  onClick={() => {
                    dismissToast(t.id)
                    t.retry()
                  }}
                  className="inline-flex items-center gap-1 rounded-full bg-white/15 hover:bg-white/25 px-2 py-0.5 text-[11px] font-medium shrink-0"
                >
                  <RefreshCw className="h-3 w-3" />
                  Retry
                </button>
              )}
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismissToast(t.id)}
                className="text-white/50 hover:text-white p-0.5 shrink-0"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </motion.div>
          )
        })}
      </AnimatePresence>
    </div>
  )
}

export function LiveRunIsland() {
  const liveRun = useUIStore((s) => s.liveRun)
  const clearLiveRun = useUIStore((s) => s.clearLiveRun)
  const pushToast = useUIStore((s) => s.pushToast)
  const [elapsed, setElapsed] = useState(0)
  const [stopping, setStopping] = useState(false)

  useEffect(() => {
    if (!liveRun?.startedAt) {
      setElapsed(0)
      return
    }
    const tick = () => setElapsed(Math.max(0, Math.floor((Date.now() - liveRun.startedAt) / 1000)))
    tick()
    const timer = setInterval(tick, 1000)
    return () => clearInterval(timer)
  }, [liveRun?.startedAt])

  const handleStop = async () => {
    if (!liveRun?.id || stopping) return
    setStopping(true)
    try {
      await api.tasks.cancel(liveRun.id)
      clearLiveRun()
      pushToast({ title: 'Run stopped', severity: 'warning' })
    } catch (err) {
      pushToast({ title: 'Cancel failed', detail: err.message, severity: 'error' })
    } finally {
      setStopping(false)
    }
  }

  return (
    <AnimatePresence>
      {liveRun && (
        <motion.div
          initial={{ opacity: 0, y: 14, scale: 0.94 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 12, scale: 0.94 }}
          transition={GLASS_SPRING}
          className="fixed bottom-20 left-1/2 -translate-x-1/2 z-[55] flex items-center gap-3 rounded-full bg-gradient-to-r from-[#2e6f3e]/95 to-[#1f4f2b]/95 backdrop-blur-2xl border border-emerald-300/30 shadow-[0_14px_34px_rgba(0,0,0,0.55)] pl-3.5 pr-2 py-1.5"
        >
          {/* Live animated green waveform */}
          <div className="flex items-end gap-0.5 h-4" aria-hidden="true">
            {[0.4, 0.9, 0.6, 1, 0.5].map((h, i) => (
              <motion.span
                key={i}
                animate={{ scaleY: [0.35, h, 0.45] }}
                transition={{ duration: 0.75 + i * 0.1, repeat: Infinity, ease: 'easeInOut' }}
                className="w-0.5 h-3.5 rounded-full bg-emerald-200 origin-bottom"
              />
            ))}
          </div>
          <div className="flex items-center gap-2 text-xs text-white max-w-[200px] sm:max-w-[280px]">
            <span className="font-medium truncate">{liveRun.title || 'Running agent...'}</span>
            <span className="text-[11px] text-emerald-100/80 tabular-nums shrink-0">{elapsed}s</span>
          </div>
          <button
            type="button"
            disabled={stopping}
            onClick={handleStop}
            aria-label="Stop running task"
            className="h-7 w-7 rounded-full bg-rose-500 hover:bg-rose-400 text-white flex items-center justify-center shadow-md transition active:scale-95 disabled:opacity-50"
          >
            <Square className="h-3 w-3 fill-current" />
          </button>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
