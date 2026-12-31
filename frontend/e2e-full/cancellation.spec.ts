import { expect, test } from '@playwright/test'
import { requireTestDatabase } from './testDatabase'

// No mocks. Needs a migrated, seeded *_test database, Redis, a JWT secret and the E2E
// administrator. Run it only through playwright.fullstack.config.ts.
requireTestDatabase()
const username = process.env.E2E_ADMIN_USERNAME
const password = process.env.E2E_ADMIN_PASSWORD
const api = 'http://localhost:8000/api/v1'

test('booking, run cancellation, replay and the passenger view agree', async ({ page, context, request }) => {
  test.skip(!username || !password, 'Set E2E_ADMIN_USERNAME and E2E_ADMIN_PASSWORD')

  // A run of its own, far enough ahead not to collide with the seeded window.
  const login = await request.post(`${api}/admin/login`, { data: { username, password } })
  const headers = { Authorization: `Bearer ${(await login.json()).access_token}` }
  const trains = await (await request.get(`${api}/admin/trains`, { headers })).json()
  const trainId = trains.find((t: { train_number: string }) => t.train_number === '99001').train_id
  let run: { run_id: number; journey_date: string } | undefined
  for (let attempt = 0; attempt < 10 && !run; attempt++) {
    const date = new Date(Date.now() + (60 + Math.floor(Math.random() * 3000)) * 86_400_000).toISOString().slice(0, 10)
    const created = await request.post(`${api}/admin/runs`, { headers, data: { train_id: trainId, journey_date: date } })
    if (created.status() === 201) run = await created.json()
  }
  const coach = await (await request.post(`${api}/admin/runs/${run!.run_id}/coaches`, { headers, data: { coach_number: 'S1', class_code: 'SL' } })).json()
  await request.put(`${api}/admin/coaches/${coach.run_coach_id}/berths`, { headers, data: { berth_types: ['LB', 'UB'] } })

  const openSearch = async (tab: typeof page) => {
    await tab.goto('/')
    await tab.getByLabel('Journey date').fill(run!.journey_date)
    await tab.getByRole('button', { name: 'Search trains' }).click()
    await expect(tab.getByRole('button', { name: 'View coach availability' })).toBeVisible()
  }

  // A second passenger searches before the cancellation happens.
  const late = await context.newPage()
  await openSearch(late)

  await openSearch(page)
  await page.getByRole('button', { name: 'View coach availability' }).click()
  await page.getByRole('button', { name: 'Book berth' }).click()
  await expect(page.getByRole('heading', { name: /Electronic ticket · PNR \d{10}/ })).toBeVisible()

  await page.getByRole('button', { name: 'Admin', exact: true }).click()
  await page.getByLabel('Username').fill(username!)
  await page.getByLabel('Password').fill(password!)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('.run-card').filter({ hasText: `Run #${run!.run_id} ·` }).getByRole('button', { name: 'Cancel run' }).click()
  await expect(page.getByRole('dialog')).toContainText('1 active booking(s), 1 passenger(s)')
  const cancelled = page.waitForResponse(r => r.request().method() === 'PATCH')
  await page.getByRole('button', { name: 'Confirm run cancellation' }).click()
  const first = await (await cancelled).json()
  expect(first).toMatchObject({ cancelled_now: true, already_cancelled: false, bookings_cancelled: 1, passengers_affected: 1, occupancy_released: 1 })

  const replay = await (await request.patch(`${api}/admin/runs/${run!.run_id}/status`, { headers, data: { run_status: 'CANCELLED' } })).json()
  expect(replay).toEqual({ ...first, cancelled_now: false, already_cancelled: true })

  await page.getByRole('button', { name: 'Passenger', exact: true }).click()
  await expect(page.getByText('This train run has been cancelled.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Coach-wise berth availability' })).toHaveCount(0)

  await late.getByRole('button', { name: 'View coach availability' }).click()
  await expect(late.getByText('This train run has been cancelled.')).toBeVisible()
  await expect(late.getByRole('heading', { name: 'Coach-wise berth availability' })).toHaveCount(0)
})
