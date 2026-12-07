import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  addEdge,
  useEdgesState,
  useNodesState,
} from 'reactflow'
import 'reactflow/dist/style.css'
import {
  Play,
  Plus,
  Save,
  Trash2,
  Download,
  Upload,
  GitBranch,
  Webhook,
  Wrench,
  Sparkles,
  Globe,
  Repeat,
  HelpCircle,
} from 'lucide-react'
import { api } from '../services/api'
import { subscribeWebSocket } from '../services/ws'
import { useUIStore } from '../store/useUIStore'
import { PageTransition } from '../components/glass/motion'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  GlassButton,
  GlassCard,
  Segmented,
  Toggle,
} from '../components/glass/GlassControls'

const NODE_TYPES_META = [
  { type: 'trigger', label: 'Trigger', icon: Play, color: 'border-emerald-400/50 bg-emerald-500/15' },
  { type: 'tool', label: 'Tool Call', icon: Wrench, color: 'border-accent/60 bg-accent/15' },
  { type: 'llm_prompt', label: 'LLM Prompt', icon: Sparkles, color: 'border-purple-400/50 bg-purple-500/15' },
  { type: 'condition', label: 'Condition', icon: HelpCircle, color: 'border-amber-400/50 bg-amber-500/15' },
  { type: 'loop', label: 'Loop', icon: Repeat, color: 'border-sky-400/50 bg-sky-500/15' },
  { type: 'http_request', label: 'HTTP Request', icon: Globe, color: 'border-teal-400/50 bg-teal-500/15' },
  { type: 'n8n_webhook', label: 'n8n Webhook', icon: Webhook, color: 'border-rose-400/50 bg-rose-500/15' },
]

function makeStarterNodes() {
  return [
    {
      id: 'n1',
      type: 'default',
      position: { x: 60, y: 120 },
      data: { label: 'Trigger (Manual)', nodeType: 'trigger', config: { kind: 'manual' } },
      style: {
        background: 'rgba(34, 30, 29, 0.9)',
        color: '#fff',
        border: '1px solid rgba(52, 211, 153, 0.5)',
        borderRadius: 16,
        fontSize: 12,
      },
    },
    {
      id: 'n2',
      type: 'default',
      position: { x: 320, y: 120 },
      data: {
        label: 'Tool: current_datetime',
        nodeType: 'tool',
        config: { tool: 'current_datetime', params: {} },
      },
      style: {
        background: 'rgba(34, 30, 29, 0.9)',
        color: '#fff',
        border: '1px solid rgba(79, 110, 247, 0.55)',
        borderRadius: 16,
        fontSize: 12,
      },
    },
  ]
}

function makeStarterEdges() {
  return [{ id: 'e1-2', source: 'n1', target: 'n2', animated: false }]
}

function styleNodeWithRunState(node, status) {
  const borderByStatus = {
    running: '2px solid #38BDF8',
    completed: '2px solid #34D399',
    failed: '2px solid #FB7185',
    skipped: '1px dashed rgba(255,255,255,0.25)',
    pending: '1px solid rgba(255,255,255,0.22)',
  }
  return {
    ...node,
    style: {
      ...(node.style || {}),
      background: 'rgba(34, 30, 29, 0.92)',
      color: status === 'skipped' ? 'rgba(255,255,255,0.45)' : '#fff',
      border: borderByStatus[status] || '1px solid rgba(255,255,255,0.22)',
      borderRadius: 16,
      fontSize: 12,
      boxShadow:
        status === 'running'
          ? '0 0 18px rgba(56, 189, 248, 0.55)'
          : status === 'completed'
          ? '0 0 14px rgba(52, 211, 153, 0.35)'
          : undefined,
    },
  }
}

export default function Workflows({ embedded = false }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)

  const [tab, setTab] = useState('list')
  const [editingId, setEditingId] = useState(null)
  const [wfName, setWfName] = useState('Daily Diagnostics Flow')
  const [wfDesc, setWfDesc] = useState('')
  const [wfTrigger, setWfTrigger] = useState('manual')
  const [nodes, setNodes, onNodesChange] = useNodesState(makeStarterNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(makeStarterEdges)
  const [selectedNodeId, setSelectedNodeId] = useState('n2')
  const [nodeStates, setNodeStates] = useState({})
  const [lastRun, setLastRun] = useState(null)
  const [saving, setSaving] = useState(false)
  const [running, setRunning] = useState(false)

  // n8n bridge form state
  const [whPath, setWhPath] = useState('')
  const [whPayload, setWhPayload] = useState('{}')
  const [n8nResult, setN8nResult] = useState(null)

  const importRef = useRef(null)
  const wsUnsubRef = useRef(null)

  const { data: workflows = [], isLoading, error, refetch } = useQuery({
    queryKey: ['workflows'],
    queryFn: () => api.workflows.list(),
  })

  const { data: tools = [] } = useQuery({
    queryKey: ['tools'],
    queryFn: () => api.tools.list(),
  })

  const { data: runs = [], refetch: refetchRuns } = useQuery({
    queryKey: ['workflow-runs'],
    queryFn: () => api.workflows.runs(null, 20),
  })

  const { data: n8nStatus } = useQuery({
    queryKey: ['n8n-status'],
    queryFn: () => api.n8n.status(),
    enabled: tab === 'n8n',
  })

  const { data: n8nFlows } = useQuery({
    queryKey: ['n8n-workflows'],
    queryFn: () => api.n8n.workflows(),
    enabled: tab === 'n8n',
  })

  useEffect(() => {
    const reqNew = searchParams.get('new')
    const reqId = searchParams.get('id')
    if (reqNew) {
      startNewWorkflow()
      const next = new URLSearchParams(searchParams)
      next.delete('new')
      setSearchParams(next, { replace: true })
    } else if (reqId && workflows.length) {
      const found = workflows.find((w) => w.id === reqId)
      if (found) loadWorkflowIntoEditor(found)
      const next = new URLSearchParams(searchParams)
      next.delete('id')
      setSearchParams(next, { replace: true })
    }
  }, [searchParams, workflows])

  useEffect(() => {
    return () => wsUnsubRef.current?.()
  }, [])

  const startNewWorkflow = () => {
    setEditingId(null)
    setWfName('Untitled Workflow')
    setWfDesc('')
    setWfTrigger('manual')
    setNodes(makeStarterNodes())
    setEdges(makeStarterEdges())
    setSelectedNodeId('n2')
    setNodeStates({})
    setLastRun(null)
    setTab('builder')
  }

  const loadWorkflowIntoEditor = (wf) => {
    setEditingId(wf.id)
    setWfName(wf.name)
    setWfDesc(wf.description || '')
    setWfTrigger(wf.trigger_type || 'manual')
    setNodes((wf.nodes || []).map((n) => styleNodeWithRunState(n, 'pending')))
    setEdges(wf.edges || [])
    setSelectedNodeId(wf.nodes?.[0]?.id || null)
    setNodeStates({})
    setTab('builder')
  }

  const onConnect = useCallback(
    (params) => setEdges((eds) => addEdge({ ...params, animated: false }, eds)),
    [setEdges]
  )

  const addPaletteNode = (nodeType) => {
    const id = `n_${Date.now().toString(36).slice(-4)}`
    const x = 140 + (nodes.length % 4) * 200
    const y = 80 + Math.floor(nodes.length / 4) * 120
    const defaultCfg =
      nodeType === 'tool'
        ? { tool: tools[0]?.name || 'current_datetime', params: {} }
        : nodeType === 'llm_prompt'
        ? { prompt: 'Summarize {{n1.output}}' }
        : nodeType === 'condition'
        ? { left: '{{n1.output}}', operator: 'truthy', right: '' }
        : nodeType === 'http_request'
        ? { method: 'GET', url: 'https://httpbin.org/get' }
        : nodeType === 'n8n_webhook'
        ? { webhook_path: 'daily-summary', payload: {} }
        : nodeType === 'loop'
        ? { items: '{{n1.output}}', tool: '' }
        : { kind: 'manual' }

    const node = styleNodeWithRunState(
      {
        id,
        type: 'default',
        position: { x, y },
        data: {
          label: `${nodeType}: ${id}`,
          nodeType,
          config: defaultCfg,
        },
      },
      'pending'
    )
    setNodes((prev) => [...prev, node])
    setSelectedNodeId(id)
  }

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || null,
    [nodes, selectedNodeId]
  )

  const updateSelectedNodeData = (patch) => {
    if (!selectedNodeId) return
    setNodes((prev) =>
      prev.map((n) =>
        n.id === selectedNodeId
          ? {
              ...n,
              data: {
                ...n.data,
                ...patch,
                config: patch.config ? { ...(n.data?.config || {}), ...patch.config } : n.data?.config,
              },
            }
          : n
      )
    )
  }

  const saveWorkflow = async () => {
    setSaving(true)
    try {
      const payload = {
        name: wfName.trim() || 'Untitled Workflow',
        description: wfDesc,
        trigger_type: wfTrigger,
        nodes: nodes.map(({ id, type, position, data }) => ({ id, type, position, data })),
        edges: edges.map(({ id, source, target, sourceHandle, label }) => ({
          id,
          source,
          target,
          sourceHandle,
          label,
        })),
      }
      const saved = editingId
        ? await api.workflows.update(editingId, payload)
        : await api.workflows.create(payload)
      setEditingId(saved.id)
      await refetch()
      pushToast({ title: `Saved workflow "${saved.name}"`, severity: 'success' })
      return saved
    } catch (err) {
      pushToast({ title: 'Could not save workflow', detail: err.message, severity: 'error' })
      return null
    } finally {
      setSaving(false)
    }
  }

  const runCurrentWorkflow = async (idOverride = null) => {
    setRunning(true)
    setNodeStates({})
    try {
      let targetId = idOverride || editingId
      if (!targetId) {
        const created = await saveWorkflow()
        if (!created) {
          setRunning(false)
          return
        }
        targetId = created.id
      }
      const { run } = await api.workflows.run(targetId, { trigger: 'manual', async_mode: false })
      setLastRun(run)
      const states = run.node_states || {}
      setNodeStates(states)
      setNodes((prev) => prev.map((n) => styleNodeWithRunState(n, states[n.id] || 'pending')))
      await refetchRuns()
      await refetch()

      wsUnsubRef.current?.()
      if (run?.id && run.status === 'running') {
        wsUnsubRef.current = subscribeWebSocket(`/ws/workflows/runs/${run.id}`, (ev) => {
          if (ev.type === 'node_update') {
            setNodeStates((prev) => ({ ...prev, [ev.node_id]: ev.status }))
            setNodes((prev) =>
              prev.map((n) => (n.id === ev.node_id ? styleNodeWithRunState(n, ev.status) : n))
            )
          }
        })
      }

      pushToast({
        title:
          run.status === 'completed'
            ? `Workflow completed in ${run.duration_ms}ms`
            : `Workflow ${run.status}`,
        detail: run.error || '',
        severity: run.status === 'completed' ? 'success' : 'error',
      })
    } catch (err) {
      pushToast({ title: 'Workflow execution failed', detail: err.message, severity: 'error' })
    } finally {
      setRunning(false)
    }
  }

  const exportJson = () => {
    const payload = {
      name: wfName,
      description: wfDesc,
      trigger_type: wfTrigger,
      nodes,
      edges,
    }
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${wfName.toLowerCase().replace(/[^a-z0-9]+/g, '-') || 'workflow'}.json`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const importJson = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const parsed = JSON.parse(await file.text())
      setEditingId(null)
      setWfName(parsed.name || 'Imported Workflow')
      setWfDesc(parsed.description || '')
      setWfTrigger(parsed.trigger_type || 'manual')
      setNodes((parsed.nodes || []).map((n) => styleNodeWithRunState(n, 'pending')))
      setEdges(parsed.edges || [])
      setTab('builder')
      pushToast({ title: 'Imported workflow JSON', severity: 'info' })
    } catch (err) {
      pushToast({ title: 'Invalid workflow JSON', detail: err.message, severity: 'error' })
    } finally {
      if (importRef.current) importRef.current.value = ''
    }
  }

  const selectedToolMeta = useMemo(() => {
    const tname = selectedNode?.data?.config?.tool
    return tools.find((t) => t.name === tname) || null
  }, [selectedNode, tools])

  const triggerN8nWebhook = async (e) => {
    e.preventDefault()
    if (!whPath.trim()) return
    try {
      const body = whPayload.trim() ? JSON.parse(whPayload) : {}
      const res = await api.n8n.run(whPath.trim(), body)
      setN8nResult({ ok: true, data: res })
      pushToast({ title: 'n8n webhook triggered', severity: 'success' })
    } catch (err) {
      setN8nResult({ ok: false, error: err.message })
      pushToast({ title: 'n8n call failed', detail: err.message, severity: 'error' })
    }
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {!embedded ? (
          <div>
            <h1 className="text-xl font-semibold text-white">Workflows</h1>
            <p className="text-xs text-white/60 mt-0.5">
              Visual automation builder, live execution, and n8n bridge
            </p>
          </div>
        ) : (
          <div className="text-xs text-white/60">Visual automation builder &amp; n8n bridge</div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            layoutId="wf-tab-seg"
            value={tab}
            onChange={setTab}
            options={[
              { value: 'list', label: 'Saved Flows' },
              { value: 'builder', label: 'Visual Builder' },
              { value: 'n8n', label: 'n8n Bridge' },
            ]}
          />
          <GlassButton size="sm" variant="primary" onClick={startNewWorkflow}>
            <Plus className="h-3.5 w-3.5" />
            New Workflow
          </GlassButton>
        </div>
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      {/* Tab 1: Saved Flows List + Runs */}
      {tab === 'list' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-[var(--grid-gap)]">
          <div className="lg:col-span-7 space-y-3">
            {isLoading ? (
              <GlassCard className="h-32 animate-pulse" />
            ) : workflows.length === 0 ? (
              <EmptyState
                icon={GitBranch}
                title="No workflows yet"
                description="Build multi-step automations wiring triggers, registered tools, LLM prompts, conditionals, HTTP requests, and n8n webhooks."
                action={
                  <GlassButton size="sm" variant="primary" onClick={startNewWorkflow}>
                    Open Visual Builder
                  </GlassButton>
                }
              />
            ) : (
              workflows.map((wf) => (
                <GlassCard key={wf.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-white truncate">{wf.name}</span>
                      <Badge tone="accent">{wf.nodes?.length || 0} nodes</Badge>
                      <Badge tone="neutral">{wf.trigger_type}</Badge>
                    </div>
                    {wf.description && (
                      <p className="text-xs text-white/60 mt-1 truncate">{wf.description}</p>
                    )}
                    <div className="text-[11px] text-white/45 mt-1">
                      {wf.last_run_at ? `Last run: ${new Date(wf.last_run_at).toLocaleString()}` : 'Never run'}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Toggle
                      id={`wf-en-${wf.id}`}
                      checked={wf.enabled}
                      onChange={async (v) => {
                        await api.workflows.toggle(wf.id, v)
                        refetch()
                      }}
                    />
                    <GlassButton size="xs" variant="secondary" onClick={() => loadWorkflowIntoEditor(wf)}>
                      Edit
                    </GlassButton>
                    <GlassButton
                      size="xs"
                      variant="primary"
                      loading={running}
                      onClick={() => {
                        loadWorkflowIntoEditor(wf)
                        runCurrentWorkflow(wf.id)
                      }}
                    >
                      <Play className="h-3 w-3" />
                      Run
                    </GlassButton>
                    <GlassButton
                      size="xs"
                      variant="danger"
                      aria-label={`Delete workflow ${wf.name}`}
                      onClick={async () => {
                        await api.workflows.remove(wf.id)
                        await refetch()
                        pushToast({ title: 'Workflow deleted', severity: 'info' })
                      }}
                    >
                      <Trash2 className="h-3 w-3" />
                    </GlassButton>
                  </div>
                </GlassCard>
              ))
            )}
          </div>

          <GlassCard className="lg:col-span-5 space-y-2.5">
            <h2 className="text-sm font-semibold text-white">Recent Workflow Runs</h2>
            {runs.length === 0 ? (
              <p className="text-xs text-white/50 py-6 text-center">No workflow executions yet.</p>
            ) : (
              <div className="space-y-2 max-h-[420px] overflow-y-auto glass-scroll">
                {runs.map((r) => (
                  <div
                    key={r.id}
                    className="rounded-2xl bg-white/[0.05] border border-white/[0.1] p-3 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-white truncate">{r.workflow_name || r.workflow_id}</div>
                      <div className="text-[11px] text-white/50 tabular-nums">
                        {r.duration_ms}ms · {new Date(r.started_at).toLocaleString()}
                      </div>
                    </div>
                    <Badge tone={r.status === 'completed' ? 'success' : r.status === 'failed' ? 'danger' : 'info'}>
                      {r.status}
                    </Badge>
                  </div>
                ))}
              </div>
            )}
          </GlassCard>
        </div>
      )}

      {/* Tab 2: Visual ReactFlow DAG Builder */}
      {tab === 'builder' && (
        <div className="space-y-3">
          {/* Toolbar */}
          <GlassCard className="p-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="Workflow name"
                value={wfName}
                onChange={(e) => setWfName(e.target.value)}
                className="rounded-xl bg-white/[0.08] border border-white/[0.16] px-3 py-1.5 text-xs font-semibold text-white w-52"
              />
              <select
                aria-label="Workflow trigger type"
                value={wfTrigger}
                onChange={(e) => setWfTrigger(e.target.value)}
                className="rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white"
              >
                <option value="manual" className="bg-[#231f1d]">Manual Trigger</option>
                <option value="schedule" className="bg-[#231f1d]">Schedule Trigger</option>
                <option value="webhook" className="bg-[#231f1d]">Webhook Trigger</option>
                <option value="event" className="bg-[#231f1d]">Event Trigger</option>
              </select>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <input ref={importRef} type="file" accept=".json" onChange={importJson} className="hidden" />
              <GlassButton size="xs" variant="ghost" onClick={() => importRef.current?.click()}>
                <Upload className="h-3 w-3" />
                Import
              </GlassButton>
              <GlassButton size="xs" variant="ghost" onClick={exportJson}>
                <Download className="h-3 w-3" />
                Export
              </GlassButton>
              <GlassButton size="xs" variant="secondary" loading={saving} onClick={saveWorkflow}>
                <Save className="h-3 w-3" />
                Save
              </GlassButton>
              <GlassButton size="xs" variant="primary" loading={running} onClick={() => runCurrentWorkflow()}>
                <Play className="h-3 w-3" />
                Run Flow
              </GlassButton>
            </div>
          </GlassCard>

          {/* Palette */}
          <div className="flex flex-wrap gap-1.5">
            {NODE_TYPES_META.map((m) => {
              const MIcon = m.icon
              return (
                <button
                  key={m.type}
                  type="button"
                  onClick={() => addPaletteNode(m.type)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs text-white/90 hover:brightness-110 transition ${m.color}`}
                >
                  <MIcon className="h-3 w-3" />
                  + {m.label}
                </button>
              )
            })}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
            {/* ReactFlow Canvas */}
            <GlassCard className="lg:col-span-8 p-0 h-[440px] overflow-hidden relative">
              <ReactFlow
                nodes={nodes}
                edges={edges}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                onConnect={onConnect}
                onNodeClick={(_, n) => setSelectedNodeId(n.id)}
                fitView
              >
                <Background color="rgba(255,255,255,0.08)" gap={18} />
                <Controls />
                <MiniMap
                  style={{ background: 'rgba(20, 18, 18, 0.85)', border: '1px solid rgba(255,255,255,0.14)' }}
                  nodeColor="rgba(79,110,247,0.7)"
                />
              </ReactFlow>
            </GlassCard>

            {/* Right Node Inspector */}
            <GlassCard className="lg:col-span-4 space-y-3 h-[440px] overflow-y-auto glass-scroll">
              {!selectedNode ? (
                <div className="h-full flex items-center justify-center text-xs text-white/50">
                  Select a node on canvas to configure it.
                </div>
              ) : (
                <>
                  <div className="flex items-center justify-between">
                    <div>
                      <Badge tone="accent">{selectedNode.data?.nodeType || 'node'}</Badge>
                      <span className="ml-2 text-[11px] font-mono text-white/50">{selectedNode.id}</span>
                    </div>
                    <GlassButton
                      size="xs"
                      variant="danger"
                      onClick={() => {
                        setNodes((prev) => prev.filter((n) => n.id !== selectedNode.id))
                        setEdges((prev) =>
                          prev.filter((e) => e.source !== selectedNode.id && e.target !== selectedNode.id)
                        )
                        setSelectedNodeId(null)
                      }}
                    >
                      <Trash2 className="h-3 w-3" />
                    </GlassButton>
                  </div>

                  <div>
                    <label className="block text-[11px] text-white/60 mb-1">Node Label</label>
                    <input
                      value={selectedNode.data?.label || ''}
                      onChange={(e) => updateSelectedNodeData({ label: e.target.value })}
                      className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-1.5 text-xs text-white"
                    />
                  </div>

                  {selectedNode.data?.nodeType === 'tool' && (
                    <div className="space-y-2.5">
                      <div>
                        <label className="block text-[11px] text-white/60 mb-1">Registered Tool</label>
                        <select
                          value={selectedNode.data?.config?.tool || ''}
                          onChange={(e) =>
                            updateSelectedNodeData({
                              label: `Tool: ${e.target.value}`,
                              config: { tool: e.target.value, params: {} },
                            })
                          }
                          className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white font-mono"
                        >
                          {tools.map((t) => (
                            <option key={t.name} value={t.name} className="bg-[#231f1d]">
                              {t.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      {selectedToolMeta &&
                        Object.entries(selectedToolMeta.parameters || {}).map(([pk, spec]) => (
                          <div key={pk}>
                            <label className="block text-[10px] font-mono text-white/65 mb-1">
                              {pk} ({spec?.type || 'string'})
                            </label>
                            <input
                              value={selectedNode.data?.config?.params?.[pk] ?? ''}
                              onChange={(e) =>
                                updateSelectedNodeData({
                                  config: {
                                    params: {
                                      ...(selectedNode.data?.config?.params || {}),
                                      [pk]: e.target.value,
                                    },
                                  },
                                })
                              }
                              placeholder={`Value or {{prev_node.output}}`}
                              className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1 text-xs text-white"
                            />
                          </div>
                        ))}
                    </div>
                  )}

                  {selectedNode.data?.nodeType === 'llm_prompt' && (
                    <div>
                      <label className="block text-[11px] text-white/60 mb-1">Prompt Template</label>
                      <textarea
                        rows={4}
                        value={selectedNode.data?.config?.prompt || ''}
                        onChange={(e) => updateSelectedNodeData({ config: { prompt: e.target.value } })}
                        placeholder="Summarize {{n1.output}}"
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] p-2.5 text-xs text-white"
                      />
                    </div>
                  )}

                  {selectedNode.data?.nodeType === 'condition' && (
                    <div className="space-y-2">
                      <input
                        placeholder="Left expression e.g. {{n2.output}}"
                        value={selectedNode.data?.config?.left || ''}
                        onChange={(e) => updateSelectedNodeData({ config: { left: e.target.value } })}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white"
                      />
                      <select
                        value={selectedNode.data?.config?.operator || 'truthy'}
                        onChange={(e) => updateSelectedNodeData({ config: { operator: e.target.value } })}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white"
                      >
                        <option value="truthy" className="bg-[#231f1d]">is truthy</option>
                        <option value="equals" className="bg-[#231f1d]">equals</option>
                        <option value="contains" className="bg-[#231f1d]">contains</option>
                        <option value="gt" className="bg-[#231f1d]">greater than</option>
                      </select>
                      <input
                        placeholder="Compare value (optional)"
                        value={selectedNode.data?.config?.right || ''}
                        onChange={(e) => updateSelectedNodeData({ config: { right: e.target.value } })}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white"
                      />
                    </div>
                  )}

                  {selectedNode.data?.nodeType === 'http_request' && (
                    <div className="space-y-2">
                      <select
                        value={selectedNode.data?.config?.method || 'GET'}
                        onChange={(e) => updateSelectedNodeData({ config: { method: e.target.value } })}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white"
                      >
                        {['GET', 'POST', 'PUT', 'DELETE'].map((m) => (
                          <option key={m} value={m} className="bg-[#231f1d]">{m}</option>
                        ))}
                      </select>
                      <input
                        placeholder="https://api.example.com/..."
                        value={selectedNode.data?.config?.url || ''}
                        onChange={(e) => updateSelectedNodeData({ config: { url: e.target.value } })}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white font-mono"
                      />
                    </div>
                  )}

                  {selectedNode.data?.nodeType === 'n8n_webhook' && (
                    <div>
                      <label className="block text-[11px] text-white/60 mb-1">Webhook Path</label>
                      <input
                        placeholder="daily-summary"
                        value={selectedNode.data?.config?.webhook_path || ''}
                        onChange={(e) =>
                          updateSelectedNodeData({ config: { webhook_path: e.target.value } })
                        }
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-2.5 py-1.5 text-xs text-white font-mono"
                      />
                    </div>
                  )}

                  {lastRun?.outputs?.[selectedNode.id] !== undefined && (
                    <div className="pt-2 border-t border-white/[0.1]">
                      <div className="flex items-center justify-between text-[11px] font-semibold text-white/75 mb-1">
                        <span>Last Output</span>
                        <Badge tone={nodeStates[selectedNode.id] === 'failed' ? 'danger' : 'success'}>
                          {nodeStates[selectedNode.id] || 'done'}
                        </Badge>
                      </div>
                      <pre className="rounded-xl bg-black/45 p-2 text-[10px] font-mono text-white/80 overflow-x-auto max-h-36">
                        {JSON.stringify(lastRun.outputs[selectedNode.id], null, 2)}
                      </pre>
                    </div>
                  )}
                </>
              )}
            </GlassCard>
          </div>
        </div>
      )}

      {/* Tab 3: n8n Integration Bridge */}
      {tab === 'n8n' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-[var(--grid-gap)]">
          <GlassCard className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">n8n Instance Status</h2>
              <Badge tone={n8nStatus?.reachable ? 'success' : 'warning'}>
                {n8nStatus?.reachable ? 'Reachable' : 'Not reachable'}
              </Badge>
            </div>
            <div className="text-xs text-white/65 font-mono">
              URL: {n8nStatus?.url || 'Configure N8N_URL in Settings -> Integrations'}
            </div>
            {n8nFlows?.error && (
              <div className="rounded-2xl bg-amber-500/15 border border-amber-400/25 p-3 text-xs text-amber-200">
                {n8nFlows.error}
              </div>
            )}
            <div className="space-y-2">
              {(n8nFlows?.workflows || []).map((nw) => (
                <div
                  key={nw.id}
                  className="rounded-2xl bg-white/[0.05] border border-white/[0.1] px-3 py-2 flex items-center justify-between text-xs"
                >
                  <span className="text-white font-medium">{nw.name}</span>
                  <Badge tone={nw.active ? 'success' : 'neutral'}>{nw.active ? 'active' : 'inactive'}</Badge>
                </div>
              ))}
            </div>
          </GlassCard>

          <GlassCard className="space-y-3">
            <h2 className="text-sm font-semibold text-white">Trigger Webhook</h2>
            <form onSubmit={triggerN8nWebhook} className="space-y-3">
              <input
                required
                value={whPath}
                onChange={(e) => setWhPath(e.target.value)}
                placeholder="Webhook path after /webhook/, e.g. daily-summary"
                className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] px-3 py-2 text-xs text-white font-mono"
              />
              <textarea
                rows={4}
                value={whPayload}
                onChange={(e) => setWhPayload(e.target.value)}
                placeholder='{"key": "value"}'
                className="w-full rounded-xl bg-white/[0.08] border border-white/[0.14] p-2.5 text-xs text-white font-mono"
              />
              <GlassButton type="submit" size="sm" variant="primary">
                <Webhook className="h-3.5 w-3.5" />
                Invoke Webhook
              </GlassButton>
            </form>
            {n8nResult && (
              <pre className="rounded-2xl bg-black/45 p-3 text-[11px] font-mono text-white/80 overflow-x-auto max-h-40">
                {JSON.stringify(n8nResult, null, 2)}
              </pre>
            )}
          </GlassCard>
        </div>
      )}
    </PageTransition>
  )
}
