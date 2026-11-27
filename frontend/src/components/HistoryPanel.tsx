import type { Dispatch, RefObject, SetStateAction } from 'react';
import { FolderGit2, History, MessageSquare, Plus, Search, ShieldCheck, Trash2, X } from 'lucide-react';
import type { SessionDetail, SessionSummary } from '../types';
import { confirmWorkbench, inEditor, workbenchLink } from '../workbenchHost';
export function HistoryPanel({ history, filteredHistory, session, busy, mobilePanel, newSession, historySearchInput, historySearch, setHistorySearch, showArchived, setShowArchived, openSession, onDelete, onAll }: {
history: SessionSummary[]; filteredHistory: SessionSummary[]; session: SessionDetail | null; busy: boolean; mobilePanel: string; newSession: () => void;
  historySearchInput: RefObject<HTMLInputElement | null>; historySearch: string; setHistorySearch: Dispatch<SetStateAction<string>>; showArchived: boolean; setShowArchived: Dispatch<SetStateAction<boolean>>; openSession: (id: string) => void; onDelete: (id: string) => void; onAll?: () => void;
}) {
  const rows = onAll ? history.slice(0, 5) : filteredHistory;
  return (
    <aside
      className={`history-panel ${mobilePanel === "history" ? "mobile-visible" : ""}`}
      aria-label="项目对话历史"
    >
      {!inEditor && <button className="new-session" onClick={newSession} disabled={busy}>
        <Plus size={18} />
        新对话
      </button>}
      {!onAll && <><div className="history-search"><Search size={15} /><input
        ref={historySearchInput}
        aria-label="搜索项目对话" placeholder="搜索对话" value={historySearch}
        onChange={(event) => setHistorySearch(event.target.value)} />
        {historySearch && <button type="button" aria-label="清除历史搜索" onClick={() => { setHistorySearch(""); historySearchInput.current?.focus(); }}><X size={14} /></button>}
      </div>
      <button type="button" className="archive-filter" aria-pressed={showArchived} onClick={() => setShowArchived(value => !value)}>{showArchived ? "返回对话历史" : "查看归档"}</button></>}
      {(!inEditor || history.length > 0) && <div className="panel-eyebrow">
        <span>{inEditor && showArchived ? '已归档' : '最近对话'}</span>
        {!inEditor && <span>
          {history.length ? String(history.length).padStart(2, "0") : ""}
        </span>}
      </div>}
      <div className="history-list">
        {!history.length ? (
          inEditor ? (!onAll && <p className="history-no-results">{showArchived ? '暂无归档' : '暂无对话'}</p>) : <div className="history-empty">
            <History size={22} />
            <p>从一个仓库开始</p>
            <span>项目对话会保存在这里</span>
          </div>
        ) : (
          rows.map((item) => (
            <div className="history-entry" key={item.id}>
            <button
              className={`history-item ${session?.id === item.id ? "active" : ""}`}
              aria-current={session?.id === item.id ? "page" : undefined}
              title={inEditor ? item.title || item.full_name : undefined}
              disabled={busy}
              onClick={() => openSession(item.id)}
            >
              {item.commit ? <FolderGit2 size={inEditor ? 14 : 17} /> : <MessageSquare size={inEditor ? 14 : 17} />}
              <span>
                <strong>{item.title || item.full_name.split("/").pop()}</strong>
                {!inEditor && <small>
                  {item.commit ? `${item.full_name.split("/")[0]} · ${item.file_count} 个文件` : '开发对话'}
                </small>}
                <time dateTime={item.updated_at}>
                  {new Date(item.updated_at).toLocaleDateString("zh-CN", {
                    month: "short",
                    day: "numeric",
                  })}
                </time>
              </span>
              {!inEditor && session?.id === item.id && <span className="current-dot" />}
            </button>
            <button type="button" className="history-delete" disabled={busy}
              aria-label={`删除对话 ${item.title || item.full_name}`}
              title={inEditor ? "删除对话" : undefined}
              onClick={async () => {
                if (await confirmWorkbench(`永久删除“${item.title || item.full_name}”？\n该对话的问答、审阅、源码快照和笔记将被删除。项目记忆可单独管理。`)) onDelete(item.id);
              }}><Trash2 size={13} />{!inEditor && <span>删除</span>}</button>
            </div>
          ))
        )}
        {history.length > 0 && !rows.length && <p className="history-no-results">没有匹配的对话</p>}
        {onAll && history.length > rows.length && <button type="button" className="archive-filter" onClick={onAll}>全部对话（{history.length}）</button>}
      </div>
      {!onAll && <div className="sidebar-bottom">
        <ShieldCheck size={16} aria-hidden="true"/>
        <a {...workbenchLink('#review')}>历史审阅</a>
      </div>}
    </aside>
  );
}
