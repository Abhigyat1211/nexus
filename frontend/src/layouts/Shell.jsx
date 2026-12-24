import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useLive } from '../context/Realtime'
import bell from '@material-symbols/svg-400/outlined/notifications.svg'
import menu from '@material-symbols/svg-400/outlined/menu.svg'
import switcher from '@material-symbols/svg-400/outlined/unfold_more.svg'
import { logout } from '../api/session'
import { useAuth } from '../context/AuthProvider'
import { useWorkspace } from '../context/WorkspaceProvider'
import { Avatar, Logo } from '../components/Design'
import { person } from '../utils/display'

function Header({ context }) {
  const { count } = useLive()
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
          <NavLink to={root + '/dependencies'}>Dependencies</NavLink>
          <NavLink to={root + '/chat'}>Chat</NavLink>
          <NavLink to={root + '/members'}>Members</NavLink>
          <NavLink to={root + '/activity'}>Activity</NavLink>
          {admin && <NavLink to={root + '/settings'}>Settings</NavLink>}
        </nav>
      </>}
      <Link to="/notifications" className="bell" aria-label={'Notifications' + (count == null ? '' : ', ' + count + ' unread')}>
        <img width="20" src={bell} alt="" />{count > 0 && <b>{count > 99 ? '99+' : count}</b>}
      </Link>
      <span className="identity" title={person(user)}><Avatar user={user}/><span className="truncate">{person(user)}</span></span>
      <button className="logout" onClick={logout}>Sign out</button>
    </div>
  </header>
}

export function Shell() {
  const main = useRef()
  const { pathname } = useLocation()
  useEffect(() => { main.current.focus()
    if (!window.location.hash) window.scrollTo(0, 0) }, [pathname])
  return <>
    {['/workspaces', '/notifications'].includes(pathname.replace(/\/$/, '')) && <Header />}
    <main ref={main} tabIndex={-1}><Outlet /></main>
  </>
}

export function WorkspaceShell() {
  const context = useWorkspace()
  return <><Header context={context} /><div className="content"><Outlet /></div></>
}
