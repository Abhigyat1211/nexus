import axios from 'axios'

const options = { baseURL: '/api/v1/', withCredentials: true, timeout: 15000 }
const auth = axios.create(options)
export const api = axios.create(options)

// Credentials live only in this module. Subscribers see identity and session state.
let access, csrf, renewing, bootstrap, closing
let generation = 0
let snapshot = { status: 'checking' }
const listeners = new Set()
export const getSession = () => snapshot
export function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function publish(status, user, message, retryLogout = false) {
  snapshot = { status, user, message, retryLogout }
  listeners.forEach(listener => listener())
}

function clear(message, retryLogout) {
  generation++
  access = csrf = undefined
  publish('anonymous', null, message, retryLogout)
}

async function postAuth(action, data = {}, epoch = generation) {
  // A sleeping free Render service can take longer than the normal request timeout.
  const token = csrf || (await auth.get('auth/csrf/', { timeout: 90000 })).data.csrf_token
  if (generation !== epoch) throw new axios.CanceledError()
  csrf = token
  try {
    const result = await auth.post('auth/' + action + '/', data, { headers: { 'X-CSRFToken': token } })
    if (generation !== epoch) throw new axios.CanceledError()
    return result.data
  } catch (error) {
    if (epoch === generation && error.response?.status === 403) csrf = undefined
    throw error
  }
}

function refresh() {
  if (renewing) return renewing
  const epoch = generation
  // Both bootstrap and concurrent 401 handlers share one cookie rotation.
  renewing = postAuth('refresh', {}, epoch).then(data => {
    if (epoch !== generation) throw new axios.CanceledError()
    access = data.access
  }).finally(() => { renewing = undefined })
  return renewing
}

export function initialize() {
  if (!bootstrap) {
    const epoch = generation
    bootstrap = refresh().then(() => api.get('auth/me/', { skipRefresh: true }))
      .then(({ data }) => {
        if (epoch === generation) publish('authenticated', data)
      }).catch(error => {
        if (epoch === generation) clear(error.response?.status === 401 ? null : 'Session check failed. Please sign in.')
      })
  }
  return bootstrap
}

export async function login(credentials) {
  const data = await postAuth('login', credentials)
  generation++
  access = data.access
  csrf = data.csrf_token
  publish('authenticated', data.user)
}

export const register = fields => postAuth('register', fields)

export function logout() {
  if (closing) return closing
  generation++
  access = undefined
  publish('checking')
  // Let any Set-Cookie from a pending refresh arrive before clearing that cookie.
  closing = Promise.resolve(renewing).catch(() => {}).then(() => postAuth('logout'))
    .then(() => clear())
    .catch(() => clear('Local session cleared. Server logout was not confirmed. Retry before leaving this browser.', true))
    .finally(() => { closing = undefined })
  return closing
}

api.interceptors.request.use(config => {
  if (!access || (config.epoch !== undefined && config.epoch !== generation)) throw new axios.CanceledError()
  config.epoch = generation
  config.headers.Authorization = 'Bearer ' + access
  return config
})

api.interceptors.response.use(response => {
  if (response.config.epoch !== generation) throw new axios.CanceledError()
  return response
}, async error => {
  const config = error.config
  if (!config || axios.isCancel(error)) throw error
  if (config.epoch !== generation || config.signal?.aborted) throw new axios.CanceledError()
  if (error.response?.status !== 401 || config.skipRefresh) throw error
  const message = 'Session expired. Please sign in again.'
  if (config.retried) {
    clear(message)
    throw error
  }
  config.retried = true
  try {
    // A delayed 401 may refer to the token that another response already replaced.
    if (config.headers.Authorization === 'Bearer ' + access) await refresh()
  } catch (failure) {
    if (config.epoch === generation) clear(message)
    throw failure
  }
  return api.request(config)
})
