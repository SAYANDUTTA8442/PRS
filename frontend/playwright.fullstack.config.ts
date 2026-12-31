import { defineConfig, devices } from '@playwright/test'
import { requireTestDatabase } from './e2e-full/testDatabase'

// Checked before any server starts. The API below is always given this database.
const database = requireTestDatabase()

export default defineConfig({
  testDir: './e2e-full',
  reporter: 'list',
  use: { baseURL: 'http://localhost:5173', trace: 'retain-on-failure', ...devices['Desktop Chrome'] },
  webServer: [
    { command: 'python -m uvicorn app.main:app --port 8000', cwd: '../backend', url: 'http://localhost:8000/health/ready', timeout: 30_000,
      // Never reuse a running API: it could be connected to the demo database.
      reuseExistingServer: false, env: { DATABASE_URL: database } },
    { command: 'npm run dev -- --port 5173 --strictPort', url: 'http://localhost:5173', timeout: 30_000,
      // Keep the browser on the API started above, whatever a local .env says.
      reuseExistingServer: false, env: { VITE_API_BASE_URL: 'http://localhost:8000' } },
  ],
})
