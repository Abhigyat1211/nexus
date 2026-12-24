import { chromium, expect as baseExpect } from '@playwright/test'
import { createServer } from 'vite'
import assert from 'node:assert/strict'
import { extensions } from './extensions.mjs'

const { NEXUS_TEST_PASSWORD: password, NEXUS_TEST_API: target } = process.env
assert.ok(password && /^http:\/\/127\.0\.0\.1:\d+$/.test(target), 'Run via Django tests.browser_smoke')
const server = await createServer({ server: {
  port: 5187, proxy: { '/ws': { target: new URL(process.env.NEXUS_TEST_WS).origin, ws: true }, '/api': { target, changeOrigin: false } },
} })
let browser
const expect = baseExpect.configure({ timeout: 15000 })
const errors = []
// CSS title case changes Chrome's accessible name without changing the action.
const exactName = name => new RegExp('^' + name.replace(/[()]/g, '\\$&') + '$', 'i')
const heading = (page, name) => page.getByRole('heading', { name: exactName(name) })
const button = (page, name) => page.getByRole('button', { name: exactName(name) })
const link = (page, name) => page.getByRole('link', { name: exactName(name) })
const field = (page, name) => page.getByLabel(name, { exact: true })

async function checkLayout(page, name) {
  await page.evaluate(() => document.fonts.ready)
  for (const width of [1280, 768, 375]) {
    await page.setViewportSize({ width, height: 850 })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    assert.equal(overflow, 0, name + ' overflows at ' + width)
    if (process.env.NEXUS_SCREENSHOTS) {
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.screenshot({ path: 'test-results/' + name + width + '.png', fullPage: true })
    }
  }
  await page.setViewportSize({ width: 1280, height: 850 })
}

async function session(username) {
  const page = await browser.newPage({ baseURL: 'http://127.0.0.1:5187' })
  if (process.env.NEXUS_V2) await page.addInitScript(() => {
    window.WebSocket = class extends WebSocket {
      constructor(url, ...args) {
        super(url, ...args)
        if (this.url.endsWith('/ws/v1/realtime/')) window.testLiveSocket = this
      }
    }
  })
  page.setDefaultTimeout(15000)
  page.on('response', response => {
    if (response.status() >= 400 && response.url().includes('/api/')) {
      console.log(username, response.status(), new URL(response.url()).pathname)
    }
  })
  page.on('pageerror', e => errors.push(e.message))
  page.on('dialog', dialog => dialog.accept())
  page.on('request', request => {
    if (request.url().includes('/auth/') && request.method() === 'POST' && !request.headers()['x-csrftoken']) {
      errors.push('Missing CSRF header')
    }
  })
  await page.goto('/login')
  await expect(field(page, 'Username')).toBeVisible()
  if (username === 'alice') await checkLayout(page, 'login')
  await field(page, 'Username').fill('mentor_' + username)
  await field(page, 'Password').fill(password)
  await button(page, 'Log in').click()
  await expect(heading(page, 'Your Workspaces')).toBeVisible()
  if (username === 'alice') await checkLayout(page, 'workspaces')
  await link(page, 'Mentor Engineering').click()
  await expect(heading(page, 'Dashboard')).toBeVisible()
  return page
}

try {
  await server.listen()
  browser = await chromium.launch({ channel: process.env.NEXUS_BROWSER || 'chrome' })
  if (process.env.NEXUS_V2) {
    await extensions({ browser, session, checkLayout, expect, heading, button, link, field })
    assert.deepEqual(errors, [])
  } else {
  const alice = await session('alice')
  const cara = await session('cara')
  const bob = await session('bob')
  await alice.reload()
  await expect(heading(alice, 'Workspace totals')).toBeVisible()
  await checkLayout(alice, 'dashboard')
  await checkLayout(cara, 'personal')
  await cara.setViewportSize({ width: 375, height: 850 })
  await button(cara, 'Workspace menu').click()
  await link(cara, 'Members').click()
  await expect(heading(cara, 'Members')).toBeVisible()
  await expect(cara.getByText('mentor_alice', { exact: true })).toBeVisible()
  await expect(button(cara, 'Add member')).toHaveCount(0)
  await checkLayout(cara, 'members')
  await link(cara, 'Activity').click()
  await expect(cara.getByRole('list')).toBeVisible()
  await checkLayout(cara, 'activity')
  await link(alice, 'My tasks').click()
  await expect(heading(alice, 'My tasks')).toBeVisible()
  await expect(link(cara, 'All tasks')).toHaveCount(0)
  const root = new URL(alice.url()).pathname.replace(/my-tasks$/, '')
  await cara.goto(root + 'tasks')
  await expect(heading(cara, 'Admin access required')).toBeVisible()
  await link(cara, 'My tasks').click()
  await expect(link(cara, 'Prepare schema')).toBeVisible()
  await checkLayout(cara, 'mine')
  await expect(link(cara, 'Check migration')).toHaveCount(0)
  console.log('PASS login, CSRF, reload, role guards and assignment scope')

  await link(alice, 'All tasks').click()
  await expect(heading(alice, 'All tasks')).toBeVisible()
  await expect(link(alice, 'Check migration')).toBeVisible()
  await checkLayout(alice, 'tasks')
  await field(alice, 'Search').fill('migration')
  await expect(alice).toHaveURL(/search=migration/)
  await expect(link(alice, 'Check migration')).toBeVisible()
  await expect(link(alice, 'Prepare schema')).toHaveCount(0)
  await link(alice, 'Create task').click()
  await expect(field(alice, 'Title')).toBeVisible()
  await checkLayout(alice, 'create-task')
  await field(alice, 'Title').fill('Browser check')
  await field(alice, 'Assignee').selectOption({ label: 'mentor_cara' })
  await field(alice, 'Deadline').fill('2030-03-01')
  await button(alice, 'Create task').click()
  await expect(heading(alice, 'Browser check')).toBeVisible()
  await button(alice, 'Edit task').click()
  await expect(field(alice, 'Title')).toBeVisible()
  await checkLayout(alice, 'create-task')
  await field(alice, 'Title').fill('Browser review')
  await button(alice, 'Save changes').click()
  await expect(heading(alice, 'Browser review')).toBeVisible()
  const detail = alice.url()
  await cara.goto(detail)
  await button(cara, 'Start task').click()
  await field(cara, 'Progress notes').fill('Checked')
  await button(cara, 'Save notes').click()
  await expect(cara.getByText('Progress saved.')).toBeVisible()
  await field(cara, 'Submission notes').fill('First version')
  await button(cara, 'Submit for review').click()
  await expect(cara.getByText('Submitted for review.')).toBeVisible()
  console.log('PASS search, create, edit, start, progress and submit')

  await link(bob, 'Approvals').click()
  await expect(link(bob, 'Browser review')).toBeVisible()
  await checkLayout(bob, 'queue')
  await link(bob, 'Browser review').click()
  await alice.reload()
  await expect(button(alice, 'Approve submission')).toBeVisible()
  await checkLayout(alice, 'detail')
  await field(bob, 'Decision').selectOption('reject')
  await field(bob, 'Feedback (required)').fill('Please revise')
  await button(bob, 'Reject submission').click()
  await expect(bob.getByText('Rejected. Work returned to the assignee.')).toBeVisible()
  await cara.reload()
  await expect(cara.getByText('Feedback: Please revise').first()).toBeVisible()
  await field(cara, 'Submission notes').fill('Final version')
  await button(cara, 'Submit for review').click()
  await expect(cara.getByText('Submitted for review.')).toBeVisible()
  await button(alice, 'Approve submission').click()
  await expect(alice.getByText(/no longer pending/i)).toBeVisible()
  await expect(alice.getByText('Final version').first()).toBeVisible()
  await button(alice, 'Approve submission').click()
  await expect(alice.getByText('Task approved.')).toBeVisible()
  await expect(alice.getByText('First version')).toHaveCount(1)
  console.log('PASS rejection, history, stale 409, authoritative reload and approval')

  let refreshes = 0
  let unauthorized = 0
  alice.on('response', res => {
    if (res.url().endsWith('/auth/refresh/')) refreshes++
    if (res.status() === 401) unauthorized++
  })
  await new Promise(resolve => setTimeout(resolve, 9200))
  await button(alice, 'Refresh task').click()
  await expect(alice.getByText('First version')).toBeVisible()
  assert.ok(unauthorized >= 1)
  assert.equal(refreshes, 1)
  console.log('PASS expired access, 401s:', unauthorized, 'shared refreshes:', refreshes)
  await button(alice, 'Delete task').click()
  await expect(alice.getByText('Task deleted.')).toBeVisible()
  await link(alice, 'Activity').click()
  await expect(heading(alice, 'Activity')).toBeVisible()
  await expect(alice.getByRole('list').getByText('Task deleted', { exact: true }).first()).toBeVisible()
  await cara.goto(detail)
  await expect(cara.getByText(/not found or no longer/i).first()).toBeVisible()
  await alice.route('**/auth/logout/', route => route.abort())
  await button(alice, 'Sign out').click()
  await expect(alice.getByText(/not confirmed/i)).toBeVisible()
  await alice.unroute('**/auth/logout/')
  await button(alice, 'Retry logout').click()
  await expect(button(alice, 'Log in')).toBeVisible()
  await alice.reload()
  await expect(button(alice, 'Log in')).toBeVisible()
  await link(alice, 'Create an account').click()
  await expect(field(alice, 'Email')).toBeVisible()
  await checkLayout(alice, 'register')
  await field(alice, 'Username').fill('browser_new')
  await field(alice, 'Email').fill('browser_new@example.invalid')
  await field(alice, 'Password').fill(password)
  await field(alice, 'Confirm password').fill(password)
  await button(alice, 'Create account').click()
  await expect(alice.getByText('Account created. Sign in to continue.')).toBeVisible()
  await field(alice, 'Username').fill('browser_new')
  await field(alice, 'Password').fill(password)
  await button(alice, 'Log in').click()
  await expect(alice.getByText(/No workspaces yet/)).toBeVisible()
  await button(alice, 'Create workspace').click()
  await expect(field(alice, 'Name')).toBeVisible()
  await checkLayout(alice, 'create-workspace')
  await alice.keyboard.press('Escape')
  await expect(button(alice, 'Create workspace')).toBeFocused()
  await button(alice, 'Create workspace').click()
  await field(alice, 'Name').fill('Browser workspace')
  await alice.getByRole('dialog').getByRole('button',{ name: /create workspace/i }).click()
  await link(alice, 'Settings').click()
  await expect(field(alice, 'Name')).toBeVisible()
  await checkLayout(alice, 'settings')
  await field(alice, 'Name').fill('Renamed workspace')
  await button(alice, 'Save workspace').click()
  await expect(alice.getByText('Renamed workspace').first()).toBeVisible()
  await link(alice, 'Members').click()
  await button(alice, 'Add member').click()
  await expect(field(alice, 'Username')).toBeVisible()
  await checkLayout(alice, 'add-member')
  await field(alice, 'Username').fill('browser_new')
  await alice.getByRole('dialog').getByRole('button',{ name: /add member/i }).click()
  await expect(alice.getByRole('dialog').getByRole('alert')).toBeVisible()
  await field(alice, 'Username').fill('mentor_bob')
  await alice.getByRole('dialog').getByRole('button',{ name: /add member/i }).click()
  await alice.getByRole('dialog').getByRole('button',{ name: /add member/i }).waitFor({state:'hidden'})
  await button(alice, 'Make admin').click()
  await expect(alice.getByText('Role updated.')).toBeVisible()
  await alice.getByRole('article').filter({ hasText: 'mentor_bob' }).getByText('Remove').click()
  await expect(alice.getByText('Member removed.')).toBeVisible()
  console.log('PASS registration, account switching, workspace creation, settings and membership')
  assert.deepEqual(errors, [])
  console.log('PASS soft delete, activity, 404, offline logout warning and logout retry')
  }
} finally {
  await browser?.close()
  await server.close()
}
