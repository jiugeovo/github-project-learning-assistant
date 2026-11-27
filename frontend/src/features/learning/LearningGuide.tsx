import { BookOpen, CircleAlert, RefreshCw, Sparkles } from 'lucide-react';
import { errorMessage } from '../../api';
import { Markdown, Source, GenerationDetails } from '../../components/Messages';
import { inEditor } from '../../workbenchHost';
import type { Citation, LearningState, SessionDetail } from '../../types';

type Props = {
  session: SessionDetail | null;
  busy: boolean;
  modelAvailable: boolean;
  generateGuide: () => void;
  saveLearning: (update: Partial<LearningState>) => Promise<void>;
  openSource: (citation: Citation) => void;
  setError: (message: string) => void;
};
export function LearningGuide({session, busy, modelAvailable, generateGuide, saveLearning, openSource, setError}: Props) {
  return (
                <section
                  id="guide-panel"
                  role="tabpanel"
                  aria-labelledby="guide-tab"
                  className="guide-panel"
                >
                  {(!inEditor || !!session?.guide?.steps.length) && <div className="section-description">
                    {!inEditor && <p>
                      {session?.guide
                        ? "顺着源码，逐步建立对项目的理解。"
                        : "从入口、核心实现到测试，组织阅读顺序。"}
                    </p>}
                    <button
                      className="text-button"
                      onClick={generateGuide}
                      disabled={busy || !session || !modelAvailable}
                    >
                      <RefreshCw size={13} />
                      {session?.guide ? "重新生成" : "生成路径"}
                    </button>
                  </div>}
                  {session?.guide?.steps.length ? (
                    <ol className="guide-steps">
                      {session.guide.steps.map((step, index) => (
                        <li key={`${step.path}-${index}`}>
                          <span className="step-number">
                            {String(index + 1).padStart(2, "0")}
                          </span>
                          <div>
                            <label className="step-complete"><input type="checkbox" aria-label={`标记完成步骤 ${index + 1}`} checked={session.learning?.completed.includes(index) ?? false} disabled={busy} onChange={event => { const completed = session.learning?.completed ?? []; void saveLearning({ completed: event.target.checked ? [...completed, index] : completed.filter(item => item !== index) }).catch(cause => setError(errorMessage(cause))); }} />已读</label>
                            <h3>{step.title}</h3>
                            <div className="markdown guide-reason">
                              <Markdown text={step.reason} />
                            </div>
                            {step.citation && (
                              <Source citation={step.citation} onOpen={openSource} />
                            )}
                          </div>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <div className="guide-empty">
                      {!inEditor && <>
                      <BookOpen size={28} />
                      <h3>为这个项目整理一条阅读路径</h3>
                      <p>
                        {!session
                          ? "先选择文件并创建学习会话。"
                          : !modelAvailable
                            ? "配置聊天模型后，可以生成阅读建议。"
                            : "根据已读取的源码，找到值得先看的文件。"}
                      </p>
                      </>}
                      <button
                        className="primary-button"
                        disabled={busy || !session || !modelAvailable}
                        onClick={generateGuide}
                      >
                        <Sparkles size={16} />
                        生成阅读路径
                      </button>
                    </div>
                  )}
                  {session?.guide?.insufficient && (
                    <div className="banner warning">
                      <CircleAlert size={16} />
                      <span>
                        {typeof session.guide.insufficient === "string"
                          ? session.guide.insufficient
                          : "当前资料不足以形成完整阅读路径，可以补充入口、源码或测试文件。"}
                      </span>
                    </div>
                  )}
                  <GenerationDetails data={session?.guide?.generation} />
                </section>
  );
}
