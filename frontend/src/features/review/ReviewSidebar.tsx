import { useEffect, useRef, useState } from 'react';
import { Bookmark, MessageSquare, PanelLeftClose, Plus, Trash2 } from 'lucide-react';
import { ProjectMemoryManager } from './ProjectMemory';
import type { ReviewSession } from './useReviewSession';
import type { ConversationSummary } from './types';

type Props = {session: ReviewSession; onDismiss: () => void};
const dateFormat = new Intl.DateTimeFormat('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});

export function ReviewSidebar({session,onDismiss}: Props) {
  const {conversation,conversations,navigationBusy} = session;
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);
  const [deleteAttempted, setDeleteAttempted] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const newButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const dialog = deleteDialog.current;
    if (deleteTarget && dialog && !dialog.open) dialog.showModal();
  }, [deleteTarget]);

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleteAttempted(true);
    if (await session.deleteConversation(deleteTarget.id)) {
      deleteDialog.current?.close();
      requestAnimationFrame(() => newButton.current?.focus());
    }
  }

  return <>
    <aside className="review-sidebar" id="review-chats" aria-label="对话列表"
      onKeyDown={event => {if (event.key === 'Escape') onDismiss();}}>
      <div className="review-sidebar-heading"><h2>最近对话</h2>
        <button type="button" className="sidebar-dismiss" onClick={onDismiss} aria-label="收起对话列表"><PanelLeftClose size={17} /></button></div>
      <button ref={newButton} type="button" className="new-review" disabled={navigationBusy} onClick={() => {session.newConversation();onDismiss();}}><Plus size={16}/>新对话</button>
      <nav className="review-history" aria-label="审阅对话">
        {!conversations.length && <p>从「新对话」开始审阅。</p>}
        {conversations.map(chat => <div key={chat.id} className="review-chat-item">
          <button className="review-chat-row" data-chat-id={chat.id} type="button" disabled={navigationBusy}
            aria-current={conversation?.id === chat.id ? 'page' : undefined} title={chat.title}
            onClick={() => {if (conversation?.id !== chat.id) session.openConversation(chat.id);onDismiss();}}>
            <MessageSquare size={15} aria-hidden="true"/><span><strong>{chat.title}</strong>
              <small>{chat.repo_path && <span title={chat.repo_path}>{chat.repo_path.split(/[\\/]/).pop()} · </span>}
                <time dateTime={chat.updated_at}>{dateFormat.format(new Date(chat.updated_at))}</time></small></span>
          </button>
          <button type="button" className="review-chat-delete" title="删除对话" aria-label={'删除对话 ' + chat.title}
            disabled={navigationBusy} onClick={() => {setDeleteAttempted(false);setDeleteTarget(chat);}}>
            <Trash2 size={16} aria-hidden="true"/>
          </button>
        </div>)}
      </nav>
      <button type="button" className="review-memory-open" aria-haspopup="dialog" disabled={navigationBusy}
        onClick={() => setMemoryOpen(true)}><Bookmark size={15}/>项目记忆</button>
    </aside>
    {memoryOpen && <ProjectMemoryManager session={session} onClose={() => setMemoryOpen(false)}/>}
    {deleteTarget && <dialog ref={deleteDialog} className="review-delete-dialog" aria-labelledby="review-delete-title"
      aria-describedby="review-delete-details" aria-busy={navigationBusy}
      onClose={() => setDeleteTarget(null)} onCancel={event => {if (navigationBusy) event.preventDefault();}}>
      <h2 id="review-delete-title">删除对话？</h2>
      <p id="review-delete-details">将永久删除「{deleteTarget.title}」的预览、审阅和复查记录。已保存的经验仍可在「项目记忆」中查看。</p>
      {deleteAttempted && session.error && <p role="alert" className="review-message error">{session.error}</p>}
      <div className="review-delete-actions">
        <button type="button" disabled={navigationBusy} onClick={() => deleteDialog.current?.close()}>取消</button>
        <button type="button" className="review-delete-confirm" disabled={navigationBusy} onClick={() => void confirmDelete()}>删除对话</button>
      </div>
    </dialog>}
  </>;
}
