import { expect, test, type Page } from '@playwright/test'

// UI behaviour with a stubbed API. e2e-full/admin-auth.spec.ts covers the real one.
const SESSION_KEY = 'rail-prs-admin-session'
const user = { user_id: 1, username: 'ops-admin', role: 'ADMIN', is_active: true }

async function stubApi(page: Page, options: { expiresIn?: number; meStatus?: () => number; loginError?: [number, unknown] } = {}) {
  const calls: { method: string; path: string; authorization?: string; body?: string | null }[] = []
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    calls.push({ method: request.method(), path, authorization: request.headers().authorization, body: request.postData() })
    if (path === '/api/v1/admin/login') {
      if (options.loginError) return route.fulfill({ status: options.loginError[0], json: options.loginError[1] })
      return route.fulfill({ json: { access_token: 'test-token', token_type: 'bearer', expires_in: options.expiresIn ?? 1800, user } })
    }
    const status = options.meStatus?.() ?? 200
    if (status !== 200) return route.fulfill({ status, json: { detail: 'Invalid or expired access token' } })
    if (path === '/api/v1/admin/me') return route.fulfill({ json: user })
    if (path === '/api/v1/admin/overview') return route.fulfill({ json: { stations: 7, active_stations: 7, trains: 0, active_trains: 0, scheduled_runs: 0, bookings: 0 } })
    return route.fulfill({ json: [] })
  })
  return calls
}

const stored = (page: Page) => page.evaluate(key => sessionStorage.getItem(key), SESSION_KEY)
const signedIn = (page: Page) => page.getByText('Signed in as')

async function signIn(page: Page) {
  await page.goto('/admin/login')
  await page.getByLabel('Username').fill(' ops-admin ')
  await page.getByLabel('Password').fill('stubbed-password')
  await page.getByLabel('Password').press('Enter')
}

test('login posts the API contract and attaches the bearer token', async ({ page }) => {
  const calls = await stubApi(page)
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  await expect(page).toHaveURL(/\/admin$/)
  expect(JSON.parse(calls[0].body!)).toEqual({ username: 'ops-admin', password: 'stubbed-password' })
  const protectedCalls = calls.filter(call => call.path !== '/api/v1/admin/login')
  expect(protectedCalls.length).toBeGreaterThanOrEqual(4)
  expect(protectedCalls.every(call => call.authorization === 'Bearer test-token')).toBe(true)
  expect(await stored(page)).not.toContain('stubbed-password')
})

test('the dashboard route requires a session', async ({ page }) => {
  const calls = await stubApi(page)
  await page.goto('/admin')
  await expect(page).toHaveURL(/\/admin\/login$/)
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await expect(signedIn(page)).toHaveCount(0)
  expect(calls).toEqual([])
})

for (const [status, detail, shown] of [
  [401, 'Invalid username or password', 'Invalid username or password'],
  [503, { code: 'AUTH_NOT_CONFIGURED', message: 'x' }, 'missing a valid JWT_SECRET_KEY'],
  [503, { code: 'RATE_LIMITER_UNAVAILABLE', message: 'x' }, 'cannot reach Redis'],
] as const) {
  test(`login failure is explained: ${shown}`, async ({ page }) => {
    await stubApi(page, { loginError: [status, { detail }] })
    await signIn(page)
    await expect(page.getByRole('status')).toContainText(shown)
    expect(await stored(page)).toBeNull()
  })
}

test('AUTH-12 logout clears the session, also after reload and Back', async ({ page }) => {
  await stubApi(page)
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/admin\/login$/)
  expect(await stored(page)).toBeNull()
  await page.reload()
  await page.goBack()
  await expect(signedIn(page)).toHaveCount(0)
})

test('AUTH-13 refresh restores a valid session after the server confirms it', async ({ page }) => {
  const calls = await stubApi(page)
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  calls.length = 0
  await page.reload()
  await expect(signedIn(page)).toBeVisible()
  await expect(page).toHaveURL(/\/admin$/)
  expect(calls.some(call => call.path === '/api/v1/admin/me')).toBe(true)
  expect(calls.some(call => call.path === '/api/v1/admin/login')).toBe(false)
})

test('AUTH-14 refresh with a token the server rejects redirects to login', async ({ page }) => {
  let status = 200
  await stubApi(page, { meStatus: () => status })
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  status = 401
  await page.reload()
  await expect(page).toHaveURL(/\/admin\/login$/)
  await expect(page.getByRole('status')).toContainText('session has expired')
  expect(await stored(page)).toBeNull()
})

test('AUTH-14 refresh with a locally expired session redirects without calling the API', async ({ page }) => {
  const calls = await stubApi(page)
  await page.addInitScript(key => sessionStorage.setItem(key, JSON.stringify({ token: 'old', expiresAt: 1 })), SESSION_KEY)
  await page.goto('/admin')
  await expect(page).toHaveURL(/\/admin\/login$/)
  await expect(page.getByRole('status')).toContainText('session has expired')
  expect(calls).toEqual([])
})

test('the session ends by itself when the token lifetime runs out', async ({ page }) => {
  await stubApi(page, { expiresIn: 2 })
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  await expect(page).toHaveURL(/\/admin\/login$/, { timeout: 6000 })
  await expect(signedIn(page)).toHaveCount(0)
})

test('a server fault during restore keeps the session and offers a retry', async ({ page }) => {
  let status = 200
  await stubApi(page, { meStatus: () => status })
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  status = 500
  await page.reload()
  await expect(page.getByRole('button', { name: 'Retry' })).toBeVisible()
  expect(await stored(page)).not.toBeNull()
  status = 200
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(signedIn(page)).toBeVisible()
})

test('a token without administrator access is signed out', async ({ page }) => {
  let status = 200
  await stubApi(page, { meStatus: () => status })
  await signIn(page)
  await expect(signedIn(page)).toBeVisible()
  status = 403
  await page.reload()
  await expect(page).toHaveURL(/\/admin\/login$/)
  await expect(page.getByRole('status')).toContainText('does not have administrator access')
})
