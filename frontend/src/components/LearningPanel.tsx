import { useEffect, useState } from 'react';
import type { LearningState, SessionDetail } from '../types';
import { confirmWorkbench } from '../workbenchHost';

export const emptyLearning: LearningState = { title: '', archived: false, current_path: '', current_line: 1, completed: [], notes: [] };

export function LearningPanel({ session, busy, onSave, onDelete }: {
  session: SessionDetail; busy: boolean;
  onSave: (update: Partial<LearningState>) => Promise<void>;
  onDelete: () => Promise<void>;
}) {
  const learning = session.learning ?? emptyLearning;
  const [title, setTitle] = useState(learning.title);
  const [text, setText] = useState('');
  const [status, setStatus] = useState('');
  const [saving, setSaving] = useState(false);
  useEffect(() => { setTitle(learning.title); }, [learning.title]);
  async function run(action: () => Promise<void>) {
    if (saving || busy) return;
    setSaving(true); setStatus('');
    try { await action(); setStatus('学习记录已保存。'); }
    catch (cause) { setStatus(cause instanceof Error ? cause.message : '保存失败，请重试。'); }
    finally { setSaving(false); }
  }
  return <details className="learning-panel"><summary>学习记录与会话管理</summary>
    <form onSubmit={event => { event.preventDefault(); void run(() => onSave({ title })); }}>
      <label>会话名称<input aria-label="会话名称" maxLength={120} value={title} onChange={event => setTitle(event.target.value)} placeholder={session.repo?.full_name || '开发对话'} /></label>
      <button type="submit" disabled={busy || saving}>保存名称</button>
    </form>
    <p>阅读进度：{learning.completed.length} / {session.guide?.steps.length ?? 0} 步</p>
    {learning.current_path && <p>上次位置：{learning.current_path} L{learning.current_line}</p>}
    <form onSubmit={event => { event.preventDefault(); if (!text.trim()) return; void run(async () => { await onSave({ notes: [...learning.notes, { text: text.trim(), path: learning.current_path }] }); setText(''); }); }}>
      <label>学习笔记<textarea aria-label="学习笔记" maxLength={4000} value={text} onChange={event => setText(event.target.value)} placeholder="记录理解与待解决的问题" /></label>
      <button type="submit" disabled={busy || saving || !text.trim()}>保存笔记</button>
    </form>
    {learning.notes.map((note, index) => <article className="learning-note" key={index}>
      <small>{note.path || '项目笔记'}</small><p>{note.text}</p>
      <button type="button" disabled={busy || saving} onClick={async () => { if (await confirmWorkbench('删除这条笔记？')) void run(() => onSave({ notes: learning.notes.filter((_, i) => i !== index) })); }}>删除笔记</button>
    </article>)}
    <div className="session-actions"><button type="button" disabled={busy || saving} onClick={() => void run(() => onSave({ archived: !learning.archived }))}>{learning.archived ? '恢复会话' : '归档会话'}</button>
      <button type="button" className="danger" disabled={busy || saving} onClick={async () => { if (await confirmWorkbench('永久删除当前对话？\n该对话的问答、审阅、源码快照和笔记将被删除。项目记忆可单独管理。')) void run(onDelete); }}>删除会话</button></div>
    <p role="status">{status}</p>
  </details>;
}
