import { expect, test, type Page } from '@playwright/test'

const KEY = 'rail-prs-pending-booking-v1'
const PAYLOAD = JSON.stringify({ source_code: 'HWH', destination_code: 'NDLS', class_code: 'SL', passengers: [{ name: 'Old Traveller', age: 30, gender: 'UNDISCLOSED', preference: 'ANY' }] })
const DAYS_AGO = Date.now() - 3 * 86_400_000

type Reply = 'lost' | 'exists' | 'slow'

async function mockApi(page: Page, reply: Reply) {
  const posts: { key: string; body: string }[] = []
  await page.context().route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/v1/trains/search') return route.fulfill({ json: [{ run_id: 42, train_number: '1', train_name: 'Demo', journey_date: '2027-01-15', departure_time: null, arrival_time: null, run_status: 'SCHEDULED' }] })
    if (path.endsWith('/availability')) return route.fulfill({ json: { run_id: 42, class_code: 'SL', total_berths: 8, available_berths: 8, coaches: [{ coach_number: 'S1', class_code: 'SL', total_berths: 8, available_berths: 8 }] } })
    posts.push({ key: request.headers()['idempotency-key'], body: request.postData() ?? '' })
    if (reply === 'lost') return route.abort('connectionreset')
    if (reply === 'slow') { await new Promise(done => setTimeout(done, 1500)); return route.abort('connectionreset') }
    return route.fulfill({ status: 409, json: { detail: { code: 'REFERENCE_UNAVAILABLE', message: 'Already created.', pnr: '9876543210' } } })
  })
  return posts
}

async function openForm(page: Page) {
  await page.getByRole('button', { name: 'Search trains' }).click()
  await page.getByRole('button', { name: 'View coach availability' }).click()
}
const book = (page: Page) => page.getByRole('button', { name: 'Book berth' }).click()
const stored = (page: Page) => page.evaluate(key => localStorage.getItem(key), KEY)
const seed = (page: Page, raw: string) => page.addInitScript(([key, value]) => {
  if (!sessionStorage.getItem('seeded')) { localStorage.setItem(key, value); sessionStorage.setItem('seeded', '1') }
}, [KEY, raw])

test('an uncertain attempt older than 24 hours is never replaced, only replayed', async ({ page }) => {
  const posts = await mockApi(page, 'lost')
  await seed(page, JSON.stringify({ runId: 42, key: 'legacy-key', payload: PAYLOAD, savedAt: DAYS_AGO }))
  await page.goto('/')
  await openForm(page)
  await book(page)
  await expect(page.getByRole('status')).toContainText('awaiting confirmation')
  expect(posts).toHaveLength(0)
  await page.getByRole('button', { name: 'Retry previous booking' }).click()
  await expect.poll(() => posts.length).toBe(1)
  expect(posts[0]).toEqual({ key: 'legacy-key', body: PAYLOAD })
  expect(await stored(page)).toContain('SUBMISSION_UNCERTAIN')
})

test('a confirmed booking survives age and reload without passenger details', async ({ page }) => {
  const posts = await mockApi(page, 'lost')
  await seed(page, JSON.stringify({ runId: 42, key: 'k', payload: PAYLOAD, savedAt: DAYS_AGO, existingPnr: '1234509876' }))
  await page.goto('/')
  await page.reload()
  await expect(page.getByText('Already booked: PNR 1234509876')).toBeVisible()
  expect(await stored(page)).not.toContain('Old Traveller')
  await openForm(page)
  await book(page)
  await expect(page.getByRole('status')).toContainText('Do not book it again')
  expect(posts).toHaveLength(0)
})

test('a live REFERENCE_UNAVAILABLE reply is stored as confirmed, without passenger details', async ({ page }) => {
  await mockApi(page, 'exists')
  await page.goto('/')
  await openForm(page)
  await book(page)
  await expect(page.getByText('Already booked: PNR 9876543210')).toBeVisible()
  const record = await stored(page)
  expect(record).toContain('BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE')
  expect(record).not.toContain('Demo Passenger')
})

for (const raw of ['not json', '{}', '{"runId":"x","key":"k"}', '{"runId":1,"key":"k","payload":"broken","savedAt":1}']) {
  test(`malformed record blocks booking: ${raw}`, async ({ page }) => {
    const posts = await mockApi(page, 'lost')
    await seed(page, raw)
    await page.goto('/')
    await openForm(page)
    await book(page)
    await expect(page.getByText('A saved booking record cannot be read')).toBeVisible()
    expect(posts).toHaveLength(0)
    expect(await stored(page)).toBe(raw)
  })
}

test('a tampered payload is not retried', async ({ page }) => {
  const posts = await mockApi(page, 'lost')
  await seed(page, JSON.stringify({ state: 'SUBMISSION_UNCERTAIN', runId: 42, key: 'k', payload: PAYLOAD, fingerprint: 'wrong', savedAt: 1 }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Retry previous booking' }).click()
  await expect(page.getByText('A saved booking record cannot be read')).toBeVisible()
  expect(posts).toHaveLength(0)
})

for (const mode of ['SecurityError', 'QuotaExceededError', 'getItem', 'unreadable', 'mismatch']) {
  test(`nothing is sent when storage fails (${mode}), then the original key is submitted`, async ({ page }) => {
    const posts = await mockApi(page, 'lost')
    await page.addInitScript(key => {
      const w = window as unknown as { fail?: string; keys: string[] }
      w.keys = []
      const uuid = crypto.randomUUID.bind(crypto)
      crypto.randomUUID = () => { const value = uuid(); w.keys.push(value); return value }
      const { setItem, getItem } = Storage.prototype
      let written = false
      Storage.prototype.setItem = function (name, value) {
        if (name === key && (w.fail === 'SecurityError' || w.fail === 'QuotaExceededError')) throw new DOMException('blocked', w.fail)
        if (name === key) written = true
        setItem.call(this, name, value)
      }
      Storage.prototype.getItem = function (name) {
        if (name === key && w.fail === 'getItem') throw new DOMException('blocked', 'SecurityError')
        const value = getItem.call(this, name)
        if (name === key && written && value !== null && w.fail === 'unreadable') return '{'
        if (name === key && written && w.fail === 'mismatch') return value?.replace('Demo', 'Other') ?? null
        return value
      }
    }, KEY)
    await page.goto('/')
    await openForm(page)
    await page.evaluate(value => { (window as unknown as { fail: string }).fail = value }, mode)
    await book(page)
    await expect(page.getByRole('status')).toContainText('has not been submitted')
    await book(page)
    await expect(page.getByRole('status')).toContainText('has not been submitted')
    expect(posts).toHaveLength(0)
    await page.evaluate(() => { (window as unknown as { fail: string }).fail = '' })
    await page.getByRole('button', { name: 'Save and submit' }).click()
    await expect.poll(() => posts.length).toBe(1)
    const keys = await page.evaluate(() => (window as unknown as { keys: string[] }).keys)
    expect(keys).toEqual([posts[0].key])
  })
}

test('rapid clicks and a second tab cannot submit concurrently', async ({ page, context }) => {
  const posts = await mockApi(page, 'slow')
  const other = await context.newPage()
  await page.goto('/')
  await other.goto('/')
  await openForm(page)
  await openForm(other)
  await page.getByRole('button', { name: 'Book berth' }).evaluate((button: HTMLButtonElement) => { button.click(); button.click() })
  await expect.poll(() => posts.length).toBe(1)
  await book(other)
  await expect(other.getByRole('status')).toContainText('another tab')
  await expect(page.getByRole('button', { name: 'Retry previous booking' })).toBeEnabled()
  expect(posts).toHaveLength(1)
})
