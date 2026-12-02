const { test, expect } = require('@playwright/test');

const marker = process.env.AMC_TEST_ID;
test.describe.configure({ mode: 'serial' });
test.skip(!marker, 'Seed the AMC fixture and set AMC_TEST_ID before running this scenario.');

test('five independent agent runs, escaped timeline and acknowledgement', async ({ page }) => {
  await page.goto('/ui/agents');
  await page.getByLabel('Project', { exact: true }).fill(marker);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  const rows = page.locator('#agent-runs tbody tr[data-run-id]');
  await expect(rows).toHaveCount(5);
  for (const session of await page.locator('tr[data-session-id] button').all()) await session.click();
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
  await page.route('**/api/agents/counts?amc=true', route => route.abort());
  await expect(page.getByText('Connection unavailable. Showing the last successful update.')).toBeVisible();
  await expect(rows).toHaveCount(5);
  await page.unroute('**/api/agents/counts?amc=true');
  await expect(page.getByText('Connection unavailable. Showing the last successful update.'))
    .toBeHidden({ timeout: 15000 });
});

test('one expandable row per session by default', async ({ page, request }) => {
  const sessionId = marker + ':s:0';
  const runId = marker + ':r:follow-up';
  const response = await request.post('/api/agents/events', { data: {
    schemaVersion: 1, eventId: sessionId + ':follow-up', sessionId, runId, sequence: 9,
    timestamp: new Date().toISOString(), eventType: 'TASK_START', payload: { prompt: 'Follow-up question' },
  }});
  expect(response.ok()).toBeTruthy();
  // Finish the fixture so the later global-clear case can remove it.
  const stop = await request.post('/api/agents/events', { data: {
    schemaVersion: 1, eventId: sessionId + ':follow-up-stop', sessionId, runId, sequence: 10,
    timestamp: new Date().toISOString(), eventType: 'TASK_STOPPED', payload: {},
  }});
  expect(stop.ok()).toBeTruthy();
  const url = '/api/agents/runs?amc=true&bySession=true&size=1&sort=startedAt&direction=desc&project=' + marker;
  const firstPage = await (await request.get(url)).json();
  expect(firstPage.hasMore).toBe(true);
  expect(firstPage.items.map(item => item.sessionId)).toEqual([sessionId]);
  expect(firstPage.items[0].runs.map(run => run.runId)).toEqual([runId, marker + ':r:0']);
  expect((await (await request.get(url + '&page=1')).json()).items[0].sessionId).not.toBe(sessionId);

  await page.goto('/ui/agents');
  await page.getByLabel('Project', { exact: true }).fill(marker);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  const headers = page.locator('tr[data-session-id]');
  const toggle = page.locator(`tr[data-session-id="${sessionId}"] button`);
  const followUp = page.locator(`tr[data-run-id="${runId}"]`);
  const original = page.locator(`tr[data-run-id="${marker}:r:0"]`);
  await expect(headers).toHaveCount(5);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(followUp).toBeHidden();
  await toggle.press('Enter');
  await expect(followUp).toBeVisible();
  await expect(original).toBeVisible();
  await page.waitForResponse(result => result.url().includes('/api/agents/runs?'));
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(original).toBeVisible();
  await expect(page.locator('tr[data-run-id]:visible')).toHaveCount(2);
  await toggle.press('Space');
  await expect(original).toBeHidden();
});

test('project groups and result expansion survive polling and paging', async ({ page, request }) => {
  const project = marker + '-groups';
  const seed = async (index, workspaceId) => {
    const sessionId = project + ':s:' + index;
    const runId = project + ':r:' + index;
    const send = async (sequence, eventType, payload) => {
      const response = await request.post('/api/agents/events', { data: {
        schemaVersion: 1, eventId: sessionId + ':' + sequence, sessionId, sequence,
        timestamp: new Date().toISOString(), eventType, payload,
        ...(sequence === 1 ? {} : { runId }),
      }});
      expect(response.status()).toBe(200);
    };
    await send(1, 'SESSION_START', { agentType: 'fixture', project, workspaceId, heartbeatSupported: false });
    await send(2, 'TASK_START', {});
    await send(3, 'TASK_COMPLETE', {
      summary: Array.from({ length: 20 }, (_, line) => `Summary ${index} line ${line}`).join('\n'),
      nextAction: Array.from({ length: 20 }, (_, line) => `Next action ${index} line ${line}`).join('\n'),
      resumeContext: 'Continue review',
    });
  };
  await Promise.all([seed(0, project + '-a'), seed(1, project + '-a'), seed(2, project + '-b')]);
  await page.route('**/api/agents/runs?*', route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('grouped') === 'true') url.searchParams.set('size', '1');
    return route.continue({ url: url.toString() });
  });
  await page.goto('/ui/agents');
  await page.getByLabel('Project', { exact: true }).fill(project);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await page.getByRole('button', { name: 'Group by project' }).click();
  const group = page.getByRole('button', { name: project, exact: true });
  const row = index => page.locator(`tr[data-run-id="${project}:r:${index}"]`);
  const result = index => row(index).locator('.agent-result');
  await expect(group).toBeVisible();
  for (const session of await page.locator('tr[data-session-id] button').all()) await session.click();
  await expect(result(0)).toBeVisible();
  const firstHeight = await result(0).evaluate(node => node.clientHeight);
  expect(firstHeight).toBeLessThanOrEqual(100);
  await row(0).getByRole('button', { name: 'Expand result' }).press('Enter');
  await expect(row(0).getByRole('button', { name: 'Collapse result' })).toHaveAttribute('aria-expanded', 'true');
  expect(await result(0).evaluate(node => node.clientHeight)).toBeGreaterThan(firstHeight);
  await expect(result(0)).toContainText('Next action 0 line 19');
  await expect(row(1).getByRole('button', { name: 'Expand result' })).toHaveAttribute('aria-expanded', 'false');
  await row(1).getByRole('button', { name: 'Expand result' }).press('Space');
  await row(0).getByRole('button', { name: 'Collapse result' }).press('Space');
  await expect(row(0).getByRole('button', { name: 'Expand result' })).toHaveAttribute('aria-expanded', 'false');
  const poll = () => page.waitForResponse(response => response.url().includes('/api/agents/runs?'));
  await row(1).getByRole('button', { name: 'Collapse result' }).focus();
  await poll();
  await expect(row(1).getByRole('button', { name: 'Collapse result' })).toBeFocused();

  await group.press('Enter');
  await expect(group).toHaveAttribute('aria-expanded', 'false');
  await expect(row(1)).toBeHidden();
  await poll();
  await expect(row(1)).toBeHidden();
  await page.getByLabel('Sort by').selectOption('startedAt');
  await page.getByLabel('Direction').selectOption('asc');
  await expect(group).toHaveAttribute('aria-expanded', 'false');
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.locator(`tr[data-session-id="${project}:s:2"]`)).toBeVisible();
  await page.getByRole('button', { name: 'Previous' }).click();
  await expect(group).toHaveAttribute('aria-expanded', 'false');
  await expect(row(1)).toBeHidden();
  await group.press('Space');
  await expect(row(1).getByRole('button', { name: 'Collapse result' })).toBeVisible();
  await expect(row(1).getByText('Timeline', { exact: true })).toBeVisible();
  await expect(row(1).getByRole('button', { name: 'Acknowledge' })).toBeVisible();
  await expect(row(1).getByRole('button', { name: 'Copy Resume Context' })).toBeVisible();
});

test('clear all previews globally, cancels and retries the same confirmation', async ({ page }) => {
  await page.goto('/ui/agents');
  await page.getByLabel('Project', { exact: true }).fill(marker);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  const rows = page.locator('#agent-runs tbody tr[data-run-id]');
  await expect(rows).toHaveCount(6);
  const clear = page.getByRole('button', { name: 'Clear all' });
  const dialog = page.getByRole('dialog');
  await clear.click();
  await expect(dialog).toContainText(/Clear \d+ completed runs from AMC across all projects and pages/);
  expect(Number((await dialog.textContent()).match(/Clear (\d+)/)[1])).toBeGreaterThan(5);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(rows).toHaveCount(6);

  let failedUrl;
  await page.route('**/api/agents/clear/*', async route => {
    if (route.request().url().endsWith('/preview')) return route.continue();
    if (failedUrl) return route.continue();
    failedUrl = route.request().url();
    await route.fulfill({ status: 503, body: '' });
  });
  await clear.click();
  await dialog.getByRole('button', { name: 'Clear completed runs' }).click();
  await expect(page.getByText('Could not clear completed runs. Try again.')).toBeVisible();
  await expect(rows).toHaveCount(6);
  await clear.click();
  const confirmed = page.waitForResponse(response => response.url() === failedUrl && response.ok());
  await dialog.getByRole('button', { name: 'Clear completed runs' }).click();
  await confirmed;
  await expect(rows).toHaveCount(0);
  await page.reload();
  await page.getByLabel('Project', { exact: true }).fill(marker);
  await page.getByRole('button', { name: 'Filter', exact: true }).click();
  await expect(page.getByText('No runs match these filters.')).toBeVisible();
});
