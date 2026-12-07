import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export const ACCENTS = {
  blue: { id: 'blue', label: 'Sapphire', hex: '#4F6EF7', rgb: '79 110 247' },
  violet: { id: 'violet', label: 'Violet', hex: '#8B5CF6', rgb: '139 92 246' },
  teal: { id: 'teal', label: 'Teal', hex: '#14B8A6', rgb: '20 184 166' },
  orange: { id: 'orange', label: 'Amber', hex: '#F97316', rgb: '249 115 22' },
  pink: { id: 'pink', label: 'Rose', hex: '#EC4899', rgb: '236 72 153' },
}

export const WALLPAPER_PRESETS = [
  {
    id: 'studio-warm',
    label: 'Warm Bokeh Studio',
    gradient: 'radial-gradient(circle at 18% 20%, rgba(164, 118, 72, 0.52), transparent 46%), radial-gradient(circle at 82% 72%, rgba(92, 128, 86, 0.44), transparent 48%), radial-gradient(circle at 52% 45%, rgba(94, 70, 56, 0.4), transparent 60%), linear-gradient(135deg, #1b1613 0%, #24211e 48%, #1d261e 100%)',
    preview: '#6b4e38',
  },
  {
    id: 'midnight-glass',
    label: 'Midnight Indigo',
    gradient: 'radial-gradient(circle at 22% 24%, rgba(79, 110, 247, 0.45), transparent 48%), radial-gradient(circle at 80% 78%, rgba(139, 92, 246, 0.35), transparent 50%), linear-gradient(140deg, #11131d 0%, #171825 52%, #131622 100%)',
    preview: '#344796',
  },
  {
    id: 'emerald-lounge',
    label: 'Sage Atrium',
    gradient: 'radial-gradient(circle at 20% 25%, rgba(20, 184, 166, 0.36), transparent 45%), radial-gradient(circle at 82% 75%, rgba(132, 169, 92, 0.34), transparent 50%), linear-gradient(140deg, #121c19 0%, #19241e 55%, #161b18 100%)',
    preview: '#1a665a',
  },
  {
    id: 'amber-dusk',
    label: 'Terracotta Dusk',
    gradient: 'radial-gradient(circle at 18% 22%, rgba(249, 115, 22, 0.38), transparent 46%), radial-gradient(circle at 85% 75%, rgba(236, 72, 153, 0.28), transparent 48%), linear-gradient(135deg, #1f1412 0%, #271b18 55%, #191318 100%)',
    preview: '#994726',
  },
]

let _toastSeq = 1

export const useUIStore = create(
  persist(
    (set, get) => ({
      accent: 'blue',
      density: 'comfortable',
      wallpaper: { mode: 'preset', id: 'studio-warm', url: '' },
      notificationPrefs: {
        taskComplete: true,
        providerFailover: true,
        workflowFailure: true,
        scheduleReminder: true,
      },
      toasts: [],
      liveRun: null,
      omniboxQuery: '',
      omniboxOpen: false,
      quickActionOpen: false,
      workspaceMenuOpen: false,
      profileMenuOpen: false,
      mobileDockOpen: false,
      navHistory: [],

      setAccent: (accentId) => {
        const next = ACCENTS[accentId] ? accentId : 'blue'
        set({ accent: next })
      },
      setDensity: (density) => set({ density: density === 'compact' ? 'compact' : 'comfortable' }),
      toggleDensity: () =>
        set((s) => ({ density: s.density === 'compact' ? 'comfortable' : 'compact' })),
      setWallpaper: (wallpaper) => set({ wallpaper }),
      setNotificationPref: (key, val) =>
        set((s) => ({ notificationPrefs: { ...s.notificationPrefs, [key]: Boolean(val) } })),

      pushToast: ({ title, detail = '', severity = 'info', retry = null, duration = 4200 }) => {
        const id = `t_${Date.now()}_${_toastSeq++}`
        set((s) => {
          const filtered = s.toasts.filter((t) => !(t.title === title && t.detail === detail))
          return { toasts: [...filtered.slice(-1), { id, title, detail, severity, retry }] }
        })
        if (duration > 0) {
          setTimeout(() => {
            get().dismissToast(id)
          }, duration)
        }
        return id
      },

      dismissToast: (id) =>
        set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),

      setLiveRun: (liveRun) => set({ liveRun }),
      clearLiveRun: () => set({ liveRun: null }),

      setOmniboxQuery: (omniboxQuery) => set({ omniboxQuery }),
      setOmniboxOpen: (omniboxOpen) => set({ omniboxOpen }),
      setQuickActionOpen: (quickActionOpen) => set({ quickActionOpen }),
      setWorkspaceMenuOpen: (workspaceMenuOpen) => set({ workspaceMenuOpen }),
      setProfileMenuOpen: (profileMenuOpen) => set({ profileMenuOpen }),
      setMobileDockOpen: (mobileDockOpen) => set({ mobileDockOpen }),
      closeAllPopovers: () =>
        set({
          omniboxOpen: false,
          quickActionOpen: false,
          workspaceMenuOpen: false,
          profileMenuOpen: false,
          mobileDockOpen: false,
        }),

      recordNavigation: (pathname) =>
        set((s) => {
          const hist = s.navHistory || []
          if (hist[hist.length - 1] === pathname) return s
          return { navHistory: [...hist.slice(-19), pathname] }
        }),

      popNavigation: () => {
        const hist = get().navHistory || []
        if (hist.length <= 1) return null
        const nextHist = hist.slice(0, -1)
        set({ navHistory: nextHist })
        return nextHist[nextHist.length - 1] || null
      },

      resetLocalPrefs: () =>
        set({
          accent: 'blue',
          density: 'comfortable',
          wallpaper: { mode: 'preset', id: 'studio-warm', url: '' },
          notificationPrefs: {
            taskComplete: true,
            providerFailover: true,
            workflowFailure: true,
            scheduleReminder: true,
          },
        }),
    }),
    {
      name: 'autopilot-glass-ui',
      partialize: (state) => ({
        accent: state.accent,
        density: state.density,
        wallpaper: state.wallpaper,
        notificationPrefs: state.notificationPrefs,
      }),
    }
  )
)

export function applyThemeTokens(accentId, density) {
  const acc = ACCENTS[accentId] || ACCENTS.blue
  const root = document.documentElement
  root.style.setProperty('--accent', acc.hex)
  root.style.setProperty('--accent-rgb', acc.rgb)
  root.style.setProperty('--accent-soft', `${acc.hex}38`)
  root.setAttribute('data-density', density === 'compact' ? 'compact' : 'comfortable')
}
