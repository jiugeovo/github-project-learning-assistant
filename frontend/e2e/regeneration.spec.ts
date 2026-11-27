import { expect, test } from '@playwright/test';
import type { APIRequestContext } from '@playwright/test';
import type { SessionDetail, Task } from '../src/types';

async function finished(api: APIRequestContext, task: Task) {
  let current: Task = task;
  await expect.poll(async () => {
    current = await (await api.get(`/api/tasks/${task.id}`)).json();
    return current.status;
  }).toMatch(/succeeded|failed|interrupted/);
  expect(current.status).toBe('succeeded');
  return current;
}

async function sessionWithAnswer(api: APIRequestContext) {
  // Fail closed if someone points the suite at their live, paid-model service.
  expect((await (await api.get('/api/health')).json()).mode).toBe('offline');
  const previewTask = await (await api.post('/api/previews', { data: { url: 'https://github.com/dbader/schedule' } })).json();
  const preview = await finished(api, previewTask);
  const creation = await (await api.post('/api/sessions', {
    data: { preview_id: preview.id, paths: preview.result!.recommended_paths },
  })).json();
  const sid = (await finished(api, creation)).result!.session_id!;
  const task = await (await api.post(`/api/sessions/${sid}/messages`, { data: { question: 'Scheduler.every 如何创建任务？' } })).json();
  await finished(api, task);
  return sid;
}

test('重新生成保留版本、草稿和引用，刷新恢复，旧版不改变导出与追问', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const sid = await sessionWithAnswer(page.request);
  await page.goto(`/?session=${sid}`);
  const answer = page.locator('.assistant-message').last();
  const originalContent = await answer.locator('.markdown').innerText();
  const originalSources = await answer.locator('.message-sources').innerText();
  await expect(answer.locator('.answer-version-label')).toHaveText('第 1 / 1 版 · 最新');
  await page.getByLabel('发送消息给鉴微').fill('这个草稿不应被重新生成清空');
  let requests = 0;
  await page.route('**/regenerate', async (route) => {
    requests++;
    await route.continue();
  });
  // Two immediate clicks exercise the same client-side in-flight lock.
  await page.getByRole('button', { name: '重新生成回答', exact: true }).evaluate((button: HTMLButtonElement) => {
    button.click(); button.click();
  });
  await expect(answer.locator('.answer-version-label')).toHaveText('第 2 / 2 版 · 最新');
  expect(requests).toBe(1);
  await expect(page.locator('.user-message')).toHaveCount(1);
  await expect(page.locator('.assistant-message')).toHaveCount(1);
  await expect(page.getByLabel('发送消息给鉴微')).toHaveValue('这个草稿不应被重新生成清空');
  await answer.getByRole('button', { name: '查看上一版回答' }).click();
  await expect(answer.locator('.answer-version-label')).toHaveText('第 1 / 2 版 · 历史');
  await expect(answer.locator('.markdown')).toHaveText(originalContent, { useInnerText: true });
  await expect(answer.locator('.message-sources')).toHaveText(originalSources, { useInnerText: true });
  await expect(answer.getByRole('button', { name: '查看上一版回答' })).toBeDisabled();
  const exported = await (await page.request.get(`/api/sessions/${sid}/export`)).text();
  expect(exported).toContain('回答（第 2 版，最新）');
  expect(exported).not.toContain('回答（第 1 版');
  await page.reload();
  await expect(answer.locator('.answer-version-label')).toHaveText('第 2 / 2 版 · 最新');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('navigation', { name: '切换工作区域' }).getByRole('button', { name: '对话', exact: true }).click();
  await expect(answer.getByRole('button', { name: '重新生成回答' })).toBeVisible();
  await answer.getByRole('button', { name: '查看上一版回答' }).click();
  await expect(answer.locator('.answer-version-label')).toHaveText('第 1 / 2 版 · 历史');
  for (const control of await answer.locator('.answer-actions button').all()) {
    const box = await control.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(391);
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({ path: 'test-results/regeneration-mobile.png', fullPage: true });
  await page.getByLabel('发送消息给鉴微').fill('它如何执行任务？');
  await page.getByRole('button', { name: '发送问题', exact: true }).click();
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  await expect(page.getByRole('button', { name: '重新生成回答', exact: true })).toHaveCount(1);
  await expect(page.locator('.assistant-message').first().getByRole('button', { name: '重新生成回答' })).toHaveCount(0);
  await expect(page.locator('.assistant-message').first().getByRole('button', { name: '查看下一版回答' })).toBeEnabled();
  expect(errors).toEqual([]);
});

test('切换版本时正文和源码出处一起切换，查看旧版不发起写请求', async ({ page }) => {
  const sid = await sessionWithAnswer(page.request);
  const detail: SessionDetail = await (await page.request.get(`/api/sessions/${sid}`)).json();
  const answer = detail.messages.at(-1)!;
  const old = { version: 1, content: '旧版：查看第一行 [C1]。', created_at: answer.created_at,
    citations: [{ id: 'C1', path: 'old.py', start_line: 1, end_line: 2, url: '' }] };
  const latest = { version: 2, content: '新版：查看另一处源码 [C2]。', created_at: answer.created_at,
    citations: [{ id: 'C2', path: 'new.py', start_line: 8, end_line: 10, url: '' }] };
  Object.assign(answer, latest, { versions: [old, latest] });
  // UI fixture only: the real persistence/grounding behavior is covered separately.
  await page.route(`**/api/sessions/${sid}`, (route) => route.fulfill({ json: detail }));
  let writes = 0;
  page.on('request', (request) => { if (request.method() === 'POST') writes++; });
  await page.goto(`/?session=${sid}`);
  const card = page.locator('.assistant-message');
  await expect(card.locator('.markdown')).toHaveText(latest.content);
  await expect(card.locator('.message-sources')).toContainText('new.py');
  await card.getByRole('button', { name: '查看上一版回答' }).focus();
  await page.keyboard.press('Enter');
  await expect(card.locator('.markdown')).toHaveText(old.content);
  await expect(card.locator('.message-sources')).toContainText('old.py');
  await expect(card.locator('.message-sources')).not.toContainText('new.py');
  await card.getByRole('button', { name: '查看下一版回答' }).focus();
  await page.keyboard.press('Enter');
  await expect(card.locator('.markdown')).toHaveText(latest.content);
  await expect(card.locator('.message-sources')).toContainText('new.py');
  await page.screenshot({ path: 'test-results/regeneration-desktop.png', fullPage: true });
  expect(writes).toBe(0);
});

test('重新生成请求失败保留旧回答，可手动再次生成', async ({ page }) => {
  const sid = await sessionWithAnswer(page.request);
  await page.goto(`/?session=${sid}`);
  const answer = page.locator('.assistant-message');
  await expect(answer.locator('.answer-version-label')).toHaveText('第 1 / 1 版 · 最新');
  const content = await answer.locator('.markdown').innerText();
  await page.route('**/regenerate', (route) => route.fulfill({ status: 503,
    json: { error: { code: 'test_unavailable', message: '测试：暂时无法生成，请重试。' } },
  }));
  await page.getByRole('button', { name: '重新生成回答', exact: true }).click();
  await expect(page.getByText('测试：暂时无法生成，请重试。', { exact: true }).first()).toBeVisible();
  await expect(answer.locator('.markdown')).toHaveText(content, { useInnerText: true });
  await expect(answer.locator('.answer-version-label')).toHaveText('第 1 / 1 版 · 最新');
  await page.unroute('**/regenerate');
  await page.getByRole('button', { name: '重新生成回答', exact: true }).click();
  await expect(answer.locator('.answer-version-label')).toHaveText('第 2 / 2 版 · 最新');
});
