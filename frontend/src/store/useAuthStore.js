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
  googleEnabled: false,

  setToken: (t) => {
    writeToken(t)
    set({ token: t || '' })
  },

  /** Store the session issued by the Google callback and load the account. */
  completeLogin: async (token) => {
    get().setToken(token)
    const me = await api.authMe()
    set({ user: me?.user || null })
    return me?.user || null
  },

  refresh: async () => {
    set({ loading: true })
    try {
      const status = await api.authStatus()
      const loginRequired = !!status?.login_enabled
      const googleEnabled = !!status?.google_enabled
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
      set({ user, loginRequired, googleEnabled, loading: false })
      return { user, loginRequired, googleEnabled }
    } catch {
      set({ loading: false })
      return { user: null, loginRequired: false, googleEnabled: false }
    }
  },

  logout: async () => {
    try { await api.authLogout() } catch { /* ignore */ }
    get().setToken('')
    set({ user: null })
  },
}))