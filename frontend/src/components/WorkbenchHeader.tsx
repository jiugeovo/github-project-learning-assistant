import type { ReactNode } from 'react';
import { ArrowLeft, Code2 } from 'lucide-react';
import type { Health } from '../types';
import { workbenchLink } from '../workbenchHost';

export function WorkbenchHeader({health, disconnected, archive, children}: {
  health: Health | null; disconnected?: boolean; archive?: boolean; children: ReactNode;
}) {
  const offline = health?.mode === 'offline';
  const status = disconnected ? '服务未连接' : offline ? '离线样例' : health ? '本机运行' : '连接中';
  return <header className="workbench-header">
    <a className="workbench-brand" {...workbenchLink()} aria-label="鉴微首页">
      <span className="workbench-mark"><Code2 size={22} strokeWidth={2.2}/></span>
      <strong>鉴微</strong>
    </a>
    {archive && <a className="archive-return" {...workbenchLink()}><ArrowLeft size={15}/>返回项目对话</a>}
    <div className="workbench-tools">
      <div className={`service-pill ${disconnected ? 'disconnected' : offline ? 'offline' : ''}`} title={status}>
        <span className={`status-dot ${!health && !disconnected ? 'muted' : ''}`} aria-hidden="true"/>
        <span>{status}</span>
      </div>
      {children}
    </div>
  </header>;
}
