import React, { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Search, Play, Wrench, CheckCircle2, AlertTriangle, Globe, Monitor } from 'lucide-react'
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
  Skeleton,
  Toggle,
} from '../components/glass/GlassControls'

function categorizeTool(t) {
  const n = (t.name || '').toLowerCase()
  if (n.startsWith('browser_')) return 'browser'
  if (n.startsWith('desktop_') || n.includes('screenshot') || n.startsWith('mouse_') || n.startsWith('keyboard_')) return 'desktop'
  if (n.includes('file') || n.includes('directory') || n.includes('csv') || n.includes('excel') || n.includes('pdf') || n.includes('docx')) return 'files'
  if (n.includes('search') || n.includes('fetch_webpage') || n.includes('answer_')) return 'web'
  if (n.startsWith('x_') || n.startsWith('youtube_') || n.startsWith('instagram_')) return 'social'
  if (n.includes('email') || n.includes('calendar') || n.includes('comms')) return 'comms'
  if (n.includes('schedule')) return 'scheduler'
  if (n.includes('n8n')) return 'n8n'
  if (n.includes('benchmark')) return 'benchmarks'
  if (n.includes('datetime') || n.includes('system')) return 'system'
  return 'automation'
}

export default function Tools() {
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const pushToast = useUIStore((s) => s.pushToast)

  const [rawSearch, setRawSearch] = useState(() => searchParams.get('q') || '')
  const [search, setSearch] = useState(() => (searchParams.get('q') || '').toLowerCase())
  const [category, setCategory] = useState('all')
  const [activeTool, setActiveTool] = useState(null)
  const [formValues, setFormValues] = useState({})
  const [testing, setTesting] = useState(false)
  const [testOutput, setTestOutput] = useState(null)

  useEffect(() => {
    const t = setTimeout(() => setSearch(rawSearch.trim().toLowerCase()), 200)
    return () => clearTimeout(t)
  }, [rawSearch])

  const { data: tools = [], isLoading, error, refetch } = useQuery({
    queryKey: ['tools'],
    queryFn: () => api.tools.list(),
  })

  const categories = useMemo(() => {
    const set = new Set(['all'])
    tools.forEach((t) => set.add(categorizeTool(t)))
    return Array.from(set)
  }, [tools])

  const filtered = useMemo(() => {
    return tools.filter((t) => {
      if (category !== 'all' && categorizeTool(t) !== category) return false
      if (!search) return true
      return (
        t.name.toLowerCase().includes(search) ||
        (t.description || '').toLowerCase().includes(search) ||
        (t.supported_intents || []).some((i) => i.toLowerCase().includes(search))
      )
    })
  }, [tools, category, search])

  const handleToggle = async (tool, enabled) => {
    try {
      await api.tools.toggle(tool.name, enabled)
      queryClient.invalidateQueries({ queryKey: ['tools'] })
      pushToast({ title: `${tool.name} ${enabled ? 'enabled' : 'disabled'}`, severity: 'info' })
    } catch (err) {
      pushToast({ title: 'Toggle failed', detail: err.message, severity: 'error' })
    }
  }

  const openTester = (tool, defaultsOverride = {}) => {
    const init = {}
    Object.entries(tool.parameters || {}).forEach(([k, spec]) => {
      if (defaultsOverride[k] !== undefined) init[k] = defaultsOverride[k]
      else if (spec?.default !== undefined) init[k] = spec.default
      else if (spec?.type === 'boolean') init[k] = false
      else init[k] = ''
    })
    setFormValues(init)
    setTestOutput(null)
    setActiveTool(tool)
  }

  const openPresetTool = (name, presetParams = {}) => {
    const found = tools.find((t) => t.name === name)
    if (found) openTester(found, presetParams)
  }

  const runToolTest = async (e) => {
    e.preventDefault()
    if (!activeTool || testing) return
    setTesting(true)
    setTestOutput(null)

    const payload = {}
    Object.entries(formValues).forEach(([k, val]) => {
      const spec = activeTool.parameters?.[k] || {}
      if (val === '' && !(activeTool.required_inputs || []).includes(k)) return
      if (spec.type === 'integer' || spec.type === 'number') {
        const num = Number(val)
        if (!Number.isNaN(num)) payload[k] = num
      } else if (spec.type === 'object' || spec.type === 'array') {
        try {
          payload[k] = typeof val === 'string' && val.trim() ? JSON.parse(val) : val
        } catch {
          payload[k] = val
        }
      } else {
        payload[k] = val
      }
    })

    try {
      const res = await api.tools.test(activeTool.name, payload)
      const pathStr = res.result?.screenshot_path || res.result?.path
      const imgUrl =
        pathStr && String(pathStr).match(/\.(png|jpg|jpeg|webp)$/i)
          ? `/api/lab/screenshots/${encodeURIComponent(String(pathStr).split(/[/\\]/).pop())}?t=${Date.now()}`
          : ''
      setTestOutput({ ok: true, imgUrl, ...res })
      queryClient.invalidateQueries({ queryKey: ['tools'] })
      queryClient.invalidateQueries({ queryKey: ['analytics'] })
      pushToast({ title: `${activeTool.name} passed (${res.latency_ms}ms)`, severity: 'success' })
    } catch (err) {
      setTestOutput({ ok: false, error: err.message })
      pushToast({ title: `${activeTool.name} test failed`, detail: err.message, severity: 'error' })
    } finally {
      setTesting(false)
    }
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Tools</h1>
          <p className="text-xs text-white/60 mt-0.5 tabular-nums">
            {tools.filter((t) => t.is_enabled).length} of {tools.length} tools enabled · toggle or test any tool directly
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <GlassButton
            size="xs"
            variant="secondary"
            onClick={() => openPresetTool('web_search', { query: 'Python automation' })}
          >
            <Search className="h-3 w-3" />
            Test Web Search
          </GlassButton>
          <GlassButton
            size="xs"
            variant="secondary"
            onClick={() => openPresetTool('browser_navigate', { url: 'https://example.com', headless: true })}
          >
            <Globe className="h-3 w-3" />
            Test Browser
          </GlassButton>
          <GlassButton
            size="xs"
            variant="secondary"
            onClick={() => openPresetTool('desktop_screenshot')}
          >
            <Monitor className="h-3 w-3" />
            Screenshot
          </GlassButton>
          <div className="flex items-center gap-2 rounded-full bg-white/[0.08] border border-white/[0.14] px-3 py-1.5">
            <Search className="h-3.5 w-3.5 text-white/45" />
            <input
              type="text"
              value={rawSearch}
              onChange={(e) => {
                setRawSearch(e.target.value)
                if (searchParams.has('q')) setSearchParams({}, { replace: true })
              }}
              placeholder="Search tools..."
              aria-label="Search tools"
              className="bg-transparent text-xs text-white placeholder:text-white/45 focus:outline-none w-40"
            />
          </div>
        </div>
      </div>

      {/* Category Filter Pills */}
      <div className="flex flex-wrap gap-1.5">
        {categories.map((cat) => (
          <button
            key={cat}
            type="button"
            onClick={() => setCategory(cat)}
            className={`rounded-full px-3 py-1 text-xs font-medium capitalize border transition ${
              category === cat
                ? 'bg-accent text-white border-white/25'
                : 'bg-white/[0.06] text-white/70 hover:text-white border-white/[0.10]'
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      <ErrorBanner error={error} onRetry={refetch} />

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          <Skeleton className="h-32" />
          <Skeleton className="h-32" />
          <Skeleton className="h-32" />
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Wrench}
          title="No tools match filter"
          description="Try clearing your search query or selecting 'all' categories."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {filtered.map((t) => {
            const total = t.total_calls || 0
            const rate = total ? Math.round(((t.successful_calls || 0) / total) * 100) : null
            return (
              <GlassCard key={t.name} className="flex flex-col justify-between gap-3">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-mono text-xs font-semibold text-white truncate">{t.name}</div>
                      <div className="text-[11px] text-white/55 capitalize">{categorizeTool(t)}</div>
                    </div>
                    <Toggle
                      id={`tool-tgl-${t.name}`}
                      checked={t.is_enabled}
                      onChange={(val) => handleToggle(t, val)}
                    />
                  </div>
                  <p className="text-xs text-white/70 mt-2 line-clamp-2">{t.description}</p>
                </div>

                <div className="flex items-center justify-between gap-2 pt-2 border-t border-white/[0.08]">
                  <div className="flex items-center gap-1.5 text-[11px] text-white/55 tabular-nums">
                    <span>{total} calls</span>
                    {rate !== null && <Badge tone={rate >= 80 ? 'success' : 'warning'}>{rate}%</Badge>}
                    {Number(t.avg_latency_ms) > 0 && <span>{Math.round(t.avg_latency_ms)}ms</span>}
                  </div>
                  <GlassButton size="xs" variant="secondary" onClick={() => openTester(t)}>
                    <Play className="h-3 w-3 text-accent" />
                    Test
                  </GlassButton>
                </div>
              </GlassCard>
            )
          })}
        </div>
      )}

      {/* Tool Test Drawer */}
      <Drawer
        open={Boolean(activeTool)}
        onClose={() => setActiveTool(null)}
        title={activeTool ? `Test: ${activeTool.name}` : 'Test Tool'}
        subtitle={activeTool?.description || ''}
      >
        {activeTool && (
          <form onSubmit={runToolTest} className="space-y-4">
            {Object.keys(activeTool.parameters || {}).length === 0 ? (
              <div className="rounded-2xl bg-white/[0.05] border border-white/[0.1] p-3 text-xs text-white/70">
                This tool takes zero parameters. Click Run Tool Test below to execute it directly.
              </div>
            ) : (
              Object.entries(activeTool.parameters || {}).map(([key, spec]) => {
                const req = (activeTool.required_inputs || []).includes(key)
                const type = spec?.type || 'string'
                return (
                  <div key={key}>
                    <label
                      htmlFor={`param-${key}`}
                      className="flex items-center justify-between text-xs font-medium text-white/85 mb-1"
                    >
                      <span className="font-mono">
                        {key} {req && <span className="text-rose-400">*</span>}
                      </span>
                      <span className="text-[10px] text-white/45 font-mono">{type}</span>
                    </label>
                    {spec?.description && (
                      <p className="text-[11px] text-white/55 mb-1.5">{spec.description}</p>
                    )}

                    {type === 'boolean' ? (
                      <Toggle
                        id={`param-${key}`}
                        checked={Boolean(formValues[key])}
                        onChange={(v) => setFormValues({ ...formValues, [key]: v })}
                        label={formValues[key] ? 'True' : 'False'}
                      />
                    ) : type === 'object' || type === 'array' ? (
                      <textarea
                        id={`param-${key}`}
                        rows={3}
                        value={
                          typeof formValues[key] === 'string'
                            ? formValues[key]
                            : JSON.stringify(formValues[key] || {}, null, 2)
                        }
                        onChange={(e) => setFormValues({ ...formValues, [key]: e.target.value })}
                        placeholder={type === 'array' ? '[]' : '{}'}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.16] p-2.5 text-xs font-mono text-white"
                      />
                    ) : (
                      <input
                        id={`param-${key}`}
                        required={req}
                        type={type === 'integer' || type === 'number' ? 'number' : 'text'}
                        value={formValues[key] ?? ''}
                        onChange={(e) => setFormValues({ ...formValues, [key]: e.target.value })}
                        placeholder={`Enter ${key}...`}
                        className="w-full rounded-xl bg-white/[0.08] border border-white/[0.16] px-3 py-2 text-xs text-white focus:outline-none focus:border-accent"
                      />
                    )}
                  </div>
                )
              })
            )}

            <div className="flex justify-end gap-2">
              <GlassButton variant="ghost" onClick={() => setActiveTool(null)}>Close</GlassButton>
              <GlassButton type="submit" variant="primary" loading={testing}>
                <Play className="h-3.5 w-3.5" />
                Run Tool Test
              </GlassButton>
            </div>

            {testOutput && (
              <div
                className={`rounded-2xl border p-3.5 space-y-2 ${
                  testOutput.ok
                    ? 'bg-emerald-500/10 border-emerald-400/30'
                    : 'bg-rose-500/15 border-rose-400/30'
                }`}
              >
                <div className="flex items-center justify-between text-xs font-semibold">
                  <span className="flex items-center gap-1.5 text-white">
                    {testOutput.ok ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-rose-400" />
                    )}
                    {testOutput.ok ? 'Succeeded' : 'Validation / Execution Error'}
                  </span>
                  {testOutput.latency_ms !== undefined && (
                    <Badge tone="neutral">{testOutput.latency_ms}ms</Badge>
                  )}
                </div>
                {testOutput.imgUrl && (
                  <img
                    src={testOutput.imgUrl}
                    alt="Tool screenshot preview"
                    className="rounded-xl border border-white/15 max-h-56 object-contain"
                  />
                )}
                <pre className="rounded-xl bg-black/45 p-2.5 text-[11px] font-mono text-white/85 overflow-x-auto max-h-64">
                  {testOutput.ok ? JSON.stringify(testOutput.result, null, 2) : testOutput.error}
                </pre>
              </div>
            )}
          </form>
        )}
      </Drawer>
    </PageTransition>
  )
}
