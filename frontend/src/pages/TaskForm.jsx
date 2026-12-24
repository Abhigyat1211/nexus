import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/session'
import { useWorkspace } from '../context/WorkspaceProvider'
import ActionForm from '../components/ActionForm'
import { Field, Options } from '../components/Common'
import Picker, { ids } from '../components/Picker'
import MemberPicker from '../components/MemberPicker'

export default function TaskForm({ task, done, cancel, conflict }) {
  const { root, base } = useWorkspace()
  const navigate = useNavigate()
  const [assignee, setAssignee] = useState(task?.assigned_to.id || '')
  const [team, setTeam] = useState([])
  const [parents, setParents] = useState([])
  const changed = task && Number(assignee) !== task.assigned_to.id
  function save(fields, signal) {
    const payload = { ...fields, assigned_to: Number(assignee) }
    const url = base + 'tasks/'
    if (!task) return api.post(url, { ...payload, collaborator_ids: ids(team), prerequisite_ids: ids(parents) }, { signal })
    if (!changed) delete payload.assigned_to
    return api.patch(url + task.id + '/', payload, { signal })
  }
  return <section className="card taskform">
    {task ? <h2>Edit task</h2> : <h1>Create task</h1>}
    <ActionForm action={save} conflict={conflict} disabled={!assignee}
      confirmText={changed ? 'Reassign this task? Current progress notes will be cleared. Submission history will remain.' : ''}
      submit={task ? 'Save changes' : 'Create task'}
      done={({ data }) => task ? done() : navigate(root + '/tasks/' + data.id, { replace: true, state: { notice: 'Task created.' } })}>
      <Field name="title" required maxLength={200} defaultValue={task?.title} />
      <Field name="description" multiline defaultValue={task?.description} />
      <MemberPicker value={assignee} onChange={value => {
        setAssignee(value)
        setTeam(team.filter(user => user.id !== Number(value)))
      }} />
      {!task && <div className="split">
        <Picker title="Collaborators (optional)" items={team} change={setTeam} exclude={assignee} max={20}/>
        <Picker title="Prerequisites (optional)" tasks items={parents} change={setParents} max={50}/>
      </div>}
      <Field name="priority" defaultValue={task?.priority || 'MEDIUM'}><Options values={['LOW','MEDIUM','HIGH']} /></Field>
      <Field type="date" name="deadline" required defaultValue={task?.deadline} />
      {task && <button type="button" onClick={cancel}>Cancel</button>}
    </ActionForm>
    {!task && <Link to={root + '/tasks'}>Cancel</Link>}
  </section>
}
