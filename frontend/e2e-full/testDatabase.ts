// The full-stack specs create stations, runs and bookings and cancel them. They must
// only ever reach a disposable database, chosen explicitly: never DATABASE_URL or .env.
const HELP = 'Set TEST_DATABASE_URL to a disposable PostgreSQL database whose name ends in _test, for example '
  + 'postgresql+psycopg://USER:PASSWORD@localhost:5432/railprs_e2e_test. See "Full-stack browser tests" in README.md.'

export function requireTestDatabase(): string {
  // The URL is never echoed: it holds a password.
  const refuse = (reason: string): never => { throw new Error(`Refusing to run full-stack tests: ${reason}. ${HELP}`) }
  const value = process.env.TEST_DATABASE_URL ?? ''
  if (!value) return refuse('TEST_DATABASE_URL is not set')
  let url: URL
  try { url = new URL(value) } catch { return refuse('TEST_DATABASE_URL is not a valid URL') }
  if (!/^postgresql(\+psycopg)?:$/.test(url.protocol)) return refuse('TEST_DATABASE_URL is not a PostgreSQL URL')
  // A query string such as ?dbname=railprs would override the name checked below.
  if (url.search || url.hash) return refuse('TEST_DATABASE_URL must not have a query string or fragment')
  if (!/^\/[A-Za-z0-9_-]+_test$/.test(url.pathname)) return refuse('the database name does not end in _test')
  return value
}
