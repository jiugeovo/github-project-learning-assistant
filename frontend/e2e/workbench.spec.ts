import { expect, test } from '@playwright/test';
import type { APIRequestContext, Page } from '@playwright/test';
import type { SessionDetail, Task } from '../src/types';

async function finished(api: APIRequestContext, task: Task) {
  let result = task;
  await expect.poll(async () => {
    result = await (await api.get(`/api/tasks/${task.id}`)).json();
    return result.status;
  }).toBe('succeeded');
  return result;
}
async function create(api: APIRequestContext, name = 'dbader/schedule') {
  expect((await (await api.get('/api/health')).json()).mode).toBe('offline');
  const preview = await finished(api, await (await api.post('/api/previews', { data: { url: `https://github.com/${name}` } })).json());
  const task = await finished(api, await (await api.post('/api/sessions', { data: { preview_id: preview.id, paths: preview.result!.recommended_paths } })).json());
  return task.result!.session_id!;
}
async function learning(page: Page, sid: string) {
  return (await (await page.request.get(`/api/sessions/${sid}`)).json() as SessionDetail).learning!;
}

test('源码快照、引用高亮、选中代码草稿、阅读位置和手机布局', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const sid = await create(page.request);
  await finished(page.request, await (await page.request.post(`/api/sessions/${sid}/messages`, { data: { question: 'Scheduler.every 如何创建任务？' } })).json());
  const detail: SessionDetail = await (await page.request.get(`/api/sessions/${sid}`)).json();
  const citation = detail.messages.at(-1)!.citations[0];
  await page.goto(`/?session=${sid}`);
  await page.getByLabel('向当前仓库提问').fill('先保留我的问题');
  await page.locator('.assistant-message .source-link').first().click();
  const reader = page.getByRole('region', { name: '源码阅读', exact: true });
  await expect(reader.getByLabel('选择源码文件')).toHaveValue(citation.path);
  await expect(reader.locator(`[data-line="${citation.start_line}"]`)).toHaveClass(/highlighted/);
  await expect(reader).toContainText(detail.repo.commit.slice(0, 8));
  await reader.getByLabel('选择源码文件').selectOption('schedule/__init__.py');
  await reader.getByRole('button', { name: '选择第 4 行', exact: true }).click();
  await reader.getByRole('button', { name: '选择第 6 行', exact: true }).click({ modifiers: ['Shift'] });
  await expect(reader.locator('.highlighted')).toHaveCount(3);
  await reader.locator('.source-lines').evaluate(element => {
    const start = element.querySelector('[data-line="4"] code')!.firstChild!;
    const end = element.querySelector('[data-line="6"] code')!.firstChild!;
    const range = document.createRange(); range.setStart(start, 0); range.setEnd(end, end.textContent!.length);
    window.getSelection()!.removeAllRanges(); window.getSelection()!.addRange(range);
  });
  await reader.locator('.source-lines').dispatchEvent('pointerup');
  await expect(reader).toContainText('已选 L4–L6');
  await reader.getByRole('button', { name: '用选中代码提问' }).click();
  await expect(page.getByLabel('向当前仓库提问')).toHaveValue(/先保留我的问题[\s\S]*schedule\/__init__.py.*L4–L6[\s\S]*self.interval/);
  await expect(page.locator('.user-message')).toHaveCount(1);
  await expect.poll(async () => (await learning(page, sid)).current_path).toBe('schedule/__init__.py');
  await expect.poll(async () => (await learning(page, sid)).current_line).toBe(4);
  await page.getByRole('button', { name: '查看归档', exact: true }).click();
  await expect(page.getByLabel('向当前仓库提问')).toHaveValue(/先保留我的问题/);
  await expect(reader.getByLabel('选择源码文件')).toHaveValue('schedule/__init__.py');
  await page.reload();
  await expect(reader.getByLabel('选择源码文件')).toHaveValue('schedule/__init__.py');
  await expect(reader.locator('[data-line="4"]')).toHaveClass(/highlighted/);
  await reader.locator('.source-lines').evaluate(element => {element.scrollTop = 600;});
  await page.locator('.assistant-message .source-link').first().click();
  await expect(reader.locator(`[data-line="${citation.start_line}"]`)).toHaveClass(/highlighted/);
  await page.screenshot({ path: 'test-results/workbench-desktop.png' });
  await page.setViewportSize({ width: 320, height: 700 });
  await expect(reader).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({ path: 'test-results/workbench-mobile.png' });
  expect(errors).toEqual([]);
});

test('学习进度、名称、笔记导出、归档恢复、删除确认和会话隔离', async ({ page }) => {
  const sid = await create(page.request);
  const other = await create(page.request, 'pypa/sampleproject');
  await finished(page.request, await (await page.request.post(`/api/sessions/${sid}/guide`, { data: {} })).json());
  await page.goto(`/?session=${sid}`);
  await page.getByLabel('标记完成步骤 1').check();
  await expect.poll(async () => (await learning(page, sid)).completed).toEqual([0]);
  await page.getByRole('tab', { name: '源码阅读', exact: true }).click();
  await page.getByLabel('选择源码文件').selectOption('schedule/__init__.py');
  await expect.poll(async () => (await learning(page, sid)).current_path).toBe('schedule/__init__.py');
  const panel = page.locator('.learning-panel');
  if (await panel.getAttribute('open') === null) await panel.locator('summary').click();
  await panel.getByLabel('会话名称').fill('我的调度器阅读');
  await panel.getByRole('button', { name: '保存名称' }).click();
  await expect(panel.getByRole('status')).toHaveText('学习记录已保存。');
  await panel.getByLabel('学习笔记').fill('任务保存到当前调度器的 jobs 列表。');
  await panel.getByRole('button', { name: '保存笔记' }).click();
  await expect(panel.locator('.learning-note')).toContainText('schedule/__init__.py');
  await expect(panel.locator('.learning-note')).toContainText('jobs 列表');
  const exported = await (await page.request.get(`/api/sessions/${sid}/export`)).text();
  expect(exported).toContain('我的调度器阅读');
  expect(exported).toContain('阅读状态：已完成');
  expect(exported).toContain('任务保存到当前调度器的 jobs 列表。');
  await panel.getByRole('button', { name: '归档会话', exact: true }).click();
  await expect.poll(async () => (await learning(page, sid)).archived).toBe(true);
  await expect(page.locator('.history-item').filter({ hasText: '我的调度器阅读' })).toHaveCount(0);
  await page.getByRole('button', { name: '查看归档', exact: true }).click();
  await page.locator('.history-item').filter({ hasText: '我的调度器阅读' }).click();
  if (await panel.getAttribute('open') === null) await panel.locator('summary').click();
  await panel.getByRole('button', { name: '恢复会话', exact: true }).click();
  await expect.poll(async () => (await learning(page, sid)).archived).toBe(false);
  await page.reload();
  if (await panel.getAttribute('open') === null) await panel.locator('summary').click();
  await expect(panel.getByLabel('会话名称')).toHaveValue('我的调度器阅读');
  await expect(panel).toContainText('1 /');
  await expect(panel.locator('.learning-note')).toHaveCount(1);
  page.once('dialog', dialog => dialog.dismiss());
  await panel.getByRole('button', { name: '删除会话', exact: true }).click();
  expect((await page.request.get(`/api/sessions/${sid}`)).status()).toBe(200);
  page.once('dialog', dialog => dialog.accept());
  await panel.getByRole('button', { name: '删除会话', exact: true }).click();
  await expect(page.getByLabel('GitHub 仓库地址')).toBeVisible();
  expect((await page.request.get(`/api/sessions/${sid}`)).status()).toBe(404);
  const isolated: SessionDetail = await (await page.request.get(`/api/sessions/${other}`)).json();
  expect(isolated.learning!.notes).toEqual([]);
  expect(isolated.learning!.completed).toEqual([]);
});

test('旧回答版本打开对应保存来源，越界引用提示，断网不访问 GitHub', async ({ page }) => {
  const sid = await create(page.request);
  await finished(page.request, await (await page.request.post(`/api/sessions/${sid}/messages`, { data: { question: 'Scheduler.every 是什么？' } })).json());
  const detail: SessionDetail = await (await page.request.get(`/api/sessions/${sid}`)).json();
  const message = detail.messages.at(-1)!;
  const old = { version: 1, content: '旧版 [C1]', created_at: message.created_at, citations: [{ id: 'C1', path: 'schedule/__init__.py', start_line: 4, end_line: 6, url: '' }] };
  const latest = { ...old, version: 2, content: '新版 [C2]', citations: [{ id: 'C2', path: 'README.rst', start_line: 900, end_line: 901, url: '' }] };
  Object.assign(message, latest, { versions: [old, latest] });
  await page.route(`**/api/sessions/${sid}`, route => route.fulfill({ json: detail }));
  const external: string[] = [];
  await page.route('**/*', async route => {
    if (new URL(route.request().url()).origin !== 'http://127.0.0.1:8001') { external.push(route.request().url()); await route.abort(); }
    else await route.fallback();
  });
  await page.goto(`/?session=${sid}`);
  await page.locator('.assistant-message .source-link').click();
  await expect(page.getByRole('alert').filter({ hasText: '引用行号超出' })).toBeVisible();
  await page.locator('.assistant-message').getByRole('button', { name: '查看上一版回答' }).click();
  await page.locator('.assistant-message .source-link').click();
  await expect(page.getByLabel('选择源码文件')).toHaveValue('schedule/__init__.py');
  await expect(page.locator('.source-line.highlighted')).toHaveCount(3);
  await expect(page.getByRole('alert').filter({ hasText: '引用行号超出' })).toHaveCount(0);
  expect(external).toEqual([]);
});

test('长源码只渲染可见行，滚动位置可恢复', async ({page}) => {
  const sid = await create(page.request);
  const content = Array.from({length: 6000}, (_, i) => `value_${i + 1} = ${i + 1}`).join('\n');
  await page.route(`**/api/sessions/${sid}/source?*`, route => route.fulfill({json: {
    path: new URL(route.request().url()).searchParams.get('path'), content,
    commit: 'a'.repeat(40), line_count: 6000, size: content.length, sha: '',
  }}));
  // UI fixture extends file length; avoid writing the fixture position into the real small sample file.
  let savedLine = 1;
  await page.route(`**/api/sessions/${sid}/learning`, route => {
    savedLine = route.request().postDataJSON().current_line;
    return route.fulfill({json: {title: '', archived: false, current_path: 'schedule/__init__.py', current_line: savedLine, completed: [], notes: []}});
  });
  await page.goto(`/?session=${sid}`);
  await page.getByRole('tab', {name: '源码阅读', exact: true}).click();
  await page.getByLabel('选择源码文件').selectOption('schedule/__init__.py');
  await expect(page.locator('.source-line')).toHaveCount(100);
  await page.locator('.source-lines').evaluate(element => {element.scrollTop = 4999 * 24;});
  await expect(page.locator('[data-line="5000"] code')).toHaveText('value_5000 = 5000');
  await expect.poll(() => savedLine).toBe(5000);
  await expect(page.locator('.source-line')).toHaveCount(100);
});

test('历史直接删除支持取消，删除其他对话保留草稿，手机可删除当前对话', async ({page}) => {
  const current = await create(page.request);
  const other = await create(page.request, 'pypa/sampleproject');
  await page.request.put(`/api/sessions/${current}/learning`, {data: {title: '当前对话入口检查'}});
  await page.request.put(`/api/sessions/${other}/learning`, {data: {title: '待删除对话入口检查'}});
  await page.goto(`/?session=${current}`);
  const draft = page.getByLabel('向当前仓库提问');
  await draft.fill('保留这段尚未发送的问题');
  const deleteOther = page.getByRole('button', {name: '删除对话 待删除对话入口检查', exact: true});
  await expect(deleteOther).toBeVisible();
  page.once('dialog', dialog => dialog.dismiss());
  await deleteOther.click();
  expect((await page.request.get(`/api/sessions/${other}`)).status()).toBe(200);
  page.once('dialog', dialog => dialog.accept());
  await deleteOther.click();
  await expect(deleteOther).toHaveCount(0);
  expect((await page.request.get(`/api/sessions/${other}`)).status()).toBe(404);
  await expect(page).toHaveURL(new RegExp(`session=${current}`));
  await expect(draft).toHaveValue('保留这段尚未发送的问题');
  await page.setViewportSize({width: 390, height: 844});
  await page.getByRole('navigation', {name: '切换工作区域'}).getByRole('button', {name: '历史', exact: true}).click();
  const deleteCurrent = page.getByRole('button', {name: '删除对话 当前对话入口检查', exact: true});
  await expect(deleteCurrent).toBeVisible();
  page.once('dialog', dialog => dialog.accept());
  await deleteCurrent.click();
  await expect(page.getByLabel('GitHub 仓库地址')).toBeVisible();
  expect((await page.request.get(`/api/sessions/${current}`)).status()).toBe(404);
});
