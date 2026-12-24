import { useId, useState } from 'react'
import { useResource } from '../hooks/useResource'
import { useWorkspace } from '../context/WorkspaceProvider'
import { ErrorBox } from './Common'

export const ids = items => items.map(item => item.id)

// Keep selected records across directory pages. These are UI controls, never form payload fields.
export default function Picker({ title, items, change, tasks = false, exclude, max = 10 }) {
  const { base } = useWorkspace()
  const [page, setPage] = useState(1)
  const id = useId()
  const state = useResource(base + (tasks ? 'tasks/' : 'members/') + '?page_size=100&page=' + page)
  const rows = (state.data?.results || []).map(row => tasks ? row : row.user)
  const options = rows.filter(row => row.id !== Number(exclude) && !items.some(x => x.id === row.id))
  return <div className="picker">
    <label htmlFor={id}>{title}</label>
    <select id={id} value="" disabled={items.length >= max || state.loading} onChange={event => {
      const row = options.find(item => item.id === Number(event.target.value))
      if (row) change([...items, row])
    }}>
      <option value="">{state.loading ? 'Loading…' : items.length >= max ? 'Selection complete' :
        options.length ? (tasks ? 'Choose a task' : 'Choose a member') : 'No more options on this page'}</option>
      {options.map(row => <option key={row.id} value={row.id}>{tasks ? '#' + row.id + ' · ' + row.title : row.username}</option>)}
    </select>
    <ErrorBox error={state.error} retry={state.reload} />
    {(page > 1 || state.data?.next) && <div className="row">
      <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous options</button>
      <button type="button" disabled={!state.data?.next} onClick={() => setPage(page + 1)}>More options</button>
    </div>}
    <div className="row">{items.map(row => <button type="button" key={row.id}
      aria-label={'Remove ' + (row.username || row.title)} onClick={() => change(items.filter(x => x.id !== row.id))}>
      {row.username || row.title} ×</button>)}</div>
  </div>
}
