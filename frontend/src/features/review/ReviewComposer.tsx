import { ChevronUp, LoaderCircle, Send } from 'lucide-react';
import { ModelSelector } from '../../components/ModelSelector';
import { inEditor, openChatGPTUsage } from '../../workbenchHost';
import { ProjectMemoryToggle } from './ProjectMemory';
import { pending, scopeNames } from './types';
import type { ReviewSession } from './useReviewSession';

export function ReviewComposer({session, onSettings}: {session: ReviewSession; onSettings: () => void}) {
  const {snapshot, purpose, setPurpose, review, batch, setBatch, model, modelError, health, modelAvailable, busy, start, selectModel} = session;
  const {chatgptSelection, chatgptModels, selectChatGPTModel} = session;
  const selectionError = chatgptSelection && !modelAvailable ? 'ChatGPT 连接或模型已变更，请重新选择。' : modelError;
  const sending = pending(review);
  const payload = session.useProjectMemory ? '本批代码和匹配到的项目记忆' : '本批代码';
  const destination = model?.source_name || model?.base_url || '所选模型来源';
  const offline = health?.mode === 'offline';
  const readsSources = snapshot?.options.context_mode === 'agent';
  return <footer className="review-composer" aria-label="审阅输入区">
    <div className="review-compose-box">
      <label className={inEditor ? 'sr-only' : undefined} htmlFor="review-purpose">审阅关注点</label>
      <textarea id="review-purpose" value={purpose} onChange={event => setPurpose(event.target.value)} disabled={busy}
        rows={2} maxLength={3000} placeholder={inEditor ? '审阅关注点' : '这次改动希望重点核对什么？'} />
      <div className="review-compose-actions">
        <ModelSelector settings={model} busy={busy} error={selectionError} taskLabel="审阅" onSelect={selectModel} onManage={onSettings}
          chatgpt={{models: chatgptModels, selected: chatgptSelection?.model, onSelect: selectChatGPTModel}} />
        {snapshot && (snapshot.batch_count > 1 ? <label className="review-batch-choice"><span className="sr-only">审阅批次</span>
          <select value={batch} disabled={busy} onChange={e => setBatch(Number(e.target.value))}>
            {snapshot.batches.map((b,i) => <option key={i} value={i} disabled={!!snapshot.recheck_of && !snapshot.recheck_of.related_batches.includes(i)}>
              第 {i + 1}/{snapshot.batch_count} 批 · {b.paths.length} 个文件</option>)}
          </select><ChevronUp size={12} /></label> : <span className="compose-scope">{scopeNames[snapshot.scope]}</span>)}
        {snapshot && <ProjectMemoryToggle session={session}/>}
        <button className="review-send" type="button" disabled={busy || !snapshot?.batch_count || !modelAvailable}
          aria-label={inEditor ? (sending ? '正在审阅当前批次' : '开始审阅当前批次') : undefined}
          onClick={() => snapshot && start(snapshot.id, batch, purpose)}>{sending ? <LoaderCircle size={15} className="spin"/> : <Send size={15}/>}
          {inEditor ? (sending ? '审阅中' : '审阅') : (sending ? '正在审阅当前批次…' : '开始审阅当前批次')}</button>
      </div>
    </div>
    {snapshot && (!inEditor || !offline) && <small className="compose-cost">{offline ? '离线演练使用模拟结果' :
      readsSources ? `${payload}和按需补读的快照源码将发往 ${chatgptSelection ? 'OpenAI（使用套餐额度）' : destination + '（可能计费）'}，最多 3 次模型请求。` :
      inEditor ? `${payload}将发往${chatgptSelection ? ' OpenAI（使用套餐额度）' : ` ${destination}（可能计费）`}。` :
      `开始后将${payload}发往${chatgptSelection ? 'OpenAI，使用已授权账号的 ChatGPT 套餐' : destination}，最多 1 次请求${chatgptSelection ? '。' : '，可能计费。'}`}</small>}
    {chatgptSelection && <button type="button" className="text-button" onClick={() => void openChatGPTUsage().catch(() => {})}>管理 ChatGPT 用量</button>}
  </footer>;
}
