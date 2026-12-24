import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api/session'

const Live = createContext(null)
export const useLive = () => useContext(Live)

// The authenticated shell owns a single connection. A fresh ticket is needed on every reconnect.
export function Realtime({ children }) {
  const [status, setStatus] = useState('Connecting')
  const [count, setCount] = useState(null)
  const [revision, setRevision] = useState(0)
  const socket = useRef(null)
  const events = useMemo(() => new EventTarget(), [])
  const { pathname } = useLocation()
  const update = useCallback(() => setRevision(n => n + 1), [])
  const send = useCallback(frame => {
    if (socket.current?.readyState !== WebSocket.OPEN) return false
    socket.current.send(JSON.stringify(frame))
    return true
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    api.get('notifications/unread-count/', { signal: controller.signal })
      .then(({ data }) => setCount(data.unread_count))
      .catch(() => { if (!controller.signal.aborted) setCount(null) })
    return () => controller.abort()
  }, [revision, pathname])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let current, timer, stable, timeout, retry = 0
    function later(wait = 0) {
      if (signal.aborted) return
      socket.current = null
      clearTimeout(stable)
      clearTimeout(timeout)
      setStatus('Reconnecting')
      const seconds = Math.max(wait, Math.min(30, 2 ** retry++))
      timer = setTimeout(connect, seconds * 1000 + Math.random() * 500)
    }
    async function connect() {
      try {
        const { data } = await api.post('realtime/ticket/', {}, { signal })
        if (signal.aborted) return
        const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
        // REST stays same-origin through Vercel. Socket tickets go directly to Render.
        const host = import.meta.env.VITE_RENDER_HOST || location.host
        const ws = new WebSocket(scheme + '//' + host + '/ws/v1/realtime/')
        current = ws
        timeout = setTimeout(() => ws.close(), 10000)
        ws.onopen = () => {
          if (!signal.aborted) ws.send(JSON.stringify({ type: 'auth', ticket: data.ticket }))
          ws.onopen = null
        }
        ws.onmessage = event => {
          if (signal.aborted || ws !== current) return
          const frame = JSON.parse(event.data)
          if (frame.type === 'auth.ok') {
            clearTimeout(timeout)
            socket.current = ws
            setStatus('Connected')
            stable = setTimeout(() => { retry = 0 }, 15000)
          }
          if (['auth.ok','notification.created','workspace.access_changed'].includes(frame.type)) update()
          events.dispatchEvent(new CustomEvent('frame', { detail: frame }))
        }
        ws.onclose = event => {
          if (!signal.aborted && current === ws) later(event.code === 4429 ? 60 : 0)
        }
      } catch (error) {
        later(Number(error.response?.headers?.['retry-after']) || 0)
      }
    }
    timer = setTimeout(connect, 0)
    const poll = setInterval(() => { if (!document.hidden) update() }, 60000)
    window.addEventListener('focus', update)
    return () => {
      controller.abort()
      clearInterval(poll)
      clearTimeout(timer)
      clearTimeout(stable)
      clearTimeout(timeout)
      window.removeEventListener('focus', update)
      socket.current = null
      current?.close()
    }
  }, [events, update])

  return <Live.Provider value={{ status, count, revision, update, events, send }}>{children}</Live.Provider>
}
