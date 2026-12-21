import { useId, useRef } from 'react'
import { person } from '../utils/display'

export function Logo() {
  return <span className="brand"><span aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24">
    <path d="M5 19V5H9.5L15 13.5V5H19V19H14.5L9 10.5V19H5Z" />
  </svg></span>Nexus</span>
}

export function Avatar({ user }) {
  const words = person(user).split(/[\s._-]+/).filter(Boolean)
  const initials = words.length > 1 ? words[0][0] + words.at(-1)[0] : person(user).slice(0, 2)
  return <span className="avatar" aria-hidden="true">{initials.toUpperCase()}</span>
}

// Native modal focus containment, Escape dismissal and focus restoration.
export function CreateDialog({ title, children }) {
  const dialog = useRef()
  const id = useId()
  return <>
    <button className="primary" onClick={() => dialog.current.showModal()}><span aria-hidden="true">+</span>{title}</button>
    <dialog ref={dialog} aria-labelledby={id} onCancel={event => {
      if (dialog.current.querySelector('fieldset:disabled')) event.preventDefault()
    }}>
      <div className="row justify-between"><h2 id={id}>{title}</h2>
        <button type="button" aria-label="Close" onClick={() => dialog.current.close()}>×</button></div>
      {children}
    </dialog>
  </>
}
