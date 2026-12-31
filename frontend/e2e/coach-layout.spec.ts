import { expect, test, type Page } from '@playwright/test'
import { adminRun, signIn, stubApi } from './fixtures'

const coach = (id: number, runId: number, number: string, classCode: string, types: string[]) => ({
  run_coach_id: id, run_id: runId, coach_number: number, class_code: classCode, berth_count: types.length,
  berths: types.map((berth_type, i) => ({ run_berth_id: id * 100 + i, berth_number: i + 1, berth_type })),
})
const card = (page: Page, number: string) => page.locator('.coach-card').filter({ has: page.getByText(number, { exact: true }) })
const layout = (page: Page, number: string) => card(page, number).getByLabel('Berth layout (comma-separated types)')
const save = (page: Page, number: string) => card(page, number).getByRole('button', { name: 'Generate / replace layout' }).click()

async function open(page: Page) {
  const calls = await stubApi(page, {
    'GET /admin/runs': route => route.fulfill({ json: [adminRun(42, 'Alpha'), adminRun(43, 'Bravo')] }),
    'GET /admin/runs/42/coaches': route => route.fulfill({ json: [
      coach(11, 42, 'S1', 'SL', ['LB', 'UB']), coach(12, 42, 'B1', '3A', ['SL', 'SU']),
    ] }),
    'GET /admin/runs/43/coaches': route => route.fulfill({ json: [coach(21, 43, 'S1', 'SL', ['MB'])] }),
    'POST /admin/runs/42/coaches': route => route.fulfill({ status: 201, json: coach(13, 42, 'A1', '2A', []) }),
    'PUT /admin/coaches/11/berths': (route, call) =>
      route.fulfill({ json: coach(11, 42, 'S1', 'SL', JSON.parse(call.body!).berth_types) }),
  })
  await page.goto('/admin/login')
  await signIn(page)
  await expect(layout(page, 'S1')).toBeVisible()
  return calls
}

test('saved layouts load, and editing or saving one coach leaves the other alone', async ({ page }) => {
  const calls = await open(page)
  await expect(layout(page, 'S1')).toHaveValue('LB,UB')
  await expect(layout(page, 'B1')).toHaveValue('SL,SU')

  await layout(page, 'S1').fill('LB,MB,UB')
  await expect(layout(page, 'B1')).toHaveValue('SL,SU')
  await layout(page, 'B1').fill('SU,SL')

  page.once('dialog', dialog => dialog.accept())
  await save(page, 'S1')
  await expect(card(page, 'S1')).toContainText('1:LB · 2:MB · 3:UB')
  await expect(layout(page, 'B1')).toHaveValue('SU,SL') // still an unsaved draft
  await expect(card(page, 'B1')).toContainText('UNSAVED CHANGES')
  expect(calls.filter(call => call.method === 'PUT').map(call => call.path)).toEqual(['/admin/coaches/11/berths'])
})

test('replacing a saved layout needs confirmation', async ({ page }) => {
  const calls = await open(page)
  await layout(page, 'S1').fill('UB')
  page.once('dialog', dialog => { expect(dialog.message()).toContain('Replace the existing berth inventory'); void dialog.dismiss() })
  await save(page, 'S1')
  await expect(card(page, 'S1')).toContainText('UNSAVED CHANGES')
  expect(calls.filter(call => call.method === 'PUT')).toHaveLength(0)

  page.once('dialog', dialog => dialog.accept())
  await save(page, 'S1')
  await expect(card(page, 'S1')).not.toContainText('UNSAVED CHANGES')
  expect(JSON.parse(calls.find(call => call.method === 'PUT')!.body!)).toEqual({ berth_types: ['UB'] })
})

test('switching runs discards drafts and loads that run’s saved layout', async ({ page }) => {
  await open(page)
  await layout(page, 'S1').fill('SU,SU,SU')
  await page.getByLabel('Train run').selectOption('43')
  await expect(layout(page, 'S1')).toHaveValue('MB')
  await expect(card(page, 'B1')).toHaveCount(0)
  await page.getByLabel('Train run').selectOption('42')
  await expect(layout(page, 'S1')).toHaveValue('LB,UB')
  await expect(card(page, 'S1')).not.toContainText('UNSAVED CHANGES')
})

test('a new coach shows its class default as an unsaved draft', async ({ page }) => {
  await open(page)
  await page.getByLabel('Coach number').fill('A1')
  await page.getByLabel('Class code').selectOption('2A')
  await page.getByRole('button', { name: 'Add coach' }).click()
  await expect(layout(page, 'A1')).toHaveValue('LB,UB,LB,UB,SL,SU')
  await expect(card(page, 'A1')).toContainText('DEFAULT LAYOUT — NOT YET SAVED')
  await expect(card(page, 'A1')).toContainText('No berth layout generated yet.')
})
