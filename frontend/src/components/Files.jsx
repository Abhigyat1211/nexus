import { useEffect, useState } from 'react'
import { api } from '../api/session'
import { useResource } from '../hooks/useResource'
import { useAuth } from '../context/AuthProvider'
import { useWorkspace } from '../context/WorkspaceProvider'
import { timestamp } from '../utils/display'
import ActionForm from './ActionForm'
import { Resource } from './Common'

export function Download({ url, file }) {
  // Authenticated download, with no credential in the URL.
  async function save(_, signal) {
    const { data } = await api.get(url + 'attachments/' + file.id + '/download/', { responseType: 'blob', signal })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(data)
    link.download = file.original_name
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  }
  return <ActionForm submit={'Download ' + file.original_name} action={save}/>
}

export function FileChoice({ file, selected, change }) {
  const checked = selected.includes(file.id)
  return <label className="check"><input type="checkbox" checked={checked}
    disabled={!checked && selected.length >= 5}
    onChange={() => change(checked ? selected.filter(id => id !== file.id) : [...selected, file.id])}/>
    Include {file.original_name} · {Math.ceil(file.size_bytes / 1024)} KB</label>
}

export function Drafts({ task, url, selected, change, conflict }) {
  const { user } = useAuth()
  const { admin } = useWorkspace()
  const path = url + 'attachments/'
  const [cursor, setCursor] = useState('')
  const state = useResource(path + cursor)
  const [progress, setProgress] = useState(null)
  const [uploadId, setUploadId] = useState(null)
  const [notice, setNotice] = useState('')
  const pending = state.data?.results.some(file => file.status === 'PENDING')
  const { reload } = state
  useEffect(() => {
    if (!pending) return
    const timer = setTimeout(reload, 5000)
    return () => clearTimeout(timer)
  }, [pending, reload])

  async function upload({ file }, signal) {
    const data = new FormData()
    data.append('file', file)
    data.append('client_upload_id', uploadId)
    try {
      return await api.post(path, data, { signal, timeout: 90000,
        onUploadProgress: e => setProgress(Math.round((e.progress || 0) * 100)) })
    } finally { setProgress(null) }
  }

  return <section className="card"><div className="row justify-between"><h2>Draft files</h2>
    <button onClick={reload}>Refresh files</button></div>
    {import.meta.env.VITE_RENDER_HOST && <p>File uploads are unavailable on the hosted demo.</p>}
    {!import.meta.env.VITE_RENDER_HOST && task.allowed_actions.includes('upload') && <ActionForm submit="Upload file" action={upload} disabled={!uploadId}
      done={({ data }, form) => {
        setNotice(data.original_name + ' · ' + data.status)
        setCursor(''); reload(); setUploadId(null); form.reset()
      }}>
      <label>Choose a file · up to 10 MiB
        <input name="file" type="file" required accept=".txt,.csv,.pdf,.jpg,.jpeg,.png,.zip"
          onChange={e => {
            const file = e.target.files[0]
            setUploadId(file ? crypto.randomUUID() : null)
            e.target.setCustomValidity(file?.size > 10485760 ? 'Choose a file of 10 MiB or less.' : '')
          }}/>
      </label>
      <p>PDF, PNG, JPEG, TXT, CSV or ZIP. Unsubmitted drafts expire after seven days.</p>
      {progress !== null && <p role="status">{progress === 100 ? 'Verifying file…' : 'Uploading ' + progress + '%'}</p>}
    </ActionForm>}
    {notice && <p role="status">{notice}</p>}
    <Resource state={state}>{data => <>
      {!data.results.length && <p>No unsubmitted files.</p>}
      {data.results.map(file => <article key={file.id}>
        <strong>{file.original_name} · {file.status === 'PENDING' ? 'Verifying' : file.status}</strong>
        <p>{file.uploaded_by.username} · expires {timestamp(file.expires_at)}</p>
        {file.status === 'FAILED' && <p role="alert">File unavailable. Choose it again for a fresh upload.</p>}
        {file.status === 'READY' && task.allowed_actions.includes('submit') && <FileChoice file={file} selected={selected} change={change}/>}
        <div className="row">
          {file.status === 'READY' && <Download url={url} file={file} />}
          {(admin || user.id === file.uploaded_by.id) &&
            <ActionForm submit="Remove draft" confirmText="Remove this draft?" conflict={conflict}
              action={(_, signal) => api.delete(path + file.id + '/', { signal })}
              done={() => { change(selected.filter(id => id !== file.id)); reload() }}/>}
        </div>
      </article>)}
      {cursor && <button onClick={() => setCursor('')}>Newest drafts</button>}
      {data.next && <button onClick={() => setCursor(new URL(data.next).search)}>Older drafts</button>}
    </>}</Resource>
  </section>
}
