import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import {
  Search,
  Plus,
  LayoutGrid,
  List,
  RefreshCw,
  Trash2,
  Square,
  CheckCircle2,
  XCircle,
  Clock,
  Ban,
} from 'lucide-react'
import { api } from '../services/api'
import { useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import {
  Badge,
  Drawer,
  EmptyState,
  ErrorBanner,
  GlassButton,
  GlassCard,
  Segmented,
  Skeleton,
} from '../components/glass/GlassControls'
import { CollapsibleTrace, MarkdownAnswer } from '../components/glass/ChatTracePanel'

const COLUMNS = [
  { id: 'active', label: 'Running / Queued', statuses: ['pending', 'running'], tone: 'info', icon: Clock },
  { id: 'completed', label: 'Completed', statuses: ['completed'], tone: 'success', icon: CheckCircle2 },
  { id: 'failed', label: 'Failed', statuses: ['failed'], tone: 'danger', icon: XCircle },
  { id: 'cancelled', label: 'Cancelled', statuses: ['cancelled'], tone: 'warning', icon: Ban },
]

export default function Tasks({ embedded = false }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)

  const clearParam = (...keys) => {
    const next = new URLSearchParams(searchParams)
    keys.forEach((k) => next.delete(k))
    setSearchParams(next, { replace: true })
  }

  const [view, setView] = useState('board')
  const [rawSearch, setRawSearch] = useState('')
  const [search, setSearch] = useState('')
  const [inspectId, setInspectId] = useState(null)
  const [newOpen, setNewOpen] = useState(false)
  const [newPrompt, setNewPrompt] = useState('')
  const [creating, setCreating] = useState(false)
  const [acting, setActing] = useState(false)

  const listParentRef = useRef(null)

  useEffect(() => {
    const timer = setTimeout(() => setSearch(rawSearch.trim().toLowerCase()), 200)
    return () => clearTimeout(timer)
  }, [rawSearch])

  useEffect(() => {
    const ins = searchParams.get('inspect')
    const wantNew = searchParams.get('new')
    if (ins) setInspectId(ins)
    if (wantNew) setNewOpen(true)
  }, [searchParams])

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['tasks', 'board'],
    queryFn: () => api.tasks.list(200, 0),
  })

  const { data: inspectedTask, isLoading: inspectLoading } = useQuery({
    queryKey: ['task-detail', inspectId],
    queryFn: () => api.tasks.get(inspectId),
    enabled: Boolean(inspectId),
  })

  const tasks = useMemo(() => {
    const all = data?.tasks || []
    if (!search) return all
    return all.filter(
      (t) =>
        (t.request || t.query || '').toLowerCase().includes(search) ||
        (t.status || '').toLowerCase().includes(search) ||
        t.id.toLowerCase().includes(search)
    )
  }, [data, search])

  const rowVirtualizer = useVirtualizer({
    count: tasks.length,
    getScrollElement: () => listParentRef.current,
    estimateSize: () => 56,
    overscan: 8,
  })

  const handleCreateTask = async (e) => {
    e.preventDefault()
    if (!newPrompt.trim() || creating) return
    setCreating(true)
    try {
      const res = await api.tasks.execute({ request: newPrompt.trim(), async_mode: false })
      setNewPrompt('')
      setNewOpen(false)
      clearParam('new')
      await refetch()
      setInspectId(res.task_id)
      pushToast({ title: 'Task executed', severity: res.status === 'completed' ? 'success' : 'error' })
    } catch (err) {
      pushToast({ title: 'Task failed', detail: err.message, severity: 'error' })
    } finally {
      setCreating(false)
    }
  }

  const handleRerun = async (taskId) => {
    setActing(true)
    try {
      const res = await api.tasks.rerun(taskId, false)
      await refetch()
      setInspectId(res.task_id)
      pushToast({ title: 'Task re-run complete', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Re-run failed', detail: err.message, severity: 'error' })
    } finally {
      setActing(false)
    }
  }

  const handleCancel = async (taskId) => {
    setActing(true)
    try {
      await api.tasks.cancel(taskId)
      await refetch()
      queryClient.invalidateQueries({ queryKey: ['task-detail', taskId] })
      pushToast({ title: 'Task cancelled', severity: 'warning' })
    } catch (err) {
      pushToast({ title: 'Cancel failed', detail: err.message, severity: 'error' })
    } finally {
      setActing(false)
    }
  }

  const handleDelete = async (taskId) => {
    setActing(true)
    try {
      await api.tasks.remove(taskId)
      setInspectId(null)
      await refetch()
      pushToast({ title: 'Task deleted', severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Delete failed', detail: err.message, severity: 'error' })
    } finally {
      setActing(false)
    }
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {!embedded ? (
          <div>
            <h1 className="text-xl font-semibold text-white">History</h1>
            <p className="text-xs text-white/60 mt-0.5 tabular-nums">
              {tasks.length} recorded run(s) across Kanban columns &amp; trace inspector
            </p>
          </div>
        ) : (
          <div className="text-xs text-white/60 tabular-nums">{tasks.length} recorded run(s)</div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-full bg-white/[0.08] border border-white/[0.14] px-3 py-1.5">
            <Search className="h-3.5 w-3.5 text-white/45" />
            <input
              type="text"
              value={rawSearch}
              onChange={(e) => setRawSearch(e.target.value)}
              placeholder="Filter tasks..."
              aria-label="Filter tasks"
              className="bg-transparent text-xs text-white placeholder:text-white/45 focus:outline-none w-36 sm:w-48"
            />
          </div>

          <Segmented
            layoutId="tasks-view-seg"
            value={view}
            onChange={setView}
            options={[
              { value: 'board', label: <><LayoutGrid className="h-3 w-3" /> Board</> },
              { value: 'list', label: <><List className="h-3 w-3" /> List</> },
            ]}
          />

          <GlassButton variant="primary" size="sm" onClick={() => setNewOpen(true)}>
            <Plus className="h-3.5 w-3.5" />
            New Task
          </GlassButton>
        </div>
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
        </div>
      ) : tasks.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title="No tasks match"
          description="Create a new task or run prompts from Overview / Chat to see execution cards here."
          action={
            <GlassButton size="sm" variant="primary" onClick={() => setNewOpen(true)}>
              <Plus className="h-3.5 w-3.5" />
              Create First Task
            </GlassButton>
          }
        />
      ) : view === 'board' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 items-start">
          {COLUMNS.map((col) => {
            const CIcon = col.icon
            const colItems = tasks.filter((t) => col.statuses.includes(t.status || 'completed'))
            return (
              <GlassCard key={col.id} className="p-3.5 space-y-2.5">
                <div className="flex items-center justify-between px-1">
                  <div className="flex items-center gap-2 text-xs font-semibold text-white">
                    <CIcon className="h-3.5 w-3.5 text-white/75" />
                    <span>{col.label}</span>
                  </div>
                  <Badge tone={col.tone}>{colItems.length}</Badge>
                </div>

                <div className="space-y-2 max-h-[540px] overflow-y-auto glass-scroll pr-0.5">
                  {colItems.length === 0 ? (
                    <div className="rounded-2xl border border-dashed border-white/[0.12] py-6 text-center text-[11px] text-white/40">
                      Empty
                    </div>
                  ) : (
                    colItems.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setInspectId(t.id)}
                        className="w-full text-left rounded-2xl bg-white/[0.06] hover:bg-white/[0.12] border border-white/[0.12] p-3 transition space-y-1.5"
                      >
                        <div className="text-xs font-medium text-white line-clamp-2">
                          {t.request || t.query}
                        </div>
                        <div className="flex items-center justify-between text-[10px] text-white/50 tabular-nums">
                          <span>{t.tool_calls_count || 0} tools</span>
                          <span>{t.created_at ? new Date(t.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}</span>
                        </div>
                      </button>
                    ))
                  )}
                </div>
              </GlassCard>
            )
          })}
        </div>
      ) : (
        <GlassCard className="p-0 overflow-hidden">
          <div className="grid grid-cols-12 gap-2 px-4 py-2.5 text-[11px] font-semibold text-white/55 border-b border-white/[0.1]">
            <div className="col-span-6">Request</div>
            <div className="col-span-2">Status</div>
            <div className="col-span-2">Tools</div>
            <div className="col-span-2 text-right">Created</div>
          </div>
          <div ref={listParentRef} className="h-[480px] overflow-y-auto glass-scroll relative">
            <div style={{ height: rowVirtualizer.getTotalSize(), position: 'relative' }}>
              {rowVirtualizer.getVirtualItems().map((vRow) => {
                const t = tasks[vRow.index]
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setInspectId(t.id)}
                    style={{
                      position: 'absolute',
                      top: 0,
                      left: 0,
                      width: '100%',
                      transform: `translateY(${vRow.start}px)`,
                      height: vRow.size,
                    }}
                    className="grid grid-cols-12 gap-2 items-center px-4 text-left border-b border-white/[0.06] hover:bg-white/[0.07] transition text-xs"
                  >
                    <div className="col-span-6 text-white truncate font-medium">{t.request || t.query}</div>
                    <div className="col-span-2">
                      <Badge
                        tone={
                          t.status === 'completed'
                            ? 'success'
                            : t.status === 'failed'
                            ? 'danger'
                            : t.status === 'cancelled'
                            ? 'warning'
                            : 'info'
                        }
                      >
                        {t.status}
                      </Badge>
                    </div>
                    <div className="col-span-2 text-white/60 tabular-nums">{t.tool_calls_count || 0}</div>
                    <div className="col-span-2 text-right text-white/50 tabular-nums text-[11px]">
                      {t.created_at ? new Date(t.created_at).toLocaleDateString() : ''}
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        </GlassCard>
      )}

      {/* Inspector Drawer */}
      <Drawer
        open={Boolean(inspectId)}
        onClose={() => {
          setInspectId(null)
          clearParam('inspect')
        }}
        title={inspectedTask?.request || inspectedTask?.query || 'Task Details'}
        subtitle={inspectedTask ? `ID: ${inspectedTask.id}` : ''}
        actions={
          inspectedTask && (
            <div className="flex items-center gap-1.5">
              {(inspectedTask.status === 'running' || inspectedTask.status === 'pending') && (
                <GlassButton
                  size="xs"
                  variant="danger"
                  loading={acting}
                  onClick={() => handleCancel(inspectedTask.id)}
                >
                  <Square className="h-3 w-3 fill-current" />
                  Cancel
                </GlassButton>
              )}
              <GlassButton
                size="xs"
                variant="secondary"
                loading={acting}
                onClick={() => handleRerun(inspectedTask.id)}
              >
                <RefreshCw className="h-3 w-3" />
                Re-run
              </GlassButton>
              <GlassButton
                size="xs"
                variant="danger"
                loading={acting}
                aria-label="Delete task"
                onClick={() => handleDelete(inspectedTask.id)}
              >
                <Trash2 className="h-3 w-3" />
              </GlassButton>
            </div>
          )
        }
      >
        {inspectLoading || !inspectedTask ? (
          <div className="space-y-3">
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-32" />
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <Badge
                tone={
                  inspectedTask.status === 'completed'
                    ? 'success'
                    : inspectedTask.status === 'failed'
                    ? 'danger'
                    : inspectedTask.status === 'cancelled'
                    ? 'warning'
                    : 'info'
                }
              >
                {inspectedTask.status}
              </Badge>
              <Badge tone="neutral">{inspectedTask.tool_calls_count || 0} tools</Badge>
              {inspectedTask.llm_trace?.provider && (
                <Badge tone="accent">{inspectedTask.llm_trace.provider}</Badge>
              )}
            </div>

            {inspectedTask.error && (
              <div className="rounded-2xl bg-rose-500/15 border border-rose-400/30 p-3 text-xs text-rose-200">
                {inspectedTask.error}
              </div>
            )}

            <div className="rounded-2xl bg-white/[0.05] border border-white/[0.1] p-4">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-white/45 mb-2">
                Answer
              </div>
              <MarkdownAnswer content={inspectedTask.answer || inspectedTask.final_llm_answer || 'No textual output.'} />
            </div>

            <CollapsibleTrace
              trace={inspectedTask.trace || []}
              dag={inspectedTask.dag}
              llmTrace={inspectedTask.llm_trace || inspectedTask.llm_trace_json}
              defaultOpen
            />
          </div>
        )}
      </Drawer>

      {/* New Task Drawer */}
      <Drawer
        open={newOpen}
        onClose={() => {
          setNewOpen(false)
          setSearchParams({}, { replace: true })
        }}
        title="Run New Task"
        subtitle="Executes via multi-provider LLM router or deterministic DAG"
      >
        <form onSubmit={handleCreateTask} className="space-y-4">
          <div>
            <label htmlFor="new-task-prompt" className="block text-xs font-medium text-white/75 mb-1.5">
              Task Prompt
            </label>
            <textarea
              id="new-task-prompt"
              rows={4}
              value={newPrompt}
              onChange={(e) => setNewPrompt(e.target.value)}
              placeholder="e.g., What is the current system date, or list workspace files..."
              className="w-full rounded-2xl bg-white/[0.08] border border-white/[0.16] p-3 text-sm text-white placeholder:text-white/40 focus:outline-none focus:border-accent"
            />
          </div>
          <div className="flex justify-end gap-2">
            <GlassButton variant="ghost" onClick={() => setNewOpen(false)}>
              Cancel
            </GlassButton>
            <GlassButton type="submit" variant="primary" loading={creating} disabled={!newPrompt.trim()}>
              Execute Task
            </GlassButton>
          </div>
        </form>
      </Drawer>
    </PageTransition>
  )
}
