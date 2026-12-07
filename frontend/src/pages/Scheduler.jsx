import React, { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarClock, Plus, Play, Pause, Trash2, ChevronLeft, ChevronRight } from 'lucide-react'
import { api } from '../services/api'
import { useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import {
  Badge,
  Drawer,
  ErrorBanner,
  GlassButton,
  GlassCard,
  Segmented,
  Skeleton,
} from '../components/glass/GlassControls'

const ALL_DAYS = [
  { key: 'mon', idx: 1, label: 'Mon' },
  { key: 'tue', idx: 2, label: 'Tue' },
  { key: 'wed', idx: 3, label: 'Wed' },
  { key: 'thu', idx: 4, label: 'Thu' },
  { key: 'fri', idx: 5, label: 'Fri' },
  { key: 'sat', idx: 6, label: 'Sat' },
  { key: 'sun', idx: 0, label: 'Sun' },
]

const HOURS = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]

function getSlotForJob(job) {
  const cfg = job.trigger_config || {}
  if (job.trigger_type === 'cron') {
    const hour = Number(cfg.hour ?? 9)
    const dow = String(cfg.day_of_week || 'mon-fri').toLowerCase()
    const days = []
    if (dow === '*' || dow.includes('mon-sun')) {
      days.push(0, 1, 2, 3, 4, 5, 6)
    } else if (dow === 'mon-fri') {
      days.push(1, 2, 3, 4, 5)
    } else {
      ALL_DAYS.forEach((d) => {
        if (dow.includes(d.key)) days.push(d.idx)
      })
    }
    return { hour: Math.min(20, Math.max(8, Number.isNaN(hour) ? 9 : hour)), days: days.length ? days : [1] }
  }
  if (job.next_run_time) {
    const d = new Date(job.next_run_time)
    if (!Number.isNaN(d.getTime())) {
      return { hour: Math.min(20, Math.max(8, d.getHours())), days: [d.getDay()] }
    }
  }
  return { hour: 10, days: [1, 3, 5] }
}

export default function Scheduler({ embedded = false }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)

  const [weekMode, setWeekMode] = useState('weekdays')
  const [weekOffset, setWeekOffset] = useState(0)
  const [inspectJob, setInspectJob] = useState(null)
  const [newOpen, setNewOpen] = useState(false)
  const [draggedId, setDraggedId] = useState(null)

  const [form, setForm] = useState({
    name: '',
    trigger_type: 'cron',
    hour: '9',
    minute: '0',
    day_of_week: 'mon',
    interval_minutes: '60',
    action: 'current_datetime',
    paramsJson: '{}',
  })

  useEffect(() => {
    if (searchParams.get('new')) {
      setNewOpen(true)
      const next = new URLSearchParams(searchParams)
      next.delete('new')
      setSearchParams(next, { replace: true })
    }
  }, [searchParams, setSearchParams])

  const { data: schedules = [], isLoading, error, refetch } = useQuery({
    queryKey: ['schedules'],
    queryFn: () => api.schedules.list(),
  })

  const { data: runs = [], refetch: refetchRuns } = useQuery({
    queryKey: ['schedule-runs'],
    queryFn: () => api.schedules.runs(),
  })

  const { data: tools = [] } = useQuery({
    queryKey: ['tools'],
    queryFn: () => api.tools.list(),
  })

  const { data: workflows = [] } = useQuery({
    queryKey: ['workflows'],
    queryFn: () => api.workflows.list(),
  })

  const visibleDays = useMemo(
    () => (weekMode === 'weekdays' ? ALL_DAYS.slice(0, 5) : ALL_DAYS),
    [weekMode]
  )

  const createSchedule = async (e) => {
    e.preventDefault()
    try {
      const trigger_config =
        form.trigger_type === 'cron'
          ? { hour: Number(form.hour), minute: Number(form.minute), day_of_week: form.day_of_week }
          : { minutes: Number(form.interval_minutes || 60) }
      const action_params = form.paramsJson.trim() ? JSON.parse(form.paramsJson) : {}
      await api.schedules.create({
        name: form.name.trim(),
        trigger_type: form.trigger_type,
        trigger_config,
        action: form.action,
        action_params,
      })
      setNewOpen(false)
      setForm({ ...form, name: '' })
      await refetch()
      pushToast({ title: 'Schedule created', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Create schedule failed', detail: err.message, severity: 'error' })
    }
  }

  const handleDropSlot = async (dayKey, hour) => {
    if (!draggedId) return
    const job = schedules.find((s) => String(s.id) === String(draggedId))
    setDraggedId(null)
    if (!job) return
    try {
      await api.schedules.update(job.id, {
        trigger_type: 'cron',
        trigger_config: {
          ...(job.trigger_config || {}),
          hour,
          minute: Number(job.trigger_config?.minute ?? 0),
          day_of_week: dayKey,
        },
      })
      await refetch()
      pushToast({ title: `Rescheduled "${job.name}" to ${dayKey.toUpperCase()} ${hour}:00`, severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Reschedule failed', detail: err.message, severity: 'error' })
    }
  }

  const handleRunNow = async (job) => {
    try {
      const res = await api.schedules.runNow(job.id)
      await refetchRuns()
      await refetch()
      pushToast({
        title: res.ok ? `Executed "${job.name}"` : `Run failed: ${res.error}`,
        severity: res.ok ? 'success' : 'error',
      })
    } catch (err) {
      pushToast({ title: 'Run now failed', detail: err.message, severity: 'error' })
    }
  }

  const handleToggle = async (job) => {
    try {
      const updated = await api.schedules.toggle(job.id, !job.is_active)
      setInspectJob(updated)
      await refetch()
      pushToast({ title: `${job.name} ${updated.is_active ? 'resumed' : 'paused'}`, severity: 'info' })
    } catch (err) {
      pushToast({ title: 'Toggle failed', detail: err.message, severity: 'error' })
    }
  }

  const handleDelete = async (job) => {
    try {
      await api.schedules.remove(job.id)
      setInspectJob(null)
      await refetch()
      pushToast({ title: 'Schedule removed', severity: 'info' })
    } catch (err) {
      pushToast({ title: 'Delete failed', detail: err.message, severity: 'error' })
    }
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {!embedded ? (
          <div>
            <h1 className="text-xl font-semibold text-white">Schedules</h1>
            <p className="text-xs text-white/60 mt-0.5">
              Drag blocks to reschedule · APScheduler backed in SQLite ({schedules.length} jobs)
            </p>
          </div>
        ) : (
          <div className="text-xs text-white/60">Drag blocks to reschedule · {schedules.length} job(s)</div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center rounded-full bg-white/[0.08] border border-white/[0.12] p-0.5">
            <button
              type="button"
              aria-label="Previous week"
              onClick={() => setWeekOffset((w) => w - 1)}
              className="p-1.5 text-white/70 hover:text-white"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setWeekOffset(0)}
              className="px-2.5 text-xs font-medium text-white"
            >
              {weekOffset === 0 ? 'This Week' : `Week ${weekOffset > 0 ? `+${weekOffset}` : weekOffset}`}
            </button>
            <button
              type="button"
              aria-label="Next week"
              onClick={() => setWeekOffset((w) => w + 1)}
              className="p-1.5 text-white/70 hover:text-white"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          <Segmented
            layoutId="sched-week-seg"
            value={weekMode}
            onChange={setWeekMode}
            options={[
              { value: 'weekdays', label: 'Mon–Fri' },
              { value: 'full', label: 'Mon–Sun' },
            ]}
          />

          <GlassButton size="sm" variant="primary" onClick={() => setNewOpen(true)}>
            <Plus className="h-3.5 w-3.5" />
            New Schedule
          </GlassButton>
        </div>
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-[var(--grid-gap)]">
        {/* Weekly Interactive Time-Slot Grid */}
        <GlassCard className="xl:col-span-9 p-3 overflow-x-auto glass-scroll">
          {isLoading ? (
            <Skeleton className="h-80" />
          ) : (
            <div className="min-w-[600px]">
              {/* Day Headers */}
              <div
                className="grid gap-1.5 pb-2 border-b border-white/[0.1] text-xs font-semibold text-white/75"
                style={{ gridTemplateColumns: `60px repeat(${visibleDays.length}, minmax(0, 1fr))` }}
              >
                <div className="text-[11px] text-white/40 pl-1">Time</div>
                {visibleDays.map((d) => (
                  <div key={d.key} className="text-center">
                    {d.label}
                  </div>
                ))}
              </div>

              {/* Hour Rows */}
              <div className="divide-y divide-white/[0.06] mt-1">
                {HOURS.map((hr) => (
                  <div
                    key={hr}
                    className="grid gap-1.5 min-h-[42px] items-stretch py-0.5"
                    style={{ gridTemplateColumns: `60px repeat(${visibleDays.length}, minmax(0, 1fr))` }}
                  >
                    <div className="text-[10px] font-mono text-white/45 tabular-nums flex items-center pl-1">
                      {String(hr).padStart(2, '0')}:00
                    </div>
                    {visibleDays.map((d) => {
                      const matchingJobs = schedules.filter((job) => {
                        const slot = getSlotForJob(job)
                        return slot.hour === hr && slot.days.includes(d.idx)
                      })
                      return (
                        <div
                          key={`${hr}-${d.key}`}
                          onDragOver={(e) => e.preventDefault()}
                          onDrop={() => handleDropSlot(d.key, hr)}
                          className="rounded-xl bg-white/[0.02] hover:bg-white/[0.06] transition p-0.5 flex flex-col gap-1"
                        >
                          {matchingJobs.map((job) => (
                            <button
                              key={job.id}
                              type="button"
                              draggable
                              onDragStart={() => setDraggedId(job.id)}
                              onClick={() => setInspectJob(job)}
                              className={`w-full text-left rounded-lg px-2 py-1 text-[11px] font-medium truncate border transition ${
                                job.is_active
                                  ? 'bg-accent/25 border-accent/50 text-white hover:bg-accent/35'
                                  : 'bg-white/[0.06] border-white/[0.12] text-white/50'
                              }`}
                            >
                              {job.name}
                            </button>
                          ))}
                        </div>
                      )
                    })}
                  </div>
                ))}
              </div>
            </div>
          )}
        </GlassCard>

        {/* Right: Configured Jobs + Run History */}
        <GlassCard className="xl:col-span-3 flex flex-col gap-4">
          <div>
            <h2 className="text-sm font-semibold text-white mb-2 flex items-center gap-1.5">
              <CalendarClock className="h-4 w-4 text-accent" />
              All Jobs
            </h2>
            {schedules.length === 0 ? (
              <p className="text-xs text-white/50 py-3">No scheduled jobs configured.</p>
            ) : (
              <div className="space-y-1.5 max-h-56 overflow-y-auto glass-scroll">
                {schedules.map((j) => (
                  <button
                    key={j.id}
                    type="button"
                    onClick={() => setInspectJob(j)}
                    className="w-full text-left rounded-xl bg-white/[0.05] hover:bg-white/[0.10] border border-white/[0.1] px-2.5 py-2 transition flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-white truncate">{j.name}</div>
                      <div className="text-[10px] font-mono text-white/50 truncate">{j.action}</div>
                    </div>
                    <Badge tone={j.is_active ? 'success' : 'neutral'}>
                      {j.is_active ? 'active' : 'paused'}
                    </Badge>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="pt-2 border-t border-white/[0.1]">
            <h2 className="text-sm font-semibold text-white mb-2">Recent Run Log</h2>
            {runs.length === 0 ? (
              <p className="text-xs text-white/50">No runs recorded yet.</p>
            ) : (
              <div className="space-y-1.5 max-h-48 overflow-y-auto glass-scroll">
                {runs.slice(0, 10).map((r) => (
                  <div key={r.id} className="rounded-xl bg-white/[0.04] border border-white/[0.08] px-2.5 py-1.5 text-[11px]">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-medium text-white truncate">{r.job_name || r.job_id}</span>
                      <Badge tone={r.status === 'completed' ? 'success' : 'danger'}>{r.status}</Badge>
                    </div>
                    <div className="text-[10px] text-white/50 tabular-nums">{r.duration_ms}ms</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </GlassCard>
      </div>

      {/* Inspect / Run / Pause / Delete Job Drawer */}
      <Drawer
        open={Boolean(inspectJob)}
        onClose={() => setInspectJob(null)}
        title={inspectJob?.name || 'Schedule Details'}
        subtitle={inspectJob ? `${inspectJob.trigger_type} · ${inspectJob.action}` : ''}
      >
        {inspectJob && (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <Badge tone={inspectJob.is_active ? 'success' : 'warning'}>
                {inspectJob.is_active ? 'Active' : 'Paused'}
              </Badge>
              <Badge tone="neutral">{inspectJob.trigger_type}</Badge>
            </div>
            <div className="rounded-2xl bg-white/[0.05] border border-white/[0.1] p-3 text-xs space-y-1">
              <div className="text-white/60">Action target: <span className="font-mono text-white">{inspectJob.action}</span></div>
              <div className="text-white/60">
                Config: <span className="font-mono text-white">{JSON.stringify(inspectJob.trigger_config)}</span>
              </div>
              {inspectJob.next_run_time && (
                <div className="text-white/60">
                  Next run: <span className="tabular-nums text-white">{new Date(inspectJob.next_run_time).toLocaleString()}</span>
                </div>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <GlassButton size="sm" variant="primary" onClick={() => handleRunNow(inspectJob)}>
                <Play className="h-3.5 w-3.5" />
                Run Now
              </GlassButton>
              <GlassButton size="sm" variant="secondary" onClick={() => handleToggle(inspectJob)}>
                {inspectJob.is_active ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {inspectJob.is_active ? 'Pause' : 'Resume'}
              </GlassButton>
              <GlassButton size="sm" variant="danger" onClick={() => handleDelete(inspectJob)}>
                <Trash2 className="h-3.5 w-3.5" />
                Delete
              </GlassButton>
            </div>
          </div>
        )}
      </Drawer>

      {/* New Schedule Drawer */}
      <Drawer open={newOpen} onClose={() => setNewOpen(false)} title="Create Schedule">
        <form onSubmit={createSchedule} className="space-y-3.5">
          <div>
            <label className="block text-xs text-white/70 mb-1" htmlFor="sched-name">Name</label>
            <input
              id="sched-name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Morning Telemetry Check"
              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.16] px-3 py-2 text-xs text-white"
            />
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label className="block text-xs text-white/70 mb-1">Trigger Type</label>
              <select
                value={form.trigger_type}
                onChange={(e) => setForm({ ...form, trigger_type: e.target.value })}
                className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-2 text-xs text-white"
              >
                <option value="cron" className="bg-[#231f1d]">Cron (Weekly/Daily)</option>
                <option value="interval" className="bg-[#231f1d]">Interval (Minutes)</option>
              </select>
            </div>

            {form.trigger_type === 'cron' ? (
              <div>
                <label className="block text-xs text-white/70 mb-1">Day(s)</label>
                <select
                  value={form.day_of_week}
                  onChange={(e) => setForm({ ...form, day_of_week: e.target.value })}
                  className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-2 text-xs text-white"
                >
                  <option value="mon" className="bg-[#231f1d]">Monday</option>
                  <option value="tue" className="bg-[#231f1d]">Tuesday</option>
                  <option value="wed" className="bg-[#231f1d]">Wednesday</option>
                  <option value="thu" className="bg-[#231f1d]">Thursday</option>
                  <option value="fri" className="bg-[#231f1d]">Friday</option>
                  <option value="mon-fri" className="bg-[#231f1d]">Weekdays (Mon–Fri)</option>
                  <option value="*" className="bg-[#231f1d]">Every Day</option>
                </select>
              </div>
            ) : (
              <div>
                <label className="block text-xs text-white/70 mb-1">Every N Minutes</label>
                <input
                  type="number"
                  min={1}
                  value={form.interval_minutes}
                  onChange={(e) => setForm({ ...form, interval_minutes: e.target.value })}
                  className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white"
                />
              </div>
            )}
          </div>

          {form.trigger_type === 'cron' && (
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs text-white/70 mb-1">Hour (0-23)</label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={form.hour}
                  onChange={(e) => setForm({ ...form, hour: e.target.value })}
                  className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-white/70 mb-1">Minute</label>
                <input
                  type="number"
                  min={0}
                  max={59}
                  value={form.minute}
                  onChange={(e) => setForm({ ...form, minute: e.target.value })}
                  className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs text-white/70 mb-1">Action (Tool or Saved Workflow)</label>
            <select
              value={form.action}
              onChange={(e) => setForm({ ...form, action: e.target.value })}
              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-2 text-xs text-white font-mono"
            >
              <optgroup label="Registered Tools" className="bg-[#231f1d]">
                {tools.map((t) => (
                  <option key={t.name} value={t.name} className="bg-[#231f1d]">
                    {t.name}
                  </option>
                ))}
              </optgroup>
              {workflows.length > 0 && (
                <optgroup label="Workflows" className="bg-[#231f1d]">
                  {workflows.map((w) => (
                    <option key={w.id} value={`workflow:${w.id}`} className="bg-[#231f1d]">
                      workflow:{w.name}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </div>

          <div>
            <label className="block text-xs text-white/70 mb-1">Action Parameters (JSON)</label>
            <textarea
              rows={3}
              value={form.paramsJson}
              onChange={(e) => setForm({ ...form, paramsJson: e.target.value })}
              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] p-2.5 text-xs font-mono text-white"
            />
          </div>

          <div className="flex justify-end gap-2">
            <GlassButton variant="ghost" onClick={() => setNewOpen(false)}>Cancel</GlassButton>
            <GlassButton type="submit" variant="primary" disabled={!form.name.trim()}>Save Schedule</GlassButton>
          </div>
        </form>
      </Drawer>
    </PageTransition>
  )
}
