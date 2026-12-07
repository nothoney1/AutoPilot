import React, { Suspense, lazy, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck, Archive, ExternalLink, Download, BarChart3 } from 'lucide-react'
import { api } from '../services/api'
import { useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  GlassButton,
  GlassCard,
  Segmented,
  Skeleton,
} from '../components/glass/GlassControls'

const HistoryChart = lazy(() =>
  import('recharts').then((m) => ({
    default: function InnerChart({ data }) {
      const { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid } = m
      return (
        <div className="h-52 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data}>
              <CartesianGrid stroke="rgba(255,255,255,0.08)" vertical={false} />
              <XAxis dataKey="label" stroke="rgba(255,255,255,0.45)" fontSize={11} />
              <YAxis stroke="rgba(255,255,255,0.45)" fontSize={11} allowDecimals={false} />
              <Tooltip
                contentStyle={{
                  backgroundColor: 'rgba(28, 25, 24, 0.94)',
                  border: '1px solid rgba(255,255,255,0.16)',
                  borderRadius: '14px',
                  fontSize: '12px',
                  color: '#fff',
                }}
              />
              <Bar dataKey="completed" name="Completed" stackId="a" fill="#34D399" radius={[4, 4, 0, 0]} />
              <Bar dataKey="failed" name="Failed" stackId="a" fill="#FB7185" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )
    },
  }))
)

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'unread', label: 'Unread' },
  { id: 'task.', label: 'Tasks' },
  { id: 'workflow.', label: 'Workflows' },
  { id: 'provider.', label: 'Models' },
  { id: 'schedule.', label: 'Schedules' },
]

export default function Activity() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)
  const [filter, setFilter] = useState('all')
  const [range, setRange] = useState('week')
  const [showChart, setShowChart] = useState(false)
  const [selected, setSelected] = useState(null)

  const { data: analytics } = useQuery({
    queryKey: ['analytics', range],
    queryFn: () => api.analytics.get(range),
  })

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['events', filter],
    queryFn: () =>
      api.events.list({
        limit: 120,
        unread_only: filter === 'unread',
        type: filter !== 'all' && filter !== 'unread' ? filter : 'all',
      }),
  })

  const events = data?.events || []
  const unreadCount = data?.unread_count || 0

  const handleMarkAll = async (archive = false) => {
    try {
      await api.events.markRead(null, archive)
      queryClient.invalidateQueries({ queryKey: ['events'] })
      pushToast({
        title: archive ? 'Events archived' : 'All notifications marked read',
        severity: 'success',
      })
    } catch (err) {
      pushToast({ title: 'Action failed', detail: err.message, severity: 'error' })
    }
  }

  const openEvent = async (ev) => {
    setSelected(ev)
    if (!ev.read) {
      await api.events.markRead([ev.id], false)
      queryClient.invalidateQueries({ queryKey: ['events'] })
    }
  }

  const exportCsv = () => {
    if (!analytics) return
    const rows = [
      ['Date/Label', 'Total Runs', 'Completed', 'Failed', 'Avg Latency (ms)'],
      ...(analytics.daily_series || []).map((d) => [
        d.date || d.label,
        d.total,
        d.completed,
        d.failed,
        d.avg_latency_ms,
      ]),
    ]
    const csv = rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `autopilot-history-${range}.csv`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    pushToast({ title: `Exported ${range} CSV`, severity: 'success' })
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Activity</h1>
          <p className="text-xs text-white/60 mt-0.5 tabular-nums">
            Live run summary and recent notifications · {unreadCount} unread
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            layoutId="act-range-seg"
            value={range}
            onChange={setRange}
            options={[
              { value: 'today', label: 'Today' },
              { value: 'week', label: 'Week' },
              { value: 'month', label: 'Month' },
              { value: 'quarter', label: 'Quarter' },
            ]}
          />
          <GlassButton size="xs" variant="secondary" onClick={() => setShowChart(!showChart)}>
            <BarChart3 className="h-3.5 w-3.5" />
            {showChart ? 'Hide Chart' : 'History Chart'}
          </GlassButton>
          <GlassButton size="xs" variant="secondary" onClick={exportCsv} disabled={!analytics}>
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </GlassButton>
        </div>
      </div>

      {/* Top Summary Numbers */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <GlassCard>
          <div className="text-[11px] text-white/55">Total Runs</div>
          <div className="text-2xl font-semibold text-white tabular-nums mt-0.5">
            {analytics?.total_tasks ?? 0}
          </div>
        </GlassCard>
        <GlassCard>
          <div className="text-[11px] text-white/55">Success Rate</div>
          <div className="text-2xl font-semibold text-emerald-300 tabular-nums mt-0.5">
            {Math.round((analytics?.success_rate || 0) * 100)}%
          </div>
        </GlassCard>
        <GlassCard>
          <div className="text-[11px] text-white/55">Average Latency</div>
          <div className="text-2xl font-semibold text-white tabular-nums mt-0.5">
            {analytics?.avg_latency_ms ?? 0} ms
          </div>
        </GlassCard>
        <GlassCard>
          <div className="text-[11px] text-white/55">Unread Events</div>
          <div className="text-2xl font-semibold text-white tabular-nums mt-0.5">{unreadCount}</div>
        </GlassCard>
      </div>

      {showChart && (
        <GlassCard className="space-y-2">
          <div className="text-xs font-semibold text-white/80">Run History ({range})</div>
          <Suspense fallback={<Skeleton className="h-52" />}>
            <HistoryChart data={analytics?.daily_series || []} />
          </Suspense>
        </GlassCard>
      )}

      {/* Event Filter & Bulk Actions */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilter(f.id)}
              className={`rounded-full px-3 py-1 text-xs font-medium border transition ${
                filter === f.id
                  ? 'bg-accent text-white border-white/25'
                  : 'bg-white/[0.06] text-white/70 hover:text-white border-white/[0.10]'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <GlassButton size="xs" variant="secondary" onClick={() => handleMarkAll(false)} disabled={unreadCount === 0}>
            <CheckCheck className="h-3.5 w-3.5" />
            Mark All Read
          </GlassButton>
          <GlassButton size="xs" variant="ghost" onClick={() => handleMarkAll(true)} disabled={events.length === 0}>
            <Archive className="h-3.5 w-3.5" />
            Archive Read
          </GlassButton>
        </div>
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      {/* Event List + Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-[var(--grid-gap)]">
        <GlassCard className="lg:col-span-7 p-3 max-h-[480px] overflow-y-auto glass-scroll space-y-1.5">
          {isLoading ? (
            <Skeleton className="h-20" />
          ) : events.length === 0 ? (
            <EmptyState
              icon={Bell}
              title="No notifications"
              description="Events appear here as chats, workflows, and schedules run."
            />
          ) : (
            events.map((ev) => (
              <button
                key={ev.id}
                type="button"
                onClick={() => openEvent(ev)}
                className={`w-full text-left rounded-2xl border p-3 transition flex items-start justify-between gap-2 ${
                  selected?.id === ev.id
                    ? 'bg-white/[0.14] border-white/30'
                    : 'bg-white/[0.04] hover:bg-white/[0.09] border-white/[0.08]'
                }`}
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    {!ev.read && <span className="h-2 w-2 rounded-full bg-accent shrink-0" />}
                    <span className="text-xs font-semibold text-white truncate">{ev.title}</span>
                  </div>
                  {ev.message && <p className="text-[11px] text-white/60 truncate">{ev.message}</p>}
                  <div className="text-[10px] text-white/45 tabular-nums">
                    {ev.type} · {new Date(ev.created_at).toLocaleString()}
                  </div>
                </div>
                <Badge
                  tone={
                    ev.severity === 'success'
                      ? 'success'
                      : ev.severity === 'error'
                      ? 'danger'
                      : ev.severity === 'warning'
                      ? 'warning'
                      : 'neutral'
                  }
                >
                  {ev.severity}
                </Badge>
              </button>
            ))
          )}
        </GlassCard>

        <GlassCard className="lg:col-span-5 flex flex-col justify-between min-h-[240px]">
          {!selected ? (
            <div className="h-full flex flex-col items-center justify-center text-center text-xs text-white/50 py-10">
              Select an event to view details and open the related run.
            </div>
          ) : (
            <div className="space-y-4">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <Badge tone="accent">{selected.type}</Badge>
                  <span className="text-[11px] text-white/50 tabular-nums">
                    {new Date(selected.created_at).toLocaleString()}
                  </span>
                </div>
                <h2 className="text-base font-semibold text-white mt-2">{selected.title}</h2>
                {selected.message && (
                  <p className="text-xs text-white/75 mt-1 whitespace-pre-wrap">{selected.message}</p>
                )}
              </div>

              {selected.metadata && Object.keys(selected.metadata).length > 0 && (
                <pre className="rounded-2xl bg-black/40 border border-white/[0.1] p-3 text-[11px] font-mono text-white/80 overflow-x-auto max-h-52">
                  {JSON.stringify(selected.metadata, null, 2)}
                </pre>
              )}

              <div className="flex flex-wrap gap-2 pt-2">
                {selected.task_id && (
                  <GlassButton
                    size="sm"
                    variant="primary"
                    onClick={() => navigate(`/automations?tab=history&inspect=${encodeURIComponent(selected.task_id)}`)}
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Inspect Run
                  </GlassButton>
                )}
                {selected.workflow_id && (
                  <GlassButton
                    size="sm"
                    variant="primary"
                    onClick={() => navigate(`/automations?tab=workflows&id=${encodeURIComponent(selected.workflow_id)}`)}
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open Workflow
                  </GlassButton>
                )}
                {selected.type?.startsWith('provider.') && (
                  <GlassButton size="sm" variant="secondary" onClick={() => navigate('/settings?tab=models')}>
                    Open Models
                  </GlassButton>
                )}
              </div>
            </div>
          )}
        </GlassCard>
      </div>
    </PageTransition>
  )
}
