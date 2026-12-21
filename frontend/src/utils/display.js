export const label = value => value.replaceAll('_', ' ').toLowerCase().replace(/^./, c => c.toUpperCase())
export const person = user => [user.first_name, user.last_name].filter(Boolean).join(' ') || user.username
// Deadlines stay calendar strings. Only timestamp fields represent instants.
export const timestamp = iso => new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium', timeStyle: 'short',
}).format(new Date(iso))

export function errorText(error) {
  const response = error.response
  if (!response) return 'Cannot reach Nexus. Check your connection and retry.'
  const { status, data, headers } = response
  if (status === 429) return 'Too many requests. Retry ' + (headers?.['retry-after'] ? 'in ' + headers['retry-after'] + ' seconds.' : 'shortly.')
  if (status >= 500) return 'The service is temporarily unavailable. Please retry.'
  if (status === 404) return 'Not found or no longer accessible.'
  if (typeof data?.detail === 'string') return data.detail
  if (status === 400 && data && typeof data === 'object') {
    return Object.entries(data).map(([key, value]) => label(key) + ': ' + [].concat(value).join(' ')).join(' ')
  }
  return 'Request failed. Please try again.'
}
