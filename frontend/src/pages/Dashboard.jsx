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
import { Resource, Tag } from '../components/Common'
import { Timeline } from './Activity'

const icons = { total, pending, completed, overdue, awaiting_approval, completion_rate }
function Metrics({ values, compact }) {
  return <dl className={compact ? 'grid grid-cols-2 sm:grid-cols-3 gap-2' : 'grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4'}>
    {Object.entries(icons).map(([key, icon]) => <div className={compact ? 'mini' : 'metric'} data-key={key} key={key}>
      <dt>{key === 'total' ? 'Total tasks' : label(key)}{!compact && <img width="18" src={icon} alt=""/>}</dt>
      <dd>{values[key]}{key === 'completion_rate' && '%'}</dd>
    </div>)}
  </dl>
}

export default function Dashboard() {
  const { base, root, workspace } = useWorkspace()
  const { state } = useLocation()
  const stats = useResource(base + 'dashboard/')
  // This feed uses the same server-side visibility rules as the activity page.
  const mine = useResource(base + 'tasks/?assigned_to_me=true&page_size=3')
  const feed = useResource(base + 'activity/?page_size=4')
  return <>
    <div><h1>Dashboard</h1><p>{workspace.name}</p></div>
    {state?.notice && <p role="status">{state.notice}</p>}
    <Resource state={stats}>{data => <>
      {data.scope === 'WORKSPACE' && <section><h2 className="sr-only">Workspace totals</h2><Metrics values={data.summary} /></section>}
      <div className="grid lg:grid-cols-12 gap-6 items-start">
        <section className="card lg:col-span-7">
          <div className="row justify-between"><h2>Assigned to me</h2><Link className="primary" to={root + '/my-tasks'}>View my tasks →</Link></div>
          <Metrics compact values={data.assigned_to_me} />
          <Resource state={mine}>{page => page.count ? <ul className="assignments">
            {page.results.map(task => <li className="row justify-between" key={task.id}>
              <Link to={root + '/tasks/' + task.id}>{task.title}</Link><Tag value={task.status}/>
            </li>)}
          </ul> : <p>No tasks assigned to you.</p>}</Resource>
        </section>
        <section className="card lg:col-span-5">
          <div className="row justify-between"><h2>Recent Activity</h2><Link to={root + '/activity'}>View all →</Link></div>
          <Resource state={feed}>{page => <Timeline events={page.results} />}</Resource>
        </section>
      </div>
      <div className="row justify-between"><time>As of {data.as_of_date}</time><button onClick={() => { stats.reload(); mine.reload(); feed.reload() }}>Refresh metrics</button></div>
    </>}</Resource>
  </>
}
