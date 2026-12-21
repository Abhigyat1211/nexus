import { Link, useLocation } from 'react-router-dom'
import { useWorkspace } from '../context/WorkspaceProvider'
import { useList } from '../hooks/useList'
import { useResource } from '../hooks/useResource'
import { Pager, Resource, Tag } from '../components/Common'
import { timestamp } from '../utils/display'
import TaskFilters from '../components/TaskFilters'

function TaskTable({ rows, root, mode }) {
  return <div className="tablebox"><table>
    <thead><tr><th>Task</th>{mode !== 'mine' && <th>Assignee</th>}<th>Status</th><th>Priority</th><th>Deadline</th><th>Updated</th><th>Action</th></tr></thead>
    <tbody>{rows.map(task => <tr key={task.id}>
      <td><Link to={root + '/tasks/' + task.id}>{task.title}</Link>
        {mode === 'queue' && <p className="text-xs mt-1">Attempt #{task.submission_version}</p>}</td>
      {mode !== 'mine' && <td data-label="Assignee">{task.assigned_to.username}</td>}
      <td data-label="Status"><Tag value={task.status} /></td><td data-label="Priority"><Tag value={task.priority} /></td>
      <td data-label="Deadline"><time>{task.deadline}</time>{task.is_overdue && ' · Overdue'}</td>
      <td data-label="Updated"><time dateTime={task.updated_at}>{timestamp(task.updated_at)}</time></td>
      <td><Link className={mode === 'queue' ? 'primary' : 'secondary'} to={root + '/tasks/' + task.id}>{mode === 'queue' ? 'Review' : 'Open'} →</Link></td>
    </tr>)}</tbody>
  </table></div>
}

export default function Tasks({ mode }) {
  const { base, root, workspace } = useWorkspace()
  const { state } = useLocation()
  const list = useList()
  const query = new URLSearchParams(list.params)
  // The route owns these restrictions, regardless of edited search parameters.
  if (mode === 'mine') {
    query.set('assigned_to_me', 'true')
    query.delete('assignee')
  }
  if (mode === 'queue') query.set('status', 'SUBMITTED')
  const rows = useResource(base + 'tasks/?' + query)
  return <>
    <div className="row justify-between">
      <div><h1>{{ mine: 'My Tasks', all: 'All Tasks', queue: 'Approvals' }[mode]}</h1>
      <p>{mode === 'queue' ? 'Submitted tasks awaiting admin review.' :
        (mode === 'mine' ? 'Tasks assigned directly to you in ' : 'Manage, assign, and track every task in ') + workspace.name + '.'}</p></div>
      {mode === 'all' && <Link className="primary" to={root + '/tasks/new'}><span aria-hidden="true">+</span>Create task</Link>}
    </div>
    {state?.notice && <p role="status">{state.notice}</p>}
    <TaskFilters list={list} mode={mode} />
    <Resource state={rows}>{data => <>
      {data.count ? <TaskTable rows={data.results} root={root} mode={mode} /> : <p>No tasks match this view.</p>}
      <Pager data={data} list={list} />
    </>}</Resource>
  </>
}
