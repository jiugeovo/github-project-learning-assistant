import { useEffect, useRef, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, Code2, ExternalLink, FileCode2, RefreshCw } from "lucide-react";
import { safeExternalUrl } from "../api";
import { copyWorkbenchText, inEditor } from "../workbenchHost";
import type { Citation, Generation, Message } from "../types";

function CodeBlock({children, onDiscuss}: {children: ReactNode; onDiscuss: (code: string) => void}) {
  const pre = useRef<HTMLPreElement>(null);
  const [status, setStatus] = useState('');
  useEffect(() => {
    if (!status) return;
    const timer = setTimeout(() => setStatus(''), 2200);
    return () => clearTimeout(timer);
  }, [status]);
  async function copy() {
    try { await copyWorkbenchText(pre.current?.textContent ?? ''); setStatus('已复制'); }
    catch { setStatus('复制失败，请选择代码复制'); }
  }
  return <div className="reply-code"><div className="reply-code-tools">
    <button type="button" onClick={() => onDiscuss(pre.current?.textContent?.trimEnd() ?? '')}>追问这段</button>
    <button type="button" onClick={() => void copy()}>复制代码</button>
    <span role="status">{status}</span>
  </div><pre ref={pre}>{children}</pre></div>;
}

export function Markdown({text, onDiscussCode}: {text: string; onDiscussCode?: (code: string) => void}) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        pre: ({children}) => onDiscussCode ? <CodeBlock onDiscuss={onDiscussCode}>{children}</CodeBlock> : <pre>{children}</pre>,
        a: ({ href, children }) =>
          safeExternalUrl(href) ? (
            <a
              href={safeExternalUrl(href)}
              target="_blank"
              rel="noopener noreferrer"
            >
              {children}
            </a>
          ) : (
            <span>{children}</span>
          ),
        img: ({ alt }) => (
          <span className="omitted-image">
            {alt ? `[图片：${alt}]` : "[图片]"}
          </span>
        ),
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

export function Source({ citation, onOpen }: { citation: Citation; onOpen?: (citation: Citation) => void }) {
  const href = safeExternalUrl(citation.url);
  const content = (
    <>
      {citation.id && <strong>[{citation.id}]</strong>}
      <FileCode2 size={13} />
      <span>{citation.path}</span>
      {citation.side && <small>{citation.side === 'old' ? '修改前' : '修改后'}</small>}
      <small>
        L{citation.start_line}
        {citation.end_line !== citation.start_line
          ? `–${citation.end_line}`
          : ""}
      </small>
      {href && <ExternalLink size={11} />}
    </>
  );
  return onOpen ? <button type="button" className="source-link" onClick={() => onOpen(citation)}>{content}</button> : href ? (
    <a
      className="source-link"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
    >
      {content}
    </a>
  ) : (
    <span className="source-link">{content}</span>
  );
}

export function GenerationDetails({ data }: { data?: Generation | null }) {
  if (!data) return null;
  const label = (value: number | null) => value === null ? '未返回' : value.toLocaleString();
  return <details className="generation-details">
    <summary>{data.chunk_count ? `检索与用量 · ${data.chunk_count} 个片段` : '回答用量'} · {data.calls.length} 次调用</summary>
    {data.chunk_count > 0 && <p>{data.strategy === 'rewritten' ? '根据对话补查源码' : data.strategy === 'local_fallback' ? '本地检索回退' : '直接检索'} · 上下文 {data.context_chars.toLocaleString()} 字符</p>}
    {data.calls.map((call, index) => <p key={index}>
      {call.mode === 'offline' ? '离线样例 · ' : ''}
      {call.purpose === 'lookup_request' ? '补查请求' : call.purpose === 'rewrite' ? '检索词改写' : call.purpose === 'guide' ? '阅读建议' : '回答'}
      {' · '}{(call.duration_ms / 1000).toFixed(1)} 秒
      {' · '}输入 {label(call.input_tokens)} / 输出 {label(call.output_tokens)} Token
      {' · '}缓存命中 {label(call.cache_read_tokens)} Token
      {call.status !== 'succeeded' && ' · 未成功'}
    </p>)}
    {data.warnings.map((warning, index) => <p key={`warning-${index}`}>{warning}</p>)}
  </details>;
}

export function MessageCard({ message, offline, canRegenerate, busy, regenerating, onRegenerate, onSource, onDiscussCode }: {
  message: Message;
  offline: boolean;
  canRegenerate: boolean;
  busy: boolean;
  regenerating: boolean;
  onRegenerate: () => void;
  onSource?: (citation: Citation) => void;
  onDiscussCode?: (code: string) => void;
}) {
  const [viewedVersion, setViewedVersion] = useState<number | null>(null);
  const [copyStatus, setCopyStatus] = useState("");
  useEffect(() => setViewedVersion(null), [message.id, message.version]);
  useEffect(() => setCopyStatus(""), [viewedVersion, message.version]);
  useEffect(() => {
    if (!copyStatus) return;
    const timer = setTimeout(() => setCopyStatus(""), 2400);
    return () => clearTimeout(timer);
  }, [copyStatus]);
  const isAnswer = message.role === "assistant";
  const versions = message.versions ?? [{
    version: 1, content: message.content, citations: message.citations, created_at: message.created_at, generation: message.generation,
  }];
  const index = viewedVersion === null ? versions.length - 1
    : Math.max(0, versions.findIndex((item) => item.version === viewedVersion));
  const displayed = isAnswer ? versions[index] : message;
  const answerKey = `${message.id}:${isAnswer ? versions[index].version : "question"}`;
  const currentAnswerKey = useRef(answerKey);
  const copyRequest = useRef(0);
  currentAnswerKey.current = answerKey;
  async function copyAnswer() {
    const request = ++copyRequest.current;
    try {
      await copyWorkbenchText(displayed.content);
      if (currentAnswerKey.current === answerKey && request === copyRequest.current) setCopyStatus("已复制");
    } catch {
      if (currentAnswerKey.current === answerKey && request === copyRequest.current) setCopyStatus("复制失败，请选择正文复制");
    }
  }
  return (
    <article className={`message ${isAnswer ? "assistant-message" : "user-message"}`}
      aria-label={inEditor && !isAnswer ? "你的问题" : undefined}>
      {(isAnswer || !inEditor) && <div className="message-topline">
        <div className="message-label">
          {isAnswer ? <><span className="assistant-avatar"><Code2 size={14} /></span>鉴微
            {offline && <small>离线样例</small>}</>
            : <><span className="user-avatar">我</span>你</>}
        </div>
        {isAnswer && <button type="button" className="copy-answer" aria-label="复制回答" onClick={() => void copyAnswer()}>
          {copyStatus === "已复制" ? <Check size={14} /> : <Copy size={14} />}
          <span>{copyStatus === "已复制" ? "已复制" : "复制"}</span>
        </button>}
      </div>}
      <span className={copyStatus && copyStatus !== "已复制" ? "copy-status" : "sr-only"} role="status">{copyStatus}</span>
      {isAnswer && displayed.generation?.review && <p className="answer-review-context">审阅快照 · {displayed.generation.review.title}</p>}
      <div className="markdown"><Markdown key={answerKey} text={displayed.content} onDiscussCode={isAnswer ? onDiscussCode : undefined}/></div>
      {displayed.citations.length > 0 && (
        <div className="message-sources">
          <span className="sources-label">源码出处</span>
          {displayed.citations.map((citation, sourceIndex) => (
            <Source key={`${citation.path}-${citation.start_line}-${sourceIndex}`} citation={citation} onOpen={onSource} />
          ))}
        </div>
      )}
      {isAnswer && <GenerationDetails data={displayed.generation} />}
      {isAnswer && (!inEditor || canRegenerate || versions.length > 1) && (
        <div className="answer-actions">
          {(!inEditor || versions.length > 1) && <div className="answer-versions" aria-label="回答版本">
            {versions.length > 1 && <button type="button" disabled={index === 0}
              aria-label="查看上一版回答" onClick={() => setViewedVersion(versions[index - 1].version)}>上一版</button>}
            <span className="answer-version-label" aria-live="polite">
              第 {versions[index].version} / {versions.length} 版{index === versions.length - 1 ? " · 最新" : " · 历史"}
            </span>
            {versions.length > 1 && <button type="button" disabled={index === versions.length - 1}
              aria-label="查看下一版回答" onClick={() => setViewedVersion(versions[index + 1].version)}>下一版</button>}
          </div>}
          {canRegenerate && <button type="button" className="regenerate-answer" disabled={busy}
            onClick={onRegenerate} aria-label="重新生成回答">
            <RefreshCw size={14} className={regenerating ? "spin" : undefined} />
            {regenerating ? "生成中…" : "重新生成回答"}
          </button>}
          {!inEditor && versions.length > 1 && <p className="answer-version-note">查看旧版不会改变后续追问；追问与导出使用最新版。</p>}
          {canRegenerate && (!inEditor || !offline) && <p className="answer-version-note">
            {offline ? "离线样例：重新生成可能得到相同内容。" : inEditor ? "重新生成会再次调用模型，可能计费。" : "重新生成将调用模型并产生接口费用，旧版会保留。"}
          </p>}
        </div>
      )}
    </article>
  );
}
