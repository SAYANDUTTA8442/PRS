\
import { useState } from 'react'

const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
type Train = { run_id: number; train_number: string; train_name: string; journey_date: string }
type Availability = { total_berths: number; available_berths: number; class_code: string }
type Booking = { pnr: string; status: string; passenger_count: number; passengers: { passenger_id: number; passenger_name: string; status: string; coach_number?: string; berth_number?: number; berth_type?: string }[] }

export default function App() {
  const [mode, setMode] = useState<'passenger' | 'admin'>('passenger')
  const [from, setFrom] = useState('HWH')
  const [to, setTo] = useState('NDLS')
  const [date, setDate] = useState('2027-01-15')
  const [trains, setTrains] = useState<Train[]>([])
  const [selectedRun, setSelectedRun] = useState<number | null>(null)
  const [availability, setAvailability] = useState<Availability | null>(null)
  const [passengerName, setPassengerName] = useState('Demo Passenger')
  const [passengerAge, setPassengerAge] = useState('24')
  const [booking, setBooking] = useState<Booking | null>(null)
  const [lookupPnr, setLookupPnr] = useState('')
  const [message, setMessage] = useState('Search a demo train run to begin.')
  const [busy, setBusy] = useState(false)

  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API}${path}`, init)
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data?.detail?.message || data?.detail?.code || `Request failed (${response.status})`)
    return data as T
  }

  async function search() {
    setBusy(true); setBooking(null); setSelectedRun(null); setAvailability(null); setMessage('Searching…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to, journey_date: date })
      const data = await request<Train[]>(`/api/v1/trains/search?${q}`)
      setTrains(data); setMessage(data.length ? `${data.length} train run(s) found.` : 'No matching train runs. Check the demo seed data.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Unable to reach API.') }
    finally { setBusy(false) }
  }

  async function checkAvailability(runId: number) {
    setBusy(true); setSelectedRun(runId); setBooking(null); setAvailability(null); setMessage('Checking live inventory…')
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to, class_code: 'SL' })
      const data = await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`)
      setAvailability(data); setMessage(`${data.available_berths} of ${data.total_berths} berths available for this segment.`)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Availability check failed.') }
    finally { setBusy(false) }
  }

  async function book() {
    if (!selectedRun) return
    setBusy(true); setMessage('Allocating berth transactionally…')
    try {
      const key = crypto.randomUUID()
      const result = await request<Booking>(`/api/v1/runs/${selectedRun}/bookings`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
        body: JSON.stringify({ source_code: from, destination_code: to, class_code: 'SL', passengers: [{ name: passengerName, age: passengerAge ? Number(passengerAge) : null }] }),
      })
      setBooking(result); setMessage('Prototype reservation confirmed. No payment was collected.')
      await checkAvailabilityAfterBooking(selectedRun)
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Booking failed.') }
    finally { setBusy(false) }
  }

  async function checkAvailabilityAfterBooking(runId: number) {
    try {
      const q = new URLSearchParams({ from_code: from, to_code: to, class_code: 'SL' })
      setAvailability(await request<Availability>(`/api/v1/runs/${runId}/availability?${q}`))
    } catch { /* Booking result remains visible if refresh fails. */ }
  }

  async function lookup() {
    setBusy(true); setBooking(null)
    try { setBooking(await request<Booking>(`/api/v1/bookings/${encodeURIComponent(lookupPnr.trim())}`)); setMessage('PNR retrieved.') }
    catch (e) { setMessage(e instanceof Error ? e.message : 'PNR lookup failed.') }
    finally { setBusy(false) }
  }

  async function cancel(passengerId: number) {
    if (!booking) return
    setBusy(true)
    try {
      await request(`/api/v1/bookings/${booking.pnr}/passengers/${passengerId}`, { method: 'DELETE' })
      setBooking(await request<Booking>(`/api/v1/bookings/${booking.pnr}`))
      setMessage('Passenger reservation cancelled and berth released.')
    } catch (e) { setMessage(e instanceof Error ? e.message : 'Cancellation failed.') }
    finally { setBusy(false) }
  }

  return <div className="shell">
    <header className="topbar"><div className="brand"><div className="mark">R</div><div><strong>RAIL-PRS</strong><small>Passenger Reservation System</small></div></div>
      <nav><button className={mode === 'passenger' ? 'active' : ''} onClick={() => setMode('passenger')}>Passenger</button><button className={mode === 'admin' ? 'active' : ''} onClick={() => setMode('admin')}>Admin</button></nav>
    </header>
    <main>
      <section className="hero"><p className="eyebrow">ACADEMIC PROTOTYPE · v0.2</p><h1>{mode === 'passenger' ? 'Plan your next journey.' : 'Operations overview.'}</h1><p>{mode === 'passenger' ? 'Search trains, check segment availability and make a prototype reservation.' : 'Administrative workspace. Protected admin operations are not enabled in this academic milestone.'}</p></section>
      {mode === 'passenger' ? <>
        <section className="panel"><h2>Find trains</h2><div className="fields">
          <label>From station code<input value={from} onChange={e => setFrom(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>To station code<input value={to} onChange={e => setTo(e.target.value.toUpperCase())} maxLength={10}/></label>
          <label>Journey date<input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
          <button className="primary" onClick={search} disabled={busy}>{busy ? 'Working…' : 'Search trains'}</button>
        </div><p className="message">{message}</p>
          {trains.map(t => <article className="train" key={t.run_id}><div><strong>{t.train_number} · {t.train_name}</strong><small>Run ID {t.run_id} · {t.journey_date}</small></div><button className="secondary" onClick={() => checkAvailability(t.run_id)} disabled={busy}>Check SL availability</button></article>)}
        </section>
        {selectedRun !== null && <section className="panel subpanel"><h2>Reservation details</h2>{availability && <p className="availability"><strong>{availability.available_berths}</strong> / {availability.total_berths} berths currently available</p>}
          <div className="fields booking-fields"><label>Passenger name<input value={passengerName} onChange={e => setPassengerName(e.target.value)} maxLength={100}/></label><label>Age<input type="number" min="0" max="120" value={passengerAge} onChange={e => setPassengerAge(e.target.value)}/></label><button className="primary" onClick={book} disabled={busy || !availability || availability.available_berths < 1 || !passengerName.trim()}>Book berth</button></div>
          <p className="note">Academic simulation only: booking is immediately confirmed, fare is ₹0 and no payment is taken.</p>
        </section>}
        <section className="panel subpanel"><h2>Retrieve PNR</h2><div className="lookup"><input placeholder="Enter PNR" value={lookupPnr} onChange={e => setLookupPnr(e.target.value)}/><button className="secondary" onClick={lookup} disabled={busy || !lookupPnr.trim()}>Find booking</button></div></section>
        {booking && <section className="panel subpanel"><div className="booking-head"><h2>Booking {booking.pnr}</h2><span className="pill">{booking.status}</span></div>{booking.passengers.map(p => <article className="train" key={p.passenger_id}><div><strong>{p.passenger_name}</strong><small>{p.status}{p.coach_number ? ` · ${p.coach_number} · Berth ${p.berth_number} (${p.berth_type})` : ''}</small></div>{p.status === 'CONFIRMED' && <button className="danger" onClick={() => cancel(p.passenger_id)} disabled={busy}>Cancel</button>}</article>)}</section>}
      </> : <section className="panel"><h2>Prototype admin</h2><p className="message">Admin CRUD, authentication, role-based authorization, audit and operational controls are planned for a later milestone. This screen is not an authenticated admin console.</p><div className="stats"><div><strong>01</strong><small>Master data</small></div><div><strong>02</strong><small>Train runs</small></div><div><strong>03</strong><small>Inventory</small></div></div></section>}
      <footer>Independent academic prototype · Not an official Indian Railways service</footer>
    </main>
  </div>
}
