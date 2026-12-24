import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/session'
import { useLive } from '../context/Realtime'
import { useResource } from '../hooks/useResource'
import { useList } from '../hooks/useList'
import { Field, Options, Resource } from '../components/Common'
import ActionForm from '../components/ActionForm'
import { label, timestamp } from '../utils/display'

const kinds = ['TASK_ASSIGNED','OWNER_CHANGED','COLLABORATOR_ADDED','TASK_SUBMITTED','TASK_APPROVED',
  'TASK_REJECTED','TASK_UNBLOCKED','MEMBER_ADDED','CHAT_MENTIONED','COMMENT_MENTIONED','DEADLINE_APPROACHING','TASK_OVERDUE']

function Preferences() {
  const path = 'notifications/preferences/'
  const state = useResource(path)
  return <details className="card"><summary>Notification preferences</summary>
    <Resource state={state}>{data => <ActionForm submit="Save preferences" done={state.reload}
      action={(fields, signal) => api.put(path, Object.fromEntries(Object.keys(data).map(key => [key, key in fields])), { signal })}>
      <p>Applies to future notifications. Workflow notifications stay enabled.</p>
      {Object.entries(data).map(([key, value]) => <label key={key} className="check">
        <input type="checkbox" name={key} defaultChecked={value}/>{label(key)}</label>)}
    </ActionForm>}</Resource>
  </details>
}

function destination(target) {
  const root = '/w/' + target.workspace_id
  if (target.type === 'CHANNEL') return root + '/chat/' + target.id + '?message=' + target.message_id
  if (target.task_id) return root + '/tasks/' + target.task_id +
    (target.type === 'COMMENT' ? '#comment-' + target.id : target.submission_id ? '#attempt-' + target.submission_id : '')
  return root + '/dashboard'
}

export default function Notifications() {
  const { revision, update: refresh, count } = useLive()
  const { params, update, reset } = useList()
  const navigate = useNavigate()
  const query = new URLSearchParams(params)
  query.delete('page')
  const state = useResource('notifications/?' + query, revision)
  const workspaces = useResource('workspaces/?page_size=100&page=' + (params.get('page') || 1))
  const filter = name => ({ name, value: params.get(name) || '', onChange: e => update({ [name]: e.target.value, cursor: '' }) })
  const wid = params.get('workspace_id')
  const resetPage = number => update({ page: number, workspace_id: '', cursor: '' })
  function nextPage(cursor) { update({ cursor }) }
  return <>
    <div className="row justify-between"><h1>Notifications {count != null && '· ' + count + ' unread'}</h1>
      <Link to="/workspaces">Workspaces</Link></div>
    <Preferences/>
    <section className="card">
      <div className="row">
        <Field {...filter('unread')} title="Read status"><option value="">All</option><option value="true">Unread</option><option value="false">Read</option></Field>
        <Field {...filter('type')}><option value="">All types</option><Options values={kinds}/></Field>
        <Resource state={workspaces}>{page => <>
          <Field {...filter('workspace_id')} title="Workspace"><option value="">All workspaces</option>
            {page.results.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</Field>
          {page.previous && <button onClick={() => resetPage(Number(params.get('page')) - 1)}>Previous workspaces</button>}
          {page.next && <button onClick={() => resetPage(Number(params.get('page') || 1) + 1)}>More workspaces</button>}
        </>}</Resource>
        <button onClick={reset}>Reset filters</button>
      </div>
      <Resource state={state}>{data => <>
        {!data.results.length && <p>No notifications in this view.</p>}
        {data.results.length > 0 && !params.has('type') && !params.has('cursor') && params.get('unread') !== 'false' &&
          <ActionForm submit={wid ? 'Mark workspace read' : 'Mark all read'}
            action={(_, signal) => api.post('notifications/read-all/', {
              through_id: Math.max(...data.results.map(n => n.id)), ...(wid && { workspace_id: Number(wid) }),
            }, { signal })} done={refresh}/>}
        {data.results.map(n => {
          const mark = (_, signal) => api.post('notifications/' + n.id + '/read/', {}, { signal })
          return <article className="notice" data-unread={!n.read_at} key={n.id}>
            <div><strong>{!n.read_at && '● '}{n.title}</strong><p>{n.body}</p>
              <small>{n.workspace.name} · {timestamp(n.created_at)}</small></div>
            <div className="row">
              {!n.read_at && <ActionForm submit="Mark read" action={mark} done={refresh}/>}
              <ActionForm submit="Open" action={mark} done={({ data }) => { refresh(); navigate(destination(data.target)) }}/>
            </div>
          </article>
        })}
        <div className="row">{params.has('cursor') && <button onClick={() => nextPage('')}>Newest</button>}
          {data.has_more && <button onClick={() => nextPage(data.next_cursor)}>Older notifications</button>}</div>
      </>}</Resource>
    </section>
  </>
}
