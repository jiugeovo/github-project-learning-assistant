import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { errorMessage } from '../../api';
import { reviewApi } from './api';
import { ReviewSourceLines, useReviewSource } from './ReviewSource';
import type { LineRange } from './ReviewSource';
import type { ManualFindingDraft, Review, SourceLocation } from './types';

const PAGE_SIZE = 40;

function FindingSourcePicker({review, file, range, onPickLine}: {
  review: Review; file: SourceLocation; range: LineRange | null;
  onPickLine: (line: number, extend: boolean) => void;
}) {
  const {source, error} = useReviewSource(review.snapshot_id, review.id, file);
  const [start, setStart] = useState(1);
  const [jump, setJump] = useState('');
  if (error) return <p className="review-message error" role="alert">{error}</p>;
  if (!source) return <p role="status">正在读取快照源码…</p>;
  const end = Math.min(start + PAGE_SIZE - 1, source.line_count);
  const target = Number(jump);
  const validJump = Number.isInteger(target) && target >= 1 && target <= source.line_count;
  const go = () => { if (validJump) setStart(target); };
  return <section className="review-source-panel manual-source-picker" aria-label="选择原审阅源码">
    <div className="manual-source-controls">
      <label>跳到行号 <input type="number" value={jump} onChange={event => setJump(event.target.value)}
        onKeyDown={event => {if (event.key === 'Enter') {event.preventDefault(); go();}}}/></label>
      <button type="button" disabled={!validJump} onClick={go}>定位</button>
      <button type="button" disabled={start === 1} onClick={() => setStart(Math.max(1, start - PAGE_SIZE))}>上一段</button>
      <button type="button" disabled={end === source.line_count} onClick={() => setStart(end + 1)}>下一段</button>
    </div>
    <p className="review-code-footer">快照 {source.fingerprint.slice(0, 8)} · L{start}–{end} / {source.line_count} 行</p>
    <ReviewSourceLines key={start} content={source.content} start={start} end={end} range={range} onPickLine={onPickLine}/>
  </section>;
}

export function ManualFindingDialog({review, busy, saveError, onSave, onClose}: {
  review: Review; busy: boolean; saveError: string;
  onSave: (draft: ManualFindingDraft) => Promise<string | null>; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [files, setFiles] = useState<SourceLocation[]>();
  const [readError, setReadError] = useState('');
  const [fileIndex, setFileIndex] = useState(0);
  const [selection, setSelection] = useState<{anchor: number; end: number} | null>(null);
  const [title, setTitle] = useState('');
  const [trigger, setTrigger] = useState('');
  const [impact, setImpact] = useState('');
  const [saveFailed, setSaveFailed] = useState(false);
  const file = files?.[fileIndex];
  const range = selection && {start_line: Math.min(selection.anchor, selection.end), end_line: Math.max(selection.anchor, selection.end)};
  const canSave = !!file && !!range && !!title.trim() && !!trigger.trim() && !!impact.trim() && !busy;

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  useEffect(() => {
    let current = true;
    const paths = review.snapshot.batches[review.batch_index]?.paths ?? [];
    void reviewApi.sourceOptions(review.id).then(({sources}) => {
      if (!current) return;
      setFiles(sources);
      setFileIndex(Math.max(0, sources.findIndex(source => source.side === 'new' && paths.includes(source.path))));
    }).catch(cause => {if (current) setReadError(errorMessage(cause));});
    return () => {current = false;};
  }, [review.id, review.snapshot, review.batch_index]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !range || !canSave) return;
    setSaveFailed(false);
    const id = await onSave({location: {...file, ...range}, title, trigger, impact});
    if (!id) {
      setSaveFailed(true);
      return;
    }
    dialog.current?.close();
    requestAnimationFrame(() => document.getElementById(`finding-${id}`)?.focus());
  }

  return <dialog ref={dialog} className="manual-finding-dialog" aria-labelledby="manual-finding-title"
    onClose={onClose} onCancel={event => {if (busy) event.preventDefault();}}>
    <header><h2 id="manual-finding-title">添加人工意见</h2></header>
    <form onSubmit={submit}>
      <div className="manual-finding-fields">
        <div className="manual-finding-source">
          {readError ? <p role="alert" className="review-message error">{readError}</p>
            : !files ? <p role="status">正在读取可选源码…</p>
            : !files.length ? <p>这次审阅的快照中没有可选的源码行。</p>
            : <label>快照文件<select value={fileIndex} disabled={busy}
                onChange={event => {setFileIndex(Number(event.target.value)); setSelection(null);}}>
                {files.map((source, index) => <option key={`${source.side}:${source.path}`} value={index}>
                  {source.path} · {source.side === 'old' ? '修改前' : '修改后'}
                </option>)}
              </select></label>}
          {file && <FindingSourcePicker key={`${file.side}:${file.path}`} review={review} file={file} range={range}
            onPickLine={(line, extend) => setSelection(current => ({anchor: extend && current ? current.anchor : line, end: line}))}/>}
          <p className="manual-selected-line" role="status">{range
            ? `已选 L${range.start_line}${range.start_line === range.end_line ? '' : `–L${range.end_line}`}`
            : '点击行号选择位置，按住 Shift 可选多行。'}</p>
        </div>
        <div className="manual-finding-notes">
          <label>问题标题<input required maxLength={200} value={title} disabled={busy} onChange={event => setTitle(event.target.value)}/></label>
          <label>触发条件<textarea required maxLength={2000} rows={3} value={trigger} disabled={busy} onChange={event => setTrigger(event.target.value)}/></label>
          <label>实际影响<textarea required maxLength={2000} rows={4} value={impact} disabled={busy} onChange={event => setImpact(event.target.value)}/></label>
          {saveFailed && <p role="alert" className="review-message error">{saveError || '暂时无法保存，请重试。'}</p>}
        </div>
      </div>
      <footer>
        <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>取消</button>
        <button type="submit" className="review-preview-button" disabled={!canSave}>{busy ? '正在保存…' : '保存人工意见'}</button>
      </footer>
    </form>
  </dialog>;
}
