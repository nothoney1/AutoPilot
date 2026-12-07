const loaders = {
  '/': () => import('../pages/Chat'),
  '/automations': () => import('../pages/Automations'),
  '/tools': () => import('../pages/Tools'),
  '/activity': () => import('../pages/Activity'),
  '/settings': () => import('../pages/Settings'),
}

const prefetched = new Set()

export function prefetchRoute(path) {
  if (!path || prefetched.has(path)) return
  const fn = loaders[path]
  if (fn) {
    prefetched.add(path)
    fn().catch(() => {})
  }
}
