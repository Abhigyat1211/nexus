import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/session'
import { Team, Discussion } from '../components/Collaboration'
import { Drafts, Download, FileChoice } from '../components/Files'
import { useWorkspace } from '../context/WorkspaceProvider'
import { useList } from '../hooks/useList'
import { useResource } from '../hooks/useResource'
import { Field, Missing, Pager, Resource, Tag } from '../components/Common'
import ActionForm from '../components/ActionForm'
import { errorText, person, timestamp } from '../utils/display'
import TaskForm from './TaskForm'

function Attempt({ attempt, url, selected, change }) {
  return <article id={selected ? 'attempt-' + attempt.id : undefined}>
    <h3>Attempt {attempt.attempt_number} · <Tag value={attempt.decision} /></h3>
    <p>Submitted by {person(attempt.submitted_by)} · {timestamp(attempt.submitted_at)}</p>
    <p className="prose-text">{attempt.notes}</p>
    <p>Contributors · {attempt.participant_snapshot.map(p => p.user.username).join(', ')}</p>
    {attempt.attachments.map(file => <div key={file.id} className="grid gap-2">
      <Download url={url} file={file} />
      {change && <FileChoice file={file} selected={selected} change={change}/>}
    </div>)}
    {attempt.reviewed_by && <p>Reviewed by {person(attempt.reviewed_by)} · {timestamp(attempt.reviewed_at)}</p>}
    {attempt.feedback && <p className="prose-text">Feedback: {attempt.feedback}</p>}
  </article>
}

function Review({ attempt, url, success, conflict }) {
  // The button belongs to a specific displayed attempt. Never infer its ID from task status.
  const [decision, setDecision] = useState('approve')
  const reject = decision === 'reject'
  return <ActionForm submit={reject ? 'Reject submission' : 'Approve submission'}
    confirmText={`${reject ? 'Reject' : 'Approve'} attempt ${attempt.attempt_number}?`}
    action={({ feedback }, signal) => api.post(url + decision + '/', {
      submission_id: attempt.id, feedback: feedback.trim(),
    }, { signal })}
    done={() => success(reject ? 'Rejected. Work returned to the assignee.' : 'Task approved.')}
    conflict={conflict}>
    <Field name="decision" value={decision} onChange={event => setDecision(event.target.value)}>
      <option value="approve">Approve</option><option value="reject">Reject</option>
    </Field>
    <Field name="feedback" title={reject ? 'Feedback (required)' : 'Feedback (optional)'} multiline required={reject} />
  </ActionForm>
}

function Actions({ task, url, success, conflict, selected }) {
  const allowed = task.allowed_actions
  const { admin, root } = useWorkspace()
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  const current = task.current_submission
  const editable = allowed.includes('edit_metadata')
  return <>
    {admin && editable && (editing ?
      <TaskForm task={task} done={() => success('Task updated.')} cancel={() => setEditing(false)} conflict={conflict} /> :
      <button onClick={() => setEditing(true)}>Edit task</button>)}

    {allowed.includes('start') &&
      <ActionForm submit="Start task" action={(_, signal) => api.post(url + 'start/', {}, { signal })}
        done={() => success('Task started.')} conflict={conflict} />}
    {allowed.includes('save_progress') && <>
      <section><h2>Progress</h2>
        <ActionForm submit="Save notes" action={(fields, signal) => api.patch(url, fields, { signal })}
          done={() => success('Progress saved.')} conflict={conflict}>
          <Field name="progress_notes" multiline defaultValue={task.progress_notes} />
        </ActionForm>
      </section>
      {allowed.includes('submit') ? <section><h2>Submit work</h2>
        <p>{selected.length} of 5 files selected · 50 MiB maximum</p>
        <ActionForm submit="Submit for review" action={(fields, signal) => api.post(url + 'submit/', { ...fields, attachment_ids: selected }, { signal })}
          done={() => success('Submitted for review.')} conflict={conflict}>
          <Field name="notes" title="Submission notes" multiline required />
        </ActionForm>
      </section> : <p role="status">Submission requires completed prerequisites and an independent admin.</p>}
    </>}
    {current && admin && task.status === 'SUBMITTED' && current.decision === 'PENDING' && <section><h2>Review</h2>
      {
        (!current.reviewer_eligible || !allowed.includes('review') ? <p>An independent admin must review this submission.</p> :
          <Review key={current.id} attempt={current} url={url} success={success} conflict={conflict} />)}
    </section>}
    {allowed.includes('delete') &&
      <ActionForm submit="Delete task" confirmText={`Delete “${task.title}”? It will disappear from task lists.`}
        action={(_, signal) => api.delete(url, { signal })} conflict={conflict}
        done={() => navigate(root + '/tasks', { replace: true, state: { notice: 'Task deleted.' } })} />}
  </>
}

export default function TaskDetail() {
  const { taskId } = useParams()
  const { state, hash } = useLocation()
  const { base, root, admin } = useWorkspace()
  const list = useList()
  const url = /^[1-9]\d*$/.test(taskId) ? base + 'tasks/' + taskId + '/' : null
  const detail = useResource(url)
  const history = useResource(url && url + 'submissions/?' + list.params)
  useEffect(() => {
    if (hash.startsWith('#attempt-') && detail.data && history.data) {
      document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'center' })
    }
  }, [hash, detail.data, history.data])
  const [selected, setSelected] = useState([])
  const [notice, setNotice] = useState(state?.notice)
  if (!url) return <Missing />
  const conflict = error => refresh(errorText(error) + ' Reloading current task data.')
  function refresh(message) {
    setSelected([])
    setNotice(message)
    detail.reload()
    if (list.page > 1) list.reset()
    else history.reload()
  }
  return <>
    <div className="row">
      <Link to={root + (admin ? '/tasks' : '/my-tasks')}>Back to tasks</Link>
      <button onClick={() => refresh('Reloaded task data.')}>Refresh task</button>
    </div>
    <p role="status">{notice}</p>
    <Resource state={detail}>{task => <>
      <div className="row"><h1>{task.title}</h1><Tag value={task.status} /><Tag value={task.priority} />{task.is_blocked && <Tag value="BLOCKED"/>}</div>
      <div className="grid lg:grid-cols-12 gap-6 items-start">
      <div className="lg:col-span-8 grid gap-6 min-w-0">
      <section className="card"><h2>Description</h2><p className="prose-text">{task.description || 'No description.'}</p>
      {task.progress_notes && <p className="prose-text">Progress: {task.progress_notes}</p>}
      </section>
      <Team task={task} url={url} refresh={refresh} conflict={conflict}/>
      {task.status === 'IN_PROGRESS' && <Drafts task={task} url={url} selected={selected} change={setSelected} conflict={conflict}/>}
      {task.current_submission && <section className="card latest"><h2>Latest Submission</h2>
        <Attempt attempt={task.current_submission} url={url} />
      </section>}
      <section className="card"><h2>Submission History</h2>
        <Resource state={history}>{data => <>
          {!data.count && <p>No attempts yet.</p>}
          {data.results.map(attempt => <Attempt key={attempt.id} attempt={attempt} url={url} selected={selected}
            change={task.allowed_actions.includes('submit') ? setSelected : null}/>)}
          <Pager list={list} data={data} />
        </>}</Resource>
      </section>
      <Discussion url={url} conflict={conflict}/></div>
      <aside className="actions grid gap-5 lg:col-span-4 min-w-0">
        <section><h2>Task Details</h2>
          <p>Assigned to <strong>{task.assigned_to.username}</strong></p>
          <p>Created by <strong>{task.created_by.username}</strong></p>
          <p>Due <time>{task.deadline}</time>{task.is_overdue && ' · Overdue'}</p>
        </section>
        <Actions task={task} url={url} success={refresh}
          conflict={conflict} selected={selected} />
      </aside></div>
    </>}</Resource>
  </>
}
