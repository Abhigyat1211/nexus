import { useEffect, useRef, useState } from 'react'
import { ErrorBox } from './Common'

// Keep form values on validation errors. A departed page cannot redirect the new page.
export default function ActionForm({ action, done, conflict, children, submit, disabled, confirmText }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState()
  const active = useRef()
  const alert = useRef()
  useEffect(() => () => active.current?.abort(), [])
  useEffect(() => { if (error) alert.current?.focus() }, [error])

  async function send(event) {
    event.preventDefault()
    if (active.current) return
    const form = event.currentTarget
    const fields = Object.fromEntries(new FormData(form))
    const question = typeof confirmText === 'function' ? confirmText(fields) : confirmText
    if (question && !window.confirm(question)) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    setError(null)
    try {
      const result = await action(fields, controller.signal)
      if (!controller.signal.aborted) done?.(result, form)
    } catch (failure) {
      if (controller.signal.aborted) return
      const stale = [403, 404, 409].includes(failure.response?.status)
      if (stale) conflict?.(failure)
      // A modal makes the background inert, so its own errors must remain inside.
      if (!stale || !conflict || form.closest('dialog')) setError(failure)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
      active.current = null
    }
  }

  return <form onSubmit={send} aria-busy={busy}>
    <fieldset disabled={busy}>
      {children}
      <div ref={alert} tabIndex={-1}><ErrorBox error={error} /></div>
      <button className={submit === 'Remove' || submit === 'Delete task' || submit === 'Reject submission' ? 'danger' : 'primary'} type="submit" disabled={disabled}>{busy ? 'Working…' : submit}</button>
    </fieldset>
  </form>
}
