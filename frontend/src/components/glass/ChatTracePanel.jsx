import React, { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ChevronDown, ChevronRight, Wrench, Brain, CheckCircle2, XCircle, GitCommitHorizontal } from 'lucide-react'
import { Badge } from './GlassControls'

/**
 * Renders conversational answers cleanly as GitHub-Flavored Markdown.
 * Moves tool calls, raw arguments, and thinking blocks out of the main bubble into a collapsible Trace.
 */
export function MarkdownAnswer({ content }) {
  const safeText = typeof content === 'string' ? content : String(content || '')
  return (
    <div className="glass-markdown break-words">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{safeText}</ReactMarkdown>
    </div>
  )
}

export function CollapsibleTrace({ trace = [], dag = null, llmTrace = null, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen)
  const [rawOpen, setRawOpen] = useState(false)

  const failovers = llmTrace?.failovers || []
  const thinking = llmTrace?.thinking_snippets || []
  const toolEvents = (trace || []).filter((e) => e.kind === 'tool' || e.kind === 'error')
  const dagNodes = dag?.nodes || []

  if (!trace?.length && !dagNodes.length && !thinking.length && !failovers.length) {
    return null
  }

  return (
    <div className="mt-2.5 rounded-2xl bg-black/25 border border-white/[0.10] overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between gap-2 px-3 py-2 text-[11px] font-medium text-white/70 hover:text-white hover:bg-white/[0.04] transition"
      >
        <span className="flex items-center gap-2">
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          <span>Trace</span>
          {toolEvents.length > 0 && <Badge tone="accent">{toolEvents.length} tools</Badge>}
          {dagNodes.length > 0 && <Badge tone="info">{dagNodes.length} DAG nodes</Badge>}
          {thinking.length > 0 && <Badge tone="neutral">{thinking.length} reasoning</Badge>}
        </span>
        {llmTrace?.provider && (
          <span className="text-[10px] font-mono text-white/50">
            {llmTrace.provider}
            {llmTrace.model ? ` · ${llmTrace.model}` : ''}
          </span>
        )}
      </button>

      {open && (
        <div className="px-3 pb-3 pt-1 space-y-2.5 border-t border-white/[0.08] text-xs">
          {/* Failover system banners */}
          {failovers.map((f, idx) => (
            <div
              key={idx}
              className="rounded-xl bg-amber-500/15 border border-amber-400/25 px-2.5 py-1.5 text-[11px] text-amber-200"
            >
              Switched from <span className="font-mono font-semibold">{f.provider}</span> ({f.reason})
            </div>
          ))}

          {/* DAG visual pipeline summary */}
          {dagNodes.length > 0 && (
            <div className="rounded-xl bg-white/[0.04] border border-white/[0.08] p-2.5">
              <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-white/50 mb-2">
                <GitCommitHorizontal className="h-3 w-3" />
                Execution Pipeline
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {dagNodes.map((n, i) => (
                  <React.Fragment key={n.node_id || i}>
                    <span className="inline-flex items-center gap-1 rounded-full bg-white/[0.08] border border-white/[0.14] px-2.5 py-1 text-[11px] text-white/90">
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          n.status === 'failed'
                            ? 'bg-rose-400'
                            : n.status === 'running'
                            ? 'bg-sky-400 animate-pulse'
                            : 'bg-emerald-400'
                        }`}
                      />
                      <span className="font-mono">{n.tool || n.intent || n.node_id}</span>
                    </span>
                    {i < dagNodes.length - 1 && <span className="text-white/30">→</span>}
                  </React.Fragment>
                ))}
              </div>
            </div>
          )}

          {/* Reasoning snippets */}
          {thinking.map((th, i) => (
            <div key={i} className="rounded-xl bg-white/[0.04] border border-white/[0.08] p-2.5 text-[11px] text-white/70">
              <div className="flex items-center gap-1.5 text-white/50 font-medium mb-1">
                <Brain className="h-3 w-3 text-accent" />
                Reasoning step {i + 1}
              </div>
              <p className="whitespace-pre-wrap">{th}</p>
            </div>
          ))}

          {/* Tool execution steps */}
          {trace.map((ev, idx) => (
            <div
              key={idx}
              className="flex items-start justify-between gap-2 rounded-xl bg-white/[0.03] border border-white/[0.08] px-2.5 py-2"
            >
              <div className="flex items-start gap-2 min-w-0">
                {ev.kind === 'error' ? (
                  <XCircle className="h-3.5 w-3.5 text-rose-400 shrink-0 mt-0.5" />
                ) : ev.kind === 'tool' ? (
                  <Wrench className="h-3.5 w-3.5 text-accent shrink-0 mt-0.5" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
                )}
                <div className="min-w-0">
                  <div className="font-medium text-white/90 text-[11px] truncate">
                    {ev.tool ? <span className="font-mono text-accent">{ev.tool}</span> : ev.kind}
                    {ev.message ? ` — ${ev.message}` : ''}
                  </div>
                  {ev.args && Object.keys(ev.args).length > 0 && (
                    <div className="text-[10px] font-mono text-white/50 truncate mt-0.5">
                      args: {JSON.stringify(ev.args)}
                    </div>
                  )}
                </div>
              </div>
              {Number(ev.duration_ms) > 0 && (
                <span className="text-[10px] font-mono text-white/45 tabular-nums shrink-0">
                  {Math.round(ev.duration_ms)}ms
                </span>
              )}
            </div>
          ))}

          <button
            type="button"
            onClick={() => setRawOpen(!rawOpen)}
            className="text-[10px] font-mono text-white/45 hover:text-white/80 underline"
          >
            {rawOpen ? 'Hide raw trace JSON' : 'Show raw trace JSON'}
          </button>
          {rawOpen && (
            <pre className="rounded-xl bg-black/50 p-2.5 text-[10px] font-mono text-white/75 overflow-x-auto max-h-48">
              {JSON.stringify({ trace, dag, llmTrace }, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  )
}
