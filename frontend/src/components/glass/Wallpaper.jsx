import React from 'react'
import { useUIStore, WALLPAPER_PRESETS } from '../../store/useUIStore'

export function Wallpaper() {
  const wallpaper = useUIStore((s) => s.wallpaper)
  const preset = WALLPAPER_PRESETS.find((p) => p.id === wallpaper?.id) || WALLPAPER_PRESETS[0]
  const customUrl = wallpaper?.mode === 'custom' && wallpaper?.url ? wallpaper.url : ''

  return (
    <div
      aria-hidden="true"
      className="fixed inset-0 -z-10 overflow-hidden pointer-events-none select-none"
    >
      {customUrl ? (
        <div
          className="absolute inset-0 bg-cover bg-center scale-105"
          style={{ backgroundImage: `url("${customUrl}")` }}
        />
      ) : (
        <div className="absolute inset-0" style={{ background: preset.gradient }} />
      )}
      {/* Ambient soft depth vignette + bokeh highlights */}
      <div
        className="absolute -top-24 -left-24 h-96 w-96 rounded-full opacity-25 blur-3xl"
        style={{ background: 'radial-gradient(circle, rgba(255,214,170,0.45), transparent 70%)' }}
      />
      <div
        className="absolute -bottom-32 right-0 h-[420px] w-[420px] rounded-full opacity-20 blur-3xl"
        style={{ background: 'radial-gradient(circle, rgb(var(--accent-rgb)), transparent 70%)' }}
      />
      <div className="absolute inset-0 bg-black/25" />
    </div>
  )
}
