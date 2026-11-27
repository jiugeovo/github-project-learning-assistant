import type { ReactNode } from 'react';
import { ArrowRight, Braces, FolderGit2 } from 'lucide-react';

export function LearningStart({onPractice, children}: {onPractice: () => void; children: ReactNode}) {
  return <section className="learning-start" aria-label="选择开始方式">
    <article className="learning-launch">
      <div className="learning-launch-copy">
        <span className="learning-launch-icon"><FolderGit2 size={23} aria-hidden="true"/></span>
        <h1>打开一个项目</h1>
        <p>读源码、提问、审阅改动，沿着同一条对话继续。</p>
      </div>
      {children}
    </article>
    <article className="learning-practice">
      <span className="learning-practice-icon"><Braces size={26} aria-hidden="true"/></span>
      <h2>预测练习</h2>
      <p>先判断代码会怎样运行，再逐步核对它的执行路径。</p>
      <button type="button" onClick={onPractice}>开始预测练习<ArrowRight size={16}/></button>
    </article>
  </section>;
}
