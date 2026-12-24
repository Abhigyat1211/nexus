import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, NavLink, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/session'
import { useWorkspace } from '../context/WorkspaceProvider'
import { useLive } from '../context/Realtime'
import { useResource } from '../hooks/useResource'
import { useConversation } from '../hooks/useConversation'
import ActionForm from '../components/ActionForm'
import Picker, { ids } from '../components/Picker'
import { Avatar } from '../components/Design'
import { ErrorBox, Field, Resource } from '../components/Common'
import { person, timestamp } from '../utils/display'

function ChannelForm({ channel, done }) {
  const { base } = useWorkspace()
  const path = base + 'channels/' + (channel ? channel.id + '/' : '')
  return <details><summary>{channel ? 'Manage channel' : 'New channel'}</summary>
    <ActionForm submit={channel ? 'Save channel' : 'Create channel'}
      action={(data, signal) => api.request({ method: channel ? 'patch' : 'post', url: path, data, signal })}
      done={({ data }, form) => { form.reset(); form.closest('details').open = false; done(data) }}>
      <Field name="name" title={channel ? 'Current channel name' : 'Channel name'} defaultValue={channel?.name} required maxLength={40}
        disabled={channel?.name === 'general'} pattern="[A-Za-z0-9][A-Za-z0-9\-]*"/>
      <Field name="description" defaultValue={channel?.description} maxLength={200}/>
    </ActionForm>
    {channel && channel.name !== 'general' && <ActionForm submit="Archive channel"
      confirmText="Permanently archive this channel? Its history will remain readable."
      action={(_, signal) => api.post(path + 'archive/', {}, { signal })} done={({ data }) => done(data)}/>}
  </details>
}

function Composer({ room }) {
  const [body, setBody] = useState('')
  const [mentions, setMentions] = useState([])
  const [tasks, setTasks] = useState([])
  const { pending } = room
  function submit(event) {
    event.preventDefault()
    if (!body.trim() || pending) return
    room.deliver({ body: body.trim(), client_message_id: crypto.randomUUID(), mentioned_user_ids: ids(mentions),
      ...(tasks.length && { task_ref_id: tasks[0].id }) })
    setBody(''); setMentions([]); setTasks([])
  }
  return <form onSubmit={submit} className="grid gap-3">
    {pending && <div role="status" className="step">
      <p>{pending.data.body}</p>{pending.failure ? <div className="row">{pending.failure}
        <button type="button" onClick={() => room.deliver(pending.data)}>Retry send</button>
        <button type="button" onClick={room.discard}>Dismiss</button>
      </div> : 'Sending…'}
    </div>}
    <details><summary>Mention members or link a task {mentions.length + tasks.length > 0 && '(' + (mentions.length + tasks.length) + ')'}</summary>
      <div className="split"><Picker title="Mention" items={mentions} change={setMentions}/>
        <Picker title="Link task" tasks items={tasks} change={setTasks} max={1}/></div>
    </details>
    <div className="compose"><textarea aria-label="Message" maxLength={4000} value={body} placeholder="Write a message…"
      onChange={e => setBody(e.target.value)}/>
      <button className="primary" disabled={!body.trim() || !!pending}>Send</button></div>
    <small>All current and future workspace members can read this text. Keep private details out of the message.</small>
  </form>
}

function Conversation({ channel, reload, changed, refresh }) {
  const { base, root, admin } = useWorkspace()
  const [params] = useSearchParams()
  const path = base + 'channels/' + channel.id + '/'
  const room = useConversation(channel, path, reload)
  const box = useRef()
  const nearBottom = useRef(true)
  const lastRead = useRef(channel.last_read_sequence)
  const [seen, setSeen] = useState(null)
  const last = room.messages.at(-1)?.sequence
  const target = params.get('message')
  const focused = useRef(null)
  const [readError, setReadError] = useState(null)
  const [readRetry, setReadRetry] = useState(0)
  useLayoutEffect(() => {
    const el = box.current
    const marked = target && document.getElementById('msg-' + target)
    if (marked && focused.current !== target) {
      focused.current = target
      marked.scrollIntoView({ block: 'nearest' })
    } else if (nearBottom.current) el.scrollTop = el.scrollHeight
    // Advance only when the most recent rendered message is actually visible.
    function observe() {
      nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 12
      const bottom = el.getBoundingClientRect().bottom
      if (nearBottom.current && last && !document.hidden && bottom > 80 && bottom <= innerHeight + 12) setSeen(last)
    }
    observe()
    el.addEventListener('scroll', observe)
    window.addEventListener('scroll', observe)
    document.addEventListener('visibilitychange', observe)
    return () => {
      el.removeEventListener('scroll', observe)
      window.removeEventListener('scroll', observe)
      document.removeEventListener('visibilitychange', observe)
    }
  }, [last, target, room.messages.length])
  useEffect(() => {
    if (!seen || seen <= lastRead.current) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.put(path + 'read-state/', { last_read_sequence: seen }, { signal: controller.signal })
        .then(({ data }) => { lastRead.current = data.last_read_sequence; setReadError(null); refresh() })
        .catch(e => { if (!controller.signal.aborted) setReadError(e) })
    }, 350)
    return () => { clearTimeout(timer); controller.abort() }
  }, [seen, path, refresh, readRetry])
  return <section className="card chatroom">
    <div className="row justify-between"><h2>#{channel.name}</h2>
      <span role="status">{room.live ? 'Live' : 'Using HTTP'}</span></div>
    {channel.description && <p>{channel.description}</p>}
    {admin && !channel.archived_at && <ChannelForm channel={channel} done={changed}/>}
    <ErrorBox error={room.error} retry={room.retry}/>
    <ErrorBox error={readError} retry={() => setReadRetry(n => n + 1)}/>
    <div ref={box} className="conversation" tabIndex={0} role="region" aria-label="Message history">
      {room.older && <ActionForm submit="Load older messages" action={room.earlier}/>}
      {target && room.ready && !room.messages.some(m => String(m.id) === target) &&
        <p>{room.older ? 'Load earlier history to find the mentioned message.' : 'Message unavailable.'}</p>}
      {!room.ready && !room.error && <p>Loading conversation…</p>}
      {room.ready && !last && <p>Start the conversation in #{channel.name}.</p>}
      {room.messages.map(m => <article key={m.sequence} id={'msg-' + m.id} data-match={String(m.id) === target}>
        <Avatar user={m.sender}/><div><strong>{person(m.sender)}</strong> · <time>{timestamp(m.created_at)}</time>
          <p className="whitespace-pre-wrap">{m.body}</p>
          <strong>{m.mentioned_users.map(u => '@' + u.username).join(' ')}</strong>
          {m.task_ref && <p><Link to={root + '/tasks/' + m.task_ref.id}>Task · {m.task_ref.title}</Link></p>}
          {m.task_ref_unavailable && <p>Task reference unavailable</p>}
        </div>
      </article>)}
    </div>
    {channel.archived_at ? <p>Archived · Read only</p> : <Composer room={room}/>}
  </section>
}

export default function Chat() {
  const { base, root, admin } = useWorkspace()
  const { channelId } = useParams()
  const { status, revision, update } = useLive()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [page, setPage] = useState(Number(params.get('channelsPage')) || 1)
  const state = useResource(base + 'channels/?include_archived=true&page_size=100&page=' + page, revision)
  const changed = data => { update(); navigate(root + '/chat/' + data.id) }
  return <><div className="row justify-between"><h1>Workspace chat</h1>
    <span role="status">{status}</span><button onClick={update}>Refresh channels</button></div>
    <Resource state={state}>{data => {
      const channel = data.results.find(c => channelId ? String(c.id) === channelId : c.name === 'general')
      return <div className="chatgrid">
        <aside className="card"><h2>Channels</h2>
          {admin && <ChannelForm done={changed}/>}
          {[false,true].map(archived => <div key={String(archived)} className="grid gap-2">
            {archived && data.results.some(c => c.archived_at) && <h3>Archived</h3>}
            {data.results.filter(c => !!c.archived_at === archived).map(c =>
              <NavLink key={c.id} className={'channel' + (channel?.id === c.id ? ' current' : '')}
                to={root + '/chat/' + c.id + (page > 1 ? '?channelsPage=' + page : '')}>#{c.name} {c.unread_count > 0 && <b>{c.unread_count}</b>}</NavLink>)}
          </div>)}
          {data.previous && <button onClick={() => setPage(page - 1)}>Previous channels</button>}
          {data.next && <button onClick={() => setPage(page + 1)}>More channels</button>}
        </aside>
        {channel ? <Conversation key={channel.id} channel={channel} reload={state.reload} changed={changed} refresh={update}/> :
          <p>Select a channel from this page.</p>}
      </div>
    }}</Resource>
  </>
}
