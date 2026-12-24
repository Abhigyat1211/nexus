import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthProvider'
import { AdminOnly, WorkspaceProvider } from '../context/WorkspaceProvider'
import { Shell, WorkspaceShell } from '../layouts/Shell'
import { Missing } from '../components/Common'
import Account from '../pages/Account'
import { Settings, Workspaces } from '../pages/Workspaces'
import Dashboard from '../pages/Dashboard'
import Members from '../pages/Members'
import Tasks from '../pages/Tasks'
import TaskDetail from '../pages/TaskDetail'
import TaskForm from '../pages/TaskForm'
import { Realtime } from '../context/Realtime'
import Chat from '../pages/Chat'
import Dependencies from '../pages/Dependencies'
import Notifications from '../pages/Notifications'
import { Landing, Demo } from '../pages/Public'
import Activity from '../pages/Activity'

function Protected() {
  const { user } = useAuth()
  return user ? <Realtime key={user.id}><Shell /></Realtime> : <Navigate replace to="/login" />
}

export default function App() {
  const { status } = useAuth()
  const { pathname } = useLocation()
  if (pathname === '/demo') return <Demo />
  if (status === 'checking') return <main role="status">Checking session…</main>
  return <Routes>
    <Route path="/" element={<Landing />} />
    <Route path="/login" element={<Account key="login" />} />
    <Route path="/register" element={<Account key="register" signup />} />
    <Route element={<Protected />}>
      <Route path="/notifications" element={<Notifications />} />
      <Route path="/workspaces" element={<Workspaces />} />
      {/* Recheck the API role on navigation; filter-only changes preserve the page. */}
      <Route path="/w/:workspaceId" element={<WorkspaceProvider key={pathname} />}>
        <Route element={<WorkspaceShell />}>
          <Route index element={<Navigate replace to="dashboard" />} />
          <Route path="dependencies" element={<Dependencies />} />
          <Route path="chat/:channelId?" element={<Chat />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="my-tasks" element={<Tasks mode="mine" />} />
          <Route path="tasks/:taskId" element={<TaskDetail />} />
          <Route path="members" element={<Members />} />
          <Route path="activity" element={<Activity />} />
          <Route element={<AdminOnly />}>
            <Route path="tasks" element={<Tasks mode="all" />} />
            <Route path="tasks/new" element={<TaskForm />} />
            <Route path="approvals" element={<Tasks mode="queue" />} />
            <Route path="settings" element={<Settings />} />
          </Route>
        </Route>
      </Route>
    </Route>
    <Route path="*" element={<main><Missing /></main>} />
  </Routes>
}
