import { createContext, useContext, useEffect, useState } from 'react'
import { Outlet, useParams } from 'react-router-dom'
import { useResource } from '../hooks/useResource'
import { Missing, Resource } from '../components/Common'

import { useLive } from './Realtime'

const Workspace = createContext(null)
export const useWorkspace = () => useContext(Workspace)

export function WorkspaceProvider() {
  const { workspaceId } = useParams()
  const valid = /^[1-9]\d*$/.test(workspaceId)
  const base = 'workspaces/' + workspaceId + '/'
  const [check, setCheck] = useState(0)
  const state = useResource(valid ? base : null, check)
  const { events } = useLive()
  const { reload } = state
  useEffect(() => {
    const changed = ({ detail }) => {
      if (detail.type === 'auth.ok') setCheck(version => version + 1)
      if (detail.type === 'workspace.access_changed' && String(detail.workspace_id) === workspaceId) reload()
    }
    events.addEventListener('frame', changed)
    return () => events.removeEventListener('frame', changed)
  }, [events, workspaceId, reload])
  if (!valid) return <Missing />
  return <Resource state={state}>{workspace =>
    <Workspace.Provider key={workspace.id + workspace.my_role} value={{
      workspace, base, root: '/w/' + workspace.id, reload: state.reload,
      admin: workspace.my_role === 'ADMIN',
    }}><Outlet /></Workspace.Provider>
  }</Resource>
}

export function AdminOnly() {
  return useWorkspace().admin ? <Outlet /> : <Missing denied />
}
