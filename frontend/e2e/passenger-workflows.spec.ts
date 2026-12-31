import { expect, test } from '@playwright/test'

const reference = 'RPRS-0123456789ABCDEF0123456789ABCDEF'
const booking = {
  pnr: '1234567890',
  booking_reference: reference,
  status: 'CONFIRMED',
  passenger_count: 1,
  ticket: {
    train_number: '12345',
    train_name: 'Demo Express',
    journey_date: '2027-01-15',
    source_code: 'HWH',
    source_name: 'Howrah Junction',
    destination_code: 'NDLS',
    destination_name: 'New Delhi',
    source_departure_time: '2027-01-15T02:30:00Z',
    destination_arrival_time: '2027-01-15T07:00:00Z',
    class_code: 'SL',
    total_fare: '0.00',
    booked_at: '2026-12-30T10:00:00Z',
  },
  passengers: [{
    passenger_id: 501,
    passenger_name: 'Demo Passenger',
    age: 24,
    gender: 'UNDISCLOSED',
    preference: 'ANY',
    status: 'CONFIRMED',
    coach_number: 'S1',
    berth_number: 1,
    berth_type: 'LB',
  }],
}

const availability = {
  run_id: 42,
  total_berths: 10,
  available_berths: 10,
  class_code: null,
  coaches: [{ coach_number: 'S1', class_code: 'SL', total_berths: 10, available_berths: 10 }],
}

test('passenger can search, book, retrieve history and cancel in Chromium', async ({ page }) => {
  let current = structuredClone(booking)
  const calls: string[] = []

  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    calls.push(`${method} ${path}`)

    if (method === 'GET' && path === '/api/v1/trains/search') {
      return route.fulfill({ json: [{
        run_id: 42, train_number: '12345', train_name: 'Demo Express',
        journey_date: '2027-01-15', departure_time: '2027-01-15T02:30:00Z',
        arrival_time: '2027-01-15T07:00:00Z', run_status: 'SCHEDULED',
      }] })
    }
    if (method === 'GET' && path === '/api/v1/runs/42/availability') {
      return route.fulfill({ json: availability })
    }
    if (method === 'POST' && path === '/api/v1/runs/42/bookings') {
      current = structuredClone(booking)
      return route.fulfill({ status: 201, json: current })
    }
    if (method === 'GET' && path === '/api/v1/passenger/bookings') {
      return route.fulfill({ json: [current] })
    }
    if (method === 'GET' && path === '/api/v1/bookings/1234567890') {
      return route.fulfill({ json: current })
    }
    if (method === 'DELETE' && path === '/api/v1/bookings/1234567890/passengers/501') {
      current = {
        ...current,
        status: 'CANCELLED',
        passengers: current.passengers.map(passenger => ({ ...passenger, status: 'CANCELLED' })),
      }
      return route.fulfill({ json: {
        pnr: current.pnr, passenger_id: 501, reservation_status: 'CANCELLED',
        booking_status: 'CANCELLED', booking_reference: current.booking_reference,
      } })
    }
    return route.fulfill({ status: 404, json: { detail: 'Unexpected API request in E2E test' } })
  })

  page.on('dialog', dialog => dialog.accept())
  await page.goto('/')

  await page.getByRole('button', { name: 'Search trains' }).click()
  await expect(page.getByText('12345 · Demo Express')).toBeVisible()
  await page.getByRole('button', { name: 'View coach availability' }).click()
  await expect(page.getByText('10 of 10 berths available across 1 coach(es).')).toBeVisible()
  await page.getByRole('button', { name: 'Book berth' }).click()

  await expect(page.getByRole('heading', { name: /Electronic ticket · PNR 1234567890/ })).toBeVisible()
  await expect(page.getByText(reference).first()).toBeVisible()

  await page.getByRole('button', { name: 'Load journeys' }).click()
  await expect(page.getByRole('heading', { name: 'Upcoming journeys' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Open ticket' })).toBeVisible()

  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('heading', { name: 'Cancelled journeys' })).toBeVisible()
  await expect(page.getByText('CANCELLED').first()).toBeVisible()

  expect(calls.some(call => call.startsWith('POST /api/v1/runs/42/bookings'))).toBeTruthy()
  expect(calls.some(call => call.startsWith('DELETE /api/v1/bookings/1234567890/passengers/501'))).toBeTruthy()
})

test('passenger can retrieve a ticket using PNR and booking reference', async ({ page }) => {
  await page.route('**/api/v1/bookings/1234567890', route => route.fulfill({ json: booking }))
  await page.goto('/')
  await page.getByPlaceholder('RPRS booking reference').fill(reference)
  await page.getByPlaceholder('Enter PNR').fill('1234567890')
  await page.getByRole('button', { name: 'Find booking' }).click()
  await expect(page.getByRole('heading', { name: /Electronic ticket · PNR 1234567890/ })).toBeVisible()
  await expect(page.getByText('Howrah Junction (HWH) → New Delhi (NDLS)')).toBeVisible()
})


test('definite booking rejection clears the unresolved retry key', async ({ page }) => {
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (request.method() === 'GET' && url.pathname === '/api/v1/trains/search') {
      return route.fulfill({ json: [{
        run_id: 42, train_number: '12345', train_name: 'Demo Express',
        journey_date: '2027-01-15', departure_time: '2027-01-15T02:30:00Z',
        arrival_time: '2027-01-15T07:00:00Z', run_status: 'SCHEDULED',
      }] })
    }
    if (request.method() === 'GET' && url.pathname === '/api/v1/runs/42/availability') {
      return route.fulfill({ json: availability })
    }
    if (request.method() === 'POST' && url.pathname === '/api/v1/runs/42/bookings') {
      return route.fulfill({ status: 409, json: { detail: { code: 'NO_INVENTORY', message: 'No berth available.' } } })
    }
    return route.fulfill({ status: 404, json: { detail: 'Unexpected API request' } })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Search trains' }).click()
  await page.getByRole('button', { name: 'View coach availability' }).click()
  await page.getByRole('button', { name: 'Book berth' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(await page.evaluate(() => localStorage.getItem('rail-prs-pending-booking-v1'))).toBeNull()
})

test('history loading preserves a reference throttled by the API', async ({ page }) => {
  const throttledReference = 'RPRS-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
  await page.addInitScript(({ first, second }) => {
    localStorage.setItem('rail-prs-booking-references', JSON.stringify([first, second]))
  }, { first: reference, second: throttledReference })
  await page.route('**/api/v1/passenger/bookings', async route => {
    const supplied = route.request().headers()['x-booking-reference']
    if (supplied === throttledReference) {
      return route.fulfill({
        status: 429,
        headers: { 'Retry-After': '30' },
        json: { detail: { code: 'RATE_LIMITED', message: 'Too many requests.' } },
      })
    }
    return route.fulfill({ json: [booking] })
  })
  await page.goto('/')
  await page.getByPlaceholder('RPRS booking reference').fill(reference)
  await page.getByRole('button', { name: 'Load journeys' }).click()
  await expect(page.getByRole('heading', { name: 'Upcoming journeys' })).toBeVisible()
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('rail-prs-booking-references') || '[]'))
  expect(stored).toContain(reference)
  expect(stored).toContain(throttledReference)
})

test('a throttled retry keeps the unresolved booking key', async ({ page }) => {
  let posts = 0
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/v1/trains/search') {
      return route.fulfill({ json: [{ run_id: 42, train_number: '12345', train_name: 'Demo Express', journey_date: '2027-01-15', departure_time: null, arrival_time: null, run_status: 'SCHEDULED' }] })
    }
    if (path === '/api/v1/runs/42/availability') return route.fulfill({ json: availability })
    if (request.method() === 'POST') {
      posts += 1
      if (posts === 1) return route.abort('connectionreset')
      return route.fulfill({ status: 429, json: { detail: { code: 'RATE_LIMITED', message: 'Too many requests.' } } })
    }
    return route.fulfill({ status: 404, json: { detail: 'Unexpected API request' } })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Search trains' }).click()
  await page.getByRole('button', { name: 'View coach availability' }).click()
  await page.getByRole('button', { name: 'Book berth' }).click()
  await page.getByRole('button', { name: 'Retry previous booking' }).click()
  await expect(page.getByText(/Too many requests/)).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem('rail-prs-pending-booking-v1'))).not.toBeNull()
})

test('offline history load reports an error and keeps the saved reference', async ({ page }) => {
  await page.addInitScript(value => localStorage.setItem('rail-prs-booking-references', JSON.stringify([value])), reference)
  await page.route('**/api/v1/passenger/bookings', route => route.abort('internetdisconnected'))
  await page.goto('/')
  await page.getByRole('button', { name: reference }).click()
  await expect(page.getByRole('status')).toContainText('could not be reached')
  expect(await page.evaluate(() => localStorage.getItem('rail-prs-booking-references'))).toContain(reference)
})

test('books several passengers in one request', async ({ page }) => {
  let sent: { name: string; age: number | null }[] = []
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/v1/trains/search') {
      return route.fulfill({ json: [{ run_id: 42, train_number: '12345', train_name: 'Demo Express', journey_date: '2027-01-15', departure_time: null, arrival_time: null, run_status: 'SCHEDULED' }] })
    }
    if (path === '/api/v1/runs/42/availability') return route.fulfill({ json: availability })
    if (request.method() === 'POST') {
      sent = request.postDataJSON().passengers
      return route.fulfill({ status: 201, json: booking })
    }
    return route.fulfill({ json: [booking] })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Search trains' }).click()
  await page.getByRole('button', { name: 'View coach availability' }).click()
  await page.getByRole('button', { name: 'Add passenger' }).click()
  await expect(page.getByRole('button', { name: 'Book 2 berths' })).toBeDisabled()
  await page.getByLabel('Passenger 2 name').fill('Second Traveller')
  await page.getByRole('button', { name: 'Book 2 berths' }).click()
  await expect(page.getByRole('heading', { name: /Electronic ticket/ })).toBeVisible()
  expect(sent.map(p => p.name)).toEqual(['Demo Passenger', 'Second Traveller'])
  expect(sent[1].age).toBeNull()
})

test('a reload restores the unresolved booking and retries it unchanged', async ({ page }) => {
  const sent: { key: string; body: string }[] = []
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/v1/trains/search') {
      return route.fulfill({ json: [{ run_id: 42, train_number: '12345', train_name: 'Demo Express', journey_date: '2027-01-15', departure_time: null, arrival_time: null, run_status: 'SCHEDULED' }] })
    }
    if (path === '/api/v1/runs/42/availability') return route.fulfill({ json: availability })
    if (request.method() === 'POST') {
      sent.push({ key: request.headers()['idempotency-key'], body: request.postData() ?? '' })
      if (sent.length === 2) return route.fulfill({ status: 201, json: booking })
      return route.abort('connectionreset')
    }
    return route.fulfill({ json: [booking] })
  })
  const stored = () => page.evaluate(() => localStorage.getItem('rail-prs-pending-booking-v1'))
  const attempt = async () => {
    await page.getByRole('button', { name: 'Search trains' }).click()
    await page.getByRole('button', { name: 'View coach availability' }).click()
    await page.getByRole('button', { name: 'Book berth' }).click()
    await expect(page.getByRole('button', { name: 'Retry previous booking' })).toBeVisible()
  }
  await page.goto('/')
  await attempt()
  await page.reload()
  await page.getByRole('button', { name: 'Retry previous booking' }).click()
  await expect(page.getByRole('heading', { name: /Electronic ticket/ })).toBeVisible()
  expect(sent[1]).toEqual(sent[0])
  expect(await stored()).toBeNull()

})

test('an existing booking with an unavailable reference cannot be booked twice', async ({ page }) => {
  let posts = 0
  page.on('dialog', dialog => dialog.dismiss())
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/trains/search') {
      return route.fulfill({ json: [{ run_id: 42, train_number: '12345', train_name: 'Demo Express', journey_date: '2027-01-15', departure_time: null, arrival_time: null, run_status: 'SCHEDULED' }] })
    }
    if (path === '/api/v1/runs/42/availability') return route.fulfill({ json: availability })
    posts += 1
    return route.fulfill({ status: 409, json: { detail: { code: 'REFERENCE_UNAVAILABLE', message: 'Already created.', pnr: '9876543210' } } })
  })
  const openForm = async () => {
    await page.getByRole('button', { name: 'Search trains' }).click()
    await page.getByRole('button', { name: 'View coach availability' }).click()
  }
  await page.goto('/')
  await openForm()
  await page.getByRole('button', { name: 'Book berth' }).click()
  await expect(page.getByText('Already booked: PNR 9876543210')).toBeVisible()
  await page.reload()
  await openForm()
  await page.getByRole('button', { name: 'Book berth' }).click()
  await expect(page.getByRole('status')).toContainText('Do not book it again')
  expect(posts).toBe(1)
})
