import { request, type FullConfig } from '@playwright/test';

export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL;
  const client = await request.newContext({ baseURL });
  try {
    const response = await client.get('/api/health');
    if (!response.ok() || (await response.json()).mode !== 'offline') {
      throw new Error('浏览器测试仅允许离线测试服务。请启动 serve_test.py，不要使用真实学习数据库。');
    }
  } finally {
    await client.dispose();
  }
}
