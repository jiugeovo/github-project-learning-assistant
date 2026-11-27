import { expect, test as base } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';
import type { RepoPreview, SessionDetail, SessionSummary, Task } from '../src/types';

const SESSION_ID = 'ui-layout-fixture';
const LONG_REPOSITORY = `example-organization/${'very-long-repository-name-'.repeat(5)}layout-fixture`;
const LONG_FILE = `src/${'deeply_nested_package/'.repeat(7)}implementation_with_a_very_long_filename.py`;
const EXTRA_FILE = 'tests/keyboard_selection_test.py';
const LONG_TOKEN = 'UnbrokenSourceIdentifier'.repeat(18);
const OLD_ANSWER = '旧版正文：请核对第一处实现。 [C1]';
const LATEST_ANSWER = [
  '## 长内容布局样例',
  `普通段落包含长标识符：${LONG_TOKEN}。`,
  `行内代码：\`${LONG_FILE}\`。`,
  '```python',
  `result = "${LONG_TOKEN.repeat(2)}"`,
  '```',
  `| ${Array.from({ length: 12 }, (_, index) => `字段 ${index + 1}`).join(' | ')} |`,
  `| ${Array.from({ length: 12 }, () => '---').join(' | ')} |`,
  `| ${Array.from({ length: 12 }, (_, index) => `value_${index}_${LONG_TOKEN.slice(0, 36)}`).join(' | ')} |`,
  `源码说明：${'这是需要完整保留的长篇源码解释。'.repeat(30)} [C1]`,
].join('\n\n').replace(/\|\n\n\|/g, '|\n|');

function makeSession(): SessionDetail {
  const citation = { id: 'C1', path: LONG_FILE, start_line: 120, end_line: 145, url: '' };
  const createdAt = '2026-09-26T08:00:00Z';
  const repo: RepoPreview = {
    full_name: LONG_REPOSITORY,
    url: `https://github.com/${LONG_REPOSITORY}`,
    description: `用于验证长仓库描述的界面。${'仓库介绍应当自然换行。'.repeat(12)} ${LONG_TOKEN}`,
    default_branch: `feature/${'long-branch-segment-'.repeat(5)}layout`,
    commit: '1234567890abcdef1234567890abcdef12345678',
    tree: [
      { path: LONG_FILE, size: 2300, supported: true, recommended: true, reason: '推荐入口' },
      { path: EXTRA_FILE, size: 1200, supported: true, recommended: false },
    ],
    recommended_paths: [LONG_FILE],
  };
  return {
    id: SESSION_ID,
    repo,
    files: [{ path: LONG_FILE, size: 2300, line_count: 200 }],
    guide: {
      steps: [{
        title: `阅读入口 ${LONG_TOKEN}`,
        path: LONG_FILE,
        reason: `先核对 \`${LONG_FILE}\`，再理解模块关系。${'阅读建议需要自然换行。'.repeat(15)}`,
        citation,
      }],
    },
    messages: [
      { id: 'question-1', role: 'user', content: `如何理解 ${LONG_FILE}？`, citations: [], created_at: createdAt },
      {
        id: 'answer-1', role: 'assistant', content: LATEST_ANSWER,
        citations: [citation], created_at: createdAt, version: 2,
        versions: [
          { version: 1, content: OLD_ANSWER, citations: [citation], created_at: createdAt },
          { version: 2, content: LATEST_ANSWER, citations: [citation], created_at: createdAt },
        ],
      },
    ],
    created_at: createdAt,
    updated_at: createdAt,
    active_task: null,
    mode: 'offline',
  };
}

type WriteRequest = { path: string; body: Record<string, unknown> };
type UiFixture = {
  writes: WriteRequest[];
  startEmpty: () => void;
  setSession: (session: SessionDetail) => void;
};
type ClipboardFixtureWindow = typeof window & {
  uiCopiedTexts: string[];
  uiFinishCopy?: () => void;
};

// All application API requests are browser fixtures. The existing global setup only
// reads the offline health endpoint; these tests never write to a backend database.
const test = base.extend<{ ui: UiFixture }>({
  ui: async ({ page, baseURL }, use) => {
    expect(new URL(baseURL ?? '').origin, 'UI tests are restricted to the offline service on port 8001')
      .toBe('http://127.0.0.1:8001');
    let detail = makeSession();
    let hasSession = true;
    const writes: WriteRequest[] = [];
    const unexpectedRequests: string[] = [];
    const errors: string[] = [];
    const tasks = new Map<string, Task>();
    page.on('pageerror', (error) => errors.push(error.message));
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(() => {
      (window as ClipboardFixtureWindow).uiCopiedTexts = [];
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: {
          writeText: async (text: string) => {
            (window as ClipboardFixtureWindow).uiCopiedTexts.push(text);
          },
        },
      });
    });
    await page.route('**/api/**', async (route) => {
      const request = route.request();
      const address = new URL(request.url());
      const path = address.pathname;
      const method = request.method();
      if (address.origin !== 'http://127.0.0.1:8001') {
        unexpectedRequests.push(`${method} ${request.url()}`);
        await route.abort();
        return;
      }
      if (method === 'GET' && path === '/api/health') {
        await route.fulfill({ json: { status: 'ok', mode: 'offline', model_configured: false } });
        return;
      }
      if (method === 'GET' && path === '/api/settings/model') {
        await route.fulfill({json: {mode:'offline', base_url:'', model:'', timeout:45, api_key_configured:false, models:[]}});
        return;
      }
      if (method === 'GET' && path === '/api/sessions') {
        const summary: SessionSummary = {
          id: SESSION_ID, full_name: LONG_REPOSITORY, commit: detail.repo.commit,
          file_count: detail.files.length, created_at: detail.created_at, updated_at: detail.updated_at,
        };
        const sessions = hasSession ? [summary, {
          ...summary, id: 'search-result-session', full_name: 'example-organization/secondary-searchable-repository',
        }] : [];
        await route.fulfill({ json: { sessions } });
        return;
      }
      if (method === 'GET' && path === `/api/sessions/${SESSION_ID}`) {
        await route.fulfill({ json: detail });
        return;
      }
      if (method === 'GET' && path === `/api/sessions/${SESSION_ID}/source`) {
        await route.fulfill({ json: {path: address.searchParams.get('path'), content: Array.from({length: 200}, (_, i) => `# fixture line ${i + 1}`).join('\n'), commit: detail.repo.commit, line_count: 200, size: 2300, sha: ''} });
        return;
      }
      if (method === 'PUT' && path === `/api/sessions/${SESSION_ID}/learning`) {
        await route.fulfill({json: {title: '', archived: false, current_path: '', current_line: 1, completed: [], notes: [], ...request.postDataJSON()}});
        return;
      }
      if (method === 'GET' && path.startsWith('/api/tasks/')) {
        const task = tasks.get(path.split('/').at(-1)!);
        if (task) {
          await route.fulfill({ json: task });
          return;
        }
      }
      if (method === 'POST') {
        const body = request.postDataJSON() as Record<string, unknown>;
        writes.push({ path, body });
        const task: Task = {
          id: `ui-task-${writes.length}`, kind: 'read', session_id: SESSION_ID,
          status: 'succeeded', result: { session_id: SESSION_ID }, error: null,
        };
        if (path === '/api/previews') {
          task.kind = 'preview';
          task.result = detail.repo;
        } else if (path === '/api/sessions') {
          detail = { ...detail, guide: null, messages: [] };
          detail.files = (body.paths as string[]).map((filePath) => ({ path: filePath, size: 1200, line_count: 100 }));
          hasSession = true;
        } else if (path === `/api/sessions/${SESSION_ID}/messages`) {
          task.kind = 'message';
          detail.messages.push(
            { id: `question-${writes.length}`, role: 'user', content: String(body.question), citations: [], created_at: detail.created_at },
            { id: `answer-${writes.length}`, role: 'assistant', content: '键盘发送已收到。', citations: [], created_at: detail.created_at },
          );
        } else {
          unexpectedRequests.push(`${method} ${path}`);
          await route.fulfill({ status: 501, json: { error: { message: 'Unexpected fixture write' } } });
          return;
        }
        tasks.set(task.id, task);
        await route.fulfill({ json: task });
        return;
      }
      unexpectedRequests.push(`${method} ${path}`);
      await route.fulfill({ status: 501, json: { error: { message: 'Unexpected fixture request' } } });
    });
    await use({
      writes,
      startEmpty: () => { hasSession = false; },
      setSession: (session) => { detail = session; hasSession = true; },
    });
    expect(unexpectedRequests, 'Every API request must stay inside the UI fixture').toEqual([]);
    expect(errors, 'No browser runtime errors').toEqual([]);
  },
});

async function assertContained(locator: Locator, viewportWidth: number) {
  const boxes = await locator.evaluateAll((elements) => elements
    .filter((element) => element.getClientRects().length > 0)
    .map((element) => {
      const box = element.getBoundingClientRect();
      return { name: element.getAttribute('aria-label') ?? element.tagName,
        left: box.left, right: box.right, client: element.clientWidth, scroll: element.scrollWidth };
    }));
  for (const box of boxes) {
    expect(box.left, `${box.name} begins inside the viewport`).toBeGreaterThanOrEqual(-1);
    expect(box.right, `${box.name} ends inside the viewport`).toBeLessThanOrEqual(viewportWidth + 1);
    expect(box.scroll, `${box.name} must not need horizontal scrolling`).toBeLessThanOrEqual(box.client + 1);
  }
}

async function assertLayout(page: Page) {
  const width = page.viewportSize()!.width;
  const documentWidths = await page.evaluate(() => ({
    root: document.documentElement.scrollWidth, body: document.body.scrollWidth, viewport: innerWidth,
  }));
  expect(documentWidths.root).toBeLessThanOrEqual(documentWidths.viewport + 1);
  expect(documentWidths.body).toBeLessThanOrEqual(documentWidths.viewport + 1);
  // Code blocks and Markdown tables may scroll locally; the main regions may not.
  await assertContained(page.getByRole('banner'), width);
  await assertContained(page.getByRole('main'), width);
  await assertContained(page.getByRole('complementary', { name: '项目对话历史' }), width);
  await assertContained(page.getByRole('region', { name: '项目对话' }), width);
  await assertContained(page.getByRole('navigation', { name: '切换工作区域' }), width);
  await assertContained(page.getByRole('tabpanel'), width);
  await assertContained(page.locator('.messages, .file-list'), width);
}

async function switchArea(page: Page, area: '资料' | '对话' | '历史') {
  const navigation = page.getByRole('navigation', { name: '切换工作区域' });
  if (await navigation.isVisible()) {
    await navigation.getByRole('button', { name: area, exact: true }).click();
    await expect(navigation.getByRole('button', { name: area, exact: true })).toHaveAttribute('aria-current', 'page');
  }
}

for (const width of [1440, 1024, 768, 390, 320]) {
  test(`${width}px：空状态、长内容与各工作区域无横向溢出`, async ({ page, ui }) => {
    await page.setViewportSize({ width, height: width <= 390 ? 844 : 1000 });
    await page.goto('/');
    await expect(page.getByLabel('发送消息给鉴微')).toBeVisible();
    await assertLayout(page);
    await page.getByRole('button', {name: '选择仓库', exact: true}).click();
    await expect(page.getByLabel('GitHub 仓库地址', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '载入仓库', exact: true })).toBeDisabled();
    await assertLayout(page);
    await page.goto(`/?session=${SESSION_ID}`);
    await expect(page.getByRole('heading', { name: LONG_REPOSITORY, exact: true })).toBeVisible();
    if (width <= 768) {
      await expect(page.getByRole('navigation', { name: '切换工作区域' })).toBeVisible();
    }
    await page.getByRole('tab', { name: /^文件/ }).click();
    await page.getByLabel('筛选文件路径', { exact: true }).fill('deeply_nested_package');
    await expect(page.getByRole('checkbox', { name: LONG_FILE })).toBeVisible();
    await assertLayout(page);
    await page.screenshot({ path: `test-results/ui-layout-${width}-files.png`, fullPage: true });
    await page.getByRole('tab', { name: '阅读路径', exact: true }).click();
    await assertLayout(page);
    await page.screenshot({ path: `test-results/ui-layout-${width}-guide.png`, fullPage: true });
    await switchArea(page, '对话');
    const chat = page.getByRole('region', { name: '项目对话' });
    await expect.poll(() => chat.locator('.messages').evaluate((element) => element.scrollTop),
      { message: 'Restoring an existing conversation starts at its first message' }).toBe(0);
    await expect(chat.getByRole('table')).toBeVisible();
    await expect(chat.locator('pre')).toBeVisible();
    await expect(page.getByLabel('发送消息给鉴微', { exact: true })).toBeEnabled();
    await assertLayout(page);
    await page.screenshot({ path: `test-results/ui-layout-${width}-chat.png`, fullPage: true });
    await switchArea(page, '历史');
    await expect(page.getByRole('complementary', { name: '项目对话历史' })).toBeVisible();
    await assertLayout(page);
    await page.screenshot({ path: `test-results/ui-layout-${width}-history.png`, fullPage: true });
    expect(ui.writes).toEqual([]);
  });
}

test('键盘可以载入仓库、调整文件选择并开始学习', async ({ page, ui }) => {
  ui.startEmpty();
  await page.goto('/');
  await page.getByRole('button', {name: '选择仓库', exact: true}).click();
  const address = page.getByLabel('GitHub 仓库地址', { exact: true });
  await address.fill('https://github.com/example-organization/layout-fixture');
  await address.press('Tab');
  await expect(page.getByRole('button', { name: '载入仓库', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: LONG_REPOSITORY, exact: true })).toBeVisible();
  const checkbox = page.getByRole('checkbox', { name: EXTRA_FILE });
  await checkbox.focus();
  await page.keyboard.press('Space');
  await expect(checkbox).toBeChecked();
  await page.getByRole('button', { name: '只读取所选文件（2）', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByLabel('发送消息给鉴微', { exact: true })).toBeEnabled();
  expect(ui.writes.map((request) => request.path)).toEqual(['/api/previews', '/api/sessions']);
  expect(ui.writes[1].body.paths).toEqual([LONG_FILE, EXTRA_FILE]);
});

test('工作区页签支持方向键、Home 和 End，并保留正确的焦点入口', async ({ page, ui }) => {
  await page.goto(`/?session=${SESSION_ID}`);
  const files = page.getByRole('tab', { name: /^文件/ });
  const guide = page.getByRole('tab', { name: '阅读路径', exact: true });
  const source = page.getByRole('tab', { name: '源码阅读', exact: true });
  await expect(guide).toHaveAttribute('aria-selected', 'true');
  await expect(guide).toHaveAttribute('tabindex', '0');
  await expect(files).toHaveAttribute('tabindex', '-1');
  await guide.focus();
  await page.keyboard.press('ArrowLeft');
  await expect(source).toBeFocused();
  await expect(source).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('ArrowLeft');
  await expect(files).toBeFocused();
  await expect(files).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', await files.getAttribute('id') as string);
  await page.keyboard.press('End');
  await expect(guide).toBeFocused();
  await expect(guide).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Home');
  await expect(files).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(source).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(guide).toBeFocused();
  await expect(files).toHaveAttribute('tabindex', '-1');
  expect(ui.writes).toEqual([]);
});

test('文件范围与路径搜索组合筛选，空结果可以清除并恢复全部文件', async ({ page, ui }) => {
  const loadedOnly = 'src/read_but_not_recommended.py';
  const recommendedOnly = 'docs/recommended_usage.md';
  const detail = makeSession();
  detail.repo.tree.push(
    { path: loadedOnly, size: 700, supported: true, recommended: false },
    { path: recommendedOnly, size: 900, supported: true, recommended: true },
  );
  detail.repo.recommended_paths.push(recommendedOnly);
  detail.files.push({ path: loadedOnly, size: 700, line_count: 40 });
  ui.setSession(detail);
  await page.goto(`/?session=${SESSION_ID}`);
  await page.getByRole('tab', { name: /^文件/ }).click();
  const scope = page.getByRole('group', { name: '文件范围', exact: true });
  const search = page.getByLabel('筛选文件路径', { exact: true });
  const filePanel = page.getByRole('tabpanel');
  const scopes = ['全部', '已读取', '推荐'] as const;
  async function expectFiles(active: typeof scopes[number], paths: string[]) {
    for (const label of scopes) {
      await expect(scope.getByRole('button', { name: new RegExp(`^${label}`) }))
        .toHaveAttribute('aria-pressed', String(label === active));
    }
    await expect(filePanel.getByRole('checkbox')).toHaveCount(paths.length);
    for (const path of paths) {
      await expect(filePanel.getByRole('checkbox', { name: path, exact: true })).toBeVisible();
    }
  }
  const allPaths = [LONG_FILE, EXTRA_FILE, loadedOnly, recommendedOnly];
  await expectFiles('全部', allPaths);
  await search.fill('tests/');
  await expectFiles('全部', [EXTRA_FILE]);
  await page.getByRole('button', { name: '清除文件筛选', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(search).toHaveValue('');
  await expect(search).toBeFocused();
  await expectFiles('全部', allPaths);

  await scope.getByRole('button', { name: /^已读取/ }).click();
  await expectFiles('已读取', [LONG_FILE, loadedOnly]);
  await search.fill('read_but_not');
  await expectFiles('已读取', [loadedOnly]);
  await page.getByRole('button', { name: '清除文件筛选', exact: true }).click();
  await expect(search).toBeFocused();
  await expectFiles('已读取', [LONG_FILE, loadedOnly]);

  await scope.getByRole('button', { name: /^推荐/ }).click();
  await expectFiles('推荐', [LONG_FILE, recommendedOnly]);
  await search.fill('DOCS/');
  await expectFiles('推荐', [recommendedOnly]);
  await search.fill('keyboard_selection_test');
  await expectFiles('推荐', []);
  await expect(filePanel.getByText('没有匹配的文件', { exact: true })).toBeVisible();
  await filePanel.getByRole('button', { name: '清除筛选', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(search).toHaveValue('');
  await expect(search).toBeFocused();
  await expectFiles('全部', allPaths);
  await expect(filePanel.getByRole('checkbox', { name: LONG_FILE, exact: true })).toBeChecked();
  await expect(filePanel.getByRole('checkbox', { name: loadedOnly, exact: true })).toBeDisabled();
  expect(ui.writes).toEqual([]);
});

test('手机区域切换、跳转链接和历史搜索可由键盘操作', async ({ page, ui }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/?session=${SESSION_ID}`);
  const navigation = page.getByRole('navigation', { name: '切换工作区域' });
  for (const area of ['对话', '历史'] as const) {
    const button = navigation.getByRole('button', { name: area, exact: true });
    await button.focus();
    await page.keyboard.press('Enter');
    await expect(button).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('main')).toBeHidden();
    const activePanel = area === '对话'
      ? page.getByRole('region', { name: '项目对话' })
      : page.getByRole('complementary', { name: '项目对话历史' });
    await expect(activePanel).toBeVisible();
    // A hidden destination must become visible before focus moves to main.
    const skipLink = page.locator('a[href="#main-content"]');
    await skipLink.focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('main')).toBeVisible();
    await expect(page.getByRole('main')).toBeFocused();
    await expect(navigation.getByRole('button', { name: '资料', exact: true })).toHaveAttribute('aria-current', 'page');
  }
  await switchArea(page, '历史');
  const history = page.getByRole('complementary', { name: '项目对话历史' });
  const search = page.getByLabel('搜索项目对话', { exact: true });
  await search.fill('secondary-searchable-repository');
  await expect(history.getByRole('button', { name: /secondary-searchable-repository/ })).toHaveCount(1);
  await expect(history.getByRole('button', { name: /very-long-repository-name/ })).toHaveCount(0);
  await page.getByRole('button', { name: '清除历史搜索', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(search).toHaveValue('');
  await expect(search).toBeFocused();
  await expect(history.getByRole('button', { name: /very-long-repository-name/ })).toHaveCount(1);
  expect(ui.writes).toEqual([]);
});

test('复制请求尚未完成时切换版本，旧请求不能将当前版本标记为已复制', async ({ page, ui }) => {
  await page.goto(`/?session=${SESSION_ID}`);
  const chat = page.getByRole('region', { name: '项目对话' });
  const copy = chat.getByRole('button', { name: '复制回答', exact: true });
  await expect(copy).toBeVisible();
  await page.evaluate(() => {
    navigator.clipboard.writeText = (text: string) => {
      (window as ClipboardFixtureWindow).uiCopiedTexts.push(text);
      return new Promise<void>((resolve) => {
        (window as ClipboardFixtureWindow).uiFinishCopy = resolve;
      });
    };
  });
  await chat.getByRole('button', { name: '查看上一版回答', exact: true }).click();
  await copy.click();
  await expect.poll(() => page.evaluate(() => (window as ClipboardFixtureWindow).uiCopiedTexts))
    .toEqual([OLD_ANSWER]);
  await chat.getByRole('button', { name: '查看下一版回答', exact: true }).click();
  await expect(chat.getByRole('button', { name: '查看下一版回答', exact: true })).toBeDisabled();
  // Let the old promise and React's queued state updates finish before inspecting
  // the current version. This reproduces delayed clipboard permission/results.
  await page.evaluate(() => new Promise<void>((resolve) => {
    (window as ClipboardFixtureWindow).uiFinishCopy!();
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  }));
  await expect(copy).toHaveText('复制');
  await expect(chat.locator('.assistant-message').getByRole('status')).toHaveText('');
  expect(ui.writes).toEqual([]);
});

test('复制内容跟随当前回答版本，Shift+Enter 换行且 Enter 只发送一次', async ({ page, ui }) => {
  await page.goto(`/?session=${SESSION_ID}`);
  const chat = page.getByRole('region', { name: '项目对话' });
  const copy = chat.getByRole('button', { name: '复制回答', exact: true });
  await expect(copy).toBeVisible();
  await copy.focus();
  await page.keyboard.press('Enter');
  await expect.poll(() => page.evaluate(() => (window as ClipboardFixtureWindow).uiCopiedTexts.at(-1)))
    .toBe(LATEST_ANSWER);
  await chat.getByRole('button', { name: '查看上一版回答', exact: true }).focus();
  await page.keyboard.press('Enter');
  await copy.click();
  await expect.poll(() => page.evaluate(() => (window as ClipboardFixtureWindow).uiCopiedTexts.at(-1)))
    .toBe(OLD_ANSWER);
  expect(ui.writes).toEqual([]);
  const question = page.getByLabel('发送消息给鉴微', { exact: true });
  await question.fill('第一行');
  await question.press('Shift+Enter');
  await page.keyboard.type('第二行');
  await expect(question).toHaveValue('第一行\n第二行');
  expect(ui.writes).toEqual([]);
  await question.press('Enter');
  await expect(question).toBeEnabled();
  await expect(question).toHaveValue('');
  expect(ui.writes).toEqual([{ path: `/api/sessions/${SESSION_ID}/messages`, body: { question: '第一行\n第二行' } }]);
});
