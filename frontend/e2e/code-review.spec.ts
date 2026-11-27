import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

function fixture(root: string) {
  mkdirSync(root, {recursive: true});
  const git = (...args: string[]) => execFileSync('git', ['-C', root, ...args]);
  git('init', '-b', 'main'); git('config', 'user.name', 'Review UI fixture'); git('config', 'user.email', 'test@example.invalid');
  writeFileSync(join(root, 'sum.py'), 'def add(a, b):\n    return a + b\n');
  git('add', '.'); git('commit', '-m', 'base');
  writeFileSync(join(root, 'sum.py'), 'def add(a, b):\n    return a - b\n');
  return git;
}

test('本地 Git 问答和审阅在同一条对话，支持恢复、过期检查及导出', async ({page}, info) => {
  const root = info.outputPath('本地项目');
  const git = fixture(root);
  const before = git('status', '--porcelain=v1', '-z').toString();
  await page.goto('/');
  await page.getByRole('button', {name: '选择仓库', exact: true}).click();
  await page.getByRole('button', {name: '本地 Git', exact: true}).click();
  await page.getByLabel('本地 Git 仓库目录', {exact: true}).fill(root);
  await page.getByRole('button', {name: '载入仓库', exact: true}).click();
  await expect(page.getByLabel('发送消息给鉴微')).toBeEnabled();
  await page.getByLabel('发送消息给鉴微').fill('add 怎样计算？');
  await page.getByRole('button', {name: '发送问题', exact: true}).click();
  await expect(page.locator('.assistant-message')).toHaveCount(1);
  const projectAddress = page.url();
  await page.getByRole('button', {name: '审阅改动', exact: true}).click();
  await expect(page.getByLabel('审阅关注点', {exact: true})).toBeVisible();
  await page.getByLabel('审阅方式', {exact: true}).selectOption('agent');
  await page.getByRole('button', {name: '预览改动', exact: true}).click();
  await page.getByRole('button', {name: /查看代码差异/}).click();
  await expect(page.getByLabel('代码差异', {exact:true})).toContainText('-    return a + b');
  await expect(page.getByLabel('代码差异')).toContainText('+    return a - b');
  const diffRows = page.locator('.review-diff > span');
  expect(await diffRows.nth(1).evaluate(el => el.getBoundingClientRect().top)).toBeGreaterThan(await diffRows.first().evaluate(el => el.getBoundingClientRect().top));
  await page.getByRole('button',{name:'收起证据'}).click();
  await page.getByLabel('审阅关注点', {exact: true}).fill('保持加法行为');
  await page.getByRole('button', {name: '开始审阅当前批次', exact: true}).click();
  await expect(page.getByText('离线演练结果，不代表实际代码没有问题。', {exact: true})).toBeVisible();
  await page.getByText('源码路径核对 · 证据不足', {exact: true}).click();
  await page.getByText('取证记录 · 1 个动作', {exact: true}).click();
  await page.getByRole('button', {name: /R1 · 修改后 sum\.py/}).click();
  await expect(page.getByRole('region', {name: '审阅源码证据'})).toContainText('return a - b');
  await page.getByRole('button',{name:'收起证据'}).click();
  const sid = new URL(page.url()).searchParams.get('session');
  const reviewPath = `/api/sessions/${sid}/reviews`;
  const history = await (await page.request.get(reviewPath)).json();
  let requestStarted!: () => void;
  let release!: () => void;
  const started = new Promise<void>(resolve => {requestStarted = resolve;});
  const held = new Promise<void>(resolve => {release = resolve;});
  await page.route('**' + reviewPath, async route => {
    requestStarted();
    await held;
    await route.fulfill({json: history});
  }, {times: 1});
  const olderResponse = page.waitForResponse(response => response.url().endsWith(reviewPath));
  try {
    await page.getByRole('button', {name: '返回对话', exact: true}).click();
    await started;
    await page.getByLabel('发送消息给鉴微').fill('add 返回的结果是什么？');
    await page.getByRole('button', {name: '发送问题', exact: true}).click();
    await expect(page.locator('.assistant-message')).toHaveCount(2);
  } finally {
    release();
  }
  await (await olderResponse).finished();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  const entry = page.getByRole('article', {name: '代码审阅记录'});
  await expect(entry).toContainText('保持加法行为');
  await expect(page).toHaveURL(projectAddress);
  const rid = history.reviews[0].id;
  const exported = await page.request.get(`/api/reviews/${rid}/export`);
  expect(await exported.text()).toContain('保持加法行为');
  expect(await exported.text()).toContain('M3 快照补读');
  await page.reload();
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  await entry.getByRole('button', {name: '打开记录'}).click();
  await expect(page.getByText('离线演练结果，不代表实际代码没有问题。', {exact: true})).toBeVisible();
  writeFileSync(join(root, 'sum.py'), 'def add(a, b):\n    return a + b\n');
  await page.getByRole('button', {name: '检查代码是否变化', exact: true}).click();
  await expect(page.getByText('结果已过期，下面显示的仍是历史快照，不能当作当前代码的审阅。', {exact: true})).toBeVisible();
  const source = await (await page.request.get(`/api/reviews/${rid}/source?path=sum.py&side=new`)).json();
  expect(source.content).toContain('a - b');
  writeFileSync(join(root, 'sum.py'), 'def add(a, b):\n    return a - b\n');
  expect(git('status', '--porcelain=v1', '-z').toString()).toBe(before);
  await page.screenshot({path: info.outputPath('review-desktop.png')});
  await page.setViewportSize({width: 390, height: 844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({path: info.outputPath('review-mobile.png')});
});

test('最终判定超时后仍能从取证记录打开原快照', async ({page}, info) => {
  const root = info.outputPath('saved-read');
  fixture(root);
  const preview = await (await page.request.post('/api/reviews/preview', {data: {repo_path: root, context_mode: 'agent'}})).json();
  const created = await (await page.request.post('/api/reviews', {data: {snapshot_id: preview.id}})).json();
  const path = `/api/reviews/${created.id}`;
  let detail = created;
  await expect.poll(async () => {
    detail = await (await page.request.get(path)).json();
    return detail.status;
  }).toBe('succeeded');
  const actions = detail.result.exploration.actions;
  let timedOut = false;
  await page.route('**' + path, route => route.fulfill({json: {
    ...detail, result: null, read_steps: actions, status: timedOut ? 'failed' : 'running',
    error: timedOut ? {code: 'model_timeout', message: '最终判定超时。'} : null,
  }}));
  writeFileSync(join(root, 'sum.py'), 'this is a later working copy\n');
  await page.goto(`/#review/${created.id}`);
  const trace = page.getByText('取证记录 · 1 个动作', {exact: true});
  const read = page.getByRole('button', {name: 'R1 · 修改后 sum.py L1–2', exact: true});
  await trace.click();
  await expect(read).toBeVisible();
  timedOut = true;
  await expect(page.getByRole('alert')).toContainText('最终判定超时');
  await expect(read).toBeVisible();
  for (let i = 0; i < 2; i++) {
    await page.reload();
    await trace.click();
    await expect(read).toHaveCount(1);
  }
  await read.click();
  const source = page.getByRole('region', {name: '审阅源码证据'});
  await expect(source.locator('.highlighted code')).toHaveText(['def add(a, b):', '    return a - b']);
  await expect(source).toContainText(`快照 ${preview.fingerprint.slice(0, 8)}`);
  await expect(page.getByText('模型未报告问题', {exact: true})).toHaveCount(0);
  await page.screenshot({path: info.outputPath('saved-read-after-timeout.png')});
});

test('模拟问题的源码定位、人工反馈与手机界面', async ({page}, info) => {
  const root = info.outputPath('finding-project'); fixture(root);
  const preview = await (await page.request.post('/api/reviews/preview', {data: {repo_path: root}})).json();
  const created = await (await page.request.post('/api/reviews', {data: {snapshot_id: preview.id}})).json();
  let detail = created;
  await expect.poll(async () => {
    detail = await (await page.request.get(`/api/reviews/${created.id}`)).json();
    return detail.status;
  }).toBe('succeeded');
  detail.result.simulated = false; // A UI fixture, not a claim of actual model quality.
  detail.result.summary = '模拟模型返回加法行为问题。';
  detail.result.findings = [{id: 'F1', title: '加法函数错误地使用减法', severity: 'high',
    location: {path: 'sum.py', side: 'new', start_line: 2, end_line: 2},
    evidence: [{id: 'E2', path: 'sum.py', side: 'new', start_line: 1, end_line: 2}],
    trigger: 'a=1，b=2', impact: '预期3，实际-1', explanation: 'return a - b 改变了加法行为。',
    suggestion: '恢复加法。', decision: 'unreviewed', note: ''}];
  // Put F1 well below the beginning so returning to the wrong scroll position is observable.
  const primary = detail.result.findings[0];
  detail.result.findings = [{...primary, id:'F2', title:'前一条示例意见'}, primary, {...primary, id:'F3', title:'后一条示例意见'}];
  await page.route(`**/api/reviews/${created.id}`, route => route.fulfill({json: detail}));
  await page.route(`**/api/reviews/${created.id}/findings/F1`, async route => {
    Object.assign(primary, route.request().postDataJSON());
    await route.fulfill({json: detail});
  });
  await page.goto(`/#review/${created.id}`);
  const drawer = page.getByRole('complementary',{name:'当前证据'});
  const findingsPanel = page.getByRole('region',{name:'审阅结果',exact:true});
  const card = page.locator('#finding-F1');
  await expect(findingsPanel).toBeVisible();
  await expect(drawer).toHaveCount(0);
  await page.getByLabel('审阅关注点',{exact:true}).fill('保留未提交的关注点');
  await page.getByRole('button',{name:'选择模型',exact:true}).click();
  const modelMenu = page.getByRole('menu',{name:'模型选择',exact:true});
  await expect(modelMenu).toContainText('选择后用于下一次审阅');
  const menuBounds = (await modelMenu.boundingBox())!;
  const composerBounds = (await page.getByLabel('审阅输入区').boundingBox())!;
  expect(menuBounds.y + menuBounds.height).toBeLessThanOrEqual(composerBounds.y + composerBounds.height);
  await page.keyboard.press('Escape');
  const title = card.getByRole('button',{name:primary.title,exact:true});
  await title.evaluate(el => el.scrollIntoView({block:'center'}));
  const beforePosition = await card.evaluate(el => el.getBoundingClientRect().top);
  const beforeScroll = await page.locator('.review-thread-scroll').evaluate(el => el.scrollTop);
  expect(beforeScroll).toBeGreaterThan(0);
  await title.click();
  await expect(drawer).toBeVisible();
  const right = (await drawer.boundingBox())!;
  const center = (await findingsPanel.boundingBox())!;
  expect(right.x).toBeGreaterThanOrEqual(center.x + center.width);
  const source = page.getByRole('region', {name: '审阅源码证据', exact: true});
  await expect(source).toContainText('return a - b');
  await expect(source.locator('.highlighted')).toHaveCount(1);
  const sourceRows = source.locator('pre > span');
  expect(await sourceRows.nth(1).evaluate(el => el.getBoundingClientRect().top)).toBeGreaterThan(await sourceRows.first().evaluate(el => el.getBoundingClientRect().top));
  await drawer.getByRole('button',{name:'原复查依据',exact:true}).click();
  await expect(drawer).toContainText('这条意见尚无已保存的复查记录');
  await drawer.getByRole('button',{name:'收起证据'}).click();
  await expect(card).toBeFocused();
  expect(Math.abs((await card.evaluate(el=>el.getBoundingClientRect().top))-beforePosition)).toBeLessThan(3);
  expect(Math.abs((await page.locator('.review-thread-scroll').evaluate(el=>el.scrollTop))-beforeScroll)).toBeLessThan(3);
  await expect(page.getByLabel('审阅关注点',{exact:true})).toHaveValue('保留未提交的关注点');
  await page.getByLabel('核对备注 F1', {exact: true}).fill('行为符合约定');
  await card.getByRole('button', {name: '误报', exact: true}).click();
  await expect(page.locator('.review-decision')).toHaveText('误报');
  await page.getByLabel('核对备注 F1', {exact: true}).fill('确认有影响，下一次提交再修');
  await card.getByRole('button', {name: '暂不处理', exact: true}).click();
  await page.reload();
  await expect(page.locator('.review-decision')).toHaveText('暂不处理');
  await expect(page.getByLabel('核对备注 F1')).toHaveValue('确认有影响，下一次提交再修');
  await page.getByLabel('核对备注 F1', {exact: true}).fill('已人工确认');
  await card.getByRole('button', {name: '接受意见', exact: true}).click();
  await expect(card.getByRole('button', {name: '接受意见', exact: true})).toHaveAttribute('aria-pressed', 'true');
  await page.reload();
  await expect(page.getByLabel('核对备注 F1', {exact: true})).toHaveValue('已人工确认');
  const reviewAddress = page.url();
  await page.getByRole('link', {name: '返回项目对话'}).click();
  await expect(page.getByRole('link', {name: '历史审阅'})).toBeVisible();
  await page.goto(reviewAddress);
  await expect(page).toHaveURL(reviewAddress);
  await page.reload();
  await expect(page.getByLabel('核对备注 F1', {exact: true})).toHaveValue('已人工确认');
  await page.setViewportSize({width: 390, height: 844});
  await card.scrollIntoViewIfNeeded();
  await title.click();
  await expect(source).toBeVisible();
  await expect(findingsPanel).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await drawer.getByRole('button',{name:'代码差异',exact:true}).click();
  await expect(drawer.getByLabel('代码差异',{exact:true})).toBeVisible();
  await drawer.getByRole('button',{name:'源码证据',exact:true}).click();
  await expect(source.locator('.highlighted')).toContainText('return a - b');
  await page.screenshot({path:info.outputPath('review-finding-mobile.png')});
  await drawer.getByRole('button',{name:'收起证据'}).click();
  await expect(card).toBeFocused();
  await page.getByRole('button',{name:'打开对话列表'}).click();
  await expect(page.getByRole('complementary',{name:'对话列表'})).toBeVisible();
  await page.getByRole('button',{name:'收起对话列表'}).click();
  await page.getByRole('button',{name:'选择模型',exact:true}).click();
  await expect(modelMenu).toBeVisible();
  await page.keyboard.press('Escape');
});

test('M2 预览可核对跨文件证据，保存后刷新恢复', async ({page}, info) => {
  const root = info.outputPath('crossfile-project');
  const git = fixture(root);
  writeFileSync(join(root, 'profiles.py'), 'def load_profile():\n    return {"name": "Ada"}\n');
  writeFileSync(join(root, 'view.py'), 'from profiles import load_profile\n\ndef greeting():\n    return load_profile()["name"].upper()\n');
  writeFileSync(join(root, 'test_view.py'), 'from view import greeting\n\ndef test_greeting():\n    assert greeting() == "ADA"\n');
  git('add', '.'); git('commit', '-m', 'caller baseline');
  writeFileSync(join(root, 'profiles.py'), 'def load_profile():\n    return ("Ada",)\n');
  await page.goto('/#review');
  await page.getByRole('button', {name:'新对话', exact:true}).click();
  await page.getByLabel('本地 Git 仓库目录', {exact: true}).fill(root);
  await expect(page.getByLabel('审阅方式', {exact: true})).toHaveValue('crossfile');
  await page.getByRole('button', {name: '预览改动', exact: true}).click();
  const context = page.locator('.review-context');
  await context.locator('summary').click();
  await expect(context).toContainText('load_profile');
  await context.getByRole('button').filter({hasText: '调用方'}).first().click();
  const source = page.getByRole('region', {name: '审阅源码证据', exact: true});
  await expect(source).toContainText('load_profile()["name"]');
  await page.getByRole('button', {name: '开始审阅当前批次', exact: true}).click();
  await expect(page.getByText('离线演练结果，不代表实际代码没有问题。', {exact: true})).toBeVisible();
  await page.reload();
  await page.locator('.review-version summary').click();
  await expect(page.locator('.review-version')).toContainText('M2 · 关联调用方与测试');
  await context.locator('summary').click();
  await context.getByRole('button').filter({hasText: '调用方'}).first().click();
  await expect(source).toContainText('load_profile()["name"]');
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({path:info.outputPath('review-context-mobile.png')});
});
