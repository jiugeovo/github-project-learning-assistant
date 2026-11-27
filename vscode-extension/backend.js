'use strict';

const {spawn} = require('node:child_process');
const {mkdir} = require('node:fs/promises');
const path = require('node:path');
const {setTimeout: pause} = require('node:timers/promises');

const identifier = '[a-f0-9]{32}';
const session = `/sessions/${identifier}`;
const review = `/reviews/${identifier}`;
const finding = `${review}/findings/F[0-9]+`;
const sourceRoute = new RegExp(`^(?:${session}|${review}|/review-snapshots/${identifier})/source$`);
const exportRoute = new RegExp(`^(?:${session}|${review})/export$`);
const routes = {
  GET: [
    '/health', '/settings/model', '/settings/chatgpt', '/settings/chatgpt/models', '/sessions', session, `${session}/reviews`,
    `/tasks/${identifier}`, '/review-conversations', `/review-conversations/${identifier}`,
    '/review-memories', '/reviews', review, `${review}/sources`,
    `/review-snapshots/${identifier}/preview`, `${finding}/rechecks/${identifier}`,
  ],
  POST: [
    '/settings/chatgpt/(?:sign-in|sign-out)', '/previews', '/sessions', '/sessions/local', '/sessions/chat', `${session}/(?:files|guide|messages)`,
    `${session}/messages/${identifier}/regenerate`, `/tasks/${identifier}/retry`,
    '/review-conversations', '/reviews/preview', '/reviews', `${review}/(?:check|findings)`, `${finding}/rechecks`,
  ],
  PUT: ['/settings/model', '/settings/chatgpt/account', `${session}/learning`, `${finding}/project-memory`, `${finding}/rechecks/${identifier}`],
  PATCH: [finding],
  DELETE: ['/settings/chatgpt/sign-in', session, `/review-conversations/${identifier}`, '/review-memories/[0-9]+'],
};
const apiRoutes = new Map(Object.entries(routes).map(([method, patterns]) =>
  [method, new RegExp(`^(?:${patterns.join('|')})$`)]));

function allowedPath(method, target, operation = 'api') {
  if (typeof target !== 'string' || !target.startsWith('/') || target.includes('#')) return false;
  const pathname = target.split('?', 1)[0];
  if (operation === 'snapshot') return sourceRoute.test(pathname);
  if (operation === 'export') return exportRoute.test(pathname);
  return apiRoutes.get(method)?.test(pathname) || (method === 'GET' && sourceRoute.test(pathname));
}

function localAddress(value) {
  let address;
  try { address = new URL(value); } catch {}
  if (!address || address.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(address.hostname) ||
      address.pathname !== '/' || address.username || address.password || address.search || address.hash) {
    throw new Error('鉴微服务地址须为本机 HTTP 地址，例如 http://127.0.0.1:8000。');
  }
  return address.origin;
}

async function ready(address) {
  try {
    const response = await fetch(address + '/api/runtime', {redirect: 'error', signal: AbortSignal.timeout(1500)});
    if (!response.ok) return false;
    const info = await response.json();
    return info.product === 'yuema' && info.protocol === 2;
  } catch {
    return false;
  }
}

class Backend {
  constructor({bundle, storage, configuration, output}) {
    this.bundle = bundle;
    this.storage = storage;
    this.configuration = configuration;
    this.output = output;
  }

  endpoint() {
    if (this.connection) return this.connection;
    this.connection = this.connect().catch(cause => {
      this.connection = undefined;
      throw cause;
    });
    return this.connection;
  }

  async connect() {
    const configuration = this.configuration();
    const existing = configuration.get('backendUrl').trim();
    if (existing) {
      const address = localAddress(existing);
      if (!await ready(address)) throw new Error('无法连接鉴微 V2。请确认服务正在运行，或清空 yuema.backendUrl。');
      return address;
    }
    await mkdir(this.storage, {recursive: true});
    const python = configuration.get('pythonPath').trim() || 'python';
    const mode = configuration.get('mode');
    const child = spawn(python, ['-B', '-X', 'utf8', path.join(this.bundle, 'serve_editor.py'),
      '--storage', this.storage, '--mode', mode], {cwd: this.bundle, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe']});
    this.child = child;
    child.stderr.setEncoding('utf8').on('data', message => this.output.append(message));
    child.once('exit', () => {
      if (this.child === child) {
        this.child = undefined;
        this.connection = undefined;
      }
    });
    try {
      const port = await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('鉴微本机服务启动超时。')), 30000);
        const finish = (callback, value) => {
          clearTimeout(timer);
          child.stdout.off('data', readPort);
          callback(value);
        };
        let buffer = '';
        function readPort(chunk) {
          buffer += chunk;
          const newline = buffer.indexOf('\n');
          if (newline < 0) return;
          try {
            const info = JSON.parse(buffer.slice(0, newline));
            if (info.product === 'yuema' && typeof info.error === 'string') {
              finish(reject, new Error(info.error));
              return;
            }
            if (info.product !== 'yuema' || !Number.isInteger(info.port) || info.port < 1 || info.port > 65535) {
              throw new Error('invalid runtime');
            }
            finish(resolve, info.port);
          } catch {
            finish(reject, new Error('鉴微服务启动时返回了无效的地址。'));
          }
        }
        child.stdout.setEncoding('utf8').on('data', readPort);
        child.once('error', () => finish(reject, new Error('无法启动 Python。请设置 yuema.pythonPath。')));
        child.once('exit', () => finish(reject, new Error('鉴微服务提前退出。请安装 Python 依赖并查看「鉴微」输出。')));
      });
      const address = `http://127.0.0.1:${port}`;
      const deadline = Date.now() + 10000;
      do {
        if (await ready(address)) {
          this.output.appendLine(`鉴微服务已启动（${mode}） ${address}`);
          return address;
        }
        if (child.exitCode !== null) break;
        await pause(120);
      } while (Date.now() < deadline);
      throw new Error('鉴微本机服务未就绪。请查看「鉴微」输出。');
    } catch (error) {
      child.kill();
      throw error;
    }
  }

  async request(method, target, body, operation) {
    if (!allowedPath(method, target, operation)) throw new Error('鉴微不支持此请求。');
    const address = await this.endpoint();
    try {
      return await fetch(address + '/api' + target, {
        method, redirect: 'error', signal: AbortSignal.timeout(120000),
        headers: body === undefined ? undefined : {'Content-Type': 'application/json'},
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new Error('鉴微本机服务未返回，请检查「鉴微」输出。');
    }
  }

  dispose() {
    this.child?.stdin.end();
  }
}

module.exports = {Backend};
