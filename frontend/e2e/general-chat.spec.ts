import { expect, test } from '@playwright/test';

test('同一输入框查源码并把原结论整理成组会发言', async ({page}, info) => {
  const messages: Record<string, unknown>[] = [];
  page.on('request', request => {
    if (request.method() === 'POST' && /\/api\/sessions\/(chat|[^/]+\/messages)$/.test(request.url())) {
      messages.push(request.postDataJSON());
    }
  });
  await page.goto('/');
  const draft = page.getByLabel('发送消息给鉴微', {exact: true});
  await expect(draft).toBeEnabled();
  await expect(page.getByLabel('GitHub 仓库地址')).toBeHidden();
  await draft.fill('把开发笔记整理成三个待办');
  await draft.press('Enter');
  await expect(page.locator('.assistant-message')).toHaveCount(1);
  const address = page.url();
  expect(new URL(address).searchParams.get('session')).toBeTruthy();
  await page.reload();
  await expect(page.locator('.user-message')).toContainText('把开发笔记整理成三个待办');
  await page.getByRole('button', {name:'选择仓库', exact:true}).click();
  await page.getByLabel('GitHub 仓库地址').fill('https://github.com/dbader/schedule');
  await page.getByRole('button',{name:'载入仓库',exact:true}).click();
  await page.getByRole('button',{name:'读取整个仓库',exact:true}).click();
  await expect(page.getByLabel('发送消息给鉴微')).toBeEnabled();
  await expect(page).toHaveURL(address);
  await expect(page.getByRole('button',{name:'审阅改动',exact:true})).toBeVisible();
  await page.getByLabel('发送消息给鉴微').fill('Scheduler 是什么？');
  await page.getByRole('button',{name:'发送问题',exact:true}).click();
  await expect(page.locator('.assistant-message')).toHaveCount(2);
  await expect(page.locator('.assistant-message').last().getByText('源码出处')).toBeVisible();
  await expect(page.getByLabel('对话方式')).toHaveCount(0);
  await draft.fill('把刚才的结论整理成一分钟的组会发言');
  await draft.press('Enter');
  await expect(page.locator('.assistant-message')).toHaveCount(3);
  await expect(page.locator('.assistant-message').last()).toContainText('大家好');
  expect(messages).toHaveLength(3);
  expect(messages.every(message => !('context' in message))).toBeTruthy();
  await expect(page).toHaveURL(address);
  await page.reload();
  const sid = new URL(address).searchParams.get('session');
  const detail = await (await page.request.get('/api/sessions/' + sid)).json();
  const original = detail.messages[3].citations[0];
  const cited = detail.messages[5].citations[0];
  for (const field of ['path','start_line','end_line','url']) expect(cited[field]).toBe(original[field]);
  await page.locator('.assistant-message').last().locator('.source-link').first().click();
  await expect(page.getByLabel('选择源码文件')).toHaveValue(original.path);
  await expect(page.locator(`.source-reader .highlighted[data-line="${original.start_line}"]`)).toBeVisible();
  await page.screenshot({path:info.outputPath('meeting-notes-with-source.png')});
  await page.getByRole('link', {name:'历史审阅',exact:true}).click();
  await page.getByRole('link', {name:'返回项目对话',exact:true}).click();
  await expect(page).toHaveURL(address);
  await expect(page.locator('.assistant-message')).toHaveCount(3);
});

test('回答的代码块可独立复制和加入追问草稿', async ({page}) => {
  const first = await (await page.request.post('/api/sessions/chat', {data:{question:'给一个 Python 示例'}})).json();
  await expect.poll(async () => (await (await page.request.get('/api/tasks/' + first.id)).json()).status).toBe('succeeded');
  const path = '/api/sessions/' + first.session_id;
  const saved = await (await page.request.get(path)).json();
  const answer = saved.messages[1];
  answer.content = '示例\n\n```python\nfor n in [1, 2]:\n    print(n)\n```';
  answer.versions[0].content = answer.content;
  await page.route('**' + path, route => route.fulfill({json:saved}));
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    value: {writeText: (value: string) => { document.body.dataset.copied = value; return Promise.resolve(); }},
  }));
  await page.goto('/?session=' + first.session_id);
  const draft = page.getByLabel('发送消息给鉴微');
  await page.getByRole('button', {name:'复制代码',exact:true}).click();
  expect(await page.locator('body').getAttribute('data-copied')).toBe('for n in [1, 2]:\n    print(n)\n');
  await draft.fill('保留这个问题');
  await page.getByRole('button', {name:'追问这段',exact:true}).click();
  await expect(draft).toBeFocused();
  await expect(draft).toHaveValue('保留这个问题\n\n请解释这段代码：\nfor n in [1, 2]:\n    print(n)');
  await expect(page.locator('.user-message')).toHaveCount(1);
});
