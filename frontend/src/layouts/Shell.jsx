import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import menu from '@material-symbols/svg-400/outlined/menu.svg'
import switcher from '@material-symbols/svg-400/outlined/unfold_more.svg'
import { logout } from '../api/session'
import { useAuth } from '../context/AuthProvider'
import { useWorkspace } from '../context/WorkspaceProvider'
import { Avatar, Logo } from '../components/Design'
import { person } from '../utils/display'

function Header({ context }) {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const toggle = useRef()
  const { workspace, admin, root } = context || {}
  return <header className="top" onKeyDown={event => {
    if (event.key === 'Escape' && open) { setOpen(false); toggle.current.focus() }
  }}>
    <div className="bar">
      <Link to="/workspaces" aria-label="Nexus · Workspaces"><Logo /></Link>
      {workspace && <>
        <Link className="switcher" to="/workspaces" title={workspace.name}>
          <span className="truncate">{workspace.name}</span><img src={switcher} alt="" width="18" />
        </Link>
        <button className="menu" ref={toggle} aria-expanded={open} aria-controls="navigation"
          aria-label="Workspace menu" onClick={() => setOpen(!open)}><img src={menu} width="22" alt="" /></button>
        <nav id="navigation" aria-label="Workspace" data-open={open} onClick={() => setOpen(false)}>
          <NavLink to={root + '/dashboard'}>Dashboard</NavLink>
          <NavLink to={root + '/my-tasks'}>My tasks</NavLink>
          {admin && <NavLink to={root + '/tasks'}>All tasks</NavLink>}
          {admin && <NavLink to={root + '/approvals'}>Approvals</NavLink>}
          <NavLink to={root + '/members'}>Members</NavLink>
          <NavLink to={root + '/activity'}>Activity</NavLink>
          {admin && <NavLink to={root + '/settings'}>Settings</NavLink>}
        </nav>
      </>}
      <span className="identity"><Avatar user={user}/><span className="truncate">{person(user)}</span></span>
      <button className="logout" onClick={logout}>Sign out</button>
    </div>
  </header>
}

export function Shell() {
  const main = useRef()
  const { pathname } = useLocation()
  useEffect(() => { main.current.focus() }, [pathname])
  return <>
    {pathname.replace(/\/$/, '') === '/workspaces' && <Header />}
    <main ref={main} tabIndex={-1}><Outlet /></main>
  </>
}

export function WorkspaceShell() {
  const context = useWorkspace()
  return <><Header context={context} /><div className="content"><Outlet /></div></>
}
