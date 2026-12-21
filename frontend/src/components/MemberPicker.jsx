import { useId, useState } from 'react'
import { useWorkspace } from '../context/WorkspaceProvider'
import { useResource } from '../hooks/useResource'
import { ErrorBox } from './Common'

// Page through the directory without losing a selection from another page.
export default function MemberPicker({ value, onChange, optional = false }) {
  const { base } = useWorkspace()
  const id = useId()
  const [page, setPage] = useState(1)
  const [chosen, setChosen] = useState(null)
  const state = useResource(base + 'members/?page_size=100&page=' + page)
  const users = state.data?.results.map(m => m.user) || []
  const selected = String(value || '')
  return <div>
    <div className="grid gap-1">
      <label htmlFor={id}>Assignee</label>
      <select id={id} required={!optional} value={selected} onChange={event => {
        const id = event.target.value
        setChosen(users.find(u => String(u.id) === id))
        onChange(id)
      }}>
        <option value="">{optional ? 'All assignees' : 'Select a member'}</option>
        {selected && !users.some(u => String(u.id) === selected) &&
          <option value={selected}>{String(chosen?.id) === selected ? chosen.username : 'User #' + selected}</option>}
        {users.map(u => <option key={u.id} value={u.id}>{u.username}</option>)}
      </select>
    </div>
    {state.loading && <small role="status">Loading members…</small>}
    <ErrorBox error={state.error} retry={state.reload} />
    {state.data?.count > 100 && <div className="row">
      <button type="button" disabled={!state.data.previous} onClick={() => setPage(page - 1)}>Previous members</button>
      <button type="button" disabled={!state.data.next} onClick={() => setPage(page + 1)}>Next members</button>
    </div>}
  </div>
}
