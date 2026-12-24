import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/session'
import { useLive } from '../context/Realtime'
import { errorText } from '../utils/display'

// The REST cursor advances only through ordered history, never to a live event beyond a gap.
export function mergeMessages(rows, incoming) {
  const bySequence = new Map(rows.map(row => [row.sequence, row]))
  for (const row of incoming) bySequence.set(row.sequence, row)
  return [...bySequence.values()].sort((a,b) => a.sequence - b.sequence)
}

export function useConversation(channel, path, reload) {
  const { events, send, status } = useLive()
  const [messages, setMessages] = useState([])
  const [older, setOlder] = useState(null)
  const [error, setError] = useState(null)
  const [pending, setPending] = useState(null)
  const [ready, setReady] = useState(false)
  const [live, setLive] = useState(false)
  const subscription = useRef(false)
  const lifetime = useRef()
  const ack = useRef()
  const sync = useRef()
  const cid = channel.id, wid = channel.workspace
  const url = path + 'messages/'
  const merge = useCallback(rows => {
    setMessages(current => mergeMessages(current, rows))
    setPending(old => old && rows.some(m => m.client_message_id === old.data.client_message_id) ? null : old)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const { signal } = controller
    let cursor = null, loading = false, queued = false
    async function reconcile(incoming) {
      // Fast path for contiguous frames. Gaps and races with the initial page use durable history.
      if (incoming && cursor !== null && !loading && incoming.sequence <= cursor + 1) {
        if (incoming.sequence > cursor) cursor = incoming.sequence
        merge([incoming])
        return
      }
      if (loading) { queued = true; return }
      loading = true
      try {
        do {
          queued = false
          const params = cursor === null ? {} : { after_sequence: cursor }
          const { data } = await api.get(url, { params, signal })
          if (signal.aborted) return
          merge(data.results)
          if (cursor === null) {
            setOlder(data.next_before_sequence)
            cursor = data.high_water_sequence
          } else {
            cursor = data.results.at(-1)?.sequence ?? cursor
            if (data.has_more) queued = true
          }
          setReady(true)
          setError(null)
        } while (queued && !signal.aborted)
      } catch (e) {
        if (!signal.aborted) {
          setError(e)
          if ([403,404].includes(e.response?.status)) reload()
        }
      } finally { loading = false }
    }
    sync.current = reconcile
    const focus = () => { if (!document.hidden) reconcile() }
    const interval = setInterval(focus, 45000)
    window.addEventListener('focus', focus)
    reconcile()
    return () => {
      controller.abort()
      clearInterval(interval)
      clearTimeout(ack.current)
      window.removeEventListener('focus', focus)
    }
  }, [url, merge, reload])

  useEffect(() => {
    const routing = { workspace_id: wid, channel_id: cid }
    const join = crypto.randomUUID()
    function handle({ detail: frame }) {
      if (frame.type === 'chat.subscribed' && frame.request_id === join) {
        subscription.current = true
        setLive(true)
        sync.current()
      }
      if (['chat.message','chat.ack'].includes(frame.type) && frame.message.channel_id === cid) {
        sync.current(frame.message)
      }
      if (frame.type === 'error') {
        if (frame.request_id === join) { setLive(false); reload() }
        setPending(old => old?.rid === frame.request_id ?
          { ...old, failure: frame.code + (frame.retry_after ? ' · Retry in ' + frame.retry_after + ' seconds' : '') } : old)
      }
    }
    events.addEventListener('frame', handle)
    if (status === 'Connected') send({ type: 'chat.subscribe', request_id: join, ...routing })
    return () => {
      events.removeEventListener('frame', handle)
      subscription.current = false
      setLive(false)
      send({ type: 'chat.unsubscribe', request_id: crypto.randomUUID(), channel_id: cid })
    }
  }, [cid, wid, events, send, status, reload])

  async function deliver(data) {
    const rid = crypto.randomUUID()
    const signal = lifetime.current.signal
    clearTimeout(ack.current)
    setPending({ data, rid })
    if (subscription.current && send({ type: 'chat.send', request_id: rid, workspace_id: wid, channel_id: cid, ...data })) {
      ack.current = setTimeout(() => {
        setPending(old => old?.rid === rid ? { ...old, failure: old.failure || 'No acknowledgement yet.' } : old)
        sync.current()
      }, 9000)
      return
    }
    try {
      const response = await api.post(url, data, { signal })
      if (!signal.aborted) sync.current(response.data)
    } catch (e) {
      if (!signal.aborted) setPending({ data, rid, failure: errorText(e) })
    }
  }

  async function earlier(_, signal) {
    const { data } = await api.get(url, { params: { before_sequence: older }, signal })
    if (!signal.aborted) { merge(data.results); setOlder(data.next_before_sequence) }
  }
  return { messages, error, ready, pending, deliver, earlier, older, live, retry: () => sync.current(),
    discard: () => setPending(null) }
}
