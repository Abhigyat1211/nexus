import { CreateDialog } from '../components/Design'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/session'
import { Field, Pager, Resource, Tag } from '../components/Common'
import ActionForm from '../components/ActionForm'
import { useResource } from '../hooks/useResource'
import { useList } from '../hooks/useList'
import { useWorkspace } from '../context/WorkspaceProvider'

function WorkspaceFields({ workspace }) {
  return <>
    <Field name="name" maxLength={120} required defaultValue={workspace?.name} />
    <Field name="description" multiline defaultValue={workspace?.description} />
  </>
}

export function Workspaces() {
  const list = useList()
  const state = useResource('workspaces/?' + list.params)
  const navigate = useNavigate()
  return <>
    <div className="row justify-between"><div><h1>Your Workspaces</h1><p>Select a team workspace or create a new one.</p></div>
      <CreateDialog title="Create workspace">
        <ActionForm submit="Create workspace" action={fields => api.post('workspaces/', fields)}
          done={({ data }) => navigate('/w/' + data.id + '/dashboard')}><WorkspaceFields /></ActionForm>
      </CreateDialog></div>
    <Resource state={state}>{data => <>
      {!data.count && <p>No workspaces yet. Create one or ask an admin to add you.</p>}
      <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">{data.results.map(w => <article className="card workspace" key={w.id}>
        <div className="row justify-between"><Link to={'/w/' + w.id + '/dashboard'}>{w.name}</Link><Tag value={w.my_role} /></div>
        {w.description && <span>{w.description}</span>}<span className="mt-auto font-bold">Open workspace →</span>
      </article>)}</div>
      <Pager list={list} data={data} />
    </>}</Resource>

  </>
}

export function Settings() {
  const { workspace, base, root } = useWorkspace()
  const navigate = useNavigate()
  return <section className="settings"><h1>Workspace Settings</h1><p>Update general workspace details for {workspace.name}.</p>
    <ActionForm submit="Save workspace" action={fields => api.patch(base, fields)}
      done={() => navigate(root + '/dashboard', { state: { notice: 'Workspace updated.' } })}>
      <WorkspaceFields workspace={workspace} />
    </ActionForm>
  </section>
}
