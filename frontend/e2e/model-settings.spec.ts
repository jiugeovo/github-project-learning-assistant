import { expect, test } from '@playwright/test';
import type { ModelSettings } from '../src/types';

test('套餐授权完成后模型自动进入对话下拉并用于提交', async ({page}) => {
  const account = 'a'.repeat(32);
  const session = 'chatgpt-picker-fixture';
  const task = {id: 'chatgpt-question', kind: 'message', session_id: session};
  const posts: unknown[] = [];
  let authorized = false;
  await page.addInitScript(profile => localStorage.setItem('yuema.chatgpt.welcome.' + profile, 'shown'), account);
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === '/api/health') return route.fulfill({json: {status: 'ok', mode: 'live',
      model_configured: false, chatgpt_available: true, chatgpt_question_available: true}});
    if (path === '/api/settings/model') return route.fulfill({json: {mode: 'live', base_url: '', model: '',
      timeout: 45, api_key_configured: false}});
    if (path === '/api/settings/chatgpt') return route.fulfill({json: {available: true, connecting: !authorized,
      active_profile: authorized ? account : null,
      profiles: authorized ? [{id: account, email: 'sample@example.invalid', signed_in: true, plan_enabled: true}] : []}});
    if (path === '/api/settings/chatgpt/models') return route.fulfill({json: {models: [{id: 'gpt-fixture', name: 'GPT 样例'}]}});
    if (path === '/api/sessions') return route.fulfill({json: {sessions: []}});
    if (path === '/api/sessions/' + session) return route.fulfill({json: {id: session, mode: 'live',
      repo: {full_name: 'demo/pagination', url: '', commit: 'a'.repeat(40), default_branch: 'main', tree: [], recommended_paths: []},
      files: [], messages: [], guide: null, active_task: null}});
    if (path === '/api/sessions/' + session + '/messages' && request.method() === 'POST') {
      posts.push(request.postDataJSON());
      return route.fulfill({status: 202, json: {...task, status: 'queued'}});
    }
    if (path === '/api/tasks/' + task.id) return route.fulfill({json: {...task, status: 'succeeded', result: {session_id: session}}});
    await route.abort();
  });

  await page.setViewportSize({width: 320, height: 700});
  await page.goto('/?session=' + session);
  await expect(page.getByRole('tab', {name: '源码阅读'})).toBeVisible();
  await page.getByRole('button', {name: '对话', exact: true}).click();
  const picker = page.getByRole('button', {name: '选择模型', exact: true});
  const choice = page.getByRole('menuitemradio', {name: 'GPT 样例'});
  await picker.click();
  await expect(choice).toHaveCount(0);
  authorized = true;
  await expect(choice).toBeVisible();
  await choice.click();
  await expect(picker).toHaveText('GPT 样例');
  await expect(page.getByText('消息、近期对话及用到的源码将发给 OpenAI，使用 ChatGPT 套餐额度。')).toBeVisible();
  expect(posts).toEqual([]);
  await page.getByLabel('发送消息给鉴微').fill('list_page 怎样切片？');
  await page.getByRole('button', {name: '发送问题'}).click();
  await expect.poll(() => posts).toEqual([{question: 'list_page 怎样切片？', chatgpt: {profile_id: account, model: 'gpt-fixture'}}]);
});

test('模型设置保存自定义兼容端点，密钥不回显且离线保存不触发模型请求', async ({ page, baseURL }) => {
  expect(new URL(baseURL ?? '').origin).toBe('http://127.0.0.1:8001');
  let settings: ModelSettings = {
    mode: 'offline', base_url: '', model: '', timeout: 45, api_key_configured: false,
  };
  const puts: Record<string, unknown>[] = [];
  const unexpected: string[] = [];

  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== 'http://127.0.0.1:8001') {
      unexpected.push(request.url());
      await route.abort();
      return;
    }
    if (request.method() === 'GET' && url.pathname === '/api/health') {
      await route.fulfill({ json: { status: 'ok', mode: 'offline', model_configured: true } });
      return;
    }
    if (request.method() === 'GET' && url.pathname === '/api/sessions') {
      await route.fulfill({ json: { sessions: [] } });
      return;
    }
    if (request.method() === 'GET' && url.pathname === '/api/settings/model') {
      await route.fulfill({ json: settings });
      return;
    }
    if (request.method() === 'PUT' && url.pathname === '/api/settings/model') {
      const body = request.postDataJSON() as Record<string, unknown>;
      puts.push(body);
      settings = {
        ...settings,
        source_name: String(body.source_name ?? settings.source_name ?? ''),
        models: [...new Set([...(body.models as string[] ?? settings.models ?? []), String(body.model)])],
        base_url: String(body.base_url), model: String(body.model), timeout: Number(body.timeout),
        max_output_tokens: 'max_output_tokens' in body ? body.max_output_tokens as number | null : settings.max_output_tokens,
        thinking_mode: body.thinking_mode === 'off' ? 'off' : 'default',
        api_key_configured: body.clear_api_key === true ? false : Boolean(body.api_key) || settings.api_key_configured,
      };
      await route.fulfill({ json: settings });
      return;
    }
    unexpected.push(`${request.method()} ${url.pathname}`);
    await route.fulfill({ status: 501, json: { error: { message: 'Unexpected API request' } } });
  });

  await page.goto('/');
  await expect(page.getByRole('button', { name: '模型设置', exact: true })).toHaveText('设置');
  await page.getByRole('button', { name: '模型设置' }).click();
  const dialog = page.getByRole('dialog', { name: '模型设置' });
  await expect(dialog.getByText('当前为离线样例模式')).toBeVisible();
  await expect(dialog.getByText('本次保存仅更新本地配置，不会请求模型服务。运行模式由启动参数控制。')).toBeVisible();
  await dialog.getByLabel('API Base URL').fill('http://127.0.0.1:11434/v1');
  await dialog.getByLabel('模型名称').fill('qwen2.5-coder');
  await dialog.getByLabel('API Key').fill('local-secret-value');
  await dialog.getByLabel('最大输出 Token', {exact: true}).fill('8192');
  await dialog.getByLabel('思考模式', {exact: true}).selectOption('off');
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  await expect(dialog.getByLabel('API Key')).toHaveValue('');
  await expect(page.locator('body')).not.toContainText('local-secret-value');
  expect(puts).toHaveLength(1);
  expect(puts[0]).toMatchObject({
    base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5-coder', timeout: 45, max_output_tokens: 8192, thinking_mode: 'off', api_key: 'local-secret-value',
  });
  await expect(dialog.getByLabel('最大输出 Token', {exact: true})).toHaveValue('8192');
  await expect(dialog.getByLabel('思考模式', {exact: true})).toHaveValue('off');

  await dialog.getByLabel('API Base URL').fill('http://localhost:1234/v1');
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByRole('alert')).toContainText('服务地址已改变');
  expect(puts).toHaveLength(1);
  await dialog.getByRole('button', { name: '使用无密钥服务' }).click();
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  expect(puts[1]).toMatchObject({ base_url: 'http://localhost:1234/v1', model: 'qwen2.5-coder', timeout: 45, clear_api_key: true });
  await dialog.getByLabel('API Key').fill('replacement-secret');
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();

  await dialog.getByRole('button', { name: '移除已保存密钥' }).click();
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  expect(puts[3]).toMatchObject({
    base_url: 'http://localhost:1234/v1', model: 'qwen2.5-coder', timeout: 45, clear_api_key: true,
  });
  await dialog.getByLabel('模型名称').fill('my-custom-coder-model');
  await dialog.getByRole('button', {name: '保存设置'}).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  expect(puts[4].model).toBe('my-custom-coder-model');
  await dialog.getByRole('button', {name: '关闭模型设置'}).click();
  await page.getByRole('button', {name: '模型设置', exact: true}).click();
  await expect(dialog.getByLabel('模型名称')).toHaveValue('my-custom-coder-model');
  await dialog.getByLabel('最大输出 Token', {exact: true}).fill('');
  await dialog.locator('#model-timeout').fill('600');
  await dialog.getByRole('button', {name: '保存设置'}).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  expect(puts[5]).toMatchObject({max_output_tokens: null, timeout: 600});
  await page.reload();
  await page.getByRole('button', {name: '模型设置', exact: true}).click();
  await expect(dialog.getByLabel('最大输出 Token', {exact: true})).toHaveValue('');
  await expect(dialog.locator('#model-timeout')).toHaveValue('600');
  expect(unexpected).toEqual([]);
});

test('损坏配置在手机设置页可恢复，保存后仍标明尚未验证', async ({ page }) => {
  let settings: ModelSettings = {
mode: 'live', base_url: '', model: '', timeout: 45, api_key_configured: false,
    config_error: '本机模型配置无法读取。原文件将保留，请重新保存设置。', last_request: 'not_run'
};
  const unexpected: string[] = [];
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/health') return route.fulfill({ json: { status: 'ok', mode: 'live', model_configured: false } });
    if (path === '/api/sessions') return route.fulfill({ json: { sessions: [] } });
    if (path === '/api/settings/model') {
      if (route.request().method() === 'PUT') settings = { ...settings, ...route.request().postDataJSON(), config_error: null };
      return route.fulfill({ json: settings });
    }
    unexpected.push(path); await route.abort();
  });
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto('/');
  await expect(page.getByRole('button', {name: '模型设置', exact: true})).toHaveText('设置');
  await page.getByRole('button', { name: '模型设置' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('alert')).toContainText('配置无法读取');
  await dialog.getByLabel('API Base URL').fill('http://localhost:11434/v1');
  await dialog.getByLabel('模型名称').fill('local-model');
  await dialog.getByRole('button', { name: '保存设置' }).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await expect(dialog).toContainText('尚未验证');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  expect(unexpected).toEqual([]);
});

test('输入框切换模型保留草稿，来源设置维护可选列表，刷新恢复且不生成回答', async ({page}) => {
  let settings: ModelSettings = {mode:'live', base_url:'https://model.example/v1', model:'coder-a',
    timeout:45, api_key_configured:true, source_name:'我的兼容服务', models:['coder-a','coder-b']};
  const writes: Record<string, unknown>[] = [];
  const unexpected: string[] = [];
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === '/api/health') return route.fulfill({json:{status:'ok', mode:'live', model_configured:true}});
    if (path === '/api/sessions') return route.fulfill({json:{sessions:[]}});
    if (path === '/api/sessions/model-picker-fixture') return route.fulfill({json:{
      id:'model-picker-fixture', repo:{full_name:'demo/code',url:'https://github.com/demo/code',commit:'a'.repeat(40),
        default_branch:'main', tree:[],recommended_paths:[],description:''},
      files:[],messages:[],guide:null,active_task:null,mode:'live',created_at:'2026-10-22',updated_at:'2026-10-22',
    }});
    if (path === '/api/settings/model') {
      if (request.method() === 'PUT') {
        const body = request.postDataJSON(); writes.push(body);
        settings = {...settings,...body,models:[...new Set([...(body.models ?? settings.models ?? []),body.model])]};
      }
      return route.fulfill({json:settings});
    }
    unexpected.push(request.method()+' '+path); await route.abort();
  });
  await page.goto('/?session=model-picker-fixture');
  const draft=page.getByLabel('发送消息给鉴微');
  await draft.fill('这个问题切换模型后还要保留');
  const trigger=page.getByRole('button',{name:'选择模型',exact:true});
  await expect(trigger).toContainText('coder-a');
  await trigger.click();
  await expect(page.getByRole('menu',{name:'模型选择'})).toContainText('我的兼容服务');
  await page.getByRole('menuitemradio',{name:'coder-b',exact:true}).click();
  await expect(trigger).toContainText('coder-b');
  await expect(draft).toHaveValue('这个问题切换模型后还要保留');
  expect(writes[0]).toEqual({base_url:'https://model.example/v1',model:'coder-b',timeout:45});
  await trigger.click();
  await page.getByRole('menuitem',{name:'管理模型来源'}).click();
  const dialog=page.getByRole('dialog',{name:'模型设置'});
  await expect(dialog.getByRole('heading',{name:'模型来源',exact:true})).toBeVisible();
  await dialog.getByLabel('来源名称').fill('我的新来源名称');
  await dialog.getByLabel('可选模型列表').fill('coder-a\ncoder-b\ncustom-coder');
  await dialog.getByRole('button',{name:'保存设置'}).click();
  await expect(dialog.getByText('模型设置已保存。')).toBeVisible();
  await dialog.getByRole('button',{name:'关闭模型设置'}).click();
  await page.setViewportSize({width:320,height:700});
  await page.getByRole('navigation',{name:'切换工作区域'}).getByRole('button',{name:'对话',exact:true}).click();
  await trigger.click();
  const custom=page.getByRole('menuitemradio',{name:'custom-coder',exact:true});
  await expect(custom).toBeVisible();
  const menuBox=await page.getByRole('menu').boundingBox();
  expect(menuBox!.x).toBeGreaterThanOrEqual(0);
  expect(menuBox!.x+menuBox!.width).toBeLessThanOrEqual(320);
  await custom.click();
  await expect(trigger).toContainText('custom-coder');
  await expect(draft).toHaveValue('这个问题切换模型后还要保留');
  await page.reload();
  await page.getByRole('navigation',{name:'切换工作区域'}).getByRole('button',{name:'对话',exact:true}).click();
  await expect(trigger).toContainText('custom-coder');
  expect(unexpected).toEqual([]);
  expect(writes).toHaveLength(3);
});
