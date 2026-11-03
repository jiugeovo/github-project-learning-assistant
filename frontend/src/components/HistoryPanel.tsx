import type { Dispatch, RefObject, SetStateAction } from 'react';
import { FolderGit2, History, Plus, Search, ShieldCheck, Trash2, X } from 'lucide-react';
import type { SessionDetail, SessionSummary } from '../types';
export function HistoryPanel({ history, filteredHistory, session, busy, mobilePanel, newSession, historySearchInput, historySearch, setHistorySearch, showArchived, setShowArchived, openSession, onDelete }: {
history: SessionSummary[]; filteredHistory: SessionSummary[]; session: SessionDetail | null; busy: boolean; mobilePanel: string; newSession: () => void;
  historySearchInput: RefObject<HTMLInputElement | null>; historySearch: string; setHistorySearch: Dispatch<SetStateAction<string>>; showArchived: boolean; setShowArchived: Dispatch<SetStateAction<boolean>>; openSession: (id: string) => void; onDelete: (id: string) => void;
}) {
  return (
    <aside
      className={`history-panel ${mobilePanel === "history" ? "mobile-visible" : ""}`}
      aria-label="学习历史"
    >
      <button className="new-session" onClick={newSession} disabled={busy}>
        <Plus size={18} />
        新的学习会话
      </button>
      <div className="history-search"><Search size={15} /><input
        ref={historySearchInput}
        aria-label="搜索学习历史" placeholder="搜索学习记录" value={historySearch}
        onChange={(event) => setHistorySearch(event.target.value)} />
        {historySearch && <button type="button" aria-label="清除历史搜索" onClick={() => { setHistorySearch(""); historySearchInput.current?.focus(); }}><X size={14} /></button>}
      </div>
      <button type="button" className="archive-filter" aria-pressed={showArchived} onClick={() => setShowArchived(value => !value)}>{showArchived ? "返回学习历史" : "查看归档"}</button>
      <div className="panel-eyebrow">
        <span>学习历史</span>
        <span>
          {history.length ? String(history.length).padStart(2, "0") : ""}
        </span>
      </div>
      <div className="history-list">
        {!history.length ? (
          <div className="history-empty">
            <History size={22} />
            <p>从一个仓库开始</p>
            <span>学习记录会保存在这里</span>
          </div>
        ) : (
          filteredHistory.map((item) => (
            <div className="history-entry" key={item.id}>
            <button
              className={`history-item ${session?.id === item.id ? "active" : ""}`}
              aria-current={session?.id === item.id ? "page" : undefined}
              disabled={busy}
              onClick={() => openSession(item.id)}
            >
              <FolderGit2 size={17} />
              <span>
                <strong>{item.title || item.full_name.split("/").pop()}</strong>
                <small>
                  {item.full_name.split("/")[0]} · {item.file_count} 个文件
                </small>
                <time dateTime={item.updated_at}>
                  {new Date(item.updated_at).toLocaleDateString("zh-CN", {
                    month: "short",
                    day: "numeric",
                  })}
                </time>
              </span>
              {session?.id === item.id && <span className="current-dot" />}
            </button>
            <button type="button" className="history-delete" disabled={busy}
              aria-label={`删除对话 ${item.title || item.full_name}`}
              onClick={() => {
                if (window.confirm(`永久删除“${item.title || item.full_name}”？\n该会话的问答、回答版本、源码快照和笔记都会删除，此操作不能撤销。`)) onDelete(item.id);
              }}><Trash2 size={12} /><span>删除</span></button>
            </div>
          ))
        )}
        {history.length > 0 && !filteredHistory.length && <p className="history-no-results">没有匹配的学习记录</p>}
      </div>
      <div className="sidebar-bottom">
        <span className="local-icon">
          <ShieldCheck size={18} />
        </span>
        <div>
          <strong>你的本地工作台</strong>
          <small>学习记录保存在本机</small>
        </div>
      </div>
    </aside>
  );
}
