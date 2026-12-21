import { createContext, useContext } from 'react'
import { Outlet, useParams } from 'react-router-dom'
import { useResource } from '../hooks/useResource'
import { Missing, Resource } from '../components/Common'

const Workspace = createContext(null)
export const useWorkspace = () => useContext(Workspace)

export function WorkspaceProvider() {
  const { workspaceId } = useParams()
  const valid = /^[1-9]\d*$/.test(workspaceId)
  const base = 'workspaces/' + workspaceId + '/'
  const state = useResource(valid ? base : null)
  if (!valid) return <Missing />
  return <Resource state={state}>{workspace =>
    <Workspace.Provider key={workspace.id} value={{
      workspace, base, root: '/w/' + workspace.id, reload: state.reload,
      admin: workspace.my_role === 'ADMIN',
    }}><Outlet /></Workspace.Provider>
  }</Resource>
}

export function AdminOnly() {
  return useWorkspace().admin ? <Outlet /> : <Missing denied />
}
