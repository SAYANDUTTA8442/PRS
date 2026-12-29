import { useState } from 'react'

const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
type Train = { run_id: number; train_number: string; train_name: string; journey_date: string; departure_time: string | null; arrival_time: string | null; run_status: string }
type CoachAvailability = { coach_number: string; class_code: string; total_berths: number; available_berths: number }
type Availability = { run_id: number; total_berths: number; available_berths: number; class_code: string | null; coaches: CoachAvailability[] }
type AdminOverview = { stations: number; active_stations: number; trains: number; active_trains: number; scheduled_runs: number; bookings: number }
type AdminUser = { username: string; role: string }
type AdminStation = { station_id: number; station_code: string; station_name: string; is_active: boolean }
type AdminTrain = { train_id: number; train_number: string; train_name: string; is_active: boolean }
type RouteStop = { station_id: number; station_code: string; station_name: string; stop_sequence: number; arrival_time: string | null; departure_time: string | null; day_offset: number }
type RouteStopDraft = { station_id: string; arrival_time: string; departure_time: string; day_offset: string }
type AdminRun = { run_id: number; train_id: number; train_number: string; train_name: string; journey_date: string; run_status: string; stops: { stop_sequence: number; station_code: string; station_name: string; arrival_time: string | null; departure_time: string | null }[] }
type RunCoach = { run_coach_id: number; run_id: number; coach_number: string; class_code: string; berth_count: number; berths: { run_berth_id: number; berth_number: number; berth_type: string }[] }
type Booking = { pnr: string; booking_reference: string; status: string; passenger_count: number; ticket: { train_number: string; train_name: string; journey_date: string; source_code: string; source_name: string; destination_code: string; destination_name: string; source_departure_time: string | null; destination_arrival_time: string | null; class_code: string; total_fare: string; booked_at: string | null }; passengers: { passenger_id: number; passenger_name: string; age: number | null; gender: string | null; preference: string | null; status: string; coach_number?: string; berth_number?: number; berth_type?: string }[] }
type PendingBookingAttempt = { runId: number; key: string; payload: string }

class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); this.name = 'ApiError' }
}

const PENDING_BOOKING_STORAGE_KEY = 'rail-prs-pending-booking-v1'

function readPendingBookingAttempt(): PendingBookingAttempt | null {
  try {
    const raw = sessionStorage.getItem(PENDING_BOOKING_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<PendingBookingAttempt>
    return typeof parsed.runId === 'number' && typeof parsed.key === 'string' && typeof parsed.payload === 'string'
      ? { runId: parsed.runId, key: parsed.key, payload: parsed.payload }
      : null
  } catch { return null }
}

function readSavedReferences(): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem('rail-prs-booking-references') || '[]')
    return Array.isArray(parsed)
      ? Array.from(new Set(parsed.filter((value): value is string => typeof value === 'string' && value.length >= 15)))
      : []
  } catch { return [] }
}

function persistSavedReferences(references: string[]): boolean {
  try {
    localStorage.setItem('rail-prs-booking-references', JSON.stringify(references))
    return true
  } catch { return false }
}

function clearPendingBookingAttempt() {
  try { sessionStorage.removeItem(PENDING_BOOKING_STORAGE_KEY) } catch { /* Session storage may be disabled. */ }
}

function indiaTodayKey() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date())
  const part = (type: string) => parts.find(item => item.type === type)?.value || ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function formatIndiaTime(value: string | null) {
  return value
    ? new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: true }).format(new Date(value))
    : 'Time TBD'
}

export default function App() {
  const [mode, setMode] = useState<'passenger' | 'admin'>('passenger')
  const [from, setFrom] = useState('HWH')
  const [to, setTo] = useState('NDLS')
  const [date, setDate] = useState(new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10))
  const [trains, setTrains] = useState<Train[]>([])
  const [selectedRun, setSelectedRun] = useState<number | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(null)
  const [selectedClass, setSelectedClass] = useState('SL')
  const [passengerName, setPassengerName] = useState('Demo Passenger')
  const [passengerAge, setPassengerAge] = useState('24')
  const [passengerGender, setPassengerGender] = useState('UNDISCLOSED')
  const [berthPreference, setBerthPreference] = useState('ANY')
  const [booking, setBooking] = useState<Booking | null>(null)
  const [pendingBookingAttempt, setPendingBookingAttempt] = useState<PendingBookingAttempt | null>(() => readPendingBookingAttempt())
  const [lookupPnr, setLookupPnr] = useState('')
  const [historyReference, setHistoryReference] = useState('')
  const [history, setHistory] = useState<Booking[]>(() => {
    try { return [] } catch { return [] }
  })
  const [savedReferences, setSavedReferences] = useState<string[]>(() => readSavedReferences())
  const [message, setMessage] = useState('Search a demo train run to begin.')
  const [busy, setBusy] = useState(false)
  const [adminUsername, setAdminUsername] = useState('')
  const [adminPassword, setAdminPassword] = useState('')
  const [adminToken, setAdminToken] = useState('')
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null)
  const [adminOverview, setAdminOverview] = useState<AdminOverview | null>(null)
  const [adminStations, setAdminStations] = useState<AdminStation[]>([])
  const [adminTrains, setAdminTrains] = useState<AdminTrain[]>([])
  const [adminRuns, setAdminRuns] = useState<AdminRun[]>([])
  const [routeTrainId, setRouteTrainId] = useState('')
  const [routeStops, setRouteStops] = useState<RouteStopDraft[]>([])
  const [runTrainId, setRunTrainId] = useState('')
  const [runDate, setRunDate] = useState('2027-01-15')
  const [newTrainNumber, setNewTrainNumber] = useState('')
  const [newTrainName, setNewTrainName] = useState('')
  const [newTrainType, setNewTrainType] = useState('')
  const [inventoryRunId, setInventoryRunId] = useState('')
  const [runCoaches, setRunCoaches] = useState<RunCoach[]>([])
  const [newCoachNumber, setNewCoachNumber] = useState('S1')
  const [newCoachClass, setNewCoachClass] = useState('SL')
  const [berthLayout, setBerthLayout] = useState('LB,MB,UB,SL,SU,SIDE_L,SIDE_U,LB,MB,UB,SL,SU')

  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const controller = new AbortController()
    const timeoutId = window.setTimeout(() => controller.abort(), 20000)
    let response: Response
    try {
      response = await fetch(`${API}${path}`, { ...init, signal: controller.signal })
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') {
        throw new Error('The request timed out. Check your connection and retry.')
      }
      throw new Error('The API could not be reached. Check the connection and retry; your current page data has been kept.')
    } finally {
      window.clearTimeout(timeoutId)
    }

    const contentType = response.headers.get('content-type') || ''
    const raw = await response.text().catch(() => '')
    let data: any = {}
    if (raw) {
      if (contentType.includes('application/json')) {
        try { data = JSON.parse(raw) } catch {
          if (response.ok) {
            const requestId = response.headers.get('X-Request-ID')
            throw new Error(`The API returned an unreadable success response. Retry safely if this was a booking.${requestId ? ` Reference ID: ${requestId}.` : ''}`)
          }
          data = { detail: 'The API returned an unreadable error response.' }
        }
      } else {
        data = { detail: raw.slice(0, 300) }
      }
    }
    if (!response.ok) {
      const detail = typeof data?.detail === 'string'
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join('; ')
          : data?.detail?.message || data?.detail?.code
      const generic: Record<number, string> = {
        400: 'The request was rejected.',
        401: 'Authentication is missing or has expired. Sign in again.',
        403: 'You do not have permission to perform this action.',
        404: 'The requested booking or resource could not be found.',
        409: 'The data changed or conflicts with the current booking state. Refresh and review before retrying.',
        422: 'Some submitted details are invalid. Review the fields and try again.',
        429: 'Too many requests were sent. Wait briefly before retrying.',
        500: 'The service encountered an internal error. Keep your reference and try again.',
        502: 'The API is temporarily unavailable. Try again shortly.',
        503: 'The service is temporarily unavailable. Try again shortly.',
      }
      const message = response.status >= 500 ? (generic[response.status] || 'The service is temporarily unavailable.')
        : (detail || generic[response.status] || `Request failed (HTTP ${response.status}).`)
      const retryAfter = response.headers.get('Retry-After')
      const requestId = response.headers.get('X-Request-ID')
      const retryMessage = retryAfter && response.status === 429
        ? (Number.isFinite(Number(retryAfter)) ? ` Retry after ${retryAfter} seconds.` : ` Retry after ${retryAfter}.`)
        : ''
      throw new ApiError(`${message}${retryMessage}${requestId ? ` Reference ID: ${requestId}.` : ''}`, response.status)
    }
    return data as T
  }

  function authHeaders(token = adminToken) {
    return { Authorization: `Bearer ${token}` }
  }

  async function loadRoute(trainId: string, token = adminToken) {
    if (!trainId) { setRouteStops([]); return }
    const rows = await request<RouteStop[]>(`/api/v1/admin/trains/${trainId}/stops`, { headers: authHeaders(token) })
    setRouteStops(rows.map(row => ({
      station_id: String(row.station_id),
      arrival_time: row.arrival_time?.slice(0, 5) || '',
      departure_time: row.departure_time?.slice(0, 5) || '',
      day_offset: String(row.day_offset),
    })))
  }

  async function loadAdminWorkspace(token: string) {
    const headers = authHeaders(token)
    const [overview, stations, trains, runs] = await Promise.all([
      request<AdminOverview>('/api/v1/admin/overview', { headers }),
      request<AdminStation[]>('/api/v1/admin/stations', { headers }),
      request<AdminTrain[]>('/api/v1/admin/trains', { headers }),
      request<AdminRun[]>('/api/v1/admin/runs', { headers }),
    ])
    setAdminOverview(overview); setAdminStations(stations); setAdminTrains(trains); setAdminRuns(runs)
    setInventoryRunId(runs[0] ? String(runs[0].run_id) : '')
    if (runs[0]) await loadRunCoaches(String(runs[0].run_id), token)
    const firstTrain = trains[0] ? String(trains[0].train_id) : ''
    setRouteTrainId(firstTrain); setRunTrainId(firstTrain)
    await loadRoute(firstTrain, token)
  }

  async function adminLogin() {
    setBusy(true); setMessage('Authenticating administrator…')
    try {
      const result = await request<{ access_token: string; user: AdminUser }>('/api/v1/admin/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: adminUsername, password: adminPassword }),
      })
      setAdminToken(result.access_token); setAdminUser(result.user); setAdminPassword('')
      await loadAdminWorkspace(result.access_token)
      setMessage('Authenticated. Route and train-run controls are ready.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Admin login failed.') }
    finally { setBusy(false) }
  }

  function adminLogout() {
    setAdminToken(''); setAdminUser(null); setAdminOverview(null)
    setAdminStations([]); setAdminTrains([]); setAdminRuns([]); setRouteStops([])
    setAdminPassword(''); setMessage('Signed out of the administration workspace.')
  }

  async function changeRouteTrain(trainId: string) {
    setRouteTrainId(trainId)
    setBusy(true)
    try { await loadRoute(trainId); setMessage('Route template loaded.') }
    catch (e) { setMessage(e instanceof Error ? e.message : 'Unable to load route.') }
    finally { setBusy(false) }
  }

  function updateRouteStop(index: number, field: keyof RouteStopDraft, value: string) {
    setRouteStops(current => current.map((stop, i) => i === index ? { ...stop, [field]: value } : stop))
  }

  async function saveRoute() {
    setBusy(true); setMessage('Validating and saving route template…')
    try {
      const payload = {
        stops: routeStops.map((stop, index) => ({
          station_id: Number(stop.station_id),
          stop_sequence: index + 1,
          arrival_time: stop.arrival_time || null,
          departure_time: stop.departure_time || null,
          day_offset: Number(stop.day_offset || 0),
        })),
      }
      const saved = await request<RouteStop[]>(`/api/v1/admin/trains/${routeTrainId}/stops`, {
        method: 'PUT', headers: { ...authHeaders(), 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      })
      setRouteStops(saved.map(row => ({
        station_id: String(row.station_id), arrival_time: row.arrival_time?.slice(0, 5) || '',
        departure_time: row.departure_time?.slice(0, 5) || '', day_offset: String(row.day_offset),
      })))
      setMessage(`Route saved with ${saved.length} ordered stops.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Route save failed.') }
    finally { setBusy(false) }
  }

  async function createTrain() {
    setBusy(true); setMessage('Creating train master record…')
    try {
      const created = await request<AdminTrain>('/api/v1/admin/trains', {
        method: 'POST', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ train_number: newTrainNumber.trim(), train_name: newTrainName.trim(), train_type: newTrainType.trim() || null }),
      })
      setAdminTrains(current => [...current, created].sort((a, b) => a.train_number.localeCompare(b.train_number)))
      setRouteTrainId(String(created.train_id)); setRunTrainId(String(created.train_id)); setRouteStops([])
      setNewTrainNumber(''); setNewTrainName(''); setNewTrainType('')
      setAdminOverview(current => current ? { ...current, trains: current.trains + 1, active_trains: current.active_trains + 1 } : current)
      setMessage('Train created. Configure its route before scheduling a run.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Train creation failed.') }
    finally { setBusy(false) }
  }

  async function scheduleRun() {
    setBusy(true); setMessage('Creating dated train run from the route snapshot…')
    try {
      const created = await request<AdminRun>('/api/v1/admin/runs', {
        method: 'POST', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ train_id: Number(runTrainId), journey_date: runDate }),
      })
      setAdminRuns(current => [created, ...current.filter(run => run.run_id !== created.run_id)])
      setAdminOverview(current => current ? { ...current, scheduled_runs: current.scheduled_runs + 1 } : current)
      setMessage(`Run #${created.run_id} scheduled with ${created.stops.length} stops.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Train scheduling failed.') }
    finally { setBusy(false) }
  }

  async function loadRunCoaches(runId: string, token = adminToken) {
    setInventoryRunId(runId)
    if (!runId) { setRunCoaches([]); return }
    const rows = await request<RunCoach[]>(`/api/v1/admin/runs/${runId}/coaches`, { headers: authHeaders(token) })
    setRunCoaches(rows)
  }

  async function transitionRun(run: AdminRun, target: string) {
    setBusy(true)
    try {
      const result = await request<{ run_id: number; run_status: string }>(`/api/v1/admin/runs/${run.run_id}/status`, {
        method: 'PATCH', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ run_status: target }),
      })
      setAdminRuns(current => current.map(item => item.run_id === run.run_id ? { ...item, run_status: result.run_status } : item))
      setMessage(`Run #${run.run_id}: ${run.run_status} → ${result.run_status}.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Run transition failed.') }
    finally { setBusy(false) }
  }

  async function createCoach() {
    setBusy(true)
    try {
      const created = await request<RunCoach>(`/api/v1/admin/runs/${inventoryRunId}/coaches`, {
        method: 'POST', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ coach_number: newCoachNumber.trim(), class_code: newCoachClass.trim() }),
      })
      setRunCoaches(current => [...current, created].sort((a, b) => a.coach_number.localeCompare(b.coach_number)))
      setMessage(`Coach ${created.coach_number} added to run #${inventoryRunId}.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Coach creation failed.') }
    finally { setBusy(false) }
  }

  async function saveBerthLayout(coachId: number) {
    setBusy(true)
    try {
      const berthTypes = berthLayout.split(',').map(value => value.trim().toUpperCase()).filter(Boolean)
      const updated = await request<RunCoach>(`/api/v1/admin/coaches/${coachId}/berths`, {
        method: 'PUT', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ berth_types: berthTypes }),
      })
      setRunCoaches(current => current.map(coach => coach.run_coach_id === coachId ? updated : coach))
      setMessage(`Generated ${updated.berth_count} berths for coach ${updated.coach_number}.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Berth layout generation failed.') }
    finally { setBusy(false) }
  }

  async function removeCoach(coachId: number) {
    setBusy(true)
    try {
      await request(`/api/v1/admin/coaches/${coachId}`, { method: 'DELETE', headers: authHeaders() })
      setRunCoaches(current => current.filter(coach => coach.run_coach_id !== coachId))
      setMessage('Coach and its berth layout removed.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Coach removal failed.') }
    finally { setBusy(false) }
  }

  async function search() {
    setBusy(true); setBooking(null); setSelectedRun(null); setAvailability(null); setTrains([]); setMessage('Searching…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to, journey_date: date })
      const data = await request<Train[]>(`/api/v1/trains/search?${q}`)
      setTrains(data); setMessage(data.length ? `${data.length} train run(s) found.` : 'No matching train runs. Check the route and schedule configuration.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Unable to reach API.') }
    finally { setBusy(false) }
  }

  async function checkAvailability(runId: number) {
    setBusy(true); setSelectedRun(runId); setBooking(null); setAvailability(null); setMessage('Checking live inventory…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to })
      const data = await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`)
      setAvailability(data)
      if (!data.coaches.some(coach => coach.class_code === selectedClass) && data.coaches[0]) setSelectedClass(data.coaches[0].class_code)
      setMessage(`${data.available_berths} of ${data.total_berths} berths available across ${data.coaches.length} coach(es).`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Availability check failed.') }
    finally { setBusy(false) }
  }

  async function submitBookingAttempt(attempt: PendingBookingAttempt) {
    setBusy(true); setMessage('Submitting booking with a protected retry key…')
    try {
      const result = await request<Booking>(`/api/v1/runs/${attempt.runId}/bookings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': attempt.key },
        body: attempt.payload,
      })
      setBooking(result)
      const refs = Array.from(new Set([result.booking_reference, ...savedReferences]))
      setSavedReferences(refs)
      const stored = persistSavedReferences(refs)
      setHistoryReference(result.booking_reference)
      setPendingBookingAttempt(null)
      clearPendingBookingAttempt()
      setMessage(stored
        ? 'Prototype reservation confirmed. No payment was collected.'
        : 'Reservation confirmed, but this browser could not save its reference. Copy the booking reference from the ticket and keep it safe.')
      await checkAvailabilityAfterBooking(attempt.runId)
    } catch (e) {
      const reason = e instanceof Error ? e.message : 'Booking request failed.'
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 408) {
        setPendingBookingAttempt(null)
        clearPendingBookingAttempt()
        setMessage(reason)
      } else {
        setMessage(`${reason} The outcome may be uncertain. Retry the exact saved request below; its idempotency key prevents a duplicate booking.`)
      }
    } finally { setBusy(false) }
  }

  async function book() {
    if (!selectedRun) return
    const payload = JSON.stringify({
      source_code: from,
      destination_code: to,
      class_code: selectedClass,
      passengers: [{ name: passengerName, age: passengerAge ? Number(passengerAge) : null, gender: passengerGender, preference: berthPreference }],
    })
    let attempt = pendingBookingAttempt
    if (attempt && (attempt.runId !== selectedRun || attempt.payload !== payload)) {
      setMessage('A previous booking request is still awaiting confirmation. Use the saved retry action above before starting a different booking.')
      return
    }
    if (!attempt) {
      attempt = { runId: selectedRun, key: crypto.randomUUID(), payload }
      setPendingBookingAttempt(attempt)
      try { sessionStorage.setItem(PENDING_BOOKING_STORAGE_KEY, JSON.stringify(attempt)) } catch { /* The in-memory retry remains available until this page is closed. */ }
    }
    await submitBookingAttempt(attempt)
  }

  async function retryPendingBooking() {
    if (pendingBookingAttempt) await submitBookingAttempt(pendingBookingAttempt)
  }

  function discardPendingBooking() {
    const confirmed = window.confirm('Discard this unresolved booking retry? Do this only after confirming that no booking was created. Otherwise a new request could create a duplicate.')
    if (!confirmed) return
    setPendingBookingAttempt(null)
    clearPendingBookingAttempt()
    setMessage('The unresolved retry was discarded. Verify your booking history before submitting another booking.')
  }

  async function checkAvailabilityAfterBooking(runId: number) {
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to })
      setAvailability(await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`))
    } catch { /* Booking result remains visible if refresh fails. */ }
  }

  async function lookup() {
    setBusy(true); setBooking(null)
    try {
      if (historyReference.trim().length < 15) throw new Error('Enter the private booking reference in the passenger dashboard first.')
      const retrieved = await request<Booking>(`/api/v1/bookings/${encodeURIComponent(lookupPnr.trim())}`, { headers: { 'X-Booking-Reference': historyReference.trim() } })
      setBooking(retrieved)
      if (retrieved.booking_reference !== historyReference.trim()) {
        const refs = Array.from(new Set([retrieved.booking_reference, ...savedReferences.filter(ref => ref !== historyReference.trim())]))
        setHistoryReference(retrieved.booking_reference)
        setSavedReferences(refs)
        persistSavedReferences(refs)
      }
      setMessage('PNR retrieved.')
    }
    catch (e) { setMessage(e instanceof Error ? e.message : 'PNR lookup failed.') }
    finally { setBusy(false) }
  }

  async function fetchHistoryRows(references: string[]) {
    const results = await Promise.allSettled(references.map(reference =>
      request<Booking[]>('/api/v1/passenger/bookings', { headers: { 'X-Booking-Reference': reference } }),
    ))
    const batches = results.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])
    const returnedReferences = Array.from(new Set(batches.flatMap(batch =>
      batch.map(item => item.booking_reference).filter((value): value is string => typeof value === 'string' && value.length >= 15),
    )))
    const invalidReferences = new Set(results.flatMap((result, index) =>
      result.status === 'rejected' && result.reason instanceof ApiError && [403, 404].includes(result.reason.status)
        ? [references[index]] : [],
    ))
    const validReferences = Array.from(new Set([
      ...returnedReferences,
      ...references.filter((reference, index) =>
        !invalidReferences.has(reference) && results[index]?.status === 'rejected'),
    ]))
    if (references.length > 0 && validReferences.length === 0) {
      throw new Error('None of the saved booking references could be verified. Check the reference and try again.')
    }
    const rows = batches.flat()
      .filter((item, index, all) => all.findIndex(other => other.pnr === item.pnr) === index)
      .sort((left, right) => right.ticket.journey_date.localeCompare(left.ticket.journey_date))
    const submittedReference = results[0]?.status === 'fulfilled'
      ? (results[0].value[0]?.booking_reference || validReferences[0] || references[0])
      : (validReferences[0] || references[0])
    return { rows, validReferences, submittedReference }
  }

  async function loadHistory(reference = historyReference) {
    const credential = reference.trim()
    if (!credential) return
    setBusy(true)
    try {
      const refs = Array.from(new Set([credential, ...savedReferences]))
      const { rows, validReferences, submittedReference } = await fetchHistoryRows(refs)
      setHistory(rows); setHistoryReference(submittedReference)
      setSavedReferences(validReferences)
      const stored = persistSavedReferences(validReferences)
      setMessage(stored
        ? `${rows.length} booking(s) retrieved from ${validReferences.length} valid reference(s).`
        : `${rows.length} booking(s) retrieved, but browser storage is unavailable. Keep your private booking reference safe.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Booking history lookup failed.') }
    finally { setBusy(false) }
  }

  async function cancel(passengerId: number) {
    if (!booking) return
    if (!window.confirm(`Cancel ${booking.passengers.find(p => p.passenger_id === passengerId)?.passenger_name || 'this passenger'}? This releases the allocated berth.`)) return
    const currentBooking = booking
    setBusy(true)
    let cancellationResult: { booking_status: string; reservation_status: string; booking_reference: string }
    try {
      cancellationResult = await request<{ booking_status: string; reservation_status: string; booking_reference: string }>(
        `/api/v1/bookings/${currentBooking.pnr}/passengers/${passengerId}`,
        { method: 'DELETE', headers: { 'X-Booking-Reference': currentBooking.booking_reference } },
      )
      setBooking({
        ...currentBooking,
        booking_reference: cancellationResult.booking_reference,
        status: cancellationResult.booking_status,
        passengers: currentBooking.passengers.map(passenger => passenger.passenger_id === passengerId
          ? { ...passenger, status: cancellationResult.reservation_status }
          : passenger),
      })
    } catch (e) {
      const reason = e instanceof Error ? e.message : 'Cancellation request failed.'
      setMessage(`${reason} If a connection or timeout error occurred, the outcome may be uncertain. Retrying the same cancellation is safe because the server treats repeated cancellation as idempotent.`)
      setBusy(false)
      return
    }

    try {
      const updatedReference = cancellationResult.booking_reference || currentBooking.booking_reference
      const refs = Array.from(new Set([
        updatedReference,
        ...savedReferences.filter(reference => reference !== currentBooking.booking_reference),
      ]))
      const [updatedBooking, historyResult] = await Promise.all([
        request<Booking>(`/api/v1/bookings/${currentBooking.pnr}`, { headers: { 'X-Booking-Reference': updatedReference } }),
        fetchHistoryRows(refs),
      ])
      setBooking(updatedBooking)
      setHistory(historyResult.rows)
      setHistoryReference(updatedReference)
      setSavedReferences(historyResult.validReferences)
      const stored = persistSavedReferences(historyResult.validReferences)
      setMessage(stored
        ? 'Passenger reservation cancelled. The ticket and all saved-reference journeys are up to date.'
        : 'Passenger reservation cancelled and displayed data refreshed, but browser storage is unavailable. Keep your private booking references safe.')
    } catch (e) {
      const reason = e instanceof Error ? e.message : 'Refresh failed.'
      setMessage(`Cancellation completed, but the updated ticket/history could not be loaded: ${reason} Use Load journeys to refresh; do not submit another cancellation.`)
    } finally { setBusy(false) }
  }

  const canOperate = adminUser?.role === 'ADMIN' || adminUser?.role === 'OPERATIONS'
  const routeLocked = adminRuns.some(run => run.train_id === Number(routeTrainId))

  return <div className="shell">
    <header className="topbar"><div className="brand"><div className="mark">R</div><div><strong>RAIL-PRS</strong><small>Passenger Reservation System</small></div></div>
      <nav><button className={mode === 'passenger' ? 'active' : ''} onClick={() => setMode('passenger')}>Passenger</button><button className={mode === 'admin' ? 'active' : ''} onClick={() => setMode('admin')}>Admin</button></nav>
    </header>
    <main>
      <section className="hero"><p className="eyebrow">ACADEMIC PROTOTYPE · v0.9.3</p><h1>{mode === 'passenger' ? 'Plan your next journey.' : 'Train operations control.'}</h1><p>{mode === 'passenger' ? 'Search trains, check segment availability and make a prototype reservation.' : 'Manage route templates, run lifecycle, coach composition and berth inventory.'}</p></section>
      {mode === 'passenger' ? <>
        {pendingBookingAttempt && <section className="panel recovery-banner" role="alert"><div><strong>Booking confirmation needs attention</strong><p>A previous request may have reached the server even though this browser did not receive its confirmation. Retry the exact request with the same key before submitting another booking.</p></div><div className="recovery-actions"><button className="primary" onClick={retryPendingBooking} disabled={busy}>{busy ? 'Checking…' : 'Retry previous booking'}</button><button className="secondary" onClick={discardPendingBooking} disabled={busy}>Discard only after verification</button></div></section>}
        <section className="panel"><h2>Find trains</h2><div className="fields">
          <label>From station code<input value={from} onChange={e => setFrom(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>To station code<input value={to} onChange={e => setTo(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>Journey date<input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
          <button className="primary" onClick={search} disabled={busy || !from.trim() || !to.trim() || !date || from.trim() === to.trim()}>{busy ? 'Working…' : 'Search trains'}</button>
        </div><p className="message" role="status" aria-live="polite">{message}</p>
          {trains.map(t => <article className="train search-result" key={t.run_id}><div><strong>{t.train_number} · {t.train_name}</strong><small>Run #{t.run_id} · {t.journey_date} · {t.departure_time ? new Date(t.departure_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Departure TBD'} → {t.arrival_time ? new Date(t.arrival_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Arrival TBD'}</small></div><button className="secondary" onClick={() => checkAvailability(t.run_id)} disabled={busy}>View coach availability</button></article>)}
        </section>
        {selectedRun !== null && <section className="panel subpanel"><h2>Coach-wise berth availability</h2>{availability && <>
          <p className="availability"><strong>{availability.available_berths}</strong> / {availability.total_berths} berths available across all classes</p>
          <div className="availability-grid">{availability.coaches.map(coach => <article className="availability-coach" key={coach.coach_number}><div><strong>{coach.coach_number}</strong><span className="pill">{coach.class_code}</span></div><p><b>{coach.available_berths}</b> / {coach.total_berths} berths available</p><div className="availability-track"><span style={{ width: coach.total_berths ? `${(coach.available_berths / coach.total_berths) * 100}%` : '0%' }} /></div></article>)}</div>
        </>}
          <div className="fields booking-fields"><label>Travel class<select value={selectedClass} onChange={e => setSelectedClass(e.target.value)}>{Array.from(new Set((availability?.coaches || []).map(coach => coach.class_code))).sort().map(code => <option key={code} value={code}>{code}</option>)}</select></label><label>Passenger name<input value={passengerName} onChange={e => setPassengerName(e.target.value)} maxLength={100}/></label><label>Age<input type="number" min="0" max="120" value={passengerAge} onChange={e => setPassengerAge(e.target.value)}/></label><label>Gender<select value={passengerGender} onChange={e => setPassengerGender(e.target.value)}><option value="UNDISCLOSED">Prefer not to say</option><option value="FEMALE">Female</option><option value="MALE">Male</option><option value="OTHER">Other</option></select></label><label>Berth preference<select value={berthPreference} onChange={e => setBerthPreference(e.target.value)}><option value="ANY">No preference</option><option value="LB">Lower berth</option><option value="MB">Middle berth</option><option value="UB">Upper berth</option><option value="SL">Side lower</option><option value="SU">Side upper</option><option value="SIDE_L">Side lower (alternate)</option><option value="SIDE_U">Side upper (alternate)</option><option value="SEAT">Seat</option></select></label><button className="primary" onClick={book} disabled={busy || !availability || availability.coaches.filter(coach => coach.class_code === selectedClass).reduce((sum, coach) => sum + coach.available_berths, 0) < 1 || !passengerName.trim()}>Book berth</button></div>
          <p className="note">Berth preference is best-effort: matching berth types are tried first, then another available berth in the selected class.</p>
          <p className="note">Academic simulation only: booking is immediately confirmed, fare is ₹0 and no payment is taken.</p>
        </section>}
        <section className="panel subpanel"><h2>Retrieve PNR</h2><div className="lookup"><input placeholder="Enter PNR" value={lookupPnr} onChange={e => setLookupPnr(e.target.value)}/><button className="secondary" onClick={lookup} disabled={busy || !lookupPnr.trim()}>Find booking</button></div></section>
        <section className="panel subpanel"><h2>Passenger dashboard</h2><p className="note">Use the private booking reference printed on your ticket. It acts as your access credential for history and cancellation. Saved references remain in this browser.</p><div className="lookup"><input placeholder="RPRS booking reference" value={historyReference} onChange={e => setHistoryReference(e.target.value.toUpperCase())}/><button className="secondary" onClick={() => loadHistory()} disabled={busy || historyReference.trim().length < 15}>Load journeys</button></div>{savedReferences.length > 0 && <div className="saved-references"><span>Saved references:</span>{savedReferences.map(ref => <button className="text-button" key={ref} onClick={() => loadHistory(ref)} disabled={busy}>{ref}</button>)}</div>}{history.length > 0 && <><h3>Upcoming journeys</h3>{history.filter(item => item.ticket.journey_date >= indiaTodayKey() && item.status !== 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>Open ticket</button></article>)}<h3>Previous journeys</h3>{history.filter(item => item.ticket.journey_date < indiaTodayKey() && item.status !== 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>View ticket</button></article>)}<h3>Cancelled journeys</h3>{history.filter(item => item.status === 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>View ticket</button></article>)}</>}</section>
        {booking && <section className="panel subpanel ticket-print-area"><div className="booking-head"><h2>Electronic ticket · PNR {booking.pnr}</h2><div className="ticket-actions"><span className="pill">{booking.status}</span><button className="secondary" onClick={() => window.print()}>Print / Download PDF</button></div></div><div className="ticket-reference"><div><small>Booking reference</small><strong>{booking.booking_reference}</strong></div><div><small>PNR</small><strong>{booking.pnr}</strong></div></div><div className="ticket-details"><strong>{booking.ticket.train_number} · {booking.ticket.train_name}</strong><p>{booking.ticket.source_name} ({booking.ticket.source_code}) → {booking.ticket.destination_name} ({booking.ticket.destination_code})</p><small>{booking.ticket.journey_date} · Class {booking.ticket.class_code} · Prototype fare ₹{booking.ticket.total_fare}</small><small>Scheduled departure: {formatIndiaTime(booking.ticket.source_departure_time)} · Scheduled arrival: {formatIndiaTime(booking.ticket.destination_arrival_time)} (IST)</small></div>{booking.passengers.map(p => <article className="train ticket-passenger" key={p.passenger_id}><div><strong>{p.passenger_name}</strong><small>{p.age ?? 'Age not supplied'} · {p.gender || 'Gender not supplied'} · Preference: {p.preference || 'ANY'}</small><small>{p.status}{p.coach_number ? ` · ${p.coach_number} · Berth ${p.berth_number} (${p.berth_type})` : ''}</small></div>{p.status === 'CONFIRMED' && <button className="danger" onClick={() => cancel(p.passenger_id)} disabled={busy}>Cancel</button>}</article>)}<p className="note">Academic prototype ticket only. Not valid for travel; no payment or railway reservation is performed. Use the browser print dialog and select “Save as PDF” to download.</p></section>}
      </> : <section className="panel">
        <div className="booking-head"><h2>Administration</h2>{adminUser && <button className="secondary" onClick={adminLogout}>Sign out</button>}</div>
        {!adminUser ? <div className="admin-login">
          <p className="message">Sign in with an administrator account provisioned by the server operator.</p>
          <label>Username<input autoComplete="username" value={adminUsername} onChange={e => setAdminUsername(e.target.value)} /></label>
          <label>Password<input type="password" autoComplete="current-password" value={adminPassword} onChange={e => setAdminPassword(e.target.value)} /></label>
          <button className="primary" onClick={adminLogin} disabled={busy || !adminUsername.trim() || !adminPassword}>Sign in</button>
        </div> : <div>
          <p className="message">Signed in as <strong>{adminUser.username}</strong> · {adminUser.role}</p>
          {adminOverview && <div className="stats">
            <div><strong>{adminOverview.stations}</strong><small>Stations · {adminOverview.active_stations} active</small></div>
            <div><strong>{adminOverview.trains}</strong><small>Trains · {adminOverview.active_trains} active</small></div>
            <div><strong>{adminOverview.scheduled_runs}</strong><small>Scheduled runs</small></div>
            <div><strong>{adminOverview.bookings}</strong><small>Bookings</small></div>
          </div>}
          <section className="ops-section">
            <div className="section-heading"><div><h3>Route management</h3><p>Maintain the ordered station path and its timetable.</p></div></div>
            {adminTrains.length === 0 || adminStations.length < 2 ? <p className="note">Add at least one train and two active stations before configuring routes.</p> : <>
              <label>Train<select value={routeTrainId} onChange={e => changeRouteTrain(e.target.value)}>{adminTrains.map(train => <option key={train.train_id} value={train.train_id}>{train.train_number} · {train.train_name}</option>)}</select></label>
              {canOperate && <div className="create-train-form"><label>New train number<input value={newTrainNumber} onChange={e => setNewTrainNumber(e.target.value.toUpperCase())} maxLength={10} /></label><label>Train name<input value={newTrainName} onChange={e => setNewTrainName(e.target.value)} maxLength={150} /></label><label>Train type (optional)<input value={newTrainType} onChange={e => setNewTrainType(e.target.value)} maxLength={50} /></label><button className="secondary" onClick={createTrain} disabled={busy || newTrainNumber.trim().length < 1 || newTrainName.trim().length < 2}>Add train</button></div>}
              <div className="route-editor">
                {routeStops.map((stop, index) => <div className="route-row" key={index}>
                  <div className="route-row-title"><strong>Stop {index + 1}</strong><button className="text-button" onClick={() => setRouteStops(current => current.filter((_, i) => i !== index))} disabled={!canOperate || routeLocked || busy}>Remove</button></div>
                  <label>Station<select value={stop.station_id} onChange={e => updateRouteStop(index, 'station_id', e.target.value)} disabled={!canOperate || routeLocked || busy}><option value="">Select station</option>{adminStations.filter(station => station.is_active).map(station => <option key={station.station_id} value={station.station_id}>{station.station_code} · {station.station_name}</option>)}</select></label>
                  <div className="route-time-grid">
                    <label>Arrival<input type="time" value={stop.arrival_time} onChange={e => updateRouteStop(index, 'arrival_time', e.target.value)} disabled={!canOperate || routeLocked || busy}/></label>
                    <label>Departure<input type="time" value={stop.departure_time} onChange={e => updateRouteStop(index, 'departure_time', e.target.value)} disabled={!canOperate || routeLocked || busy}/></label>
                    <label>Day offset<input type="number" min="0" max="7" value={stop.day_offset} onChange={e => updateRouteStop(index, 'day_offset', e.target.value)} disabled={!canOperate || routeLocked || busy}/></label>
                  </div>
                </div>)}
              </div>
              {canOperate && <div className="button-row"><button className="secondary" onClick={() => setRouteStops(current => [...current, { station_id: '', arrival_time: '', departure_time: '', day_offset: '0' }])} disabled={busy || routeLocked}>Add stop</button><button className="primary" onClick={saveRoute} disabled={busy || routeLocked || !routeTrainId || routeStops.length < 2 || routeStops.some(stop => !stop.station_id)}>Save route template</button></div>}
              <p className="note">Origin requires a departure; terminal requires an arrival. Intermediate stops may have both. Times are interpreted in Asia/Kolkata. {routeLocked ? 'This route is locked because a dated run already exists.' : 'The route will lock after its first dated run is created.'}</p>
            </>}
          </section>
          <section className="ops-section">
            <div className="section-heading"><div><h3>Train scheduling</h3><p>Create an operational run from a saved route template.</p></div></div>
            {adminTrains.length === 0 ? <p className="note">No trains available to schedule.</p> : <div className="schedule-form">
              <label>Train<select value={runTrainId} onChange={e => setRunTrainId(e.target.value)} disabled={!canOperate || routeLocked || busy}>{adminTrains.map(train => <option key={train.train_id} value={train.train_id}>{train.train_number} · {train.train_name}</option>)}</select></label>
              <label>Journey date<input type="date" value={runDate} onChange={e => setRunDate(e.target.value)} disabled={!canOperate || routeLocked || busy}/></label>
              {canOperate && <button className="primary" onClick={scheduleRun} disabled={busy || !runTrainId || !runDate}>Create train run</button>}
            </div>}
            <div className="run-list"><h4>Recent scheduled runs</h4>
              {adminRuns.length === 0 ? <p className="note">No train runs have been scheduled yet.</p> : adminRuns.map(run => <article className="run-card" key={run.run_id}>
                <div><strong>{run.train_number} · {run.train_name}</strong><small>Run #{run.run_id} · {run.journey_date} · {run.stops.length} stops</small></div><span className="pill">{run.run_status}</span>
                <p>{run.stops.map(stop => stop.station_code).join(' → ')}</p>
                {canOperate && <div className="run-actions">
                  {run.run_status === 'SCHEDULED' && <><button className="secondary" onClick={() => transitionRun(run, 'BOARDING')} disabled={busy}>Start boarding</button><button className="danger" onClick={() => transitionRun(run, 'CANCELLED')} disabled={busy}>Cancel run</button></>}
                  {run.run_status === 'BOARDING' && <><button className="primary" onClick={() => transitionRun(run, 'DEPARTED')} disabled={busy}>Mark departed</button><button className="danger" onClick={() => transitionRun(run, 'CANCELLED')} disabled={busy}>Cancel run</button></>}
                  {run.run_status === 'DEPARTED' && <button className="primary" onClick={() => transitionRun(run, 'ARRIVED')} disabled={busy}>Mark arrived</button>}
                </div>}
              </article>)}
            </div>
          </section>
          <section className="ops-section">
            <div className="section-heading"><div><h3>Coach & berth inventory</h3><p>Assign coaches to a run, assign travel classes and generate berth layouts.</p></div></div>
            {adminRuns.length === 0 ? <p className="note">Schedule a run before configuring its inventory.</p> : <>
              <label>Train run<select value={inventoryRunId} onChange={e => loadRunCoaches(e.target.value)} disabled={busy}>{adminRuns.map(run => <option key={run.run_id} value={run.run_id}>#{run.run_id} · {run.train_number} · {run.journey_date} · {run.run_status}</option>)}</select></label>
              {canOperate && <div className="create-train-form coach-create"><label>Coach number<input value={newCoachNumber} onChange={e => setNewCoachNumber(e.target.value.toUpperCase())} maxLength={10}/></label><label>Class code<input value={newCoachClass} onChange={e => setNewCoachClass(e.target.value.toUpperCase())} maxLength={10}/></label><button className="secondary" onClick={createCoach} disabled={busy || !inventoryRunId || !newCoachNumber.trim() || newCoachClass.trim().length < 2}>Add coach</button></div>}
              {runCoaches.length === 0 ? <p className="note">No coaches assigned to this run.</p> : runCoaches.map(coach => <article className="coach-card" key={coach.run_coach_id}>
                <div className="coach-heading"><div><strong>{coach.coach_number}</strong><small>Class {coach.class_code} · {coach.berth_count} berths</small></div>{canOperate && <button className="danger" onClick={() => removeCoach(coach.run_coach_id)} disabled={busy}>Remove coach</button>}</div>
                <p className="berth-summary">{coach.berths.length ? coach.berths.map(berth => `${berth.berth_number}:${berth.berth_type}`).join(' · ') : 'No berth layout generated yet.'}</p>
                {canOperate && <div className="layout-editor"><label>Berth layout (comma-separated types)<textarea rows={2} value={berthLayout} onChange={e => setBerthLayout(e.target.value)} placeholder="LB,MB,UB,SL,SU,SIDE_L,SIDE_U"/></label><button className="secondary" onClick={() => saveBerthLayout(coach.run_coach_id)} disabled={busy || !berthLayout.trim()}>Generate / replace layout</button></div>}
              </article>)}
              <p className="note">Supported berth types: LB, MB, UB, SL, SU, SIDE_L, SIDE_U, SEAT. Berth numbers are generated sequentially from 1. Inventory is locked after the first booking or when the run leaves SCHEDULED.</p>
            </>}
          </section>
          <p className="note">Route edits and run creation require ADMIN or OPERATIONS. VIEWER accounts can inspect route and schedule data only. All changes are audited.</p>
        </div>}
        <p className="message">{message}</p>
      </section>}
      <footer>Independent academic prototype · Not an official Indian Railways service</footer>
    </main>
  </div>
}
