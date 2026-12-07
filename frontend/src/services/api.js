import axios from 'axios'

function genRequestId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID()
  }
  return `req_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`
}

export const http = axios.create({
  baseURL: '/api',
  timeout: 45000,
})

http.interceptors.request.use((config) => {
  config.headers = config.headers || {}
  config.headers['X-Request-Id'] = genRequestId()
  try {
    const token = localStorage.getItem('autopilot_api_token')
    if (token) {
      config.headers['Authorization'] = `Bearer ${token}`
    }
  } catch {
    // ignore storage errors
  }
  return config
})

http.interceptors.response.use(
  (res) => res,
  (err) => {
    const status = err?.response?.status || 0
    const rawDetail =
      err?.response?.data?.detail ||
      err?.response?.data?.error ||
      err?.response?.data?.message ||
      err?.message ||
      'Request failed'
    const message = Array.isArray(rawDetail)
      ? rawDetail.map((d) => d.msg || JSON.stringify(d)).join('; ')
      : String(rawDetail)
    const normalized = new Error(message)
    normalized.status = status
    normalized.detail = message
    return Promise.reject(normalized)
  }
)

export const api = {
  health: () => http.get('/health').then((r) => r.data),
  authStatus: () => http.get('/auth/status').then((r) => r.data),

  providers: {
    list: () => http.get('/providers').then((r) => r.data.providers || []),
    create: (payload) => http.post('/providers', payload).then((r) => r.data.provider),
    update: (name, payload) => http.put(`/providers/${encodeURIComponent(name)}`, payload).then((r) => r.data.provider),
    remove: (name) => http.delete(`/providers/${encodeURIComponent(name)}`).then((r) => r.data),
    test: (name) => http.post(`/providers/${encodeURIComponent(name)}/test`).then((r) => r.data),
    health: (live = false) => http.get('/providers/health', { params: { live } }).then((r) => r.data),
  },

  tasks: {
    list: (limit = 100, offset = 0) => http.get('/tasks', { params: { limit, offset } }).then((r) => r.data),
    get: (id) => http.get(`/tasks/${encodeURIComponent(id)}`).then((r) => r.data),
    trace: (id) => http.get(`/tasks/${encodeURIComponent(id)}/trace`).then((r) => r.data),
    execute: (payload) => http.post('/tasks/execute', payload).then((r) => r.data),
    cancel: (id) => http.post(`/tasks/${encodeURIComponent(id)}/cancel`).then((r) => r.data),
    rerun: (id, asyncMode = false) =>
      http.post(`/tasks/${encodeURIComponent(id)}/rerun`, null, { params: { async_mode: asyncMode } }).then((r) => r.data),
    remove: (id) => http.delete(`/tasks/${encodeURIComponent(id)}`).then((r) => r.data),
  },

  workflows: {
    list: () => http.get('/workflows').then((r) => r.data.workflows || []),
    get: (id) => http.get(`/workflows/${encodeURIComponent(id)}`).then((r) => r.data.workflow),
    create: (payload) => http.post('/workflows', payload).then((r) => r.data.workflow),
    update: (id, payload) => http.put(`/workflows/${encodeURIComponent(id)}`, payload).then((r) => r.data.workflow),
    remove: (id) => http.delete(`/workflows/${encodeURIComponent(id)}`).then((r) => r.data),
    toggle: (id, enabled) => http.patch(`/workflows/${encodeURIComponent(id)}/toggle`, { enabled }).then((r) => r.data.workflow),
    run: (id, payload = { trigger: 'manual', async_mode: false }) =>
      http.post(`/workflows/${encodeURIComponent(id)}/run`, payload).then((r) => r.data),
    runs: (workflowId = null, limit = 50) =>
      http.get('/workflows/runs', { params: { workflow_id: workflowId || undefined, limit } }).then((r) => r.data.runs || []),
    runById: (runId) => http.get(`/workflows/runs/${encodeURIComponent(runId)}`).then((r) => r.data.run),
  },

  schedules: {
    list: () => http.get('/schedules').then((r) => r.data),
    create: (payload) => http.post('/schedules', payload).then((r) => r.data),
    update: (id, payload) => http.put(`/schedules/${encodeURIComponent(id)}`, payload).then((r) => r.data),
    toggle: (id, is_active) => http.patch(`/schedules/${encodeURIComponent(id)}`, { is_active }).then((r) => r.data),
    remove: (id) => http.delete(`/schedules/${encodeURIComponent(id)}`).then((r) => r.data),
    runNow: (id) => http.post(`/schedules/${encodeURIComponent(id)}/run`).then((r) => r.data),
    runs: (jobId = null) =>
      http.get('/schedules/runs', { params: { job_id: jobId || undefined } }).then((r) => r.data.runs || []),
  },

  tools: {
    list: () => http.get('/tools').then((r) => (Array.isArray(r.data) ? r.data : r.data.tools || [])),
    toggle: (name, enabled) => http.patch(`/tools/${encodeURIComponent(name)}/toggle`, { enabled }).then((r) => r.data),
    test: (name, params = {}) => http.post(`/tools/${encodeURIComponent(name)}/test`, { params }).then((r) => r.data),
  },

  memory: {
    query: (query = '', top_k = 100) => http.get('/memory', { params: { query, top_k } }).then((r) => r.data),
    clear: () => http.delete('/memory').then((r) => r.data),
    remove: (id) => http.delete(`/memory/${encodeURIComponent(id)}`).then((r) => r.data),
  },

  events: {
    list: (params = {}) => http.get('/events', { params }).then((r) => r.data),
    markRead: (ids = null, archive = false) => http.post('/events/read', { ids, archive }).then((r) => r.data),
  },

  analytics: {
    get: (range = 'week') => http.get('/analytics', { params: { range } }).then((r) => r.data),
    insights: () => http.get('/insights').then((r) => r.data.insights || []),
  },

  n8n: {
    status: () => http.get('/n8n/status').then((r) => r.data),
    workflows: () => http.get('/n8n/workflows').then((r) => r.data),
    run: (webhook_path, payload = {}) => http.post('/n8n/run', { webhook_path, payload }).then((r) => r.data),
  },

  search: {
    run: (payload) => http.post('/search', payload).then((r) => r.data),
  },

  social: {
    post: (payload) => http.post('/social/post', payload).then((r) => r.data),
    youtubeIdeas: (payload) => http.post('/ideas/youtube', payload).then((r) => r.data),
  },

  benchmarks: {
    run: () => http.post('/benchmarks/run').then((r) => r.data),
    latest: () => http.get('/benchmarks/latest').then((r) => r.data),
  },

  settings: {
    get: () => http.get('/settings').then((r) => r.data),
    update: (payload) => http.post('/settings', payload).then((r) => r.data),
    profile: () => http.get('/profile').then((r) => r.data),
    updateProfile: (payload) => http.put('/profile', payload).then((r) => r.data),
    app: () => http.get('/settings/app').then((r) => r.data),
    updateApp: (payload) => http.put('/settings/app', payload).then((r) => r.data),
    reset: (confirm, clear_history = false) => http.post('/settings/reset', { confirm, clear_history }).then((r) => r.data),
  },

  auth: {
    status: () => http.get('/auth/status').then((r) => r.data),
    bootstrap: (payload) => http.post('/auth/bootstrap', payload).then((r) => r.data),
    login: (payload) => http.post('/auth/login', payload).then((r) => r.data),
    logout: () => http.post('/auth/logout').then((r) => r.data),
    me: () => http.get('/auth/me').then((r) => r.data),
  },

  users: {
    list: () => http.get('/users').then((r) => r.data.users || []),
    create: (payload) => http.post('/users', payload).then((r) => r.data.user),
    update: (id, payload) => http.patch(`/users/${encodeURIComponent(id)}`, payload).then((r) => r.data.user),
    remove: (id) => http.delete(`/users/${encodeURIComponent(id)}`).then((r) => r.data),
  },

  account: {
    update: (payload) => http.put('/account', payload).then((r) => r.data.user),
  },

  uploads: {
    send: (file, purpose = 'chat') => {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('purpose', purpose)
      return http.post('/uploads', fd, { headers: { 'Content-Type': 'multipart/form-data' } }).then((r) => r.data)
    },
  },
}
