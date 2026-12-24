import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useAuth } from '../context/AuthProvider'
import { Logo } from '../components/Design'
import { Resource, Tag } from '../components/Common'

function PublicHeader() {
  return <header className="row justify-between"><Link to="/"><Logo/></Link>
    <div className="row"><Link to="/login">Log in</Link><Link className="primary" to="/register">Create account</Link></div>
  </header>
}

export function Landing() {
  const { user } = useAuth()
  if (user) return <Navigate to="/workspaces" replace/>
  return <main className="landing"><PublicHeader/>
    <section className="hero split">
      <div className="grid gap-5"><h1>From assignment to approval.<br/><mark>Every step in sync.</mark></h1>
        <p>Share the work, follow dependencies and keep every version of a submission in one workspace.</p>
        <div className="row"><Link className="primary" to="/register">Create account →</Link>
          <Link className="secondary" to="/demo">Explore demo</Link></div></div>
      <Preview/>
    </section>
    <section className="workflow"><h2>How a task moves</h2><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {['Assign an owner and collaborators','Finish prerequisites and start work','Submit notes and files','Get an independent review'].map((step,i) =>
          <div className="row step" key={step}><b>0{i+1}</b>{step}</div>)}</div>
    </section>
    <div className="benefits grid gap-5 md:grid-cols-3">
      <section className="card"><h2>Plan dependencies</h2>See which tasks are waiting and what will unblock them.</section>
      <section className="card"><h2>Discuss in context</h2>Keep feedback on tasks and share updates in team channels.</section>
      <section className="card"><h2>Review every attempt</h2>Compare files and decisions across revisions.</section>
    </div>
    <footer className="row justify-between"><Logo/><Link className="primary" to="/register">Create your workspace →</Link></footer>
  </main>
}

function useDemo() {
  const [version, bump] = useState(0)
  const [state, set] = useState({ loading: true })
  useEffect(() => {
    const controller = new AbortController()
    // This read-only projection never receives account credentials.
    fetch('/api/v1/demo/', { credentials: 'omit', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw { response }
        return response.json()
      }).then(data => set({ data })).catch(error => { if (!controller.signal.aborted) set({ error }) })
    return () => controller.abort()
  }, [version])
  return { ...state, reload: () => bump(version + 1) }
}

function Preview() {
  const state = useDemo()
  return <section className="card preview">
    <div className="row justify-between"><Logo/><small>DEMO WORKSPACE</small></div>
    <Resource state={state}>{data => <>
      <h2>{data.name}</h2>
      <ul className="assignments">{data.tasks.map(task =>
        <li key={task.title} className="row justify-between"><strong>{task.title}</strong><Tag value={task.status}/></li>)}</ul>
    </>}</Resource>
  </section>
}

export function Demo() {
  const state = useDemo()
  return <main><PublicHeader/><p className="step">Demo workspace · Sample data · Read only</p>
    <Resource state={state}>{data => <>
      <h1>{data.name} — Demo overview</h1>
      <div className="split"><section className="card"><h2>Sample tasks</h2>
        {data.tasks.map(row => <article key={row.title}>
          <div className="row justify-between"><strong>{row.title}</strong><Tag value={row.status}/></div>
          <p>{row.owner} {row.requires && ' · Requires ' + row.requires}</p></article>)}
      </section>
      <section className="card"><h2>What happens next?</h2>
        <p>Integration checks stay blocked until an independent admin approves the API changes. Approval makes the checks ready for Noor to start.</p>
        <Link className="primary" to="/register">Create your own workspace →</Link></section></div>
    </>}</Resource>
  </main>
}
