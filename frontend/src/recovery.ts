// Client-side record of a booking whose outcome is not yet settled. PostgreSQL is
// the source of truth; this only keeps the idempotency key so we can ask again.
// Nothing here expires by age: time passing does not tell us whether it committed.

export const RECOVERY_KEY = 'rail-prs-pending-booking-v1'

export type Recovery = {
  state: 'SUBMISSION_UNCERTAIN' | 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE' | 'UNREADABLE'
  runId: number
  key: string
  payload: string // emptied once the booking is known to exist
  fingerprint: string // '' on records written by older versions
  savedAt: number
  existingPnr?: string
  unsent?: true // memory only: never persisted successfully, never sent
}

const UNREADABLE: Recovery = { state: 'UNREADABLE', runId: 0, key: '', payload: '', fingerprint: '', savedAt: 0 }

export async function fingerprint(runId: number, payload: string): Promise<string> {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${runId}\n${payload}`))
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('')
}

function parse(raw: string): Recovery {
  try {
    const data = JSON.parse(raw)
    if (typeof data?.key !== 'string' || !data.key || !Number.isInteger(data.runId)) return UNREADABLE
    const base = {
      runId: data.runId, key: data.key,
      fingerprint: typeof data.fingerprint === 'string' ? data.fingerprint : '',
      savedAt: Number.isFinite(data.savedAt) ? data.savedAt : 0,
    }
    if (typeof data.existingPnr === 'string' && data.existingPnr) {
      return { ...base, state: 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE', payload: '', existingPnr: data.existingPnr }
    }
    // Older records have no state field.
    if (data.state !== undefined && data.state !== 'SUBMISSION_UNCERTAIN') return UNREADABLE
    if (typeof data.payload !== 'string' || !data.payload) return UNREADABLE
    JSON.parse(data.payload)
    return { ...base, state: 'SUBMISSION_UNCERTAIN', payload: data.payload }
  } catch {
    return UNREADABLE
  }
}

/** `ok: false` means storage could not be read, which is not the same as empty. */
export function readRecovery(): { ok: boolean; record: Recovery | null } {
  try {
    const raw = localStorage.getItem(RECOVERY_KEY)
    if (raw === null) return { ok: true, record: null }
    const record = parse(raw)
    // Drop passenger details an older version kept beside a confirmed booking.
    if (record.state === 'BOOKING_CONFIRMED_REFERENCE_UNAVAILABLE' && raw !== JSON.stringify(record)) persistRecovery(record)
    return { ok: true, record }
  } catch {
    return { ok: false, record: null }
  }
}

/** True only if the exact record was written and read back. */
export function persistRecovery(record: Recovery): boolean {
  try {
    const raw = JSON.stringify({ ...record, unsent: undefined })
    localStorage.setItem(RECOVERY_KEY, raw)
    return localStorage.getItem(RECOVERY_KEY) === raw
  } catch {
    return false
  }
}

/** Removes the record only if it still belongs to `key`, so one tab cannot erase another's. */
export function clearRecovery(key: string) {
  try {
    const raw = localStorage.getItem(RECOVERY_KEY)
    if (raw !== null && parse(raw).key === key) localStorage.removeItem(RECOVERY_KEY)
  } catch { /* A record that stays behind only causes a safe replay. */ }
}
