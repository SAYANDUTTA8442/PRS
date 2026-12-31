import { FormEvent, useState } from 'react'

export type StationInput = { station_code: string; station_name: string; city: string | null; state: string | null; is_active?: boolean }
type Station = StationInput & { station_id: number; is_active: boolean }

type Props = {
  stations: Station[]
  busy: boolean
  canEdit: boolean
  canDelete: boolean
  message: string
  onChange: (method: 'POST' | 'PUT' | 'DELETE', id: number | null, body?: StationInput) => Promise<boolean>
}

const empty = { station_code: '', station_name: '', city: '', state: '', is_active: true }

export default function StationManager({ stations, busy, canEdit, canDelete, message, onChange }: Props) {
  const [form, setForm] = useState(empty)
  const [editing, setEditing] = useState<number | null>(null)
  const [confirming, setConfirming] = useState<number | null>(null)
  const [query, setQuery] = useState('')
  const [touched, setTouched] = useState(false)

  const shown = stations.filter(s => `${s.station_code} ${s.station_name} ${s.city ?? ''}`.toLowerCase().includes(query.trim().toLowerCase()))
  const set = (key: keyof typeof empty, value: string | boolean) => setForm(f => ({ ...f, [key]: value }))
  const reset = () => { setForm(empty); setEditing(null) }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setTouched(true)
    const base = { station_code: form.station_code.trim(), station_name: form.station_name.trim(), city: form.city.trim() || null, state: form.state.trim() || null }
    const ok = editing === null
      ? await onChange('POST', null, base)
      : await onChange('PUT', editing, { ...base, is_active: form.is_active })
    if (ok) reset()
  }

  function edit(s: Station) {
    setEditing(s.station_id)
    setConfirming(null)
    setForm({ station_code: s.station_code, station_name: s.station_name, city: s.city ?? '', state: s.state ?? '', is_active: s.is_active })
    document.getElementById('stations')?.scrollIntoView({ block: 'start' })
  }

  return <section id="stations" className="ops-section">
    <div className="section-heading"><div><h3>Station management</h3><p>Add, edit, deactivate or delete stations.</p></div></div>
    {canEdit && <form className="station-form" onSubmit={submit}>
      <label>Station code<input value={form.station_code} onChange={e => set('station_code', e.target.value.toUpperCase())} required minLength={2} maxLength={10} pattern="[A-Z0-9]+" title="Letters and numbers only"/></label>
      <label>Station name<input value={form.station_name} onChange={e => set('station_name', e.target.value)} required minLength={2} maxLength={150}/></label>
      <label>City<input value={form.city} onChange={e => set('city', e.target.value)} maxLength={100}/></label>
      <label>State<input value={form.state} onChange={e => set('state', e.target.value)} maxLength={100}/></label>
      {editing !== null && <label className="check"><input type="checkbox" checked={form.is_active} onChange={e => set('is_active', e.target.checked)}/>Active (can be searched and booked)</label>}
      <div className="station-buttons">
        <button type="submit" className="primary" disabled={busy}>{editing === null ? 'Add station' : 'Save station'}</button>
        {editing !== null && <button type="button" className="secondary" onClick={reset}>Stop editing</button>}
      </div>
    </form>}
    {touched && <p className="message" aria-live="polite">{message}</p>}
    <label>Search stations<input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Code, name or city"/></label>
    <div className="station-list">
      {shown.length === 0 && <p className="note">{stations.length === 0 ? 'No stations yet. Add the first one.' : 'No station matches your search.'}</p>}
      {shown.map(s => <article className="station-row" key={s.station_id}>
        <div>
          <strong>{s.station_code}, {s.station_name}</strong>
          <small>{[s.city, s.state].filter(Boolean).join(', ') || 'No city or state'}{s.is_active ? '' : ' (inactive)'}</small>
        </div>
        {canEdit && <div className="station-buttons">
          {confirming === s.station_id ? <>
            <button className="danger" disabled={busy} onClick={async () => { setTouched(true); if (await onChange('DELETE', s.station_id) && editing === s.station_id) reset(); setConfirming(null) }}>Confirm delete {s.station_code}</button>
            <button className="secondary" onClick={() => setConfirming(null)}>Keep</button>
          </> : <>
            <button className="secondary" aria-label={`Edit ${s.station_code}`} onClick={() => edit(s)}>Edit</button>
            {canDelete && <button className="danger" aria-label={`Delete ${s.station_code}`} disabled={busy} onClick={() => setConfirming(s.station_id)}>Delete</button>}
          </>}
        </div>}
      </article>)}
    </div>
  </section>
}
