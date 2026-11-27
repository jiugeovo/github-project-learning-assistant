import { useEffect, useRef, useState } from 'react';
import { api, errorMessage, safeExternalUrl } from '../api';
import { inEditor } from '../workbenchHost';
import { EditorSourceButton } from './HostActions';
import type { Citation, SessionDetail, SourceFile } from '../types';

export function SourceReader({ session, target, busy, onPosition, onAsk }: {
  session: SessionDetail; target: Citation | null; busy: boolean;
  onPosition: (path: string, line: number) => Promise<void>;
  onAsk: (text: string) => void;
}) {
  const [path, setPath] = useState(target?.path || session.learning?.current_path || session.files[0]?.path || '');
  const [source, setSource] = useState<SourceFile | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [range, setRange] = useState<[number, number]>([target?.start_line || session.learning?.current_line || 1, target?.end_line || session.learning?.current_line || 1]);
  const [jump, setJump] = useState({ line: range[0] });
  const [windowStart, setWindowStart] = useState(Math.max(0, range[0] - 31));
  const scrollArea = useRef<HTMLDivElement>(null);
  const positionCallback = useRef(onPosition);
  const busyRef = useRef(busy);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const pendingPosition = useRef<{ path: string; line: number } | null>(null);
  positionCallback.current = onPosition;
  busyRef.current = busy;

  useEffect(() => {
    if (target) { setPath(target.path); setRange([target.start_line, target.end_line]); setJump({ line: target.start_line }); }
  }, [target]);
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    setLoading(true); setError(''); setSource(null);
    void api<SourceFile>(`/sessions/${encodeURIComponent(session.id)}/source?path=${encodeURIComponent(path)}`)
      .then(file => { if (!cancelled) setSource(file); })
      .catch(cause => { if (!cancelled) setError(errorMessage(cause)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [session.id, path]);
  useEffect(() => {
    if (!source || source.path !== path || !scrollArea.current) return;
    const first = Math.max(1, Math.min(jump.line, Math.max(1, source.line_count)));
    scrollArea.current.scrollTop = (first - 1) * 24;
    setWindowStart(Math.max(0, Math.floor(scrollArea.current.scrollTop / 24) - 30));
    remember(first);
  }, [source, jump]);
  useEffect(() => () => {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    const position = pendingPosition.current;
    if (position && !busyRef.current) void positionCallback.current(position.path, position.line).catch(() => { });
  }, []);

  function remember(line: number) {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    pendingPosition.current = { path, line };
    saveTimer.current = setTimeout(() => {
      pendingPosition.current = null;
      if (!busyRef.current) void positionCallback.current(path, line).catch(cause => setError(errorMessage(cause)));
    }, 350);
  }
  const lines = source?.content.split(/\r?\n/) ?? [];
  if (lines.at(-1) === '') lines.pop();
  const windowEnd = Math.min(lines.length, windowStart + 100);
  const invalidRange = source && (range[0] > Math.max(1, source.line_count) || range[1] > Math.max(1, source.line_count));
  function ask() {
    if (!source) return;
    const text = lines.slice(range[0] - 1, range[1]).join('\n');
    if (text.length > 3200) { setError('选中的代码过长，请减少到 3200 字符以内。'); return; }
    onAsk(`请解释 \`${path}\` L${range[0]}–L${range[1]} 的这段代码：\n\n\`\`\`\n${text}\n\`\`\``);
  }
  const github = source && session.repo?.url && session.mode !== 'offline' ? safeExternalUrl(`${session.repo.url}/blob/${source.commit}/${path.split('/').map(encodeURIComponent).join('/')}#L${range[0]}-L${range[1]}`) : undefined;
  return <section className="source-reader" aria-label="源码阅读">
    <label className="reader-file">已保存的文件<select aria-label="选择源码文件" value={path} onChange={event => { setPath(event.target.value); setRange([1, 1]); setJump({ line: 1 }); }}>
      {session.files.map(file => <option key={file.path} value={file.path}>{file.path}</option>)}
    </select></label>
    <div className="reader-toolbar"><span>固定版本 {session.repo?.commit.slice(0, 8)} · {source?.line_count ?? '…'} 行</span>
      {source && <EditorSourceButton path={`/sessions/${encodeURIComponent(session.id)}/source?path=${encodeURIComponent(path)}`} line={range[0]}/>}
      {github && <a href={github} target="_blank" rel="noopener noreferrer">在 GitHub 查看</a>}
    </div>
    {!inEditor && <p className="reader-help">点击行号选择一行，Shift 点击选择范围；拖选代码会选择对应的完整行。</p>}
    {loading && <p role="status">正在读取本机快照…</p>}
    {error && <p className="field-error" role="alert">{error}</p>}
    {invalidRange && <p className="field-error" role="alert">引用行号超出当前快照范围，请核对来源。已打开对应文件。</p>}
    <div className="source-lines" ref={scrollArea} tabIndex={0} aria-label="源码正文" onScroll={() => {
      if (!source) return;
      const line = Math.max(1, Math.min(source.line_count, Math.floor((scrollArea.current?.scrollTop ?? 0) / 24) + 1));
      setWindowStart(Math.max(0, line - 31));
      remember(line);
    }} onPointerUp={() => {
      const selection = window.getSelection();
      if (!selection || selection.isCollapsed || !scrollArea.current?.contains(selection.anchorNode) || !scrollArea.current.contains(selection.focusNode)) return;
      const lineOf = (node: Node | null) => Number((node instanceof Element ? node : node?.parentElement)?.closest('[data-line]')?.getAttribute('data-line'));
      const start = lineOf(selection.anchorNode), end = lineOf(selection.focusNode);
      if (start && end) { setRange([Math.min(start, end), Math.max(start, end)]); remember(Math.min(start, end)); }
    }}>
      <div aria-hidden="true" style={{ height: windowStart * 24 }} />
      {source && lines.slice(windowStart, windowEnd).map((line, offset) => {
        const index = windowStart + offset;
        return <div key={index} data-line={index + 1} className={index + 1 >= range[0] && index + 1 <= range[1] ? 'source-line highlighted' : 'source-line'}>
          <button type="button" aria-label={`选择第 ${index + 1} 行`} aria-pressed={index + 1 >= range[0] && index + 1 <= range[1]} onClick={event => {
            const next: [number, number] = event.shiftKey ? [Math.min(range[0], index + 1), Math.max(range[0], index + 1)] : [index + 1, index + 1];
            setRange(next); window.getSelection()?.removeAllRanges(); remember(next[0]);
          }}>{index + 1}</button><code>{line || ' '}</code>
        </div>;
      })}
      <div aria-hidden="true" style={{ height: Math.max(0, lines.length - windowEnd) * 24 }} />
      {source && !source.line_count && <p>空文件</p>}
    </div>
    <div className="reader-actions"><span>已选 L{range[0]}–L{range[1]}</span><button className="primary-button" type="button" disabled={!source || !source.line_count || busy || !!invalidRange} onClick={ask}>用选中代码提问</button></div>
  </section>;
}
