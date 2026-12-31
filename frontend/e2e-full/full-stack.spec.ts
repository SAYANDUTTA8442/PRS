import { expect, test } from '@playwright/test'

// No mocks: real browser, API, PostgreSQL and Redis. Needs a migrated, seeded database.
test('books two passengers, reloads history and cancels one', async ({ page }) => {
  page.on('dialog', dialog => dialog.accept())
  await page.goto('/')
  await page.getByRole('button', { name: 'Search trains' }).click()
  await page.getByRole('button', { name: 'View coach availability' }).first().click()
  await page.getByRole('button', { name: 'Add passenger' }).click()
  await page.getByLabel('Passenger 2 name').fill('Second Traveller')
  await page.getByRole('button', { name: 'Book 2 berths' }).click()
  await expect(page.getByRole('heading', { name: /Electronic ticket · PNR \d{10}/ })).toBeVisible()
  await expect(page.getByText('Second Traveller').first()).toBeVisible()

  await page.getByRole('button', { name: 'Load journeys' }).click()
  await expect(page.getByRole('heading', { name: 'Upcoming journeys' })).toBeVisible()

  const cancelled = page.waitForResponse(r => r.request().method() === 'DELETE')
  await page.getByRole('button', { name: 'Cancel' }).first().click()
  expect((await cancelled).status()).toBe(200)
  await expect(page.getByText('CANCELLED').first()).toBeVisible()
})
