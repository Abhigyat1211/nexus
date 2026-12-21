import test from 'node:test'
import assert from 'node:assert/strict'
import axios from 'axios'

// Exercise Axios interceptors in isolation. Browser coverage uses the real Django API.
async function setup() {
  const calls = []
  let respond
  axios.defaults.adapter = async config => {
    calls.push(config.url)
    const reply = await respond(config)
    if (typeof reply === 'number') {
      throw new axios.AxiosError('Request failed', 'ERR_BAD_REQUEST', config, {}, { status: reply, config })
    }
    return { status: 200, config, data: reply }
  }
  const session = await import('../src/api/session.js?' + Math.random())
  respond = ({ url }) => {
    if (url === 'auth/csrf/') return { csrf_token: 'csrf-test' }
    if (url === 'auth/refresh/') return { access: 'before' }
    if (url === 'auth/me/') return { id: 1 }
    throw Error(url)
  }
  await Promise.all([session.initialize(), session.initialize()])
  assert.deepEqual(calls, ['auth/csrf/', 'auth/refresh/', 'auth/me/'])
  calls.length = 0
  return { ...session, calls, setResponse: fn => { respond = fn } }
}

test('one refresh across concurrent 401s, one retry per request', async () => {
  const s = await setup()
  s.setResponse(({ url, headers }) => {
    if (url === 'auth/refresh/') return { access: 'after' }
    return headers.Authorization === 'Bearer after' ? {} : 401
  })
  await Promise.all([s.api.get('a'), s.api.get('b')])
  assert.equal(s.calls.filter(x => x === 'auth/refresh/').length, 1)
  assert.equal(s.calls.length, 5)
  s.calls.length = 0
  s.setResponse(({ url }) => url === 'auth/refresh/' ? { access: 'again' } : 401)
  await assert.rejects(s.api.get('a'))
  assert.deepEqual(s.calls, ['a', 'auth/refresh/', 'a'])
  assert.equal(s.getSession().status, 'anonymous')
})

test('non-401 responses never renew and failed refresh clears identity', async () => {
  const s = await setup()
  for (const status of [400, 403, 404, 409, 429, 503]) {
    s.setResponse(() => status)
    await assert.rejects(s.api.get('a'))
  }
  assert.ok(!s.calls.includes('auth/refresh/'))
  s.setResponse(() => 401)
  await assert.rejects(s.api.get('a'))
  assert.equal(s.getSession().status, 'anonymous')
})

test('logout waits for rotating cookie and discards late access', async () => {
  const s = await setup()
  const refresh = Promise.withResolvers()
  const started = Promise.withResolvers()
  s.setResponse(({ url }) => {
    if (url === 'auth/refresh/') {
      started.resolve()
      return refresh.promise
    }
    return url === 'auth/logout/' ? {} : 401
  })
  const request = assert.rejects(s.api.get('a'))
  await started.promise
  const closing = s.logout()
  refresh.resolve({ access: 'late' })
  await Promise.all([closing, request])
  assert.deepEqual(s.calls, ['a', 'auth/refresh/', 'auth/logout/'])
  assert.equal(s.getSession().status, 'anonymous')
  await assert.rejects(s.api.get('b'))
})
