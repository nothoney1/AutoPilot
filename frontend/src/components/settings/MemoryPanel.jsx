import React, { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Database, Search, Trash2 } from 'lucide-react'
import { api } from '../../services/api'
import { useUIStore } from '../../store/useUIStore'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  GlassButton,
  GlassCard,
  Skeleton,
} from '../glass/GlassControls'

export function MemoryPanel() {
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)

  const [rawQuery, setRawQuery] = useState('')
  const [query, setQuery] = useState('')
  const [confirmClear, setConfirmClear] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const t = setTimeout(() => setQuery(rawQuery.trim()), 200)
    return () => clearTimeout(t)
  }, [rawQuery])

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['memory', query],
    queryFn: () => api.memory.query(query, 100),
  })

  const memories = data?.memories || []

  const kindDistribution = useMemo(() => {
    const counts = {}
    memories.forEach((m) => {
      const k = m.kind || 'fact'
      counts[k] = (counts[k] || 0) + 1
    })
    const max = Math.max(1, ...Object.values(counts))
    return Object.entries(counts)
      .map(([kind, count]) => ({ kind, count, pct: Math.round((count / max) * 100) }))
      .sort((a, b) => b.count - a.count)
  }, [memories])

  const handleDeleteOne = async (id) => {
    setBusy(true)
    try {
      await api.memory.remove(id)
      queryClient.invalidateQueries({ queryKey: ['memory'] })
      queryClient.invalidateQueries({ queryKey: ['analytics'] })
      pushToast({ title: 'Memory deleted', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Delete failed', detail: err.message, severity: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const handleClearAll = async () => {
    setBusy(true)
    try {
      await api.memory.clear()
      setConfirmClear(false)
      queryClient.invalidateQueries({ queryKey: ['memory'] })
      queryClient.invalidateQueries({ queryKey: ['analytics'] })
      pushToast({ title: 'All memory cleared', severity: 'warning' })
    } catch (err) {
      pushToast({ title: 'Clear failed', detail: err.message, severity: 'error' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-white/60 tabular-nums">
          {memories.length} saved memory record(s)
        </p>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-full bg-white/[0.08] border border-white/[0.14] px-3 py-1.5">
            <Search className="h-3.5 w-3.5 text-white/45" />
            <input
              type="text"
              value={rawQuery}
              onChange={(e) => setRawQuery(e.target.value)}
              placeholder="Search memory..."
              aria-label="Search memory records"
              className="bg-transparent text-xs text-white placeholder:text-white/45 focus:outline-none w-48"
            />
          </div>

          {memories.length > 0 &&
            (confirmClear ? (
              <div className="flex items-center gap-1.5">
                <GlassButton size="xs" variant="danger" loading={busy} onClick={handleClearAll}>
                  Confirm Clear All
                </GlassButton>
                <GlassButton size="xs" variant="ghost" onClick={() => setConfirmClear(false)}>
                  Cancel
                </GlassButton>
              </div>
            ) : (
              <GlassButton size="sm" variant="danger" onClick={() => setConfirmClear(true)}>
                <Trash2 className="h-3.5 w-3.5" />
                Clear Memory
              </GlassButton>
            ))}
        </div>
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      {kindDistribution.length > 0 && (
        <GlassCard className="space-y-2.5">
          <div className="text-xs font-semibold text-white/80">Memory Breakdown</div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {kindDistribution.map((item) => (
              <div key={item.kind} className="space-y-1">
                <div className="flex items-center justify-between text-[11px] text-white/75">
                  <span className="capitalize">{item.kind}</span>
                  <span className="tabular-nums font-mono">{item.count}</span>
                </div>
                <div className="h-2 rounded-full bg-white/[0.08] overflow-hidden">
                  <div
                    className="h-full rounded-full bg-accent transition-all duration-300"
                    style={{ width: `${item.pct}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      {isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
        </div>
      ) : memories.length === 0 ? (
        <EmptyState
          icon={Database}
          title="No memory records found"
          description={
            query
              ? `No entries matched "${query}".`
              : 'AutoPilot remembers execution facts and task context automatically as tasks run.'
          }
        />
      ) : (
        <div className="space-y-2.5">
          {memories.map((m) => (
            <GlassCard key={m.id} className="flex items-start justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">{m.kind || 'fact'}</Badge>
                  {m.score !== undefined && (
                    <Badge tone="neutral">score {Number(m.score).toFixed(2)}</Badge>
                  )}
                  <span className="text-[11px] text-white/45 tabular-nums">
                    {m.created_at ? new Date(m.created_at).toLocaleString() : ''}
                  </span>
                </div>
                <p className="text-xs text-white/90 whitespace-pre-wrap break-words">{m.content}</p>
                {m.meta && Object.keys(m.meta).length > 0 && (
                  <div className="text-[10px] font-mono text-white/50 truncate">
                    {JSON.stringify(m.meta)}
                  </div>
                )}
              </div>
              <GlassButton
                size="xs"
                variant="ghost"
                disabled={busy}
                aria-label={`Delete memory ${m.id}`}
                onClick={() => handleDeleteOne(m.id)}
                className="text-white/55 hover:text-rose-300 shrink-0"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </GlassButton>
            </GlassCard>
          ))}
        </div>
      )}
    </div>
  )
}
