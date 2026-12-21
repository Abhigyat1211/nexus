import { useId } from 'react'
import { Link } from 'react-router-dom'
import { errorText, label } from '../utils/display'

export function ErrorBox({ error, retry }) {
  if (!error) return null
  return <div role="alert">{errorText(error)} {retry && <button type="button" onClick={retry}>Retry</button>}</div>
}

export function Resource({ state, children }) {
  if (state.error) return <ErrorBox error={state.error} retry={state.reload} />
  if (state.loading) return <p role="status">Loading…</p>
  return children(state.data)
}

export function Field({ title, name, children, multiline, ...props }) {
  const Control = children ? 'select' : multiline ? 'textarea' : 'input'
  const id = useId()
  return <div className="grid gap-1 min-w-0">
    <label htmlFor={id}>{title || label(name)}</label>
    <Control id={id} name={name} {...props}>{children}</Control>
  </div>
}

export function Options({ values }) {
  return values.map(value => <option key={value} value={value}>{label(value)}</option>)
}

export function Pager({ data, list }) {
  if (!data.count) return null
  const size = Math.min(Number(list.params.get('page_size') || 20), 100)
  return <nav aria-label="Pagination" className="row">
    <button disabled={!data.previous} onClick={() => list.update({ page: list.page - 1 })}>Previous</button>
    <span>Page {list.page} of {Math.ceil(data.count / size)} · {data.count} total</span>
    <button disabled={!data.next} onClick={() => list.update({ page: list.page + 1 })}>Next</button>
  </nav>
}

export function Missing({ denied = false }) {
  return <section><h1>{denied ? 'Admin access required' : 'Page not found'}</h1>
    <Link to="/workspaces">Choose a workspace</Link></section>
}

export function Tag({ value }) {
  return <span className="tag" data-value={value}>{['ADMIN', 'MEMBER'].includes(value) ? label(value) : value}</span>
}
