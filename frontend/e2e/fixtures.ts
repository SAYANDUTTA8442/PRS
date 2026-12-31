import { expect, type Page, type Route } from '@playwright/test'

// Deterministic stubbed API shared by the lifecycle and coach-layout specs.
export const reference = 'RPRS-0123456789ABCDEF0123456789ABCDEF'

export const train = (runId: number, name: string) => ({
  run_id: runId, train_number: `100${runId}`, train_name: name, journey_date: '2027-01-15',
  departure_time: '2027-01-15T02:30:00Z', arrival_time: '2027-01-15T07:00:00Z', run_status: 'SCHEDULED',
})

export const availability = (runId: number, free: number) => ({
  run_id: runId, total_berths: 10, available_berths: free, class_code: null,
  coaches: [{ coach_number: `S${runId}`, class_code: 'SL', total_berths: 10, available_berths: free }],
})

export const booking = (runId: number) => ({
  pnr: '1234567890', booking_reference: reference, status: 'CONFIRMED', run_id: runId, passenger_count: 1,
  ticket: {
    train_number: `100${runId}`, train_name: 'Booked Express', journey_date: '2027-01-15',
    source_code: 'HWH', source_name: 'Howrah Junction', destination_code: 'NDLS', destination_name: 'New Delhi',
    source_departure_time: null, destination_arrival_time: null, class_code: 'SL', total_fare: '0.00', booked_at: null,
  },
  passengers: [{ passenger_id: 501, passenger_name: 'Demo Passenger', age: 24, gender: 'UNDISCLOSED', preference: 'ANY', status: 'CONFIRMED' }],
})

export const conflict = (code: string, message: string, runStatus?: string) =>
  ({ status: 409, json: { detail: { code, message, ...(runStatus ? { run_status: runStatus } : {}) } } })

export const cancelledRun = () => conflict('RUN_NOT_BOOKABLE', 'Availability is only shown for active, scheduled runs.', 'CANCELLED')

export const adminRun = (runId: number, name: string) => ({
  run_id: runId, train_id: runId, train_number: `100${runId}`, train_name: name, journey_date: '2027-01-15', run_status: 'SCHEDULED',
  stops: [
    { stop_sequence: 1, station_code: 'HWH', station_name: 'Howrah Junction', arrival_time: null, departure_time: '2027-01-15T02:30:00Z' },
    { stop_sequence: 2, station_code: 'NDLS', station_name: 'New Delhi', arrival_time: '2027-01-15T07:00:00Z', departure_time: null },
  ],
})

export type Call = { method: string; path: string; search: URLSearchParams; body: string | null }
type Handler = (route: Route, call: Call) => unknown

/** Routes "METHOD /path" (below /api/v1) to a handler; anything unlisted fails loudly. */
export async function stubApi(page: Page, handlers: Record<string, Handler>) {
  const calls: Call[] = []
  const user = { user_id: 1, username: 'ops-admin', role: 'ADMIN', is_active: true }
  const defaults: Record<string, Handler> = {
    'POST /admin/login': route => route.fulfill({ json: { access_token: 'test-token', token_type: 'bearer', expires_in: 1800, user } }),
    'GET /admin/overview': route => route.fulfill({ json: { stations: 2, active_stations: 2, trains: 0, active_trains: 0, scheduled_runs: 1, bookings: 0 } }),
    'GET /admin/stations': route => route.fulfill({ json: [] }),
    'GET /admin/trains': route => route.fulfill({ json: [] }),
  }
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    const call = { method: route.request().method(), path: url.pathname.replace('/api/v1', ''), search: url.searchParams, body: route.request().postData() }
    calls.push(call)
    const handler = handlers[`${call.method} ${call.path}`] ?? defaults[`${call.method} ${call.path}`]
    if (!handler) return route.fulfill({ status: 404, json: { detail: `Unstubbed ${call.method} ${call.path}` } })
    await handler(route, call)
  })
  return calls
}

/** A response held until the test releases it. */
export function gate() {
  let release!: () => void
  const opened = new Promise<void>(resolve => { release = resolve })
  return { opened, release }
}

/** Release a held response and return once the page has received and rendered it. */
export async function deliver(page: Page, held: { release: () => void }, urlPart: string) {
  const response = page.waitForResponse(r => r.url().includes(urlPart))
  held.release()
  await (await response).finished()
  await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
}

export async function signIn(page: Page) {
  await page.getByLabel('Username').fill('ops-admin')
  await page.getByLabel('Password').fill('stubbed-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText('Signed in as')).toBeVisible()
}
