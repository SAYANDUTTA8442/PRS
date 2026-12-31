import { expect, test, type Page, type Route } from '@playwright/test'
import {
  adminRun, availability, booking, cancelledRun, conflict, deliver, gate, reference, signIn, stubApi, train,
} from './fixtures'

const CANCELLED_NOTE = 'This train run has been cancelled. Availability is no longer available.'
const panel = (page: Page) => page.getByRole('heading', { name: 'Coach-wise berth availability' })
const view = (page: Page, name: string) =>
  page.getByRole('article').filter({ hasText: name }).getByRole('button', { name: 'View coach availability' })
const search = async (page: Page) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Search trains' }).click()
}
const trains = { 'GET /trains/search': (route: Route) => route.fulfill({ json: [train(42, 'Alpha Express'), train(43, 'Bravo Express')] }) }

test('A: a run cancelled before the availability check clears the selection', async ({ page }) => {
  let cancelled = false
  await stubApi(page, {
    ...trains,
    'GET /runs/42/availability': route => route.fulfill(cancelled ? cancelledRun() : { json: availability(42, 7) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(page.getByText('7 of 10 berths available')).toBeVisible()
  await page.getByLabel('Berth preference').selectOption('UB')

  cancelled = true
  await view(page, 'Alpha').click()

  await expect(page.getByText(CANCELLED_NOTE)).toBeVisible()
  await expect(panel(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Book berth' })).toHaveCount(0)
  await expect(page.getByText(/berths available/)).toHaveCount(0)
  await expect(page.getByText('only shown for active')).toHaveCount(0)
  await expect(page.getByLabel('From station code')).toHaveValue('HWH')
  await expect(page.getByLabel('To station code')).toHaveValue('NDLS')
})

for (const [name, response, shown, keepsSelection] of [
  ['boarding run', conflict('RUN_NOT_BOOKABLE', 'Only scheduled runs are shown.', 'BOARDING'), 'Only scheduled runs are shown.', false],
  ['departed station', conflict('DEPARTURE_PASSED', 'This train has already departed.'), 'This train has already departed.', false],
  ['unrelated conflict', conflict('SOMETHING_ELSE', 'A different conflict.'), 'A different conflict.', true],
] as const) {
  test(`A: a 409 for a ${name} is not reported as a cancellation`, async ({ page }) => {
    await stubApi(page, { ...trains, 'GET /runs/42/availability': route => route.fulfill(response) })
    await search(page)
    await view(page, 'Alpha').click()
    await expect(page.getByText(shown)).toBeVisible()
    await expect(page.getByText(CANCELLED_NOTE)).toHaveCount(0)
    await expect(panel(page)).toHaveCount(keepsSelection ? 1 : 0)
  })
}

test('a booking rejected because the run was cancelled removes the stale availability', async ({ page }) => {
  let cancelled = false
  await stubApi(page, {
    ...trains,
    'GET /runs/42/availability': route => route.fulfill(cancelled ? cancelledRun() : { json: availability(42, 7) }),
    'POST /runs/42/bookings': route => route.fulfill({ status: 400, json: { detail: { code: 'INVALID_BOOKING', message: 'Train run is not open for booking.' } } }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(panel(page)).toBeVisible()
  cancelled = true
  await page.getByRole('button', { name: 'Book berth' }).click()
  await expect(page.getByText(CANCELLED_NOTE)).toBeVisible()
  await expect(panel(page)).toHaveCount(0)
  await expect(page.getByText('Train run is not open for booking.')).toBeVisible()
})

// Passenger cancels the only passenger on a ticket, which triggers a refresh for its run.
function ticketStubs(runId: number) {
  return {
    'GET /bookings/1234567890': (route: Route) => route.fulfill({ json: booking(runId) }),
    'GET /passenger/bookings': (route: Route) => route.fulfill({ json: [booking(runId)] }),
    'DELETE /bookings/1234567890/passengers/501': (route: Route) => route.fulfill({ json: {
      pnr: '1234567890', passenger_id: 501, reservation_status: 'CANCELLED', booking_status: 'CANCELLED', booking_reference: reference,
    } }),
  }
}
async function openTicketAndCancel(page: Page) {
  page.once('dialog', dialog => dialog.accept())
  await page.getByPlaceholder('RPRS booking reference').fill(reference)
  await page.getByPlaceholder('Enter PNR').fill('1234567890')
  await page.getByRole('button', { name: 'Find booking' }).click()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByText('Passenger reservation cancelled.')).toBeVisible()
}

test('B: cancelling a ticket on another run leaves the displayed availability alone', async ({ page }) => {
  const calls = await stubApi(page, {
    ...trains, ...ticketStubs(43), 'GET /runs/42/availability': route => route.fulfill({ json: availability(42, 7) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(page.getByText('7 of 10 berths available')).toBeVisible()
  await openTicketAndCancel(page)
  await expect(page.locator('.availability-coach')).toContainText('S42')
  expect(calls.filter(call => call.path.endsWith('/availability')).map(call => call.path)).toEqual(['/runs/42/availability'])
})

test('B: the displayed run is refreshed for the journey segment on screen', async ({ page }) => {
  let free = 7
  const calls = await stubApi(page, {
    ...trains, ...ticketStubs(42), 'GET /runs/42/availability': route => route.fulfill({ json: availability(42, free) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(page.locator('.availability-coach')).toContainText('7 / 10')
  await page.getByLabel('To station code').fill('GAYA') // edited, not searched
  free = 8
  await openTicketAndCancel(page)
  await expect(page.locator('.availability-coach')).toContainText('8 / 10')
  const last = calls.filter(call => call.path === '/runs/42/availability').at(-1)!
  expect([last.search.get('from_code'), last.search.get('to_code')]).toEqual(['HWH', 'NDLS'])
})

test('C: a refresh that finds the run cancelled clears it without a generic error', async ({ page }) => {
  let cancelled = false
  await stubApi(page, {
    ...trains, ...ticketStubs(42),
    'GET /runs/42/availability': route => route.fulfill(cancelled ? cancelledRun() : { json: availability(42, 7) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(page.getByText('7 of 10 berths available')).toBeVisible()
  cancelled = true
  await openTicketAndCancel(page)
  await expect(page.getByText(CANCELLED_NOTE)).toBeVisible()
  await expect(panel(page)).toHaveCount(0)
  await expect(page.getByText('could not be refreshed')).toHaveCount(0)
  await expect(page.getByText(/berths available/)).toHaveCount(0)
})

test('C: an unrelated conflict on refresh keeps the selected run', async ({ page }) => {
  let conflicting = false
  await stubApi(page, {
    ...trains, ...ticketStubs(42),
    'GET /runs/42/availability': route => route.fulfill(conflicting ? conflict('SOMETHING_ELSE', 'A different conflict.') : { json: availability(42, 7) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  conflicting = true
  await openTicketAndCancel(page)
  await expect(page.getByText('Availability could not be refreshed: A different conflict.')).toBeVisible()
  await expect(panel(page)).toHaveCount(1)
  await expect(page.getByText(CANCELLED_NOTE)).toHaveCount(0)
})

test('a late "cancelled" reply for the previous run cannot clear the newly selected one', async ({ page }) => {
  const late = gate()
  let requests = 0
  await stubApi(page, {
    ...trains, ...ticketStubs(42),
    'GET /runs/42/availability': async route => {
      if (++requests === 1) return route.fulfill({ json: availability(42, 7) })
      await late.opened
      return route.fulfill(cancelledRun())
    },
    'GET /runs/43/availability': route => route.fulfill({ json: availability(43, 3) }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(page.getByText('7 of 10 berths available')).toBeVisible()
  await openTicketAndCancel(page) // leaves the Alpha refresh in flight
  await view(page, 'Bravo').click()
  await expect(page.locator('.availability-coach')).toContainText('S43')

  await deliver(page, late, '/runs/42/availability')

  await expect(page.locator('.availability-coach')).toContainText('S43')
  await expect(page.getByText(CANCELLED_NOTE)).toHaveCount(0)
})

test('D: a slow coach list for one run cannot replace the next run’s coaches', async ({ page }) => {
  const late = gate()
  const coach = (runId: number, number: string) => [{ run_coach_id: runId, run_id: runId, coach_number: number, class_code: 'SL', berth_count: 0, berths: [] }]
  await stubApi(page, {
    'GET /admin/runs': route => route.fulfill({ json: [adminRun(40, 'Initial'), adminRun(42, 'Alpha'), adminRun(43, 'Bravo')] }),
    'GET /admin/runs/40/coaches': route => route.fulfill({ json: [] }),
    'GET /admin/runs/42/coaches': async route => { await late.opened; await route.fulfill({ json: coach(42, 'ALPHA-S1') }) },
    'GET /admin/runs/43/coaches': route => route.fulfill({ json: coach(43, 'BRAVO-S1') }),
  })
  await page.goto('/admin/login')
  await signIn(page)
  const select = page.getByLabel('Train run')
  await expect(select).toBeEnabled()
  await select.selectOption('42')
  await select.selectOption('43')
  await expect(page.getByText('BRAVO-S1')).toBeVisible()

  await deliver(page, late, '/runs/42/coaches')

  await expect(page.getByText('BRAVO-S1')).toBeVisible()
  await expect(page.getByText('ALPHA-S1')).toHaveCount(0)
})

const original = { bookings_cancelled: 4, passengers_affected: 7, occupancy_released: 7, cancelled_at: '2026-12-31T10:30:00Z' }
const fresh = { run_id: 42, run_status: 'CANCELLED', cancelled_now: true, already_cancelled: false, ...original }
const replay = { ...fresh, cancelled_now: false, already_cancelled: true }
const adminStubs = {
  'GET /admin/runs': (route: Route) => route.fulfill({ json: [adminRun(42, 'Alpha Express')] }),
  'GET /admin/runs/42/coaches': (route: Route) => route.fulfill({ json: [] }),
  'GET /admin/runs/42/cancellation-impact': (route: Route) => route.fulfill({ json: { bookings: 3, passengers: 5 } }),
}
const openDialog = async (page: Page) => {
  await page.getByRole('button', { name: 'Cancel run' }).click()
  return page.getByRole('dialog')
}

test('E: the dialog previews, can be dismissed, and reports the committed counts', async ({ page }) => {
  const calls = await stubApi(page, { ...adminStubs, 'PATCH /admin/runs/42/status': route => route.fulfill({ json: fresh }) })
  await page.goto('/admin/login')
  await signIn(page)

  let dialog = await openDialog(page)
  for (const text of ['10042 · Alpha Express', '2027-01-15', 'Howrah Junction → New Delhi', '3 active booking(s), 5 passenger(s)', 'preview']) {
    await expect(dialog).toContainText(text)
  }
  await dialog.getByRole('button', { name: 'Go back' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(calls.filter(call => call.method === 'PATCH')).toHaveLength(0)

  dialog = await openDialog(page)
  await dialog.getByRole('button', { name: 'Confirm run cancellation' }).click()

  await expect(page.getByRole('status').filter({ hasText: 'Run #42 cancelled: 4 booking(s), 7 passenger(s), 7 occupancy record(s) released.' }).last()).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.locator('.run-card .pill')).toHaveText('CANCELLED')
  await expect(page.getByRole('button', { name: 'Cancel run' })).toHaveCount(0)
})

for (const [label, body, summary] of [
  ['with its original summary', replay, 'Original cancellation: 4 booking(s), 7 passenger(s), 7 occupancy record(s) released.'],
  ['with unrecorded counts', { ...replay, bookings_cancelled: null, passengers_affected: null, occupancy_released: null }, 'The original counts were not recorded.'],
] as const) {
  test(`F: a retry after a lost response says already cancelled, ${label}`, async ({ page }) => {
    let attempts = 0
    await stubApi(page, {
      ...adminStubs,
      // The first request "commits" on the server, but its response never arrives.
      'PATCH /admin/runs/42/status': route => ++attempts === 1 ? route.abort('connectionreset') : route.fulfill({ json: body }),
    })
    await page.goto('/admin/login')
    await signIn(page)
    const dialog = await openDialog(page)
    await dialog.getByRole('button', { name: 'Confirm run cancellation' }).click()
    await expect(dialog.getByRole('alert')).toContainText('could not be reached')
    await expect(page.getByText('Run #42 cancellation was not confirmed').last()).toBeAttached()

    await dialog.getByRole('button', { name: 'Confirm run cancellation' }).click()

    const result = page.getByText(/Run #42 was already cancelled on .*31 Dec 2026.*4:00:00.*IST\. Nothing changed this time\./).last()
    await expect(result).toContainText(summary)
    await expect(page.getByText('Run #42 cancelled:')).toHaveCount(0)
    await expect(page.locator('.run-card .pill')).toHaveText('CANCELLED')
    expect(attempts).toBe(2)
  })
}

const INCOMPLETE = 'The original counts are incomplete, so they are not shown.'
for (const [name, body] of [
  ['bookings_cancelled null', { ...replay, bookings_cancelled: null }],
  ['passengers_affected null', { ...replay, passengers_affected: null }],
  ['occupancy_released null', { ...replay, occupancy_released: null }],
  ['a count field absent', { ...replay, occupancy_released: undefined }],
  ['a count that is not a number', { ...replay, passengers_affected: '7' }],
  ['a negative count', { ...replay, passengers_affected: -1 }],
  ['a new cancellation missing a count', { ...fresh, occupancy_released: null }],
] as const) {
  test(`partial summary: no numbers are shown with ${name}`, async ({ page }) => {
    await stubApi(page, { ...adminStubs, 'PATCH /admin/runs/42/status': route => route.fulfill({ json: body }) })
    await page.goto('/admin/login')
    await signIn(page)
    await (await openDialog(page)).getByRole('button', { name: 'Confirm run cancellation' }).click()
    const result = page.getByText(/^Run #42 (was already )?cancelled/).last()
    await expect(result).toContainText(INCOMPLETE)
    await expect(result).not.toContainText(/booking\(s\)|passenger\(s\)|record\(s\)|null|undefined/)
  })
}

test('a recorded summary of zeros is shown as numbers', async ({ page }) => {
  const zeros = { ...replay, bookings_cancelled: 0, passengers_affected: 0, occupancy_released: 0 }
  await stubApi(page, { ...adminStubs, 'PATCH /admin/runs/42/status': route => route.fulfill({ json: zeros }) })
  await page.goto('/admin/login')
  await signIn(page)
  await (await openDialog(page)).getByRole('button', { name: 'Confirm run cancellation' }).click()
  await expect(page.getByText(/^Run #42 was already cancelled/).last())
    .toContainText('0 booking(s), 0 passenger(s), 0 occupancy record(s) released.')
})

test('cancelling the run being viewed clears the passenger selection', async ({ page }) => {
  await stubApi(page, {
    ...trains, ...adminStubs,
    'GET /runs/42/availability': route => route.fulfill({ json: availability(42, 7) }),
    'PATCH /admin/runs/42/status': route => route.fulfill({ json: fresh }),
  })
  await search(page)
  await view(page, 'Alpha').click()
  await expect(panel(page)).toBeVisible()
  await page.getByRole('button', { name: 'Admin', exact: true }).click()
  await signIn(page)
  await (await openDialog(page)).getByRole('button', { name: 'Confirm run cancellation' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: 'Passenger', exact: true }).click()
  await expect(page.getByText(CANCELLED_NOTE)).toBeVisible()
  await expect(panel(page)).toHaveCount(0)
})
