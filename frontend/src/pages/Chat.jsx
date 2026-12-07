import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Send,
  Paperclip,
  Plus,
  Square,
  Bot,
  User,
  X,
  CheckCircle2,
  XCircle,
  Clock,
  Cpu,
  ArrowUpRight,
} from 'lucide-react'
import { api } from '../services/api'
import { subscribeWebSocket } from '../services/ws'
import { useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import { Badge, GlassButton, GlassCard } from '../components/glass/GlassControls'
import { CollapsibleTrace, MarkdownAnswer } from '../components/glass/ChatTracePanel'

const EXAMPLE_PROMPTS = [
  'What is the current date and time?',
  'List files in workspace directory',
  'Search web for Python automation ideas',
]

export default function Chat() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)
  const setLiveRun = useUIStore((s) => s.setLiveRun)
  const clearLiveRun = useUIStore((s) => s.clearLiveRun)

  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [selectedModel, setSelectedModel] = useState('')
  const [attachments, setAttachments] = useState([])
  const [uploading, setUploading] = useState(false)
  const [runningTaskId, setRunningTaskId] = useState(null)

  const wsUnsubRef = useRef(null)
  const pollRef = useRef(null)
  const bottomRef = useRef(null)
  const fileRef = useRef(null)

  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn: () => api.health(),
    staleTime: 15000,
  })
  const { data: providers = [] } = useQuery({
    queryKey: ['providers'],
    queryFn: () => api.providers.list(),
    staleTime: 20000,
  })
  const { data: tasksData } = useQuery({
    queryKey: ['tasks', 'chat-recent'],
    queryFn: () => api.tasks.list(8, 0),
  })

  // Plain human-readable model status chip
  const statusChip = useMemo(() => {
    if (selectedModel) {
      return {
        label: `Model: ${selectedModel}`,
        tone: 'accent',
      }
    }
    if (health?.ollama_alive || health?.ollama) {
      return {
        label: `Model: ${health.model || 'qwen3.5:4b'}, Ollama connected`,
        tone: 'success',
      }
    }
    const cloudOnline = providers.find((p) => p.enabled && p.has_key && p.kind !== 'ollama')
    if (cloudOnline) {
      return {
        label: `Model: ${cloudOnline.model}, ${cloudOnline.display_name} ready`,
        tone: 'success',
      }
    }
    return {
      label: 'Offline mode · fallback tools active',
      tone: 'warning',
    }
  }, [health, providers, selectedModel])

  useEffect(() => {
    const q = searchParams.get('q')
    if (q) {
      setInput(q)
      setSearchParams({}, { replace: true })
    }
  }, [searchParams, setSearchParams])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length])

  useEffect(() => {
    return () => {
      wsUnsubRef.current?.()
      clearInterval(pollRef.current)
    }
  }, [])

  const applyTaskCompletion = (taskId, data) => {
    wsUnsubRef.current?.()
    clearInterval(pollRef.current)
    setRunningTaskId(null)
    clearLiveRun()

    const trace = data.trace || []
    const llmTrace = data.llm_trace || data.llm_trace_json || null
    const content =
      data.answer ||
      data.final_llm_answer ||
      (data.error ? `Error: ${data.error}` : 'Done.')

    setMessages((prev) =>
      prev.map((m) =>
        m.id === taskId
          ? {
              ...m,
              content,
              status: data.status || 'completed',
              trace,
              dag: data.dag || null,
              llmTrace,
              mode: llmTrace?.mode || m.mode || 'task',
            }
          : m
      )
    )
    queryClient.invalidateQueries({ queryKey: ['tasks'] })
    queryClient.invalidateQueries({ queryKey: ['analytics'] })
    queryClient.invalidateQueries({ queryKey: ['events'] })
  }

  const handleUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUploading(true)
    try {
      const up = await api.uploads.send(file, 'chat')
      setAttachments((prev) => [...prev, up])
      pushToast({ title: `Attached ${up.filename}`, severity: 'success' })
    } catch (err) {
      pushToast({ title: 'Upload failed', detail: err.message, severity: 'error' })
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const handleSend = async (e) => {
    e?.preventDefault()
    const raw = input.trim()
    if (!raw || runningTaskId) return

    const attachmentSuffix = attachments.length
      ? `\n\n[Attached files: ${attachments.map((a) => `${a.filename} (${a.path})`).join(', ')}]`
      : ''
    const promptToRun = `${raw}${attachmentSuffix}`

    const userMsgId = `u_${Date.now()}`
    const tempAssistantId = `pending_${Date.now()}`
    setInput('')
    setAttachments([])

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: 'user', content: raw, files: attachments },
      {
        id: tempAssistantId,
        role: 'assistant',
        content: 'Thinking...',
        status: 'running',
        trace: [],
        dag: null,
        llmTrace: null,
        mode: 'task',
      },
    ])

    try {
      const started = await api.tasks.execute({
        request: promptToRun,
        model: selectedModel || undefined,
        async_mode: true,
      })
      const tid = started.task_id
      setRunningTaskId(tid)
      setLiveRun({
        id: tid,
        kind: 'task',
        title: raw.slice(0, 48),
        status: 'running',
        startedAt: Date.now(),
      })

      setMessages((prev) =>
        prev.map((m) => (m.id === tempAssistantId ? { ...m, id: tid } : m))
      )

      if (started.status && started.status !== 'running' && started.status !== 'pending') {
        applyTaskCompletion(tid, started)
        return
      }

      wsUnsubRef.current?.()
      wsUnsubRef.current = subscribeWebSocket(`/ws/tasks/${tid}`, (msg) => {
        if (msg?.event === 'trace' && msg.data) {
          setMessages((prev) =>
            prev.map((m) => (m.id === tid ? { ...m, trace: [...(m.trace || []), msg.data] } : m))
          )
        } else if (['completed', 'failed', 'cancelled'].includes(msg?.event)) {
          applyTaskCompletion(tid, msg)
        } else if (msg?.event === 'replay' && Array.isArray(msg.events)) {
          const doneEv = msg.events.find((x) => ['completed', 'failed', 'cancelled'].includes(x?.event))
          if (doneEv) applyTaskCompletion(tid, doneEv)
        }
      })

      clearInterval(pollRef.current)
      pollRef.current = setInterval(async () => {
        try {
          const fresh = await api.tasks.get(tid)
          if (['completed', 'failed', 'cancelled'].includes(fresh.status)) {
            applyTaskCompletion(tid, fresh)
          }
        } catch {
          // ignore transient poll error
        }
      }, 1500)
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === tempAssistantId ? { ...m, status: 'failed', content: `Error: ${err.message}` } : m
        )
      )
      setRunningTaskId(null)
      clearLiveRun()
      pushToast({ title: 'Message failed', detail: err.message, severity: 'error' })
    }
  }

  const handleStop = async () => {
    if (!runningTaskId) return
    try {
      await api.tasks.cancel(runningTaskId)
      applyTaskCompletion(runningTaskId, { status: 'cancelled', answer: 'Cancelled by user.' })
    } catch (err) {
      pushToast({ title: 'Cancel failed', detail: err.message, severity: 'error' })
    }
  }

  const loadRunIntoChat = (t) => {
    setMessages([
      { id: `${t.id}-u`, role: 'user', content: t.request || t.query || '' },
      {
        id: t.id,
        role: 'assistant',
        content: t.answer || t.error || 'Done.',
        status: t.status,
        trace: t.trace || [],
        dag: t.dag || null,
        llmTrace: t.llm_trace_json || null,
        mode: t.llm_trace_json?.mode || 'task',
      },
    ])
  }

  const recentRuns = (tasksData?.tasks || []).slice(0, 5)

  return (
    <PageTransition className="flex flex-col gap-4 h-full min-h-[560px]">
      {/* Main Chat Panel */}
      <GlassCard className="flex-1 min-h-0 flex flex-col p-4 overflow-hidden">
        {/* Header with plain Model Status Chip */}
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-white/[0.1]">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-base font-semibold text-white">Chat</h1>
            <button
              type="button"
              onClick={() => navigate('/settings?tab=models')}
              className="focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-full"
            >
              <Badge tone={statusChip.tone} className="cursor-pointer hover:brightness-110">
                <Cpu className="h-3 w-3" />
                {statusChip.label}
              </Badge>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <select
              aria-label="Select model"
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              className="rounded-full bg-white/[0.08] border border-white/[0.14] px-3 py-1 text-xs text-white focus:outline-none focus:ring-2 focus:ring-accent"
            >
              <option value="" className="bg-[#231f1d]">Auto (priority order)</option>
              {providers
                .filter((p) => p.enabled && p.model)
                .map((p) => (
                  <option key={p.name} value={p.model} className="bg-[#231f1d]">
                    {p.display_name}: {p.model}
                  </option>
                ))}
            </select>
            {messages.length > 0 && (
              <GlassButton size="xs" variant="ghost" onClick={() => setMessages([])}>
                <Plus className="h-3 w-3" />
                New Chat
              </GlassButton>
            )}
          </div>
        </div>

        {/* Conversation Area + 3 Example Prompts */}
        <div className="flex-1 overflow-y-auto glass-scroll py-4 space-y-4 pr-1">
          {messages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center px-6">
              <div className="h-12 w-12 rounded-2xl bg-accent/20 border border-accent/40 flex items-center justify-center mb-3">
                <Bot className="h-6 w-6 text-accent" />
              </div>
              <h2 className="text-base font-semibold text-white">Ask a question or run a task</h2>
              <p className="text-xs text-white/60 max-w-md mt-1">
                Questions reply directly. Action prompts run AutoPilot tools with collapsible traces.
              </p>
              <div className="flex flex-wrap justify-center gap-2 mt-4">
                {EXAMPLE_PROMPTS.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => setInput(sample)}
                    className="rounded-full bg-white/[0.08] hover:bg-white/[0.15] border border-white/[0.12] px-3.5 py-1.5 text-xs text-white/85 transition"
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m) => (
              <div
                key={m.id}
                className={`flex gap-3 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {m.role === 'assistant' && (
                  <div className="h-8 w-8 rounded-full bg-accent/25 border border-accent/40 flex items-center justify-center shrink-0 mt-0.5">
                    <Bot className="h-4 w-4 text-accent" />
                  </div>
                )}

                <div
                  className={`max-w-[85%] rounded-[22px] px-4 py-3 ${
                    m.role === 'user'
                      ? 'bg-accent text-white shadow-[0_10px_28px_-8px_rgba(var(--accent-rgb),0.55)]'
                      : 'glass-card-sub text-white/95'
                  }`}
                >
                  {m.role === 'user' ? (
                    <div className="space-y-1.5">
                      <p className="text-sm whitespace-pre-wrap">{m.content}</p>
                      {m.files?.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {m.files.map((f) => (
                            <span
                              key={f.id}
                              className="rounded-full bg-black/25 px-2 py-0.5 text-[10px] text-white/90"
                            >
                              {f.filename}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5 mb-2">
                        <Badge tone={m.status === 'failed' ? 'danger' : m.status === 'running' ? 'info' : 'accent'}>
                          {m.mode || 'task'}
                        </Badge>
                        {m.llmTrace?.provider && (
                          <Badge tone="neutral">{m.llmTrace.provider}</Badge>
                        )}
                        {m.status === 'running' && (
                          <span className="text-[11px] text-sky-300 animate-pulse">running...</span>
                        )}
                      </div>
                      <MarkdownAnswer content={m.content} />
                      <CollapsibleTrace trace={m.trace} dag={m.dag} llmTrace={m.llmTrace} />
                    </div>
                  )}
                </div>

                {m.role === 'user' && (
                  <div className="h-8 w-8 rounded-full bg-white/[0.12] border border-white/[0.18] flex items-center justify-center shrink-0 mt-0.5">
                    <User className="h-4 w-4 text-white/85" />
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={bottomRef} />
        </div>

        {/* Attachments preview */}
        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pb-2">
            {attachments.map((a) => (
              <span
                key={a.id}
                className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.10] border border-white/[0.16] px-2.5 py-1 text-xs text-white"
              >
                {a.filename}
                <button
                  type="button"
                  onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}
                  aria-label={`Remove ${a.filename}`}
                  className="text-white/60 hover:text-white"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}

        {/* Composer */}
        <form onSubmit={handleSend} className="flex items-center gap-2 pt-2 border-t border-white/[0.1]">
          <input ref={fileRef} type="file" onChange={handleUpload} className="hidden" />
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileRef.current?.click()}
            aria-label="Attach file"
            className="h-10 w-10 rounded-full bg-white/[0.08] hover:bg-white/[0.15] border border-white/[0.14] flex items-center justify-center text-white/75 hover:text-white transition shrink-0"
          >
            <Paperclip className="h-4 w-4" />
          </button>

          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Message AutoPilot or ask it to run something..."
            aria-label="Chat message input"
            className="flex-1 min-w-0 rounded-full bg-white/[0.08] border border-white/[0.14] px-4 py-2.5 text-sm text-white placeholder:text-white/45 focus:outline-none focus:border-accent"
          />

          {runningTaskId ? (
            <GlassButton
              variant="danger"
              onClick={handleStop}
              aria-label="Stop current run"
              className="shrink-0"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop
            </GlassButton>
          ) : (
            <GlassButton
              type="submit"
              variant="primary"
              disabled={!input.trim()}
              aria-label="Send message"
              className="shrink-0"
            >
              <Send className="h-3.5 w-3.5" />
              Send
            </GlassButton>
          )}
        </form>
      </GlassCard>

      {/* Recent Runs underneath */}
      <GlassCard className="p-3.5 shrink-0">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-xs font-semibold text-white/80">Recent Runs</h2>
          <button
            type="button"
            onClick={() => navigate('/automations?tab=history')}
            className="inline-flex items-center gap-1 text-[11px] text-accent hover:underline font-medium"
          >
            Open History
            <ArrowUpRight className="h-3 w-3" />
          </button>
        </div>

        {recentRuns.length === 0 ? (
          <p className="text-xs text-white/45 py-1">No runs yet. Send a prompt above to start.</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-2">
            {recentRuns.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => loadRunIntoChat(t)}
                className="rounded-2xl bg-white/[0.05] hover:bg-white/[0.11] border border-white/[0.09] px-3 py-2 text-left transition flex items-center justify-between gap-2"
              >
                <div className="flex items-center gap-2 min-w-0">
                  {t.status === 'completed' ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                  ) : t.status === 'failed' ? (
                    <XCircle className="h-3.5 w-3.5 text-rose-400 shrink-0" />
                  ) : (
                    <Clock className="h-3.5 w-3.5 text-sky-400 shrink-0" />
                  )}
                  <span className="text-xs text-white/85 truncate">{t.request || t.query}</span>
                </div>
                <span className="text-[10px] text-white/45 tabular-nums shrink-0">
                  {t.tool_calls_count || 0}t
                </span>
              </button>
            ))}
          </div>
        )}
      </GlassCard>
    </PageTransition>
  )
}
