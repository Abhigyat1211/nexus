import { useState } from 'react'
import eye from '@material-symbols/svg-400/outlined/visibility.svg'
import { Logo } from '../components/Design'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { login, logout, register } from '../api/session'
import { useAuth } from '../context/AuthProvider'
import { Field } from '../components/Common'
import ActionForm from '../components/ActionForm'

export default function Account({ signup = false }) {
  const [visible, setVisible] = useState(false)
  const session = useAuth()
  const navigate = useNavigate()
  const { state } = useLocation()
  if (session.status === 'authenticated') return <Navigate replace to="/workspaces" />
  const title = signup ? 'Create account' : 'Log in'
  return <main className="account" onSubmitCapture={event => {
    // Confirmation stays in the browser and never enters the registration payload.
    const { confirmation, password } = event.target.elements
    if (signup && confirmation.value !== password.value) {
      event.preventDefault()
      event.stopPropagation()
      confirmation.setCustomValidity('Passwords do not match.')
      confirmation.reportValidity()
      confirmation.setCustomValidity('')
    }
  }}><article className="card">
    <Logo />
    <div><h1>{signup ? 'Create your account' : 'Sign in to Nexus'}</h1>
    <p>{signup ? 'Join a team workspace or start your own.' : 'Enter your team credentials to open your workspaces.'}</p></div>
    {session.message && <p role="alert">{session.message}</p>}
    {session.retryLogout && <button onClick={logout}>Retry logout</button>}
    {state?.registered && <p role="status">Account created. Sign in to continue.</p>}
    <ActionForm submit={title} action={fields => {
      delete fields.confirmation
      return signup ? register(fields) : login(fields)
    }}
      done={() => signup && navigate('/login', { replace: true, state: { registered: true } })}>
      {signup && <div className="grid gap-4 sm:grid-cols-2">
        <Field name="first_name" title="First name (optional)" autoComplete="given-name" />
        <Field name="last_name" title="Last name (optional)" autoComplete="family-name" />
      </div>}
      <Field name="username" placeholder="Enter your username" autoComplete="username" maxLength={150} required />
      {signup && <Field name="email" autoComplete="email" type="email" required />}
      <div className="relative"><Field name="password" placeholder="Enter your password" type={visible ? 'text' : 'password'} required autoComplete={signup ? 'new-password' : 'current-password'} />
      <button className="eye" type="button" aria-pressed={visible} aria-label="Show password" onClick={() => setVisible(!visible)}><img width="20" alt="" src={eye}/></button></div>
      {signup && <Field name="confirmation" title="Confirm password" required type="password" autoComplete="new-password" />}
    </ActionForm>
    <Link to={signup ? '/login' : '/register'}>{signup ? 'Back to sign in' : 'Create an account'}</Link>
  </article></main>
}
