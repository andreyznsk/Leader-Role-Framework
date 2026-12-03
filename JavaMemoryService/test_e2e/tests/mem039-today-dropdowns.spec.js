const { test, expect } = require('@playwright/test');

test.describe('MEM-039 inline choices', () => {
  let task;
  test.beforeEach(async ({ request }) => {
    const response = await request.post('/api/tasks', { data: {
      title: 'MEM039 dropdown test', date: new Date().toISOString().slice(0, 10), priority: 'LOW', source: 'MANUAL'
    }});
    expect(response.ok()).toBeTruthy();
    task = await response.json();
  });
  test.afterEach(async ({ request }) => { if (task) await request.delete(`/api/tasks/${task.id}`); });

  test('direct changes, dismissals, persistence and failure retry', async ({ page }) => {
    const url = '/ui/today?sortBy=title&sortDir=asc';
    await page.goto(url);
    const row = page.locator(`.task-row[data-id="${task.id}"]`);
    const priority = row.locator('button[aria-haspopup="menu"]').first();
    const status = row.locator('button[aria-haspopup="menu"]').last();
    const changes = [];
    page.on('request', req => { if (req.url().includes(`/api/tasks/${task.id}`) && ['PUT', 'PATCH', 'POST'].includes(req.method())) changes.push(req); });
    await priority.click();
    await expect(page.getByRole('menuitemradio', { name: /LOW/ })).toHaveAttribute('aria-checked', 'true');
    await page.keyboard.press('Escape');
    await expect(priority).toBeFocused();
    await priority.click();
    await page.getByRole('menuitemradio', { name: /LOW/ }).click();
    await status.click();
    await page.locator('body').click({ position: { x: 1, y: 1 } });
    expect(changes).toHaveLength(0);
    await priority.click();
    await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /CRITICAL/ }).click()]);
    await expect(page).toHaveURL(/sortBy=title&sortDir=asc/);
    await expect(row.locator('button[title="Приоритет: CRITICAL"]')).toBeVisible();
    expect(changes[0].postDataJSON().priority).toBe('CRITICAL');
    await status.click();
    await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /IN_PROGRESS/ }).click()]);
    await expect(row).toContainText('IN_PROGRESS');
    expect(changes[1].postDataJSON().status).toBe('IN_PROGRESS');
    await page.reload();
    await expect(row).toContainText('IN_PROGRESS');
    await expect(row.locator('button[title="Приоритет: CRITICAL"]')).toBeVisible();
    await page.route(`**/api/tasks/${task.id}/status`, route => route.fulfill({ status: 500, body: 'error' }));
    await status.click();
    await page.getByRole('menuitemradio', { name: /BLOCKED/ }).click();
    await expect(page.getByRole('alert')).toContainText('Не удалось');
    await expect(row).toContainText('IN_PROGRESS');
    await page.unroute(`**/api/tasks/${task.id}/status`);
    await status.click();
    await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /BLOCKED/ }).click()]);
    await expect(row).toContainText('BLOCKED');
  });

  test('DONE confirmation, reopening, checkbox and delegation guard', async ({ page }) => {
    await page.goto('/ui/today');
    const row = page.locator(`.task-row[data-id="${task.id}"]`);
    const status = row.locator('button[aria-haspopup="menu"]').last();
    await status.click();
    await page.getByRole('menuitemradio', { name: /DELEGATED/ }).click();
    await expect(page.getByRole('alert')).toContainText('исполнителя');
    page.once('dialog', dialog => dialog.dismiss());
    await status.click();
    await page.getByRole('menuitemradio', { name: /DONE/ }).click();
    await expect(row).toContainText('TODO');
    page.once('dialog', dialog => dialog.accept());
    await status.click();
    await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /DONE/ }).click()]);
    await page.goto('/ui/today?status=DONE');
    await expect(row).toContainText('DONE');
    await status.click();
    await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /TODO/ }).click()]);
    await page.goto('/ui/today');
    await expect(row).toContainText('TODO');
    page.once('dialog', dialog => dialog.accept());
    await Promise.all([page.waitForNavigation(), row.locator('button[title="Выполнено"]').click()]);
    await page.goto('/ui/today?status=DONE');
    await expect(row).toContainText('DONE');
  });
  test('delegation with assignee preserves assignment and timeline', async ({ page, request }) => {
    const suffix = Date.now();
    const created = await request.post('/api/people', { data: {
      fullName: `MEM039 Person ${suffix}`, login: `mem039_${suffix}`, email: `mem039-${suffix}@example.com`, domain: 'Test'
    }});
    expect(created.ok()).toBeTruthy();
    const person = await created.json();
    try {
      expect((await request.put(`/api/tasks/${task.id}`, { data: { assignedPersonId: person.id } })).ok()).toBeTruthy();
      await page.goto('/ui/today');
      const row = page.locator(`.task-row[data-id="${task.id}"]`);
      await row.locator('button[aria-haspopup="menu"]').first().click();
      await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /CRITICAL/ }).click()]);
      await row.locator('button[aria-haspopup="menu"]').last().click();
      await Promise.all([page.waitForNavigation(), page.getByRole('menuitemradio', { name: /DELEGATED/ }).click()]);
      await expect(row).toContainText('DELEGATED');
      const updated = await (await request.get(`/api/tasks/${task.id}`)).json();
      expect(updated.assignedPersonId).toBe(person.id);
      const timeline = await (await request.get(`/api/tasks/${task.id}/timeline`)).json();
      expect(timeline.map(event => event.eventType)).toEqual(expect.arrayContaining(['PRIORITY_CHANGED', 'STATUS_CHANGED']));
    } finally {
      await request.delete(`/api/tasks/${task.id}`);
      task = null;
      await request.delete(`/api/people/${person.id}`);
    }
  });

  test('keyboard navigation and menu stays within viewport', async ({ page }) => {
    await page.setViewportSize({ width: 600, height: 600 });
    await page.goto('/ui/today');
    const row = page.locator(`.task-row[data-id="${task.id}"]`);
    const trigger = row.locator('button[aria-haspopup="menu"]').first();
    await trigger.focus();
    await page.keyboard.press('Enter');
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    const box = await menu.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(600);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height).toBeLessThanOrEqual(600);
    await page.keyboard.press('ArrowDown');
    await expect(page.getByRole('menuitemradio', { name: /NORMAL/ })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(trigger).toBeFocused();
    await expect(menu).toHaveCount(0);
  });

});
