import { useEffect, useRef, useState, type FormEvent } from 'react'
import { clearAdminSession, readAdminSession, saveAdminSession, type AdminSession } from './adminSession'
import { clearRecovery, fingerprint, persistRecovery, readRecovery, RECOVERY_KEY, type Recovery } from './recovery'

import Layout from './Layout'
import TrainManager, { TrainInput } from './TrainManager'
import StationManager, { StationInput } from './StationManager'
import { COACH_CLASSES, DEFAULT_LAYOUTS } from './berths'
import RunCancellationDialog from './RunCancellationDialog'

const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
type Train = { run_id: number; train_number: string; train_name: string; journey_date: string; departure_time: string | null; arrival_time: string | null; run_status: string }
type CoachAvailability = { coach_number: string; class_code: string; total_berths: number; available_berths: number }
type Availability = { run_id: number; total_berths: number; available_berths: number; class_code: string | null; coaches: CoachAvailability[] }
type AdminOverview = { stations: number; active_stations: number; trains: number; active_trains: number; scheduled_runs: number; bookings: number }
type AdminUser = { username: string; role: string }
type AdminStation = { station_id: number; station_code: string; station_name: string; is_active: boolean; city: string | null; state: string | null }
type AdminTrain = { train_id: number; train_number: string; train_name: string; is_active: boolean; train_type: string | null }
type RouteStop = { station_id: number; station_code: string; station_name: string; stop_sequence: number; arrival_time: string | null; departure_time: string | null; day_offset: number }
type RouteStopDraft = { station_id: string; arrival_time: string; departure_time: string; day_offset: string }
type AdminRun = { run_id: number; train_id: number; train_number: string; train_name: string; journey_date: string; run_status: string; stops: { stop_sequence: number; station_code: string; station_name: string; arrival_time: string | null; departure_time: string | null }[] }
type RunCoach = { run_coach_id: number; run_id: number; coach_number: string; class_code: string; berth_count: number; berths: { run_berth_id: number; berth_number: number; berth_type: string }[] }
type Booking = { run_id: number; pnr: string; booking_reference: string; status: string; passenger_count: number; ticket: { train_number: string; train_name: string; journey_date: string; source_code: string; source_name: string; destination_code: string; destination_name: string; source_departure_time: string | null; destination_arrival_time: string | null; class_code: string; total_fare: string; booked_at: string | null }; passengers: { passenger_id: number; passenger_name: string; age: number | null; gender: string | null; preference: string | null; status: string; coach_number?: string; berth_number?: number; berth_type?: string }[] }

class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string, readonly pnr?: string, readonly runStatus?: string) { super(message); this.name = 'ApiError' }
}

// Mirrors RunStatusResult in backend/app/schemas.py. Only run_id and run_status are
// sent for transitions other than cancellation.
type RunStatusResult = {
  run_id: number; run_status: string; cancelled_now?: boolean; already_cancelled?: boolean
  bookings_cancelled?: number | null; passengers_affected?: number | null; occupancy_released?: number | null
  cancelled_at?: string | null
}

const RUN_CANCELLED_NOTE = 'This train run has been cancelled. Availability is no longer available.'

// The message to show when a 409 means the run can no longer be booked; null for any
// other failure. RUN_NOT_BOOKABLE alone does not mean cancelled: check run_status.
function unbookableReason(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  if (error.code === 'RUN_NOT_BOOKABLE') return error.runStatus === 'CANCELLED' ? RUN_CANCELLED_NOTE : error.message
  return error.code === 'DEPARTURE_PASSED' ? error.message : null
}

function describeCancellation(runId: number, result: RunStatusResult) {
  // Show numbers only if all three are real counts. Missing means unknown, not zero.
  const counts = [result.bookings_cancelled, result.passengers_affected, result.occupancy_released]
  const summary = counts.every(count => typeof count === 'number' && Number.isInteger(count) && count >= 0)
    ? `${result.bookings_cancelled} booking(s), ${result.passengers_affected} passenger(s), ${result.occupancy_released} occupancy record(s) released.`
    : counts.every(count => count == null)
      ? 'The original counts were not recorded.'
      : 'The original counts are incomplete, so they are not shown.'
  if (!result.already_cancelled) return `Run #${runId} cancelled: ${summary}`
  const when = result.cancelled_at
    ? ` on ${new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(result.cancelled_at))} IST`
    : ''
  return `Run #${runId} was already cancelled${when}. Nothing changed this time. Original cancellation: ${summary}`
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

function indiaTodayKey() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date())
  const part = (type: string) => parts.find(item => item.type === type)?.value || ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function indiaDateAfter(days: number) {
  const date = new Date(`${indiaTodayKey()}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function formatIndiaTime(value: string | null) {
  return value
    ? new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: true }).format(new Date(value))
    : 'Time TBD'
}

const SESSION_EXPIRED = 'Your administrator session has expired. Sign in again.'
const isAdminPath = (path: string) => path === '/admin' || path.startsWith('/admin/')

export default function App() {
  const [path, setPath] = useState(() => window.location.pathname)
  const mode = isAdminPath(path) ? 'admin' : 'passenger'
  const [from, setFrom] = useState('HWH')
  const [to, setTo] = useState('NDLS')
  const [date, setDate] = useState(() => indiaDateAfter(7))
  const [trains, setTrains] = useState<Train[]>([])
  const [selectedRun, setSelectedRun] = useState<number | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(null)
  const [selectedClass, setSelectedClass] = useState('SL')
  const [passengerName, setPassengerName] = useState('Demo Passenger')
  const [passengerAge, setPassengerAge] = useState('24')
  const [passengerGender, setPassengerGender] = useState('UNDISCLOSED')
  const [extraPassengers, setExtraPassengers] = useState<{ id: string; name: string; age: string; gender: string; preference: string }[]>([])
  const [berthPreference, setBerthPreference] = useState('ANY')
  const [booking, setBooking] = useState<Booking | null>(null)
  const [pendingBookingAttempt, setPendingBookingAttempt] = useState<Recovery | null>(() => readRecovery().record)
  const submitting = useRef(false)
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
  const [adminSession, setAdminSession] = useState<AdminSession | null>(() => readAdminSession())
  const adminToken = adminSession?.token ?? ''
  // Read by in-flight requests, which would otherwise see the token of an older render.
  const tokenRef = useRef(adminToken)
  const sessionEndedReason = useRef(SESSION_EXPIRED)
  const restoring = useRef(false)
  const [restoreFailed, setRestoreFailed] = useState(false)
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null)
  const [adminOverview, setAdminOverview] = useState<AdminOverview | null>(null)
  const [adminStations, setAdminStations] = useState<AdminStation[]>([])
  const [adminTrains, setAdminTrains] = useState<AdminTrain[]>([])
  const [adminRuns, setAdminRuns] = useState<AdminRun[]>([])
  const [routeTrainId, setRouteTrainId] = useState('')
  const [routeStops, setRouteStops] = useState<RouteStopDraft[]>([])
  const [runTrainId, setRunTrainId] = useState('')
  const [runDate, setRunDate] = useState(() => indiaDateAfter(31))
  const [inventoryRunId, setInventoryRunId] = useState('')
  const [runCoaches, setRunCoaches] = useState<RunCoach[]>([])
  const [newCoachNumber, setNewCoachNumber] = useState('S1')
  const [newCoachClass, setNewCoachClass] = useState('SL')
  const [coachLayouts, setCoachLayouts] = useState<Record<number, string>>({})
  const [cancelTarget, setCancelTarget] = useState<{ run: AdminRun; bookings: number; passengers: number; error: string } | null>(null)
  const [availabilityNote, setAvailabilityNote] = useState('')
  const availabilitySeq = useRef(0)
  const shownRef = useRef<{ runId: number; from: string; to: string } | null>(null)
  const coachSeq = useRef(0)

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
    const bearer = (init?.headers as Record<string, string> | undefined)?.Authorization?.slice('Bearer '.length)
    // A response that arrives after sign-out or expiry must not repopulate the workspace.
    if (bearer !== undefined && bearer !== tokenRef.current) throw new Error(sessionEndedReason.current)
    if (bearer !== undefined && response.status === 401) {
      endAdminSession(SESSION_EXPIRED)
      throw new ApiError(SESSION_EXPIRED, 401)
    }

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
      const errorDetail: { code?: string; pnr?: string; run_status?: string } | undefined =
        data?.detail && typeof data.detail === 'object' && !Array.isArray(data.detail) ? data.detail : undefined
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
      throw new ApiError(`${message}${retryMessage}${requestId ? ` Reference ID: ${requestId}.` : ''}`, response.status, errorDetail?.code, errorDetail?.pnr, errorDetail?.run_status)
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

  function navigate(to: string, replace = false) {
    if (window.location.pathname !== to) window.history[replace ? 'replaceState' : 'pushState'](null, '', to)
    setPath(to)
  }

  function clearAdminState() {
    tokenRef.current = ''
    clearAdminSession()
    setAdminSession(null); setAdminUser(null); setAdminOverview(null); setRestoreFailed(false)
    setAdminStations([]); setAdminTrains([]); setAdminRuns([]); setRouteStops([]); setRunCoaches([]); setCoachLayouts({}); coachSeq.current++
    setRouteTrainId(''); setRunTrainId(''); setInventoryRunId('')
    setAdminPassword('')
  }

  function endAdminSession(reason: string) {
    sessionEndedReason.current = reason
    clearAdminState()
    if (isAdminPath(window.location.pathname)) {
      setMessage(reason)
      navigate('/admin/login', true)
    }
  }

  async function restoreAdminSession(session: AdminSession) {
    if (restoring.current) return
    restoring.current = true
    setRestoreFailed(false); setBusy(true); setMessage('Restoring your administrator session…')
    try {
      const user = await request<AdminUser>('/api/v1/admin/me', { headers: authHeaders(session.token) })
      setAdminUser(user)
      await loadAdminWorkspace(session.token)
      setMessage('Session restored.')
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) endAdminSession('This account does not have administrator access.')
      else {
        // A network or server fault says nothing about the token, so keep it.
        if (tokenRef.current === session.token) setRestoreFailed(true)
        setMessage(e instanceof Error ? e.message : 'Unable to restore the session.')
      }
    } finally { restoring.current = false; setBusy(false) }
  }

  async function adminLogin(event: FormEvent) {
    event.preventDefault()
    if (busy || !adminUsername.trim() || !adminPassword) return
    setBusy(true); setMessage('Authenticating administrator…')
    try {
      const result = await request<{ access_token: string; expires_in: number; user: AdminUser }>('/api/v1/admin/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: adminUsername.trim(), password: adminPassword }),
      })
      const session = { token: result.access_token, expiresAt: Date.now() + result.expires_in * 1000 }
      tokenRef.current = session.token
      saveAdminSession(session)
      setAdminSession(session); setAdminUser(result.user); setAdminPassword('')
      navigate('/admin', true)
      await loadAdminWorkspace(session.token)
      setMessage('Authenticated. Route and train-run controls are ready.')
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined
      setMessage(
        code === 'AUTH_NOT_CONFIGURED' ? 'Sign-in is unavailable: the server is missing a valid JWT_SECRET_KEY. Contact the server operator.'
          : code === 'RATE_LIMITER_UNAVAILABLE' ? 'Sign-in is unavailable: the server cannot reach Redis. Contact the server operator.'
            : e instanceof Error ? e.message : 'Admin login failed.')
    } finally { setBusy(false) }
  }

  function adminLogout() {
    sessionEndedReason.current = 'Signed out of the administration workspace.'
    clearAdminState()
    setMessage(sessionEndedReason.current)
    navigate('/admin/login', true)
  }

  useEffect(() => {
    const onPopState = () => setPath(window.location.pathname)
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // Admin route guard. The API enforces access; this only picks the right screen.
  useEffect(() => {
    if (mode !== 'admin') return
    if (!adminSession) { if (path !== '/admin/login') navigate('/admin/login', true); return }
    if (adminSession.expiresAt <= Date.now()) { endAdminSession(SESSION_EXPIRED); return }
    if (path !== '/admin') navigate('/admin', true)
    if (!adminUser && !restoreFailed) void restoreAdminSession(adminSession)
  }, [path, adminSession, adminUser, restoreFailed])

  useEffect(() => {
    if (!adminSession) return
    const timer = window.setTimeout(() => endAdminSession(SESSION_EXPIRED), Math.max(0, adminSession.expiresAt - Date.now()))
    return () => window.clearTimeout(timer)
  }, [adminSession])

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

  // Returns true on success so the form knows when to reset.
  async function changeStation(method: 'POST' | 'PUT' | 'DELETE', id: number | null, body?: StationInput) {
    if (!adminSession) return false
    setBusy(true); setMessage('Saving station…')
    try {
      const headers = authHeaders(adminSession.token)
      await request(`/api/v1/admin/stations${id === null ? '' : `/${id}`}`, {
        method, headers: { ...headers, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body),
      })
      const [stations, overview] = await Promise.all([
        request<AdminStation[]>('/api/v1/admin/stations', { headers }),
        request<AdminOverview>('/api/v1/admin/overview', { headers }),
      ])
      setAdminStations(stations); setAdminOverview(overview)
      setMessage(method === 'DELETE' ? 'Station deleted.' : method === 'PUT' ? 'Station updated.' : 'Station added.')
      return true
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'The station could not be saved.')
      return false
    } finally { setBusy(false) }
  }

  async function changeTrain(method: 'POST' | 'PUT' | 'DELETE', id: number | null, body?: TrainInput) {
    if (!adminSession) return false
    setBusy(true); setMessage('Saving train…')
    try {
      const headers = authHeaders(adminSession.token)
      const saved = await request<AdminTrain | null>(`/api/v1/admin/trains${id === null ? '' : `/${id}`}`, {
        method, headers: { ...headers, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body),
      })
      const [trains, overview, runs] = await Promise.all([
        request<AdminTrain[]>('/api/v1/admin/trains', { headers }),
        request<AdminOverview>('/api/v1/admin/overview', { headers }),
        request<AdminRun[]>('/api/v1/admin/runs', { headers }),
      ])
      setAdminTrains(trains); setAdminOverview(overview); setAdminRuns(runs)
      const first = trains[0] ? String(trains[0].train_id) : ''
      if (method === 'POST' && saved) {
        setRouteTrainId(String(saved.train_id)); setRunTrainId(String(saved.train_id)); setRouteStops([])
      } else if (method === 'DELETE') {
        if (runTrainId === String(id)) setRunTrainId(first)
        if (routeTrainId === String(id)) { setRouteTrainId(first); await loadRoute(first, adminSession.token) }
      }
      setMessage(method === 'DELETE' ? 'Train deleted.' : method === 'PUT' ? 'Train updated.' : 'Train created. Configure its route before scheduling a run.')
      return true
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'The train could not be saved.')
      return false
    } finally { setBusy(false) }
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
    const seq = ++coachSeq.current
    setInventoryRunId(runId); setRunCoaches([]); setCoachLayouts({})
    if (!runId) return
    try {
      const rows = await request<RunCoach[]>(`/api/v1/admin/runs/${runId}/coaches`, { headers: authHeaders(token) })
      if (seq === coachSeq.current) setRunCoaches(rows)
    } catch (e) {
      if (seq === coachSeq.current) setMessage(e instanceof Error ? e.message : 'Coaches could not be loaded.')
    }
  }

  async function askCancel(run: AdminRun) {
    setBusy(true)
    try {
      const impact = await request<{ bookings: number; passengers: number }>(`/api/v1/admin/runs/${run.run_id}/cancellation-impact`, { headers: authHeaders() })
      setCancelTarget({ run, ...impact, error: '' })
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Could not load cancellation details.') }
    finally { setBusy(false) }
  }

  async function transitionRun(run: AdminRun, target: string) {
    setBusy(true)
    try {
      const result = await request<RunStatusResult>(`/api/v1/admin/runs/${run.run_id}/status`, {
        method: 'PATCH', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ run_status: target }),
      })
      setAdminRuns(current => current.map(item => item.run_id === run.run_id ? { ...item, run_status: result.run_status } : item))
      setMessage(`Run #${run.run_id}: ${run.run_status} → ${result.run_status}.`)
      if (target === 'CANCELLED') {
        setCancelTarget(null)
        setMessage(describeCancellation(run.run_id, result))
        if (shownRef.current?.runId === run.run_id) dropSelectedRun(RUN_CANCELLED_NOTE)
      }
    } catch (e) {
      const reason = e instanceof Error ? e.message : 'Run transition failed.'
      setMessage(target === 'CANCELLED' ? `Run #${run.run_id} cancellation was not confirmed: ${reason} It is safe to confirm again.` : reason)
      setCancelTarget(current => current && { ...current, error: reason })
    }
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
      setCoachLayouts(current => ({ ...current, [created.run_coach_id]: DEFAULT_LAYOUTS[created.class_code] ?? '' }))
      void refreshAvailability(Number(inventoryRunId))
      setMessage(`Coach ${created.coach_number} added to run #${inventoryRunId}.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Coach creation failed.') }
    finally { setBusy(false) }
  }

  async function saveBerthLayout(coachId: number) {
    if (runCoaches.some(coach => coach.run_coach_id === coachId && coach.berths.length) && !window.confirm('Replace the existing berth inventory for this coach?')) return
    setBusy(true)
    try {
      const saved = runCoaches.find(coach => coach.run_coach_id === coachId)
      const berthTypes = (coachLayouts[coachId] ?? saved?.berths.map(berth => berth.berth_type).join(',') ?? '').split(',').map(value => value.trim().toUpperCase()).filter(Boolean)
      const updated = await request<RunCoach>(`/api/v1/admin/coaches/${coachId}/berths`, {
        method: 'PUT', headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ berth_types: berthTypes }),
      })
      setRunCoaches(current => current.map(coach => coach.run_coach_id === coachId ? updated : coach))
      setCoachLayouts(current => { const { [coachId]: _, ...rest } = current; return rest })
      void refreshAvailability(updated.run_id)
      setMessage(`Generated ${updated.berth_count} berths for coach ${updated.coach_number}.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Berth layout generation failed.') }
    finally { setBusy(false) }
  }

  async function removeCoach(coachId: number) {
    setBusy(true)
    try {
      await request(`/api/v1/admin/coaches/${coachId}`, { method: 'DELETE', headers: authHeaders() })
      setRunCoaches(current => current.filter(coach => coach.run_coach_id !== coachId))
      void refreshAvailability(Number(inventoryRunId))
      setMessage('Coach and its berth layout removed.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Coach removal failed.') }
    finally { setBusy(false) }
  }

  async function search() {
    availabilitySeq.current++; shownRef.current = null; setAvailabilityNote('')
    setBusy(true); setBooking(null); setSelectedRun(null); setAvailability(null); setTrains([]); setMessage('Searching…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to, journey_date: date })
      const data = await request<Train[]>(`/api/v1/trains/search?${q}`)
      setTrains(data); setMessage(data.length ? `${data.length} train run(s) found.` : 'No matching train runs. Check the route and schedule configuration.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Unable to reach API.') }
    finally { setBusy(false) }
  }

  // Forget everything derived from the selected run. Search inputs and passenger details stay.
  function dropSelectedRun(note: string) {
    availabilitySeq.current++; shownRef.current = null
    setSelectedRun(null); setAvailability(null); setAvailabilityNote(note)
    setSelectedClass('SL'); setBerthPreference('ANY')
    setExtraPassengers(list => list.map(item => ({ ...item, preference: 'ANY' })))
    // Do not leave the old "N of M berths available" summary on screen.
    setMessage(current => current.includes('berths available across') ? 'Select another train run or search again.' : current)
  }

  async function checkAvailability(runId: number) {
    const seq = ++availabilitySeq.current; setAvailabilityNote('')
    shownRef.current = { runId, from, to }
    setBusy(true); setSelectedRun(runId); setBooking(null); setAvailability(null); setMessage('Checking live inventory…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to })
      const data = await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`)
      if (seq !== availabilitySeq.current) return
      setAvailability(data)
      if (!data.coaches.some(coach => coach.class_code === selectedClass) && data.coaches[0]) setSelectedClass(data.coaches[0].class_code)
      setMessage(`${data.available_berths} of ${data.total_berths} berths available across ${data.coaches.length} coach(es).`)
    } catch (e) {
      if (seq !== availabilitySeq.current) return
      const unbookable = unbookableReason(e)
      if (unbookable) { dropSelectedRun(unbookable); setMessage('Select another train run or search again.') }
      else setMessage(e instanceof Error ? e.message : 'Availability check failed.')
    }
    finally { setBusy(false) }
  }

  async function submitBookingAttempt(attempt: Recovery) {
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
      clearRecovery(attempt.key)
      setMessage(stored
        ? 'Prototype reservation confirmed. No payment was collected.'
        : 'Reservation confirmed, but this browser could not save its reference. Copy the booking reference from the ticket and keep it safe.')
      await refreshAvailability(attempt.runId)
    } catch (e) {
      const reason = e instanceof Error ? e.message : 'Booking request failed.'
      // Only a booking-level rejection proves that no booking exists for this key.
      // Timeouts, throttling (429) and server errors say nothing about an earlier attempt.
      if (e instanceof ApiError && e.code === 'REFERENCE_UNAVAILABLE') {
        // The booking EXISTS. Keep a record without passenger details so nothing books it twice.
        const recovered: Recovery = { ...attempt, state: 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE', payload: '', existingPnr: e.pnr ?? 'unknown' }
        setPendingBookingAttempt(recovered)
        persistRecovery(recovered) // If this fails the uncertain record remains, and a retry learns this again.
        setMessage(reason)
      } else if (e instanceof ApiError && [400, 404, 409, 422].includes(e.status)) {
        setPendingBookingAttempt(null)
        clearRecovery(attempt.key)
        setMessage(reason)
        // The rejection may mean the run changed. No-op unless that run is on screen.
        void refreshAvailability(attempt.runId)
      } else {
        setMessage(`${reason} The outcome may be uncertain. Retry the exact saved request below; its idempotency key prevents a duplicate booking.`)
      }
    } finally { setBusy(false) }
  }

  // One submission at a time, in this tab and (where supported) across tabs.
  async function exclusively(action: () => Promise<void>) {
    if (submitting.current) return
    submitting.current = true
    setBusy(true)
    try {
      if (!navigator.locks) await action()
      else await navigator.locks.request(RECOVERY_KEY, { ifAvailable: true }, async lock => {
        if (lock) await action()
        else setMessage('A booking is being submitted in another tab. Wait for it to finish.')
      })
    } catch {
      setMessage('The booking was not submitted because this browser could not prepare it safely. Reload and try again.')
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  // The only route to the booking API: nothing is sent until the record is saved and verified.
  async function saveThenSubmit(attempt: Recovery) {
    const record: Recovery = { ...attempt, unsent: undefined }
    if (!persistRecovery(record)) {
      // Unsent means storage was empty before this write, so a garbled copy is ours to remove.
      if (attempt.unsent) {
        try { localStorage.removeItem(RECOVERY_KEY) } catch { /* Storage unavailable. */ }
      }
      storageFailed(attempt)
      return
    }
    setPendingBookingAttempt(record)
    await submitBookingAttempt(record)
  }

  function storageFailed(attempt: Recovery) {
    setPendingBookingAttempt(attempt)
    setMessage(attempt.unsent
      ? 'Your booking has not been submitted because secure recovery information could not be saved in this browser. Please enable browser storage and try again.'
      : 'The retry was not sent because browser storage is unavailable. Your earlier request may still have succeeded; enable storage and try again.')
  }

  function explainBlock(held: Recovery) {
    setPendingBookingAttempt(held)
    setMessage(held.state === 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE'
      ? `PNR ${held.existingPnr} already exists for your earlier request. Do not book it again.`
      : 'A previous booking request is still awaiting confirmation. Resolve it above before starting a different booking.')
  }

  async function book() {
    if (!selectedRun) return
    const runId = selectedRun
    const payload = JSON.stringify({
      source_code: from,
      destination_code: to,
      class_code: selectedClass,
      passengers: [{ name: passengerName, age: passengerAge, gender: passengerGender, preference: berthPreference }, ...extraPassengers]
        .map(p => ({ name: p.name, age: p.age ? Number(p.age) : null, gender: p.gender, preference: p.preference })),
    })
    await exclusively(async () => {
      const print = await fingerprint(runId, payload)
      const stored = readRecovery()
      const held = stored.record ?? pendingBookingAttempt
      const same = !!held && held.state === 'SUBMISSION_UNCERTAIN' && (held.fingerprint
        ? held.fingerprint === print : held.runId === runId && held.payload === payload)
      // An attempt that was never sent can safely be replaced by an edited one.
      if (held && !same && !held.unsent) return explainBlock(held)
      const attempt: Recovery = same ? held! : {
        state: 'SUBMISSION_UNCERTAIN', runId, key: crypto.randomUUID(), payload,
        fingerprint: print, savedAt: Date.now(), unsent: true,
      }
      // Never write over a record we could not read.
      if (!stored.ok) return storageFailed(attempt)
      await saveThenSubmit(attempt)
    })
  }

  async function retryPendingBooking() {
    await exclusively(async () => {
      const stored = readRecovery()
      const held = stored.record ?? pendingBookingAttempt
      if (!held) return
      if (!stored.ok) return storageFailed(held)
      if (held.state !== 'SUBMISSION_UNCERTAIN') return explainBlock(held)
      if (held.fingerprint && held.fingerprint !== await fingerprint(held.runId, held.payload)) {
        return explainBlock({ ...held, state: 'UNREADABLE' })
      }
      await saveThenSubmit(held)
    })
  }

  function discardPendingBooking() {
    const attempt = pendingBookingAttempt
    if (!attempt) return
    if (!attempt.unsent && !window.confirm('Discard this unresolved booking? Do this only after confirming that no booking was created. Otherwise a new request could create a duplicate.')) return
    if (attempt.state === 'UNREADABLE') {
      try { localStorage.removeItem(RECOVERY_KEY) } catch { /* Storage unavailable. */ }
    } else if (!attempt.unsent) clearRecovery(attempt.key)
    setPendingBookingAttempt(null)
    setMessage(attempt.unsent ? 'The unsent booking was removed.' : 'The record was discarded. Verify your booking history before booking again.')
  }

  async function refreshAvailability(runId: number) {
    const shown = shownRef.current
    if (!shown || shown.runId !== runId) return
    const seq = ++availabilitySeq.current
    setAvailability(null); setAvailabilityNote('Refreshing availability…')
    try {
      const q = new URLSearchParams({ from_code: shown.from, to_code: shown.to })
      const data = await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`)
      if (seq !== availabilitySeq.current) return
      setAvailability(data); setAvailabilityNote('')
    } catch (e) {
      if (seq !== availabilitySeq.current) return
      const unbookable = unbookableReason(e)
      if (unbookable) dropSelectedRun(unbookable)
      else setAvailabilityNote(`Availability could not be refreshed: ${e instanceof Error ? e.message : 'request failed'}`)
    }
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
      result.status === 'rejected' && result.reason instanceof ApiError && [403, 404, 422].includes(result.reason.status)
        ? [references[index]] : [],
    ))
    const validReferences = Array.from(new Set([
      ...returnedReferences,
      ...references.filter((reference, index) =>
        !invalidReferences.has(reference) && results[index]?.status === 'rejected'),
    ]))
    const failedReferences = references.filter((reference, index) =>
      results[index]?.status === 'rejected' && !invalidReferences.has(reference))
    // Nothing answered: surface the real error instead of an empty history.
    const firstFailure = results.find(result => result.status === 'rejected')
    if (failedReferences.length === references.length && firstFailure?.status === 'rejected') {
      throw firstFailure.reason
    }
    if (references.length > 0 && validReferences.length === 0) {
      throw new Error('None of the saved booking references could be verified. Check the reference and try again.')
    }
    const rows = batches.flat()
      .filter((item, index, all) => all.findIndex(other => other.pnr === item.pnr) === index)
      .sort((left, right) => right.ticket.journey_date.localeCompare(left.ticket.journey_date))
    const submittedReference = results[0]?.status === 'fulfilled'
      ? (results[0].value[0]?.booking_reference || validReferences[0] || references[0])
      : (failedReferences.includes(references[0]) ? references[0] : (validReferences[0] || references[0]))
    return { rows, validReferences, submittedReference, failedReferences }
  }

  async function loadHistory(reference = historyReference) {
    const credential = reference.trim()
    if (!credential) return
    setBusy(true)
    try {
      const refs = Array.from(new Set([credential, ...savedReferences]))
      const { rows, validReferences, submittedReference, failedReferences } = await fetchHistoryRows(refs)
      // Keep what is already on screen for references that could not be checked.
      setHistory(current => [...rows, ...current.filter(item =>
        failedReferences.includes(item.booking_reference) && !rows.some(row => row.pnr === item.pnr))])
      setHistoryReference(submittedReference)
      setSavedReferences(validReferences)
      const stored = persistSavedReferences(validReferences)
      setMessage(failedReferences.length
        ? `${rows.length} booking(s) retrieved. ${failedReferences.length} saved reference(s) could not be checked; they are kept, so try again shortly.`
        : stored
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
      void refreshAvailability(currentBooking.run_id)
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
      setHistory(current => [...historyResult.rows, ...current.filter(item =>
        historyResult.failedReferences.includes(item.booking_reference) && !historyResult.rows.some(row => row.pnr === item.pnr))])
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

  const navItems = mode === 'passenger' ? [
    { id: 'find-trains', label: 'Find trains' },
    ...(selectedRun !== null ? [{ id: 'availability', label: 'Berth availability' }] : []),
    { id: 'pnr', label: 'PNR status' },
    { id: 'journeys', label: 'My journeys' },
    ...(booking ? [{ id: 'ticket', label: 'E-ticket' }] : []),
  ] : adminUser ? [
    { id: 'overview', label: 'Overview' },
    { id: 'stations', label: 'Stations' },
    { id: 'trains', label: 'Trains' },
    { id: 'routes', label: 'Routes' },
    { id: 'scheduling', label: 'Scheduling' },
    { id: 'inventory', label: 'Coaches and berths' },
  ] : [{ id: 'overview', label: 'Sign in' }]

  return <Layout mode={mode} signedInAs={adminUser?.username ?? null} items={navItems}
    onPassenger={() => navigate('/')} onAdmin={() => navigate(adminSession ? '/admin' : '/admin/login')}>
      <section className="hero"><h1>{mode === 'passenger' ? 'Plan your next journey.' : 'Train operations control.'}</h1><p>{mode === 'passenger' ? 'Search trains, check segment availability and make a prototype reservation.' : 'Manage route templates, run lifecycle, coach composition and berth inventory.'}</p></section>
      {mode === 'passenger' ? <>
        {pendingBookingAttempt && <section className="panel recovery-banner" role="alert">{
          pendingBookingAttempt.state === 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE' ? <>
            <div><strong>Already booked: PNR {pendingBookingAttempt.existingPnr}</strong><p>Do not book again. Write this PNR down, then open the ticket under PNR lookup with the booking reference you saved. If you do not have the reference, contact the system administrator with the PNR.</p></div>
            <div className="recovery-actions">
              <button className="primary" onClick={() => setLookupPnr(pendingBookingAttempt.existingPnr ?? '')}>Fill in PNR lookup</button>
              <button className="secondary" onClick={() => { if (window.confirm('Have you noted the PNR? Removing this notice allows new bookings.')) { clearRecovery(pendingBookingAttempt.key); setPendingBookingAttempt(null) } }}>I have noted the PNR</button>
            </div>
          </> : pendingBookingAttempt.state === 'UNREADABLE' ? <>
            <div><strong>A saved booking record cannot be read</strong><p>It may belong to a booking that succeeded. Check your journeys or ask the administrator before discarding it.</p></div>
            <div className="recovery-actions"><button className="secondary" onClick={discardPendingBooking} disabled={busy}>Discard only after verification</button></div>
          </> : pendingBookingAttempt.unsent ? <>
            <div><strong>Booking not submitted</strong><p>Recovery information could not be saved in this browser, so nothing was sent. Enable browser storage, then try again.</p></div>
            <div className="recovery-actions"><button className="primary" onClick={retryPendingBooking} disabled={busy}>Save and submit</button><button className="secondary" onClick={discardPendingBooking} disabled={busy}>Cancel this booking</button></div>
          </> : <>
            <div><strong>Booking confirmation needs attention</strong><p>Your request may have reached the server. Retrying uses the same key, so it cannot book twice. If it never arrived, retrying books it now.</p></div>
            <div className="recovery-actions"><button className="primary" onClick={retryPendingBooking} disabled={busy}>{busy ? 'Checking…' : 'Retry previous booking'}</button><button className="secondary" onClick={discardPendingBooking} disabled={busy}>Discard only after verification</button></div>
          </>
        }</section>}
        <section id="find-trains" className="panel"><h2>Find trains</h2><div className="fields">
          <label>From station code<input value={from} onChange={e => setFrom(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>To station code<input value={to} onChange={e => setTo(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>Journey date<input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
          <button className="primary" onClick={search} disabled={busy || !from.trim() || !to.trim() || !date || from.trim() === to.trim()}>{busy ? 'Working…' : 'Search trains'}</button>
        </div><p className="message" role="status" aria-live="polite">{message}</p>
          {trains.map(t => <article className="train search-result" key={t.run_id}><div><strong>{t.train_number} · {t.train_name}</strong><small>Run #{t.run_id} · {t.journey_date} · {t.departure_time ? formatIndiaTime(t.departure_time) : 'Departure TBD'} → {t.arrival_time ? formatIndiaTime(t.arrival_time) : 'Arrival TBD'}</small></div><button className="secondary" onClick={() => checkAvailability(t.run_id)} disabled={busy}>View coach availability</button></article>)}
        </section>
        {availabilityNote && <p className="note" role="status">{availabilityNote}</p>}
        {selectedRun !== null && <section id="availability" className="panel subpanel"><h2>Coach-wise berth availability</h2>{availability && <>
          <p className="availability"><strong>{availability.available_berths}</strong> / {availability.total_berths} berths available across all classes</p>
          <div className="availability-grid">{availability.coaches.map(coach => <article className="availability-coach" key={coach.coach_number}><div><strong>{coach.coach_number}</strong><span className="pill">{coach.class_code}</span></div><p><b>{coach.available_berths}</b> / {coach.total_berths} berths available</p><div className="availability-track"><span style={{ width: coach.total_berths ? `${(coach.available_berths / coach.total_berths) * 100}%` : '0%' }} /></div></article>)}</div>
        </>}
          <div className="fields booking-fields"><label>Travel class<select value={selectedClass} onChange={e => setSelectedClass(e.target.value)}>{Array.from(new Set((availability?.coaches || []).map(coach => coach.class_code))).sort().map(code => <option key={code} value={code}>{code}</option>)}</select></label><label>Passenger name<input value={passengerName} onChange={e => setPassengerName(e.target.value)} maxLength={100}/></label><label>Age<input type="number" min="0" max="120" value={passengerAge} onChange={e => setPassengerAge(e.target.value)}/></label><label>Gender<select value={passengerGender} onChange={e => setPassengerGender(e.target.value)}><option value="UNDISCLOSED">Prefer not to say</option><option value="FEMALE">Female</option><option value="MALE">Male</option><option value="OTHER">Other</option></select></label><label>Berth preference<select value={berthPreference} onChange={e => setBerthPreference(e.target.value)}><option value="ANY">No preference</option><option value="LB">Lower berth</option><option value="MB">Middle berth</option><option value="UB">Upper berth</option><option value="SL">Side lower</option><option value="SU">Side upper</option><option value="SEAT">Seat</option></select></label></div>
          {extraPassengers.map((p, i) => {
            const n = i + 2
            const update = (field: string, value: string) => setExtraPassengers(list => list.map(item => item.id === p.id ? { ...item, [field]: value } : item))
            return <div className="fields passenger-row" key={p.id}>
              <label>Passenger {n} name<input value={p.name} maxLength={100} onChange={e => update('name', e.target.value)}/></label>
              <label>Passenger {n} age<input type="number" min="0" max="120" value={p.age} onChange={e => update('age', e.target.value)}/></label>
              <label>Passenger {n} gender<select value={p.gender} onChange={e => update('gender', e.target.value)}><option value="UNDISCLOSED">Prefer not to say</option><option value="FEMALE">Female</option><option value="MALE">Male</option><option value="OTHER">Other</option></select></label>
              <label>Passenger {n} berth<select value={p.preference} onChange={e => update('preference', e.target.value)}><option value="ANY">No preference</option><option value="LB">Lower</option><option value="MB">Middle</option><option value="UB">Upper</option><option value="SL">Side lower</option><option value="SU">Side upper</option></select></label>
              <button className="text-button" onClick={() => setExtraPassengers(list => list.filter(item => item.id !== p.id))}>Remove passenger {n}</button>
            </div>
          })}
          <div className="button-row"><button className="secondary" disabled={extraPassengers.length >= 5} onClick={() => setExtraPassengers(list => [...list, { id: crypto.randomUUID(), name: '', age: '', gender: 'UNDISCLOSED', preference: 'ANY' }])}>Add passenger</button><button className="primary" onClick={book} disabled={busy || !availability || availability.coaches.filter(coach => coach.class_code === selectedClass).reduce((sum, coach) => sum + coach.available_berths, 0) < 1 + extraPassengers.length || !passengerName.trim() || extraPassengers.some(p => !p.name.trim())}>{extraPassengers.length ? `Book ${1 + extraPassengers.length} berths` : 'Book berth'}</button></div>
          <p className="note">Berth preference is best-effort: matching berth types are tried first, then another available berth in the selected class.</p>
          <p className="note">Academic simulation only: booking is immediately confirmed, fare is ₹0 and no payment is taken.</p>
        </section>}
        <section id="pnr" className="panel subpanel"><h2>Retrieve PNR</h2><div className="lookup"><input placeholder="Enter PNR" value={lookupPnr} onChange={e => setLookupPnr(e.target.value)}/><button className="secondary" onClick={lookup} disabled={busy || !lookupPnr.trim()}>Find booking</button></div></section>
        <section id="journeys" className="panel subpanel"><h2>Passenger dashboard</h2><p className="note">Use the private booking reference printed on your ticket. It acts as your access credential for history and cancellation. Saved references remain in this browser.</p><div className="lookup"><input placeholder="RPRS booking reference" value={historyReference} onChange={e => setHistoryReference(e.target.value.toUpperCase())}/><button className="secondary" onClick={() => loadHistory()} disabled={busy || historyReference.trim().length < 15}>Load journeys</button></div>{savedReferences.length > 0 && <div className="saved-references"><span>Saved references:</span>{savedReferences.map(ref => <button className="text-button" key={ref} onClick={() => loadHistory(ref)} disabled={busy}>{ref}</button>)}<button className="text-button" disabled={busy} onClick={() => { if (window.confirm('Remove all saved references from this browser? Without your own copy you cannot reopen or cancel those bookings.') && persistSavedReferences([])) { setSavedReferences([]); setHistory([]) } }}>Forget saved references</button></div>}{history.length > 0 && <><h3>Upcoming journeys</h3>{history.filter(item => item.ticket.journey_date >= indiaTodayKey() && item.status !== 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>Open ticket</button></article>)}<h3>Previous journeys</h3>{history.filter(item => item.ticket.journey_date < indiaTodayKey() && item.status !== 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>View ticket</button></article>)}<h3>Cancelled journeys</h3>{history.filter(item => item.status === 'CANCELLED').map(item => <article className="history-card" key={item.pnr}><div><strong>{item.ticket.train_number} · {item.ticket.train_name}</strong><small>{item.ticket.journey_date} · {item.ticket.source_code} → {item.ticket.destination_code}</small></div><span className="pill">{item.status}</span><button className="secondary" onClick={() => { setBooking(item); setLookupPnr(item.pnr) }}>View ticket</button></article>)}</>}</section>
        {booking && <section id="ticket" className="panel subpanel ticket-print-area"><div className="booking-head"><h2>Electronic ticket · PNR {booking.pnr}</h2><div className="ticket-actions"><span className="pill">{booking.status}</span><button className="secondary" onClick={() => window.print()}>Print / Download PDF</button></div></div><div className="ticket-reference"><div><small>Booking reference</small><strong>{booking.booking_reference}</strong></div><div><small>PNR</small><strong>{booking.pnr}</strong></div></div><div className="ticket-details"><strong>{booking.ticket.train_number} · {booking.ticket.train_name}</strong><p>{booking.ticket.source_name} ({booking.ticket.source_code}) → {booking.ticket.destination_name} ({booking.ticket.destination_code})</p><small>{booking.ticket.journey_date} · Class {booking.ticket.class_code} · Prototype fare ₹{booking.ticket.total_fare}</small><small>Scheduled departure: {formatIndiaTime(booking.ticket.source_departure_time)} · Scheduled arrival: {formatIndiaTime(booking.ticket.destination_arrival_time)} (IST)</small></div>{booking.passengers.map(p => <article className="train ticket-passenger" key={p.passenger_id}><div><strong>{p.passenger_name}</strong><small>{p.age ?? 'Age not supplied'} · {p.gender || 'Gender not supplied'} · Preference: {p.preference || 'ANY'}</small><small>{p.status}{p.coach_number ? ` · ${p.coach_number} · Berth ${p.berth_number} (${p.berth_type})` : ''}</small></div>{p.status === 'CONFIRMED' && <button className="danger" onClick={() => cancel(p.passenger_id)} disabled={busy}>Cancel</button>}</article>)}<p className="note">Academic prototype ticket only. Not valid for travel; no payment or railway reservation is performed. Use the browser print dialog and select “Save as PDF” to download.</p></section>}
      </> : <section id="overview" className="panel">
        <div className="booking-head"><h2>Administration</h2>{adminSession && <button className="secondary" onClick={adminLogout}>Sign out</button>}</div>
        {!adminUser && adminSession ? <div className="admin-login">
          {restoreFailed && <button className="primary" onClick={() => restoreAdminSession(adminSession)} disabled={busy}>Retry</button>}
        </div> : !adminUser ? <form className="admin-login" onSubmit={adminLogin}>
          <p className="message">Sign in with an administrator account provisioned by the server operator.</p>
          <label>Username<input autoComplete="username" value={adminUsername} onChange={e => setAdminUsername(e.target.value)} required minLength={3} maxLength={80} /></label>
          <label>Password<input type="password" autoComplete="current-password" value={adminPassword} onChange={e => setAdminPassword(e.target.value)} required maxLength={256} /></label>
          <button type="submit" className="primary" disabled={busy || !adminUsername.trim() || !adminPassword}>Sign in</button>
        </form> : <div>
          <p className="message">Signed in as <strong>{adminUser.username}</strong> · {adminUser.role}</p>
          {adminOverview && <div className="stats">
            <div><strong>{adminOverview.stations}</strong><small>Stations · {adminOverview.active_stations} active</small></div>
            <div><strong>{adminOverview.trains}</strong><small>Trains · {adminOverview.active_trains} active</small></div>
            <div><strong>{adminOverview.scheduled_runs}</strong><small>Scheduled runs</small></div>
            <div><strong>{adminOverview.bookings}</strong><small>Bookings</small></div>
          </div>}
          <StationManager stations={adminStations} busy={busy} canEdit={canOperate} canDelete={adminUser.role === 'ADMIN'} message={message} onChange={changeStation}/>
          <TrainManager trains={adminTrains} busy={busy} canEdit={canOperate} canDelete={adminUser.role === 'ADMIN'} message={message} onChange={changeTrain}/>
          <section id="routes" className="ops-section">
            <div className="section-heading"><div><h3>Route management</h3><p>Maintain the ordered station path and its timetable.</p></div></div>
            {adminTrains.length === 0 || adminStations.length < 2 ? <p className="note">Add at least one train and two active stations before configuring routes.</p> : <>
              <label>Train<select value={routeTrainId} onChange={e => changeRouteTrain(e.target.value)}>{adminTrains.map(train => <option key={train.train_id} value={train.train_id}>{train.train_number} · {train.train_name}</option>)}</select></label>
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
              <p className="note">Origin requires a departure; terminal requires an arrival. Intermediate stops may have both. Times are interpreted in Asia/Kolkata. {routeLocked ? 'Route template is locked because dated train runs already exist. Existing runs retain their configured route.' : 'The route will lock after its first dated run is created.'}</p>
            </>}
          </section>
          <section id="scheduling" className="ops-section">
            <div className="section-heading"><div><h3>Train scheduling</h3><p>Create an operational run from a saved route template.</p></div></div>
            {adminTrains.length === 0 ? <p className="note">No trains available to schedule.</p> : <div className="schedule-form">
              <label>Train<select value={runTrainId} onChange={e => setRunTrainId(e.target.value)} disabled={!canOperate || busy}>{adminTrains.map(train => <option key={train.train_id} value={train.train_id}>{train.train_number} · {train.train_name}</option>)}</select></label>
              <label>Journey date<input type="date" value={runDate} onChange={e => setRunDate(e.target.value)} disabled={!canOperate || busy}/></label>
              {canOperate && <button className="primary" onClick={scheduleRun} disabled={busy || !runTrainId || !runDate}>Create train run</button>}
            </div>}
            <div className="run-list"><h4>Recent scheduled runs</h4>
              {adminRuns.length === 0 ? <p className="note">No train runs have been scheduled yet.</p> : adminRuns.map(run => <article className="run-card" key={run.run_id}>
                <div><strong>{run.train_number} · {run.train_name}</strong><small>Run #{run.run_id} · {run.journey_date} · {run.stops.length} stops</small></div><span className="pill">{run.run_status}</span>
                <p>{run.stops.map(stop => stop.station_code).join(' → ')}</p>
                {canOperate && <div className="run-actions">
                  {run.run_status === 'SCHEDULED' && <><button className="secondary" onClick={() => transitionRun(run, 'BOARDING')} disabled={busy}>Start boarding</button><button className="danger" onClick={() => askCancel(run)} disabled={busy}>Cancel run</button></>}
                  {run.run_status === 'BOARDING' && <><button className="primary" onClick={() => transitionRun(run, 'DEPARTED')} disabled={busy}>Mark departed</button><button className="danger" onClick={() => askCancel(run)} disabled={busy}>Cancel run</button></>}
                  {run.run_status === 'DEPARTED' && <button className="primary" onClick={() => transitionRun(run, 'ARRIVED')} disabled={busy}>Mark arrived</button>}
                </div>}
              </article>)}
            </div>
          </section>
          <section id="inventory" className="ops-section">
            <div className="section-heading"><div><h3>Coach & berth inventory</h3><p>Assign coaches to a run, assign travel classes and generate berth layouts.</p></div></div>
            {adminRuns.length === 0 ? <p className="note">Schedule a run before configuring its inventory.</p> : <>
              <label>Train run<select value={inventoryRunId} onChange={e => loadRunCoaches(e.target.value)} disabled={busy}>{adminRuns.map(run => <option key={run.run_id} value={run.run_id}>#{run.run_id} · {run.train_number} · {run.journey_date} · {run.run_status}</option>)}</select></label>
              {canOperate && <div className="create-train-form coach-create"><label>Coach number<input value={newCoachNumber} onChange={e => setNewCoachNumber(e.target.value.toUpperCase())} maxLength={10}/></label><label>Class code<select value={newCoachClass} onChange={e => setNewCoachClass(e.target.value)}>{COACH_CLASSES.map(code => <option key={code}>{code}</option>)}</select></label><button className="secondary" onClick={createCoach} disabled={busy || !inventoryRunId || !newCoachNumber.trim() || newCoachClass.trim().length < 2}>Add coach</button></div>}
              {runCoaches.length === 0 ? <p className="note">No coaches assigned to this run.</p> : runCoaches.map(coach => <article className="coach-card" key={coach.run_coach_id}>
                <div className="coach-heading"><div><strong>{coach.coach_number}</strong><small>Class {coach.class_code} · {coach.berth_count} berths</small></div>{canOperate && <button className="danger" onClick={() => removeCoach(coach.run_coach_id)} disabled={busy}>Remove coach</button>}</div>
                <p className="berth-summary">{coach.berths.length ? coach.berths.map(berth => `${berth.berth_number}:${berth.berth_type}`).join(' · ') : 'No berth layout generated yet.'}</p>
                {canOperate && <div className="layout-editor">{coachLayouts[coach.run_coach_id] !== undefined && <strong role="status">{coach.berths.length ? 'UNSAVED CHANGES' : 'DEFAULT LAYOUT — NOT YET SAVED'}</strong>}<label>Berth layout (comma-separated types)<textarea rows={2} value={coachLayouts[coach.run_coach_id] ?? coach.berths.map(berth => berth.berth_type).join(',')} onChange={e => setCoachLayouts(current => ({ ...current, [coach.run_coach_id]: e.target.value }))} placeholder="LB,MB,UB,SL,SU"/></label><button className="text-button" type="button" onClick={() => setCoachLayouts(current => ({ ...current, [coach.run_coach_id]: DEFAULT_LAYOUTS[coach.class_code] ?? '' }))}>Reset to {coach.class_code} default</button><button className="secondary" onClick={() => saveBerthLayout(coach.run_coach_id)} disabled={busy || !(coachLayouts[coach.run_coach_id] ?? coach.berths.map(berth => berth.berth_type).join(',')).trim()}>Generate / replace layout</button></div>}
              </article>)}
              <p className="note">Supported berth types: LB, MB, UB, SL (side lower), SU (side upper), SEAT. Berth numbers are generated sequentially from 1. Inventory is locked after the first booking or when the run leaves SCHEDULED.</p>
            </>}
          </section>
          <p className="note">Route edits and run creation require ADMIN or OPERATIONS. VIEWER accounts can inspect route and schedule data only. All changes are audited.</p>
        </div>}
        <p className="message" role="status" aria-live="polite">{message}</p>
      </section>}
      <footer>Independent academic prototype · Not an official Indian Railways service</footer>
  {cancelTarget && <RunCancellationDialog {...cancelTarget} busy={busy} onBack={() => setCancelTarget(null)} onConfirm={() => transitionRun(cancelTarget.run, 'CANCELLED')} />}
    </Layout>
}
