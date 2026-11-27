type EditorState = {stored?: Record<string, string>; hash?: string};
type EditorApi = {
  postMessage: (message: object) => void;
  getState: () => EditorState | undefined;
  setState: (state: EditorState) => void;
};
type EditorContext = {workspacePath?: string; hash?: string};

declare global {
  interface Window {
    acquireVsCodeApi?: () => EditorApi;
    __YUEMA_EDITOR__?: EditorContext;
  }
}

const editor = window.acquireVsCodeApi?.();
export const inEditor = !!editor;
export const editorWorkspacePath = window.__YUEMA_EDITOR__?.workspacePath ?? '';
const initialHash = window.__YUEMA_EDITOR__?.hash;
if (editor && initialHash) replaceWorkbenchLocation({hash: initialHash});

type EditorReply = {type: 'yuema.reply'; id: number; value?: unknown; error?: string};
const pending = new Map<number, (reply: EditorReply) => void>();
let nextId = 0;
if (editor) {
  window.addEventListener('hashchange', rememberEditorRoute);
  window.addEventListener('message', event => {
    const message = event.data;
    if (message?.type === 'yuema.reply') {
      const finish = pending.get(message.id);
      pending.delete(message.id);
      finish?.(message);
    } else if (message?.type === 'yuema.navigate' && typeof message.hash === 'string') {
      location.hash = message.hash;
    }
  });
}

function rememberEditorRoute() {
  if (editor) editor.setState({...editor.getState(), hash: location.hash.startsWith('#review') ? location.hash : ''});
}

export function announceWorkbenchReady() {
  rememberEditorRoute();
  editor?.postMessage({type: 'yuema.ready'});
}

export function workbenchSessionId() {
  return new URLSearchParams(location.search).get('session');
}

export function replaceWorkbenchLocation({session, hash}: {session?: string | null; hash?: string}) {
  const address = new URL(location.href);
  if (session === null) address.searchParams.delete('session');
  else if (session) address.searchParams.set('session', session);
  if (hash !== undefined) address.hash = hash;
  history.replaceState(null, '', address);
  rememberEditorRoute();
}

function invokeEditor<T>(operation: string, fields: object): Promise<T> {
  if (!editor) return Promise.reject(new Error('此操作需要在 VS Code 中打开鉴微。'));
  const id = ++nextId;
  return new Promise((resolve, reject) => {
    pending.set(id, reply => reply.error ? reject(new Error(reply.error)) : resolve(reply.value as T));
    editor.postMessage({type: 'yuema.request', id, operation, ...fields});
  });
}

export type WorkbenchMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
export async function requestWorkbench(method: WorkbenchMethod, path: string, body?: unknown): Promise<Response> {
  if (editor) {
    const reply = await invokeEditor<{status: number; body: string; contentType: string}>('api', {method, path, body});
    return new Response(reply.body || null, {status: reply.status, headers: {'Content-Type': reply.contentType}});
  }
  return fetch('/api' + path, {
    method,
    headers: body === undefined ? undefined : {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function workbenchLink(hash = '') {
  const session = workbenchSessionId();
  const fromConversation = session && (hash || location.hash.startsWith('#review'));
  const base = fromConversation ? `/?session=${encodeURIComponent(session)}` : '/';
  return {
    href: editor ? hash || '#' : base + hash,
    onClick(event: {preventDefault: () => void}) {
      if (!editor) return;
      event.preventDefault();
      location.hash = hash;
    },
  };
}

export function saveInEditor(path: string, filename: string) {
  return invokeEditor<void>('export', {path, filename});
}

export function openSnapshotInEditor(path: string, line: number) {
  return invokeEditor<void>('snapshot', {path, line});
}

export function openChatGPTSignIn(profileId?: string, consent = false) {
  return invokeEditor<void>('chatgptSignIn', {profileId, consent});
}

export function openChatGPTUsage() {
  if (editor) return invokeEditor<void>('chatgptUsage', {});
  window.open('https://chatgpt.com/settings/usage', '_blank', 'noopener,noreferrer');
  return Promise.resolve();
}

export function showChatGPTWelcome(profileId: string) {
  return invokeEditor<void>('chatgptWelcome', {profileId});
}

export function confirmWorkbench(text: string) {
  return editor ? invokeEditor<boolean>('confirm', {text}).catch(() => false) : Promise.resolve(window.confirm(text));
}

export function copyWorkbenchText(text: string) {
  return editor ? invokeEditor<void>('copy', {text}) : navigator.clipboard.writeText(text);
}

export function editorPreference(key: string) {
  return editor?.getState()?.stored?.[key] ?? null;
}

export function saveEditorPreference(key: string, value: string | null) {
  if (!editor) return;
  const stored = {...editor.getState()?.stored};
  if (value === null) delete stored[key];
  else stored[key] = value;
  editor.setState({...editor.getState(), stored});
}
