import React, { Suspense, lazy } from 'react'
import { useSearchParams } from 'react-router-dom'
import { PageTransition } from '../components/glass/motion'
import { Segmented, Skeleton } from '../components/glass/GlassControls'

const Tasks = lazy(() => import('./Tasks'))
const Workflows = lazy(() => import('./Workflows'))
const Scheduler = lazy(() => import('./Scheduler'))

const TABS = [
  { value: 'history', label: 'History' },
  { value: 'workflows', label: 'Workflows' },
  { value: 'schedules', label: 'Schedules' },
]

export default function Automations() {
  const [searchParams, setSearchParams] = useSearchParams()
  const rawTab = searchParams.get('tab') || 'history'
  const tab = TABS.some((t) => t.value === rawTab) ? rawTab : 'history'

  const selectTab = (val) => {
    setSearchParams({ tab: val }, { replace: true })
  }

  return (
    <PageTransition className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-white">Automations</h1>
          <p className="text-xs text-white/60 mt-0.5">
            Execution history, multi-step workflows, and recurring schedules
          </p>
        </div>

        <Segmented
          layoutId="automations-main-tabs"
          value={tab}
          onChange={selectTab}
          options={TABS}
        />
      </div>

      <Suspense fallback={<Skeleton className="h-72 rounded-[28px]" />}>
        {tab === 'history' && <Tasks embedded />}
        {tab === 'workflows' && <Workflows embedded />}
        {tab === 'schedules' && <Scheduler embedded />}
      </Suspense>
    </PageTransition>
  )
}
