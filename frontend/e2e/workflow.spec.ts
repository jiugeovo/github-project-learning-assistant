import { expect, test } from '@playwright/test';

test('仓库、阅读建议、连续问答、刷新与导出', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', err => errors.push(err.message));
  await page.goto('/');
  await expect(page.locator('.service-pill')).toHaveText('离线样例');
  await page.getByRole('button', {name: '选择仓库', exact: true}).click();
  await page.getByLabel('GitHub 仓库地址').fill('https://github.com/dbader/schedule');
  await page.getByRole('button', { name: '载入仓库', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'dbader/schedule', exact: true })).toBeVisible();
  const reading = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/sessions'));
  await page.getByRole('button', { name: '读取整个仓库', exact: true }).click();
  expect((await reading).postDataJSON().all_files).toBe(true);
  await expect(page.getByLabel('发送消息给鉴微')).toBeEnabled();
  await expect(page.getByRole('button', { name: '整仓已读取', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: '新对话' })).toBeEnabled();
  await page.getByRole('tab', { name: '阅读路径', exact: true }).click();
  await page.getByRole('button', { name: '生成阅读路径', exact: true }).click();
  await expect(page.getByRole('button', { name: '重新生成', exact: true })).toBeEnabled();
  await expect(page.locator('.guide-steps > li').first()).toBeVisible();
  for (const question of ['Scheduler 是什么？', '它如何执行任务？']) {
    await page.getByLabel('发送消息给鉴微').fill(question);
    await page.getByRole('button', { name: '发送问题', exact: true }).click();
    await expect(page.getByLabel('发送消息给鉴微')).toBeEnabled();
    await expect(page.getByLabel('发送消息给鉴微')).toHaveValue('');
  }
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  const usage = page.locator('.assistant-message .generation-details');
  await expect(usage).toHaveCount(2);
  await usage.first().locator('summary').click();
  await expect(usage.first()).toContainText('1 次调用');
  await expect(usage.first()).toContainText('输入 未返回');
  await usage.last().locator('summary').click();
  await expect(usage.last()).toContainText('2 次调用');
  await page.reload();
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  await expect(page.locator('.assistant-message .generation-details')).toHaveCount(2);
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: '导出 Markdown 对话记录' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/learning-.+\.md$/);
  const markdown = await page.request.get(new URL(page.url()).searchParams.get('session') ? `/api/sessions/${new URL(page.url()).searchParams.get('session')}/export` : '');
  expect(await markdown.text()).toContain('Scheduler 是什么？');
  await page.screenshot({ path: 'test-results/desktop-session.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  for (const panel of ['资料', '对话', '历史']) {
    await page.getByRole('navigation', { name: '切换工作区域' }).getByRole('button', { name: panel, exact: true }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
    await page.screenshot({ path: `test-results/mobile-${panel === '资料' ? 'workspace' : panel === '对话' ? 'chat' : 'history'}.png`, fullPage: true });
  }
  expect(errors).toEqual([]);
});

test('错误显示和会话之间互不混入', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', {name: '选择仓库', exact: true}).click();
  await page.getByLabel('GitHub 仓库地址').fill('https://example.com/not-github');
  await page.getByRole('button', { name: '载入仓库', exact: true }).click();
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeVisible();
  await page.getByLabel('GitHub 仓库地址').fill('https://github.com/pypa/sampleproject');
  await page.getByRole('button', { name: '载入仓库', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'pypa/sampleproject', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '读取整个仓库', exact: true }).click();
  await expect(page.getByLabel('发送消息给鉴微')).toBeEnabled();
  await expect(page.locator('.assistant-message')).toHaveCount(0);
  await page.getByLabel('发送消息给鉴微').fill('main 入口在哪里？');
  await page.getByRole('button', { name: '发送问题', exact: true }).click();
  await expect(page.locator('.assistant-message')).toHaveCount(1);
  expect(await page.locator('.assistant-message').innerText()).not.toContain('Scheduler');
});

test('历史恢复失败任务与手动重试', async ({ page, playwright, baseURL }) => {
  const apiClient = await playwright.request.newContext({ baseURL });
  // Use the actual backend's invalid additional file request to produce a saved failure.
  const previewResponse = await apiClient.post('/api/previews', { data: { url: 'https://github.com/pypa/sampleproject' } });
  const previewTask = await previewResponse.json();
  async function finished(id: string) {
    let value;
    await expect.poll(async () => {
      value = await (await apiClient.get(`/api/tasks/${id}`)).json();
      return value.status;
    }).toMatch(/succeeded|failed|interrupted/);
    return value as { status: string; result: { session_id: string; recommended_paths: string[] } };
  }
  const preview = await finished(previewTask.id);
  const creation = await (await apiClient.post('/api/sessions', { data: { preview_id: previewTask.id, paths: preview.result.recommended_paths } })).json();
  const sid = (await finished(creation.id)).result.session_id;
  const failure = await (await apiClient.post(`/api/sessions/${sid}/files`, { data: { paths: ['absent.py'] } })).json();
  expect((await finished(failure.id)).status).toBe('failed');
  await page.goto(`/?session=${sid}`);
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByRole('button', { name: '重试', exact: true })).toBeEnabled();
  const oldRetry = await apiClient.post(`/api/tasks/${failure.id}/retry`);
  expect(oldRetry.status()).toBe(409);
  await apiClient.dispose();
});
