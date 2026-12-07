function wsOrigin() {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}`
}

/**
 * Subscribe to a WebSocket channel with automatic exponential reconnect.
 * Returns an unsubscribe cleanup function.
 */
export function subscribeWebSocket(path, onMessage, { onOpen, onClose } = {}) {
  let ws = null
  let closed = false
  let attempt = 0
  let retryTimer = null
  let pingTimer = null

  function connect() {
    if (closed) return
    try {
      ws = new WebSocket(`${wsOrigin()}${path}`)
    } catch {
      scheduleReconnect()
      return
    }

    ws.onopen = () => {
      attempt = 0
      onOpen?.()
      pingTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 20000)
    }

    ws.onmessage = (ev) => {
      if (ev.data === 'pong') return
      try {
        const parsed = JSON.parse(ev.data)
        onMessage?.(parsed)
      } catch {
        onMessage?.(ev.data)
      }
    }

    ws.onclose = () => {
      clearInterval(pingTimer)
      onClose?.()
      if (!closed) scheduleReconnect()
    }

    ws.onerror = () => {
      try {
        ws?.close()
      } catch {
        // ignored
      }
    }
  }

  function scheduleReconnect() {
    if (closed) return
    const delay = Math.min(8000, 600 * Math.pow(1.6, attempt++))
    retryTimer = setTimeout(connect, delay)
  }

  connect()

  return () => {
    closed = true
    clearTimeout(retryTimer)
    clearInterval(pingTimer)
    try {
      ws?.close()
    } catch {
      // ignored
    }
  }
}

/**
 * Subscribe to the global live activity feed.
 *
 * The feed runs over a WebSocket, not an EventSource: browsers cap concurrent
 * HTTP/1.1 connections per host at ~6, so a never-ending SSE stream in every
 * open tab exhausts that pool and every later request (including POSTs) queues
 * forever. WebSocket connections do not count against that limit.
 */
export function subscribeActivityStream(onEvent) {
  return subscribeWebSocket('/ws/events', (msg) => {
    if (!msg || typeof msg !== 'object') return
    if (msg.type === 'connected' || msg.type === 'keepalive') return
    onEvent?.(msg)
  })
}
