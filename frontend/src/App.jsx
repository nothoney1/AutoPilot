import React, { Suspense, lazy, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AnimatePresence, MotionConfig } from 'framer-motion'
import { GlassShell } from './components/glass/GlassShell'
import { Skeleton } from './components/glass/GlassControls'
import { useAuthStore } from './store/useAuthStore'

const Chat = lazy(() => import('./pages/Chat'))
const Login = lazy(() => import('./pages/Login'))
const Automations = lazy(() => import('./pages/Automations'))
const Tools = lazy(() => import('./pages/Tools'))
const Activity = lazy(() => import('./pages/Activity'))
const Settings = lazy(() => import('./pages/Settings'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
})

function PageFallback() {
  return (
    <div className="space-y-4 pt-2">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Skeleton className="h-28 rounded-[28px]" />
        <Skeleton className="h-28 rounded-[28px]" />
        <Skeleton className="h-28 rounded-[28px]" />
        <Skeleton className="h-28 rounded-[28px]" />
      </div>
      <Skeleton className="h-64 rounded-[28px]" />
    </div>
  )
}

function AuthGate({ children }) {
  const navigate = useNavigate()
  const location = useLocation()
  const { user, loading, loginRequired, refresh } = useAuthStore()

  useEffect(() => {
    refresh()
  }, [refresh])

  useEffect(() => {
    if (!loading && loginRequired && !user && location.pathname !== '/login') {
      navigate('/login', { replace: true })
    }
  }, [loading, loginRequired, user, location.pathname, navigate])

  if (loading) {
    return <PageFallback />
  }
  return children
}

export default function App() {
  const location = useLocation()

  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <GlassShell>
          <Suspense fallback={<PageFallback />}>
            <AuthGate>
              <AnimatePresence mode="wait">
                <Routes location={location} key={location.pathname}>
                {/* Canonical 5 Screens */}
                <Route path="/" element={<Chat />} />
                <Route path="/automations" element={<Automations />} />
                <Route path="/tools" element={<Tools />} />
                <Route path="/activity" element={<Activity />} />
                <Route path="/settings" element={<Settings />} />

                {/* Clean Redirects from Legacy Routes */}
                <Route path="/chat" element={<Navigate to="/" replace />} />
                <Route path="/tasks" element={<Navigate to="/automations?tab=history" replace />} />
                <Route path="/workflows" element={<Navigate to="/automations?tab=workflows" replace />} />
                <Route path="/scheduler" element={<Navigate to="/automations?tab=schedules" replace />} />
                <Route path="/lab" element={<Navigate to="/tools" replace />} />
                <Route path="/analytics" element={<Navigate to="/activity" replace />} />
                <Route path="/team" element={<Navigate to="/settings?tab=models" replace />} />
                <Route path="/memory" element={<Navigate to="/settings?tab=memory" replace />} />
                <Route path="/login" element={<Login />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </AnimatePresence>
            </AuthGate>
          </Suspense>
        </GlassShell>
      </MotionConfig>
    </QueryClientProvider>
  )
}
