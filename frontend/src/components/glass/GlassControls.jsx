import React, { useEffect } from 'react'
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion'
import { X, RefreshCw, AlertTriangle } from 'lucide-react'
import { GLASS_SPRING } from './motion'

export function GlassCard({
  children,
  className = '',
  interactive = false,
  accentGlow = false,
  onClick,
  as = 'div',
  style = {},
  ...rest
}) {
  const Tag = interactive || onClick ? motion.div : as
  const motionProps =
    interactive || onClick
      ? {
          whileHover: { y: -2, scale: 1.005 },
          whileTap: onClick ? { scale: 0.992 } : undefined,
          transition: { duration: 0.16 },
        }
      : {}

  return (
    <Tag
      onClick={onClick}
      style={{
        padding: 'var(--card-p)',
        boxShadow: accentGlow
          ? '0 20px 44px -12px rgba(0,0,0,0.45), 0 0 28px -8px var(--accent-soft), inset 0 1px 0 rgba(255,255,255,0.16)'
          : undefined,
        ...style,
      }}
      className={`glass-card rounded-[28px] transition-colors duration-200 ${
        interactive || onClick ? 'cursor-pointer hover:bg-white/[0.11]' : ''
      } ${className}`}
      {...motionProps}
      {...rest}
    >
      {children}
    </Tag>
  )
}

export function GlassButton({
  children,
  variant = 'secondary',
  size = 'md',
  className = '',
  loading = false,
  disabled = false,
  type = 'button',
  onClick,
  ...rest
}) {
  const variants = {
    primary:
      'bg-accent text-white shadow-[0_8px_24px_-6px_rgba(var(--accent-rgb),0.6)] hover:brightness-110 border border-white/20',
    secondary:
      'bg-white/[0.10] hover:bg-white/[0.17] text-white/90 border border-white/[0.16] shadow-glass-pill',
    ghost:
      'bg-transparent hover:bg-white/[0.08] text-white/75 hover:text-white border border-transparent',
    danger:
      'bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 border border-rose-400/30',
    success:
      'bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-200 border border-emerald-400/30',
  }
  const sizes = {
    xs: 'px-2.5 py-1 text-xs rounded-full gap-1',
    sm: 'px-3.5 py-1.5 text-xs rounded-full gap-1.5',
    md: 'px-4 py-2 text-sm rounded-full gap-2',
    lg: 'px-5 py-2.5 text-sm rounded-full gap-2 font-medium',
  }

  return (
    <button
      type={type}
      disabled={disabled || loading}
      onClick={onClick}
      className={`inline-flex items-center justify-center font-medium transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 disabled:opacity-45 disabled:cursor-not-allowed active:scale-[0.98] ${
        variants[variant] || variants.secondary
      } ${sizes[size] || sizes.md} ${className}`}
      {...rest}
    >
      {loading && (
        <span className="h-3.5 w-3.5 rounded-full border-2 border-white/30 border-t-white animate-spin" />
      )}
      {children}
    </button>
  )
}

export function Toggle({ checked, onChange, label, description, disabled = false, id }) {
  return (
    <label
      htmlFor={id}
      className={`flex items-center justify-between gap-3 ${
        disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
      }`}
    >
      {(label || description) && (
        <div className="min-w-0">
          {label && <div className="text-sm font-medium text-white/90">{label}</div>}
          {description && <div className="text-xs text-white/55 mt-0.5">{description}</div>}
        </div>
      )}
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={Boolean(checked)}
        aria-label={label || 'Toggle'}
        disabled={disabled}
        onClick={() => !disabled && onChange?.(!checked)}
        className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border p-0.5 transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
          checked
            ? 'bg-accent border-white/25'
            : 'bg-white/[0.12] border-white/[0.18]'
        }`}
      >
        <motion.span
          layout
          transition={GLASS_SPRING}
          className={`inline-block h-4 w-4 rounded-full bg-white shadow-md ${
            checked ? 'translate-x-5' : 'translate-x-0.5'
          }`}
        />
      </button>
    </label>
  )
}

export function Segmented({ options, value, onChange, size = 'sm', className = '', layoutId = 'seg' }) {
  return (
    <div
      className={`inline-flex items-center gap-1 rounded-full bg-white/[0.06] border border-white/[0.12] p-1 ${className}`}
      role="tablist"
    >
      {options.map((opt) => {
        const active = opt.value === value
        return (
          <button
            key={opt.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange?.(opt.value)}
            className={`relative rounded-full font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
              size === 'xs' ? 'px-2.5 py-1 text-xs' : 'px-3.5 py-1.5 text-xs'
            } ${active ? 'text-white' : 'text-white/60 hover:text-white/85'}`}
          >
            {active && (
              <motion.span
                layoutId={layoutId}
                transition={GLASS_SPRING}
                className="absolute inset-0 rounded-full bg-white/[0.18] border border-white/20 shadow-sm"
              />
            )}
            <span className="relative z-10 flex items-center gap-1.5">{opt.label}</span>
          </button>
        )
      })}
    </div>
  )
}

export function Gauge({ value = 0, label = '', sublabel = '', size = 124 }) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0))
  const r = 44
  const cx = 60
  const cy = 56
  const circ = Math.PI * r
  const offset = circ - (pct / 100) * circ

  return (
    <div className="flex flex-col items-center justify-center">
      <svg width={size} height={size * 0.62} viewBox="0 0 120 74" aria-label={label || 'Gauge'}>
        <defs>
          <linearGradient id="glassGaugeGrad" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="rgb(var(--accent-rgb))" />
            <stop offset="100%" stopColor="#34D399" />
          </linearGradient>
        </defs>
        <path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`}
          fill="none"
          stroke="rgba(255,255,255,0.12)"
          strokeWidth="9"
          strokeLinecap="round"
        />
        <motion.path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`}
          fill="none"
          stroke="url(#glassGaugeGrad)"
          strokeWidth="9"
          strokeLinecap="round"
          strokeDasharray={circ}
          initial={{ strokeDashoffset: circ }}
          animate={{ strokeDashoffset: offset }}
          transition={{ duration: 0.7, ease: 'easeOut' }}
        />
        <text
          x={cx}
          y={cy - 10}
          textAnchor="middle"
          className="fill-white text-[19px] font-semibold tabular-nums"
        >
          {Math.round(pct)}%
        </text>
      </svg>
      {label && <div className="text-xs font-medium text-white/80 mt-0.5">{label}</div>}
      {sublabel && <div className="text-[11px] text-white/50">{sublabel}</div>}
    </div>
  )
}

export function Sparkline({ data = [], height = 38, color = 'rgb(var(--accent-rgb))' }) {
  if (!data.length) {
    return (
      <div
        className="w-full flex items-center justify-center text-[11px] text-white/35"
        style={{ height }}
      >
        No data yet
      </div>
    )
  }
  const vals = data.map((d) => (typeof d === 'number' ? d : Number(d?.value ?? d?.total ?? 0)))
  const min = Math.min(...vals)
  const max = Math.max(...vals, min + 1)
  const w = 180
  const pts = vals
    .map((v, i) => {
      const x = vals.length === 1 ? w / 2 : (i / (vals.length - 1)) * w
      const y = height - 4 - ((v - min) / (max - min)) * (height - 10)
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')

  return (
    <svg viewBox={`0 0 ${w} ${height}`} className="w-full overflow-visible" style={{ height }}>
      <polyline
        fill="none"
        stroke={color}
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
      />
    </svg>
  )
}

export function Drawer({ open, onClose, title, subtitle, children, width = 'max-w-lg', actions }) {
  const reduce = useReducedMotion()

  useEffect(() => {
    if (!open) return
    const onKey = (e) => {
      if (e.key === 'Escape') onClose?.()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex justify-end p-3 sm:p-5">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0, pointerEvents: 'none' }}
            transition={{ duration: 0.14 }}
            onClick={onClose}
            className="fixed inset-0 bg-black/50 backdrop-blur-sm"
          />
          <motion.aside
            role="dialog"
            aria-modal="true"
            aria-label={title || 'Inspector'}
            initial={reduce ? { opacity: 1 } : { opacity: 0, x: 36 }}
            animate={{ opacity: 1, x: 0 }}
            exit={reduce ? { opacity: 0 } : { opacity: 0, x: 28, pointerEvents: 'none' }}
            transition={{ duration: 0.16 }}
            className={`relative z-10 w-full ${width} h-full rounded-[32px] bg-[#231f1d]/90 backdrop-blur-2xl border border-white/[0.16] shadow-glass-window flex flex-col overflow-hidden`}
          >
            <div className="flex items-start justify-between gap-3 px-6 py-4 border-b border-white/[0.1]">
              <div className="min-w-0">
                <h2 className="text-base font-semibold text-white truncate">{title}</h2>
                {subtitle && <p className="text-xs text-white/55 mt-0.5 truncate">{subtitle}</p>}
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {actions}
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Close drawer"
                  className="h-8 w-8 rounded-full bg-white/[0.08] hover:bg-white/[0.18] flex items-center justify-center text-white/75 hover:text-white transition"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-y-auto glass-scroll p-6">{children}</div>
          </motion.aside>
        </div>
      )}
    </AnimatePresence>
  )
}

export function Skeleton({ className = 'h-4 w-full', rounded = 'rounded-xl' }) {
  return <div className={`animate-pulse bg-white/[0.10] ${rounded} ${className}`} />
}

export function Badge({ children, tone = 'neutral', className = '' }) {
  const tones = {
    neutral: 'bg-white/[0.1] text-white/80 border-white/[0.14]',
    accent: 'bg-accent/20 text-white border-accent/40',
    success: 'bg-emerald-500/20 text-emerald-200 border-emerald-400/30',
    warning: 'bg-amber-500/20 text-amber-200 border-amber-400/30',
    danger: 'bg-rose-500/20 text-rose-200 border-rose-400/30',
    info: 'bg-sky-500/20 text-sky-200 border-sky-400/30',
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tabular-nums ${
        tones[tone] || tones.neutral
      } ${className}`}
    >
      {children}
    </span>
  )
}

export function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="glass-card rounded-[28px] p-10 text-center flex flex-col items-center justify-center">
      {Icon && (
        <div className="h-12 w-12 rounded-2xl bg-white/[0.08] border border-white/[0.14] flex items-center justify-center text-white/70 mb-3">
          <Icon className="h-5 w-5" />
        </div>
      )}
      <h3 className="text-sm font-semibold text-white">{title}</h3>
      {description && <p className="text-xs text-white/60 max-w-md mt-1">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function ErrorBanner({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="glass-card rounded-2xl border-rose-400/30 bg-rose-500/15 px-4 py-3 flex items-center justify-between gap-3">
      <div className="flex items-center gap-2.5 min-w-0">
        <AlertTriangle className="h-4 w-4 text-rose-300 shrink-0" />
        <span className="text-xs text-rose-100 truncate">{String(error.message || error)}</span>
      </div>
      {onRetry && (
        <GlassButton size="xs" variant="danger" onClick={onRetry}>
          <RefreshCw className="h-3 w-3" />
          Retry
        </GlassButton>
      )}
    </div>
  )
}
