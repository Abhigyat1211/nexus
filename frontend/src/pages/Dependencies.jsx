import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useList } from '../hooks/useList'
import { useResource } from '../hooks/useResource'
import { useWorkspace } from '../context/WorkspaceProvider'
import { Resource, Tag } from '../components/Common'
import Picker from '../components/Picker'

// Lay out each visible task one column after its last visible prerequisite.
function arrange(nodes, edges) {
  const byId = new Map(nodes.map(n => [n.id, { ...n, parents: [], children: [], level: 0 }]))
  for (const edge of edges) {
    const a = byId.get(edge.prerequisite_id), b = byId.get(edge.task_id)
    a.children.push(b)
    b.parents.push(a)
  }
  const levels = []
  const queue = [...byId.values()].filter(n => !n.parents.length)
  for (const row of queue) {
    if (!levels[row.level]) levels[row.level] = []
    row.x = row.level * 260 + 8
    row.y = levels[row.level].length * 136 + 8
    levels[row.level].push(row)
    for (const child of row.children) {
      child.level = Math.max(child.level, row.level + 1)
      child.seen = (child.seen || 0) + 1
      if (child.seen === child.parents.length) queue.push(child)
    }
  }
  return { rows: queue, width: levels.length * 260, height: Math.max(1, ...levels.map(l => l.length)) * 136 }
}

function Graph({ data }) {
  const { root } = useWorkspace()
  const [zoom, setZoom] = useState(1)
  const [list, setList] = useState(false)
  // A missing visible edge does not prove the absence of private prerequisites.
  const linked = new Set(data.edges.flatMap(edge => [edge.prerequisite_id, edge.task_id]))
  const separate = data.nodes.filter(task => !linked.has(task.id))
  const { rows, width, height } = arrange(data.nodes.filter(task => linked.has(task.id)), data.edges)
  if (!data.nodes.length) return <p>No visible tasks yet.</p>
  return <>
    <div className="row">
      <button onClick={() => setList(!list)}>{list ? 'Graph view' : 'List view'}</button>
      {!list && rows.length > 0 && <><button aria-label="Zoom out" disabled={zoom <= 0.5} onClick={() => setZoom(zoom - 0.25)}>−</button>
        <button onClick={() => setZoom(1)}>{zoom * 100}%</button>
        <button aria-label="Zoom in" disabled={zoom >= 2} onClick={() => setZoom(zoom + 0.25)}>+</button></>}
      <span>{data.nodes.length} {data.nodes.length === 1 ? 'task' : 'tasks'} · {data.edges.length} {data.edges.length === 1 ? 'link' : 'links'}</span>
    </div>
    {data.truncated && <p role="status">Showing a limited graph. Focus on a task to explore its neighborhood.</p>}
    {list ? rows.map(row => <article key={row.id}>
      <Link to={root + '/tasks/' + row.id}>{row.title}</Link>
      <p>{row.status} · {row.is_blocked ? 'Blocked' : 'Unblocked'} · Requires {row.parents.map(p => p.title).join(', ') || 'no tasks in this view'}
        {row.hidden_unmet_count > 0 && ' · ' + row.hidden_unmet_count + ' private blockers'}</p>
    </article>) : rows.length > 0 && <div className="graph" tabIndex={0} role="region" aria-label="Dependencies, scroll to pan">
      <div style={{ width: width * zoom, height: height * zoom }}>
        <div style={{ position: 'relative', width, height, transformOrigin: 'top left', transform: 'scale(' + zoom + ')' }}>
          <svg width={width} height={height} aria-hidden="true">
            <defs><marker id="tip" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z"/></marker></defs>
            {rows.flatMap(a => a.children.map(b => <path key={a.id + '-' + b.id}
              d={'M' + (a.x+212) + ' ' + (a.y+53) + ' C' + (a.x+245) + ' ' + (a.y+53) + ' ' + (b.x-32) + ' ' + (b.y+53) + ' ' + (b.x-2) + ' ' + (b.y+53)}
              stroke="black" strokeWidth="2" fill="none" markerEnd="url(#tip)"/>))}
          </svg>
          {rows.map(row => <Link className="node" style={{ left: row.x, top: row.y }} key={row.id} to={root + '/tasks/' + row.id}>
            <small>#{row.id} · {row.priority}</small><span className="truncate">{row.title}</span>
            <span><Tag value={row.status}/> {row.is_blocked ? 'Blocked' : row.status === 'TODO' && 'Ready'}</span>
          </Link>)}
        </div>
      </div>
    </div>}
    {separate.length > 0 && <section><h2>Tasks without visible links</h2>
      <div className="loose">{separate.map(task =>
        <Link key={task.id} className="mini" to={root + '/tasks/' + task.id}>
          <small>#{task.id} · {task.priority}</small>{task.title}
          <span><Tag value={task.status}/> {task.is_blocked && 'Blocked'}</span>
        </Link>)}</div></section>}
  </>
}

export default function Dependencies() {
  const { base } = useWorkspace()
  const { params, update, reset } = useList()
  const state = useResource(base + 'dependency-graph/?' + params)
  return <><div><h1>Dependencies</h1><p>Arrows point from prerequisite to dependent. Open a task to manage its prerequisites.</p></div>
    <section className="card">
      <div className="row"><Picker title="Focus on a task" tasks items={[]} change={rows => update({ root_task_id: rows[0].id })}/>
        {params.has('root_task_id') && <><label>Depth from #{params.get('root_task_id')}
          <select value={params.get('depth') || 2} onChange={e => update({ depth: e.target.value })}>
            {[1,2,3,4,5].map(n => <option key={n}>{n}</option>)}</select></label>
          <button onClick={reset}>Show all</button></>}
      </div>
      <Resource state={state}>{data => <Graph data={data}/>}</Resource>
    </section></>
}
