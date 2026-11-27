import type { Dispatch, FormEvent, ReactNode, RefObject, SetStateAction } from 'react';
import { ArrowUp, LoaderCircle } from 'lucide-react';
import { inEditor } from '../workbenchHost';

type Props = {
  question: string; setQuestion: Dispatch<SetStateAction<string>>; questionInput: RefObject<HTMLTextAreaElement | null>;
  busy: boolean; modelAvailable: boolean; ask: (event: FormEvent) => void;
  modelSelector: ReactNode; projectAction?: ReactNode; context?: ReactNode; providerNotice?: string;
};
export function Composer({question, setQuestion, questionInput, busy, modelAvailable, ask,
  modelSelector, projectAction, context, providerNotice}: Props) {
  return (
    <form className="composer" onSubmit={ask}>
      {(!inEditor || context) && <div className="composer-topline">
        {context}
        {!inEditor && <span>{question.length} / 4000</span>}
      </div>}
      <label className="sr-only" htmlFor="question">
        发送消息给鉴微
      </label>
      <textarea
        ref={questionInput}
        id="question"
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
        placeholder={
          !modelAvailable ? "选择或配置模型后开始提问…" : "描述开发问题，或贴一段代码…"
        }
        disabled={busy}
        rows={2}
        maxLength={4000}
        onKeyDown={(event) => {
          if (
            event.key === "Enter" &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing
          ) {
            event.preventDefault();
            if (!busy && question.trim() && modelAvailable)
              ask(event);
          }
        }}
      />
      <div className="composer-bottom">
        {modelSelector}
        {projectAction}
        {!inEditor && <span className="composer-keyboard-hint">
          <CornerHint />
          Enter 发送 · Shift + Enter 换行
        </span>}
        <button
          className="send-button"
          type="submit"
          disabled={
            busy || !modelAvailable || !question.trim()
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
      {providerNotice && <p className="composer-provider-notice">{providerNotice}</p>}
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
