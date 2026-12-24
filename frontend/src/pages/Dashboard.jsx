import { Link, useLocation } from 'react-router-dom'
import total from '@material-symbols/svg-400/outlined/assignment.svg'
import pending from '@material-symbols/svg-400/outlined/pending_actions.svg'
import completed from '@material-symbols/svg-400/outlined/task_alt.svg'
import overdue from '@material-symbols/svg-400/outlined/warning.svg'
import awaiting_approval from '@material-symbols/svg-400/outlined/fact_check.svg'
import completion_rate from '@material-symbols/svg-400/outlined/pie_chart.svg'
import { label } from '../utils/display'
import { useResource } from '../hooks/useResource'
import { useWorkspace } from '../context/WorkspaceProvider'
import { Resource } from '../components/Common'
import { Timeline } from './Activity'

import blocked from '@material-symbols/svg-400/outlined/block.svg'
const icons = { total, pending, completed, overdue, awaiting_approval, blocked, completion_rate }
function Metrics({ values }) {
  return <dl className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-7 gap-4">
    {Object.entries(icons).map(([key, icon]) => <div className="metric" data-key={key} key={key}>
      <dt>{key === 'total' ? 'Total tasks' : label(key)}<img width="18" src={icon} alt=""/></dt>
      <dd>{values[key]}{key === 'completion_rate' && '%'}</dd>
    </div>)}
  </dl>
}

export default function Dashboard() {
  const { base, root, workspace, admin } = useWorkspace()
  const { state } = useLocation()
  const stats = useResource(base + 'dashboard/')
  // This feed uses the same server-side visibility rules as the activity page.
  // Each shortcut uses the same scoped query as the destination list.
  const tasks = root + (admin ? '/tasks' : '/my-tasks')
  const feed = useResource(base + 'activity/?page_size=4')
  return <>
    <div className="row justify-between"><div><h1>Dashboard</h1><p>{workspace.name} · {admin ? 'Workspace overview' : 'My overview'}</p></div>
      {admin && <Link className="primary" to={root + '/tasks/new'}>+ Create task</Link>}</div>
    {state?.notice && <p role="status">{state.notice}</p>}
    <Resource state={stats}>{data => <>
      <section><h2 className="sr-only">{data.scope === 'WORKSPACE' ? 'Workspace totals' : 'Personal totals'}</h2><Metrics values={data.summary} /></section>
      <div className="grid lg:grid-cols-2 gap-6">
        <section className="card">
          <div className="row justify-between"><h2>My workload</h2><Link className="primary" to={root + '/my-tasks'}>View my tasks →</Link></div>
          <div className="workload">
            {[['owned', 'Assigned to me', data.assigned_to_me], ['collaborating', 'Collaborating on', data.collaborating_on]].map(([filter, title, metrics]) =>
              <Link key={filter} className="mini" to={root + '/my-tasks?participation=' + filter}>
                {title}<strong>{metrics.total}</strong><span>{metrics.pending} pending · {metrics.completed} approved</span>
              </Link>)}
          </div>
          <p>{data.participating_in.total} in my workload · <Link to={root + '/my-tasks?blocked=true'}>{data.participating_in.blocked} blocked</Link></p>
        </section>
        <section className="card">
          <h2>Tasks needing attention</h2>
          <ul className="attention">
            {[
              ['Overdue', '?overdue=true', 'overdue'],
              ['Waiting on prerequisites', '?blocked=true', 'blocked'],
              ['Awaiting approval', '?status=SUBMITTED', 'awaiting_approval'],
            ].map(([title, query, key]) => <li key={key}>
              <Link to={admin && key === 'awaiting_approval' ? root + '/approvals' : tasks + query}>
                {title}<b data-key={key}>{data.summary[key]} →</b>
              </Link>
            </li>)}
          </ul>
        </section>
        </div>
        <section className="card">
          <div className="row justify-between"><h2>Recent Activity</h2><Link to={root + '/activity'}>View all →</Link></div>
          <Resource state={feed}>{page => <Timeline events={page.results} />}</Resource>
        </section>
      <div className="row justify-between"><time>As of {data.as_of_date}</time><button onClick={() => { stats.reload(); feed.reload() }}>Refresh metrics</button></div>
    </>}</Resource>
  </>
}
