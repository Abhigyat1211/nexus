import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { api } from '../api/session'
import { useResource } from '../hooks/useResource'
import { useWorkspace } from '../context/WorkspaceProvider'
import { person, timestamp } from '../utils/display'
import { Field, Resource, Tag } from './Common'
import Picker, { ids } from './Picker'
import ActionForm from './ActionForm'

export function Team({ task, url, refresh, conflict }) {
  const { root } = useWorkspace()
  const [team, setTeam] = useState(task.collaborators)
  const [parents, setParents] = useState(task.dependencies.prerequisites)
  const state = useResource(url + 'dependencies/')
  const allowed = task.allowed_actions
  return <div className="split">
    <section className="card"><h2>Participants</h2>
      <p>Owner · <strong>{task.assigned_to.username}</strong></p>
      {allowed.includes('manage_collaborators') ?
        <ActionForm submit="Save collaborators" conflict={conflict}
          action={(_, signal) => api.put(url + 'collaborators/', { user_ids: ids(team) }, { signal })}
          done={() => refresh('Collaborators updated.')}>
          <Picker title="Collaborators" items={team} change={setTeam} exclude={task.assigned_to.id} max={20} />
        </ActionForm> : <p>Collaborators · {task.collaborators.map(u => u.username).join(', ') || 'None'}</p>}
    </section>
    <section className="card"><h2>Dependencies</h2>
      <Resource state={state}>{data => <>
        {data.prerequisites.map(row => <div className="row" key={row.id}>
          <Link to={root + '/tasks/' + row.id}>{row.title}</Link><Tag value={row.status}/></div>)}
        {data.hidden_unmet_count > 0 && <p>{data.hidden_unmet_count} unmet prerequisites outside your access.</p>}
        {!data.prerequisites.length && !data.hidden_unmet_count && <p>No visible prerequisites.</p>}
        {data.dependents.length > 0 && <div className="row">Required by {data.dependents.map(row =>
          <Link key={row.id} to={root + '/tasks/' + row.id}>{row.title}</Link>)}{data.truncated && '…'}</div>}
      </>}</Resource>
      {allowed.includes('manage_dependencies') && <ActionForm submit="Save prerequisites" conflict={conflict}
        action={(_, signal) => api.put(url + 'dependencies/', { prerequisite_ids: ids(parents) }, { signal })}
        done={() => refresh('Prerequisites updated.')}>
        <Picker title="Prerequisites" items={parents} change={setParents} tasks exclude={task.id} max={50}/>
      </ActionForm>}
      <Link to={root + '/dependencies?root_task_id=' + task.id}>View dependency graph →</Link>
    </section>
  </div>
}

function CommentForm({ row, url, done, cancel, conflict }) {
  const [mentions, setMentions] = useState(row?.mentioned_users || [])
  return <ActionForm submit={row ? 'Save comment' : 'Post comment'} conflict={conflict}
    action={({ body }, signal) => api.request({ method: row ? 'patch' : 'post', url,
      data: { body, mentioned_user_ids: ids(mentions) }, signal })}
    done={(_, form) => { form.reset(); setMentions([]); done() }}>
    <Field title={row ? 'Edit comment' : 'New comment'} name="body" multiline required maxLength={4000} defaultValue={row?.body} />
    <Picker title="Mention members with task access" items={mentions} change={setMentions} />
    {cancel && <button type="button" onClick={cancel}>Cancel</button>}
  </ActionForm>
}

export function Discussion({ url, conflict }) {
  const [trail, setTrail] = useState([])
  const [editing, setEditing] = useState(null)
  const state = useResource(url + 'comments/' + (trail.at(-1) || ''))
  const { hash } = useLocation()
  useEffect(() => {
    if (hash.startsWith('#comment-') && state.data) {
      document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'center' })
    }
  }, [hash, state.data])
  function reset() { setEditing(null); setTrail([]); state.reload() }
  return <section className="card"><h2>Discussion</h2>
    <Resource state={state}>{data => <>
      {!data.results.length && <p>No comments yet.</p>}
      {data.results.map(row => {
        const target = url + 'comments/' + row.id + '/'
        return <article id={'comment-' + row.id} key={row.id}>
          <div><strong>{person(row.author)}</strong> · <time>{timestamp(row.created_at)}</time> {row.edited_at && '(edited)'}</div>
          {editing === row.id ? <CommentForm row={row} url={target} done={reset} cancel={() => setEditing(null)} conflict={conflict} /> :
            <><p className="prose-text">{row.deleted_at ? 'Comment removed' : row.body}</p>
              <div>{row.mentioned_users.map(user => '@' + user.username).join(' ')}</div>
              <div className="row">
                {row.can_edit && <button onClick={() => setEditing(row.id)}>Edit comment</button>}
                {row.can_delete && <ActionForm submit="Delete comment" confirmText="Remove this comment?" conflict={conflict}
                  action={(_, signal) => api.delete(target, { signal })} done={reset}/>}
              </div></>}
        </article>
      })}
      <div className="row">
        {trail.length > 0 && <button onClick={() => setTrail(trail.slice(0,-1))}>Newer comments</button>}
        {data.next && <button onClick={() => setTrail([...trail, new URL(data.next).search])}>Older comments</button>}
      </div>
    </>}</Resource>
    <CommentForm url={url + 'comments/'} done={reset} conflict={conflict}/>
  </section>
}
