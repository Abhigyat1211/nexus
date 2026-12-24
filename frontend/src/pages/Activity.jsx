import { Avatar } from '../components/Design'
import { Field, Pager, Resource, Options } from '../components/Common'
import { useList } from '../hooks/useList'
import { useResource } from '../hooks/useResource'
import { useWorkspace } from '../context/WorkspaceProvider'
import { label, timestamp } from '../utils/display'

const actions = ['WORKSPACE_CREATED','WORKSPACE_UPDATED','MEMBER_ADDED','MEMBER_ROLE_CHANGED',
  'MEMBER_REMOVED','TASK_CREATED','TASK_UPDATED','TASK_ASSIGNED','TASK_STARTED','TASK_SUBMITTED',
  'TASK_APPROVED','TASK_REJECTED','TASK_DELETED','COLLABORATORS_UPDATED','DEPENDENCIES_UPDATED','TASK_UNBLOCKED',
  'COMMENT_CREATED','COMMENT_EDITED','COMMENT_DELETED','ATTACHMENT_READY','ATTACHMENT_REMOVED',
  'CHANNEL_CREATED','CHANNEL_RENAMED','CHANNEL_ARCHIVED']

export function Timeline({ events }) {
  if (!events.length) return <p>No activity to show.</p>
  return <ol className="timeline">{events.map(event => <li key={event.id} ><Avatar user={event.actor}/><div>
    <strong>{label(event.action)}</strong> · {event.actor.username}<time dateTime={event.created_at}>{timestamp(event.created_at)}</time>
    {event.task && <p>#{event.task} {event.details.task_title}</p>}
    {event.details.attempt_number && <span>Attempt {event.details.attempt_number} </span>}
    {event.details.to_status && <span>{label(event.details.to_status)}</span>}
    {event.details.user_id && <p>User #{event.details.user_id} {event.details.to_role || event.details.role}</p>}
  </div></li>)}</ol>
}

export default function Activity() {
  const list = useList()
  const { base, workspace } = useWorkspace()
  const state = useResource(base + 'activity/?' + list.params)
  return <>
    <div><h1>Activity</h1><p>Chronological audit feed for {workspace.name}.</p></div>
    <form className="row filterbar" key={list.params.toString()} onSubmit={event => {
      event.preventDefault()
      list.update(Object.fromEntries(new FormData(event.currentTarget)))
    }}>
      <Field name="task_id" title="Task ID" type="number" min="1" defaultValue={list.params.get('task_id') || ''} />
      <Field name="action" defaultValue={list.params.get('action') || ''}>
        <option value="">All events</option><Options values={actions} />
      </Field>
      <button>Apply filters</button>
      <button type="button" onClick={list.reset}>Reset</button>
    </form>
    <Resource state={state}>{data => <>
      {data.count ? <Timeline events={data.results} /> : <p>No activity to show.</p>}
      <Pager data={data} list={list} />
    </>}</Resource>
  </>
}
