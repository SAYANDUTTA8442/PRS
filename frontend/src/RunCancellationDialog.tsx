import { useEffect, useRef } from 'react'

type Props = {
  run: { train_number: string; train_name: string; journey_date: string; stops: { station_name: string }[] }
  bookings: number; passengers: number; error: string; busy: boolean
  onBack: () => void; onConfirm: () => void
}

export default function RunCancellationDialog({ run, bookings, passengers, error, busy, onBack, onConfirm }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { if (!ref.current?.open) ref.current?.showModal() }, [])
  return <dialog ref={ref} aria-labelledby="cancel-title" onCancel={e => { e.preventDefault(); if (!busy) onBack() }}>
    <h3 id="cancel-title">Cancel this train run?</h3>
    <p>{run.train_number} · {run.train_name}<br/>{run.journey_date}<br/>{run.stops[0]?.station_name} → {run.stops[run.stops.length - 1]?.station_name}</p>
    <p><strong>{bookings} active booking(s), {passengers} passenger(s).</strong> Their reservations will be cancelled. Counts are a preview and may change before you confirm.</p>
    {error && <p role="alert">{error}</p>}
    <button className="secondary" onClick={onBack} disabled={busy}>Go back</button>{' '}
    <button className="danger" onClick={onConfirm} disabled={busy}>{busy ? 'Cancelling…' : 'Confirm run cancellation'}</button>
  </dialog>
}
