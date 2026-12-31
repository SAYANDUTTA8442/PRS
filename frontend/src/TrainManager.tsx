import { FormEvent, useState } from 'react'

export type TrainInput = { train_number: string; train_name: string; train_type: string | null; is_active?: boolean }
type Train = TrainInput & { train_id: number; is_active: boolean }

type Props = {
  trains: Train[]
  busy: boolean
  canEdit: boolean
  canDelete: boolean
  message: string
  onChange: (method: 'POST' | 'PUT' | 'DELETE', id: number | null, body?: TrainInput) => Promise<boolean>
}

const empty = { train_number: '', train_name: '', train_type: '', is_active: true }

export default function TrainManager({ trains, busy, canEdit, canDelete, message, onChange }: Props) {
  const [form, setForm] = useState(empty)
  const [editing, setEditing] = useState<number | null>(null)
  const [confirming, setConfirming] = useState<number | null>(null)
  const [query, setQuery] = useState('')
  const [touched, setTouched] = useState(false)

  const shown = trains.filter(s => `${s.train_number} ${s.train_name} ${s.train_type ?? ''}`.toLowerCase().includes(query.trim().toLowerCase()))
  const set = (key: keyof typeof empty, value: string | boolean) => setForm(f => ({ ...f, [key]: value }))
  const reset = () => { setForm(empty); setEditing(null) }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setTouched(true)
    const base = { train_number: form.train_number.trim(), train_name: form.train_name.trim(), train_type: form.train_type.trim() || null }
    const ok = editing === null
      ? await onChange('POST', null, base)
      : await onChange('PUT', editing, { ...base, is_active: form.is_active })
    if (ok) reset()
  }

  function edit(s: Train) {
    setEditing(s.train_id)
    setConfirming(null)
    setForm({ train_number: s.train_number, train_name: s.train_name, train_type: s.train_type ?? '', is_active: s.is_active })
    document.getElementById('trains')?.scrollIntoView({ block: 'start' })
  }

  return <section id="trains" className="ops-section">
    <div className="section-heading"><div><h3>Train management</h3><p>Add, edit, deactivate or delete trains.</p></div></div>
    {canEdit && <form className="train-form" onSubmit={submit}>
      <label>Train number<input value={form.train_number} onChange={e => set('train_number', e.target.value.toUpperCase())} required minLength={1} maxLength={10} pattern="[A-Z0-9]+" title="Letters and numbers only"/></label>
      <label>Train name<input value={form.train_name} onChange={e => set('train_name', e.target.value)} required minLength={2} maxLength={150}/></label>
      <label>Train type<input value={form.train_type} onChange={e => set('train_type', e.target.value)} maxLength={50}/></label>
      {editing !== null && <label className="check"><input type="checkbox" checked={form.is_active} onChange={e => set('is_active', e.target.checked)}/>Active (can be searched and booked)</label>}
      <div className="train-buttons">
        <button type="submit" className="primary" disabled={busy}>{editing === null ? 'Add train' : 'Save train'}</button>
        {editing !== null && <button type="button" className="secondary" onClick={reset}>Stop editing</button>}
      </div>
    </form>}
    {touched && <p className="message" aria-live="polite">{message}</p>}
    <label>Search trains<input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Number, name or type"/></label>
    <div className="train-list">
      {shown.length === 0 && <p className="note">{trains.length === 0 ? 'No trains yet. Add the first one.' : 'No train matches your search.'}</p>}
      {shown.map(s => <article className="train-row" key={s.train_id}>
        <div>
          <strong>{s.train_number}, {s.train_name}</strong>
          <small>{s.train_type || 'No type'}{s.is_active ? '' : ' (inactive)'}</small>
        </div>
        {canEdit && <div className="train-buttons">
          {confirming === s.train_id ? <>
            <button className="danger" disabled={busy} onClick={async () => { setTouched(true); if (await onChange('DELETE', s.train_id) && editing === s.train_id) reset(); setConfirming(null) }}>Confirm delete {s.train_number}</button>
            <button className="secondary" onClick={() => setConfirming(null)}>Keep</button>
          </> : <>
            <button className="secondary" aria-label={`Edit ${s.train_number}`} onClick={() => edit(s)}>Edit</button>
            {canDelete && <button className="danger" aria-label={`Delete ${s.train_number}`} disabled={busy} onClick={() => setConfirming(s.train_id)}>Delete</button>}
          </>}
        </div>}
      </article>)}
    </div>
  </section>
}
