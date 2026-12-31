// The administrator token lives in sessionStorage: it survives a page refresh
// and is discarded when the tab closes. The server remains the authority; a
// restored token is only trusted after GET /api/v1/admin/me accepts it.

const KEY = 'rail-prs-admin-session'

export type AdminSession = { token: string; expiresAt: number }

export function readAdminSession(): AdminSession | null {
  try {
    const data = JSON.parse(sessionStorage.getItem(KEY) || 'null')
    return typeof data?.token === 'string' && data.token && Number.isFinite(data.expiresAt)
      ? { token: data.token, expiresAt: data.expiresAt }
      : null
  } catch { return null }
}

export function saveAdminSession(session: AdminSession) {
  // If storage is blocked the session still works until the page is reloaded.
  try { sessionStorage.setItem(KEY, JSON.stringify(session)) } catch { /* memory only */ }
}

export function clearAdminSession() {
  try { sessionStorage.removeItem(KEY) } catch { /* nothing stored */ }
}
