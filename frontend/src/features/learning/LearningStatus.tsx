import { Check, CircleAlert, LoaderCircle, Sparkles, X } from 'lucide-react';
import { api, errorMessage } from '../../api';
import { inEditor } from '../../workbenchHost';
import type { Task } from '../../types';
import type { useLearningSession } from './useLearningSession';

export function LearningStatus({learning}: {learning: ReturnType<typeof useLearningSession>}) {
  const {health, healthError, refreshHealth, refreshHistory, error, setError, busy, pollError, task,
    submitting, retryPolling, action, trackTask, notice, chatgptModels, chatgptLoading} = learning;
  const failedTask = task?.status === 'failed' || task?.status === 'interrupted';
  return (
          <div className="status-region" aria-live="polite">
            {healthError && (
              <div className="banner warning">
                <CircleAlert size={16} />
                <span>无法连接后端服务。</span>
                <button
                  onClick={() => {
                    void refreshHealth().then(current => {
                      if (current) return refreshHistory();
                    }).catch(cause => setError(errorMessage(cause)));
                  }}
                >
                  重新连接
                </button>
              </div>
            )}
            {!inEditor && health?.mode === "offline" && (
              <div className="banner info">
                <Sparkles size={16} />
                <span>离线样例模式：使用固定仓库与示例回答。</span>
              </div>
            )}
            {!inEditor && health?.mode !== "offline" &&
              health &&
              !health.model_configured && !chatgptModels.length && !chatgptLoading && (
                <div className="banner warning">
                  <CircleAlert size={16} />
                  <span>
                    选择已连接的模型或添加一个模型来源，即可开始聊天。
                  </span>
                  <span>请使用右上角模型设置。</span>
                </div>
              )}
            {error && (
              <div className="banner error" role="alert">
                <CircleAlert size={16} />
                <span>{error}</span>
                <button
                  className="icon-button"
                  aria-label="关闭错误提示"
                  onClick={() => setError("")}
                >
                  <X size={14} />
                </button>
              </div>
            )}
            {(busy || failedTask || pollError) && (
              <div
                className={`banner ${failedTask || pollError ? "error" : "info"}`}
                role={failedTask || pollError ? "alert" : "status"}
              >
                {busy && !pollError ? (
                  <LoaderCircle className="spin" size={16} />
                ) : (
                  <CircleAlert size={16} />
                )}
                <span>
                  {pollError ||
                    (failedTask
                      ? task?.error?.message || "上次操作已中断，可以手动重试。"
                      : submitting
                        ? "正在提交…"
                        : inEditor ? "正在处理…" : "正在处理，结果将自动保存。")}
                </span>
                {pollError ? (
                  <button
                    onClick={() => {
                      retryPolling();
                    }}
                  >
                    恢复查询
                  </button>
                ) : failedTask ? (
                  <button
                    disabled={submitting}
                    onClick={() =>
                      void action(async () =>
                        trackTask(
                          await api<Task>(`/tasks/${task!.id}/retry`, {}),
                        ),
                      )
                    }
                  >
                    重试
                  </button>
                ) : null}
              </div>
            )}
            {!inEditor && notice && !busy && (
              <div className="banner success">
                <Check size={16} />
                <span>{notice}</span>
              </div>
            )}
          </div>
  );
}
