import React from 'react'
import { motion, useReducedMotion } from 'framer-motion'

export const GLASS_SPRING = { type: 'spring', stiffness: 420, damping: 32, mass: 0.9 }
export const DETENT_SPRING = { type: 'spring', stiffness: 520, damping: 28, mass: 0.7 }
export const SMOOTH_EASE = [0.22, 1, 0.36, 1]

export function PageTransition({ children, className = '' }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      initial={reduce ? { opacity: 1 } : { opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={reduce ? { opacity: 0 } : { opacity: 0, y: -8 }}
      transition={reduce ? { duration: 0.01 } : { duration: 0.24, ease: SMOOTH_EASE }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

export function StaggerGrid({ children, className = '' }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      initial="hidden"
      animate="visible"
      variants={{
        hidden: {},
        visible: {
          transition: {
            staggerChildren: reduce ? 0 : 0.04,
            delayChildren: 0.02,
          },
        },
      }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

export function StaggerItem({ children, className = '' }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      variants={{
        hidden: reduce ? { opacity: 1 } : { opacity: 0, y: 10 },
        visible: {
          opacity: 1,
          y: 0,
          transition: reduce ? { duration: 0.01 } : { duration: 0.26, ease: SMOOTH_EASE },
        },
      }}
      className={className}
    >
      {children}
    </motion.div>
  )
}
