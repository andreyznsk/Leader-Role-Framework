const { test, expect } = require('@playwright/test');

const marker = process.env.AMC_TEST_ID;
test.skip(!marker, 'Seed the AMC fixture and set AMC_TEST_ID before running this scenario.');

test('five independent agent runs, escaped timeline and acknowledgement', async ({ page }) => {
  await page.goto('/ui/agents');
  await page.getByLabel('Project').fill(marker);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  const rows = page.locator('#agent-runs tbody tr');
  await expect(rows).toHaveCount(5);
  const completed = page.locator(`tr[data-run-id="${marker}:r:0"]`);
  await expect(completed).toContainText('COMPLETED');
  await expect(completed).toContainText('<img src=x onerror=alert(1)>');
  await expect(completed.locator('img')).toHaveCount(0);
  await completed.getByText('Timeline', { exact: true }).click();
  await expect(completed).toContainText('TASK_COMPLETE');
  await expect(completed.getByRole('button', { name: 'Copy Resume Context' })).toBeVisible();
  await completed.getByRole('button', { name: 'Acknowledge', exact: true }).click();
  await expect(completed).toContainText('Acknowledged');
  await expect(completed).toContainText('Build passed');
  await expect(page.getByText('Outcome unknown', { exact: true })).toHaveCount(2);
  await page.route('**/api/agents/counts', route => route.abort());
  await expect(page.getByText('Connection unavailable. Showing the last successful update.')).toBeVisible();
  await expect(rows).toHaveCount(5);
  await page.unroute('**/api/agents/counts');
  await expect(page.getByText('Connection unavailable. Showing the last successful update.'))
    .toBeHidden({ timeout: 15000 });
});
