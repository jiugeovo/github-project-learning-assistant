import type { Dispatch, FormEvent, ReactNode, RefObject, SetStateAction } from 'react';
import { ArrowUp, Code2, LoaderCircle } from 'lucide-react';
import type { SessionDetail } from '../types';
export function Composer({ question, setQuestion, questionInput, session, busy, modelAvailable, ask, modelSelector }: { question: string; setQuestion: Dispatch<SetStateAction<string>>; questionInput: RefObject<HTMLTextAreaElement | null>; session: SessionDetail | null; busy: boolean; modelAvailable: boolean; ask: (event: FormEvent) => void; modelSelector: ReactNode; }) {
  return (
    <form className="composer" onSubmit={ask}>
      <div className="composer-topline"><span><Code2 size={14} />{session ? "基于已读取的源码" : "等待载入仓库"}</span><span>{question.length} / 4000</span></div>
      <label className="sr-only" htmlFor="question">
        向当前仓库提问
      </label>
      <textarea
        ref={questionInput}
        id="question"
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
        placeholder={
          !session
            ? "先载入一个仓库…"
            : !modelAvailable
              ? "配置聊天模型后开始提问…"
              : "关于这段源码，你想了解什么？"
        }
        disabled={!session || busy || !modelAvailable}
        rows={2}
        maxLength={4000}
        onKeyDown={(event) => {
          if (
            event.key === "Enter" &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing
          ) {
            event.preventDefault();
            if (!busy && question.trim() && session && modelAvailable)
              ask(event);
          }
        }}
      />
      <div className="composer-bottom">
        {modelSelector}
        <span className="composer-keyboard-hint">
          <CornerHint />
          Enter 发送 · Shift + Enter 换行
        </span>
        <button
          className="send-button"
          type="submit"
          disabled={
            !session || busy || !modelAvailable || !question.trim()
          }
          aria-label="发送问题"
        >
          {busy ? (
            <LoaderCircle size={17} className="spin" />
          ) : (
            <ArrowUp size={19} />
          )}
        </button>
      </div>
    </form>
  );
}
function CornerHint() {
  return (
    <span aria-hidden="true" className="keyboard-hint">
      ↵
    </span>
  );
}
