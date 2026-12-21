import { Avatar, CreateDialog } from '../components/Design'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/session'
import { useWorkspace } from '../context/WorkspaceProvider'
import { useAuth } from '../context/AuthProvider'
import { useList } from '../hooks/useList'
import { useResource } from '../hooks/useResource'
import { Field, Options, Pager, Resource, Tag } from '../components/Common'
import ActionForm from '../components/ActionForm'
import { errorText, timestamp } from '../utils/display'

export default function Members() {
  const { admin, base, root, workspace } = useWorkspace()
  const { user } = useAuth()
  const navigate = useNavigate()
  const list = useList()
  const url = base + 'members/'
  const directory = useResource(url + '?' + list.params)
  const [message, setMessage] = useState('')
  function refresh(text) {
    setMessage(text)
    directory.reload()
  }
  function conflict(error) {
    refresh(errorText(error))
  }
  function changed(member, removed) {
    if (member.user.id === user.id) {
      navigate(removed ? '/workspaces' : root + '/dashboard', { replace: true })
      return
    }
    if (removed && directory.data.results.length === 1 && list.page > 1) list.reset()
    refresh(removed ? 'Member removed.' : 'Role updated.')
  }
  return <>
    <div className="row justify-between"><div><h1>Members</h1><p>{admin ? 'Manage workspace roles and team access in ' : 'Team directory for '}{workspace.name}.</p></div>
    {admin && <CreateDialog title="Add member">
      <ActionForm submit="Add member" action={(fields, signal) => api.post(url, fields, { signal })}
        done={(_, form) => { form.reset(); form.closest('dialog').close(); refresh('Member added.') }} conflict={() => directory.reload()}>
        <Field name="username" required maxLength={150} />
        <Field name="role" defaultValue="MEMBER"><Options values={['MEMBER','ADMIN']} /></Field>
      </ActionForm>
    </CreateDialog>}</div><p role="status">{message}</p>
    <Resource state={directory}>{data => <>
      {!data.count && <p>No members found.</p>}
      <div className="directory"><div className="columns"><strong>User</strong><strong>Role</strong><strong>Joined</strong>{admin && <strong>Actions</strong>}</div>
      {data.results.map(m => {
        const detail = url + m.id + '/'
        const role = m.role === 'ADMIN' ? 'MEMBER' : 'ADMIN'
        return <article key={m.id} className="columns">
          <div className="row"><Avatar user={m.user}/><strong>{m.user.username}{user.id === m.user.id && ' (You)'}</strong></div><Tag value={m.role} />
            <time>{timestamp(m.joined_at)}</time>
          {admin && <div className="row">
            <ActionForm submit={role === 'ADMIN' ? 'Make admin' : 'Make member'}
              confirmText={`Change ${m.user.username} to ${role}?`} conflict={conflict}
              action={(_, signal) => api.patch(detail, { role }, { signal })} done={() => changed(m, false)} />
            <ActionForm submit="Remove" confirmText={`Remove ${m.user.username} from this workspace?`}
              action={(_, signal) => api.delete(detail, { signal })} done={() => changed(m, true)} conflict={conflict} />
          </div>}
        </article>
      })}</div>
      <Pager data={data} list={list} />
    </>}</Resource>
  </>
}
