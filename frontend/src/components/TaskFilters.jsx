import { useEffect, useRef } from 'react'
import { Field, Options } from './Common'
import MemberPicker from './MemberPicker'

function Search({ value, update }) {
  const timer = useRef()
  const input = useRef()
  useEffect(() => {
    input.current.value = value
    return () => clearTimeout(timer.current)
  }, [value, update])
  return <label>Search
    <input type="search" ref={input} defaultValue={value} placeholder="Title or description"
      onChange={event => {
        const search = event.target.value.trim()
        clearTimeout(timer.current)
        timer.current = setTimeout(() => update({ search }, true), 400)
      }} />
  </label>
}

export default function TaskFilters({ list, mode }) {
  const { params, update, reset } = list
  const control = name => ({
    name, value: params.get(name) || '', onChange: event => update({ [name]: event.target.value }),
  })
  return <section aria-label="Task filters">
    <div className="filters">
      <Search value={params.get('search') || ''} update={update} />
      {mode !== 'queue' && <Field {...control('status')}>
        <option value="">All statuses</option><Options values={['TODO','IN_PROGRESS','SUBMITTED','APPROVED']} />
      </Field>}
      <Field {...control('priority')}><option value="">All priorities</option><Options values={['LOW','MEDIUM','HIGH']} /></Field>
      {mode !== 'mine' && <MemberPicker optional value={params.get('assignee')} onChange={assignee => update({ assignee })} />}
      <Field {...control('deadline_from')} type="date" />
      <Field {...control('deadline_to')} type="date" />
      <Field {...control('overdue')}><option value="">Any deadline</option><option value="true">Overdue</option><option value="false">Not overdue</option></Field>
      <Field {...control('ordering')} title="Sort by">
        <option value="">Newest first</option><option value="created_at">Oldest first</option>
        <option value="deadline">Earliest deadline</option><option value="-deadline">Latest deadline</option>
        <option value="-priority">Highest priority</option><option value="priority">Lowest priority</option>
      </Field>
    </div>
    <button type="button" onClick={reset}>Clear filters</button>
  </section>
}
