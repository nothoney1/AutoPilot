import { create } from 'zustand'
import { api } from '../services/api'

const TOKEN_KEY = 'autopilot_session_token'

function readToken() {
  try { return localStorage.getItem(TOKEN_KEY) || '' } catch { return '' }
}
function writeToken(t) {
  try {
    if (t) localStorage.setItem(TOKEN_KEY, t)
    else localStorage.removeItem(TOKEN_KEY)
  } catch { /* ignore */ }
}

export const useAuthStore = create((set, get) => ({
  user: null,
  token: readToken(),
  loading: true,
  loginRequired: false,

  setToken: (t) => {
    writeToken(t)
    set({ token: t || '' })
  },

  refresh: async () => {
    set({ loading: true })
    try {
      const status = await api.authStatus()
      const loginRequired = !!status?.login_enabled
      let user = status?.user || null
      const token = get().token
      if (token && !user) {
        try {
          const me = await api.authMe()
          user = me?.user || null
        } catch {
          writeToken('')
          set({ token: '' })
          user = null
        }
      }
      set({ user, loginRequired, loading: false })
      return { user, loginRequired }
    } catch {
      set({ loading: false })
      return { user: null, loginRequired: false }
    }
  },

  bootstrap: async (username, password, displayName) => {
    const res = await api.authBootstrap({ username, password, display_name: displayName })
    get().setToken(res.token)
    set({ user: res.user })
    return res.user
  },

  login: async (username, password) => {
    const res = await api.authLogin({ username, password })
    get().setToken(res.token)
    set({ user: res.user })
    return res.user
  },

  logout: async () => {
    try { await api.authLogout() } catch { /* ignore */ }
    get().setToken('')
    set({ user: null })
  },
}))