import { expect, test } from '@playwright/test'

// No mocks. Needs a migrated database, Redis, a JWT secret, and an administrator
// created by `python -m app.bootstrap_admin` with these same credentials.
const username = process.env.E2E_ADMIN_USERNAME
const password = process.env.E2E_ADMIN_PASSWORD
const api = 'http://localhost:8000/api/v1/admin'

test('administrator signs in, survives refresh and signs out', async ({ page, request }) => {
  test.skip(!username || !password, 'Set E2E_ADMIN_USERNAME and E2E_ADMIN_PASSWORD')

  await page.goto('/admin')
  await expect(page).toHaveURL(/\/admin\/login$/)
  await page.getByLabel('Username').fill(username!)
  await page.getByLabel('Password').fill(password!)
  const login = page.waitForResponse(r => r.url() === `${api}/login`)
  await page.getByRole('button', { name: 'Sign in' }).click()
  const { access_token: token } = await (await login).json()
  await expect(page.getByText('Signed in as')).toBeVisible()
  await expect(page.getByText('Scheduled runs', { exact: true })).toBeVisible()
  await expect(page).toHaveURL(/\/admin$/)

  const authorized = await request.get(`${api}/overview`, { headers: { Authorization: `Bearer ${token}` } })
  expect(authorized.status()).toBe(200)

  const restored = page.waitForResponse(r => r.url() === `${api}/me`)
  await page.reload()
  expect((await restored).status()).toBe(200)
  await expect(page.getByText('Signed in as')).toBeVisible()

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/admin\/login$/)
  await page.reload()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()

  expect((await request.get(`${api}/overview`)).status()).toBe(401)
  // There are no passenger accounts; a passenger's only credential is a booking reference.
  const passenger = await request.get(`${api}/overview`, { headers: { Authorization: `Bearer RPRS-${'A'.repeat(32)}` } })
  expect(passenger.status()).toBe(401)
})
