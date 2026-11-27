'use strict';

const {randomBytes} = require('node:crypto');
const {readFile} = require('node:fs/promises');
const vscode = require('vscode');
const {Backend} = require('./backend');

const panelType = 'yuema.workbench';
const workbenchViewId = 'yuema.workbenchView';
const snapshotScheme = 'yuema-snapshot';
let backend;

function requireLocalWorkspace() {
  if (!vscode.workspace.isTrusted || vscode.env.remoteName || vscode.env.uiKind === vscode.UIKind.Web) {
    throw new Error('鉴微需要桌面 VS Code 中受信任的本机工作区。');
  }
}

async function responseData(response) {
  if (response.ok) return response.json();
  const failure = await response.json().catch(() => null);
  throw new Error(failure?.error?.message || `鉴微请求失败（HTTP ${response.status}）。`);
}

function defaultWorkspacePath() {
  const folders = vscode.workspace.workspaceFolders;
  return folders?.length === 1 && folders[0].uri.scheme === 'file' ? folders[0].uri.fsPath : '';
}

async function workbenchHtml(webview, assets, hash) {
  const index = await readFile(vscode.Uri.joinPath(assets, 'index.html').fsPath, 'utf8');
  const nonce = randomBytes(18).toString('base64');
  const context = JSON.stringify({workspacePath: defaultWorkspacePath(), hash}).replaceAll('<', '\\u003c');
  const csp = `default-src 'none'; script-src ${webview.cspSource} 'nonce-${nonce}'; style-src ${webview.cspSource} 'unsafe-inline'; img-src ${webview.cspSource} data:`;
  const html = index.replace(/(href|src)="(?:\.\/|\/)?(assets\/[a-zA-Z0-9_.-]+|favicon\.svg)"/g,
    (_, attribute, asset) => `${attribute}="${webview.asWebviewUri(vscode.Uri.joinPath(assets, asset))}"`);
  return html.replace('<head>', () => `<head>
    <meta http-equiv="Content-Security-Policy" content="${csp}">
    <script nonce="${nonce}">window.__YUEMA_EDITOR__ = ${context};</script>`);
}

async function openSnapshot(path, line) {
  const query = new URLSearchParams(path.split('?')[1]);
  const filename = query.get('path')?.split('/').at(-1) || 'source.txt';
  const version = path.split('/')[2].slice(0, 8);
  const side = query.get('side') === 'old' ? '旧侧' : '快照';
  const ref = vscode.Uri.from({scheme: snapshotScheme, path: `/${version}/${side}/${filename}`,
    query: new URLSearchParams({source: path}).toString()});
  const document = await vscode.workspace.openTextDocument(ref);
  const row = Math.min(Math.max(1, Math.trunc(line) || 1), document.lineCount) - 1;
  await vscode.window.showTextDocument(document, {
    viewColumn: vscode.ViewColumn.Beside, preview: true, selection: document.lineAt(row).range,
  });
}

async function perform(message, globalState) {
  requireLocalWorkspace();
  switch (message.operation) {
    case 'api': {
      const response = await backend.request(message.method, message.path, message.body);
      return {status: response.status, body: await response.text(), contentType: response.headers.get('Content-Type') ?? ''};
    }
    case 'export': {
      const response = await backend.request('GET', message.path, undefined, 'export');
      if (!response.ok) await responseData(response);
      const filename = /^[\p{L}\p{N}_-]+\.md$/u.test(message.filename) ? message.filename : 'jianwei.md';
      const root = defaultWorkspacePath();
      const destination = await vscode.window.showSaveDialog({
        defaultUri: root ? vscode.Uri.joinPath(vscode.Uri.file(root), filename) : undefined,
        filters: {Markdown: ['md']},
      });
      if (destination) await vscode.workspace.fs.writeFile(destination, new Uint8Array(await response.arrayBuffer()));
      return;
    }
    case 'snapshot':
      await openSnapshot(message.path, message.line);
      return;
    case 'chatgptSignIn': {
      const session = await responseData(await backend.request('POST', '/settings/chatgpt/sign-in', {
        profile_id: message.profileId, consent: !!message.consent,
      }));
      const url = new URL(session.authorization_url);
      if (url.origin !== 'https://auth.openai.com' || url.pathname !== '/api/accounts/authorize' || url.username || url.password) {
        throw new Error('ChatGPT 授权地址不在官方登录域名。');
      }
      if (!await vscode.env.openExternal(vscode.Uri.parse(url.href))) {
        await backend.request('DELETE', '/settings/chatgpt/sign-in');
        throw new Error('无法打开 ChatGPT 登录页。');
      }
      return;
    }
    case 'chatgptUsage':
      await vscode.env.openExternal(vscode.Uri.parse('https://chatgpt.com/settings/usage'));
      return;
    case 'chatgptWelcome': {
      if (!/^[a-f0-9]{32}$/.test(message.profileId)) throw new Error('ChatGPT 账号信息无效。');
      const key = 'chatgpt.welcome.' + message.profileId;
      if (globalState.get(key)) return;
      await globalState.update(key, true);
      await vscode.window.showInformationMessage('已授权使用 ChatGPT 套餐', {
        modal: true, detail: '在对话或审阅中选择 ChatGPT 模型并提交，会使用此账号的套餐额度。可在模型设置管理用量。',
      }, '知道了');
      return;
    }
    case 'copy':
      await vscode.env.clipboard.writeText(message.text);
      return;
    case 'confirm': {
      const [text, ...detail] = message.text.split('\n');
      return await vscode.window.showWarningMessage(text, {modal: true, detail: detail.join('\n')}, '确认删除') === '确认删除';
    }
    default:
      throw new Error('鉴微不支持此操作。');
  }
}

function activate(context) {
  const output = vscode.window.createOutputChannel('鉴微');
  const assets = vscode.Uri.joinPath(context.extensionUri, 'web');
  backend = new Backend({
    bundle: vscode.Uri.joinPath(context.extensionUri, 'backend').fsPath,
    storage: context.globalStorageUri.fsPath,
    configuration: () => vscode.workspace.getConfiguration('yuema'),
    output,
  });
  let sidebar;
  let sidebarHash;

  function bindWorkbench(surface) {
    let ready = false;
    let pendingHash;
    const navigate = hash => {
      if (ready) void surface.webview.postMessage({type: 'yuema.navigate', hash});
      else pendingHash = hash;
    };
    surface.webview.options = {enableScripts: true, localResourceRoots: [assets]};
    const listener = surface.webview.onDidReceiveMessage(async message => {
      if (message?.type === 'yuema.ready') {
        ready = true;
        if (pendingHash !== undefined) {
          navigate(pendingHash);
          pendingHash = undefined;
        }
        return;
      }
      if (message?.type !== 'yuema.request' || !Number.isInteger(message.id)) return;
      const reply = {type: 'yuema.reply', id: message.id};
      try {
        reply.value = await perform(message, context.globalState);
      } catch (error) {
        reply.error = error.message;
        if (message.operation !== 'api') void vscode.window.showErrorMessage(reply.error);
      }
      await surface.webview.postMessage(reply);
    });
    surface.onDidDispose(() => listener.dispose());
    return {
      navigate,
      async load(hash) { surface.webview.html = await workbenchHtml(surface.webview, assets, hash); },
    };
  }

  async function showWorkbench(hash) {
    requireLocalWorkspace();
    const workbench = sidebar;
    if (!workbench && hash !== undefined) sidebarHash = hash;
    await vscode.commands.executeCommand(`${workbenchViewId}.focus`);
    if (hash !== undefined) workbench?.navigate(hash);
  }

  async function previewWorkspace() {
    requireLocalWorkspace();
    const folders = vscode.workspace.workspaceFolders ?? [];
    const folder = folders.length > 1 ? await vscode.window.showWorkspaceFolderPick() : folders[0];
    if (!folder) {
      if (!folders.length) throw new Error('先在 VS Code 中打开一个本地 Git 仓库文件夹。');
      return;
    }
    if (folder.uri.scheme !== 'file') throw new Error('请选择本机 Git 仓库。');
    const range = await vscode.window.showQuickPick([
      {label: '工作区改动', scope: 'worktree'}, {label: '已暂存改动', scope: 'staged'},
    ], {placeHolder: '选择要固定的 Git 改动'});
    if (!range) return;
    const snapshot = await vscode.window.withProgress(
      {location: vscode.ProgressLocation.Notification, title: '鉴微正在固定 Git 改动'},
      async () => responseData(await backend.request('POST', '/reviews/preview', {
        repo_path: folder.uri.fsPath, scope: range.scope,
      })));
    await showWorkbench(`#review/preview/${snapshot.id}`);
  }

  function command(name, action) {
    return vscode.commands.registerCommand(name, async () => {
      try { await action(); }
      catch (error) { void vscode.window.showErrorMessage(error.message); }
    });
  }

  context.subscriptions.push(output, backend,
    command('yuema.openWorkbench', () => showWorkbench()),
    command('yuema.previewWorkspace', previewWorkspace),
    vscode.window.registerWebviewViewProvider(workbenchViewId, {
      async resolveWebviewView(view, {state}) {
        requireLocalWorkspace();
        const workbench = bindWorkbench(view);
        sidebar = workbench;
        view.onDidDispose(() => {
          if (sidebar === workbench) sidebar = undefined;
        });
        const hash = sidebarHash ?? state?.hash;
        sidebarHash = undefined;
        await workbench.load(hash);
      },
    }, {webviewOptions: {retainContextWhenHidden: true}}),
    vscode.window.registerWebviewPanelSerializer(panelType, {
      async deserializeWebviewPanel(panel, state) {
        requireLocalWorkspace();
        await bindWorkbench(panel).load(state?.hash);
      },
    }),
    vscode.workspace.registerTextDocumentContentProvider(snapshotScheme, {
      async provideTextDocumentContent(uri) {
        requireLocalWorkspace();
        const path = new URLSearchParams(uri.query).get('source');
        const source = await responseData(await backend.request('GET', path, undefined, 'snapshot'));
        return source.content;
      },
    }));
}

function deactivate() {
  backend?.dispose();
}

module.exports = {activate, deactivate};
