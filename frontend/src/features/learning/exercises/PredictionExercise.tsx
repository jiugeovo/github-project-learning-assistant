import { useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowLeft, ArrowRight, Check, CircleCheck, Code2, Lightbulb, RotateCcw } from 'lucide-react';
import sample from './navigationCase.json';
import './prediction.css';

type Version = typeof sample.versions[number];

function CodeFragment({path, code, start, highlighted}: {path: string; code: string; start: number; highlighted: number[]}) {
  return <div className="prediction-source">
    <div className="prediction-source-heading"><Code2 size={14} /><span>{path}</span><small>L{start}–L{start + code.split('\n').length - 1}</small></div>
    <pre>{code.split('\n').map((line, index) => <span key={index} className={highlighted.includes(start + index) ? 'prediction-code-line active' : 'prediction-code-line'}>
      <span className="prediction-line-number" aria-hidden="true">{start + index}</span><code>{line || ' '}</code>
    </span>)}</pre>
  </div>;
}

function PredictionChoices({title, name, value, onChange, options}: {
  title: string; name: string; value: string; onChange: (value: string) => void;
  options: {value: string; label: string; detail: string}[];
}) {
  return <fieldset className="prediction-question">
    <legend>{title}</legend>
    {options.map(option => <label key={option.value} className={value === option.value ? 'prediction-choice selected' : 'prediction-choice'}>
      <input type="radio" name={name} value={option.value} checked={value === option.value}
        aria-label={option.label} required onChange={() => onChange(option.value)} />
      <span><strong>{option.label}</strong><small>{option.detail}</small></span>
    </label>)}
  </fieldset>;
}

function ExecutionWalkthrough({version, stepIndex, onStep}: {version: Version; stepIndex: number; onStep: (index: number) => void}) {
  const step = version.trace[stepIndex];
  return <section className="prediction-walkthrough" aria-label="逐步执行核对">
    <div className="prediction-step-heading"><h3>跟着代码走一遍</h3><span>步骤 {stepIndex + 1} / {sample.steps.length}</span></div>
    <div className="prediction-steps" role="group" aria-label="查看执行步骤">
      {sample.steps.map((title, index) => <button type="button" key={title} aria-label={`${index + 1}. ${title}`} aria-pressed={stepIndex === index} onClick={() => onStep(index)}><span>{index + 1}</span>{title}</button>)}
    </div>
    <dl className="prediction-state">
      <div><dt>当前页面</dt><dd>{step.screen === 'review' ? '审阅' : '学习'}</dd></div>
      <div><dt>地址 hash</dt><dd><code>{step.hash || '空字符串'}</code></dd></div>
      <div><dt>ref 保存的 hash</dt><dd><code>{step.saved_hash ?? '没有保存地址的 ref'}</code></dd></div>
      {stepIndex === 3 && <div><dt>初始化读到的 ID</dt><dd><code>{version.trace[3].restored_id ?? 'null'}</code></dd></div>}
    </dl>
    <div className="prediction-step-actions">
      <button type="button" disabled={stepIndex === 0} onClick={() => onStep(stepIndex - 1)}><ArrowLeft size={14} />上一步</button>
      <button type="button" disabled={stepIndex === sample.steps.length - 1} onClick={() => onStep(stepIndex + 1)}>下一步<ArrowRight size={14} /></button>
    </div>
  </section>;
}

function PredictionAttempt({version, onNextVersion}: {version: Version; onNextVersion: () => void}) {
  const [hash, setHash] = useState('');
  const [restoration, setRestoration] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const [hintOpen, setHintOpen] = useState(false);
  const [stepIndex, setStepIndex] = useState(0);
  const actualHash = version.trace[2].hash;
  const restoredId = version.trace[3].restored_id;
  const hashCorrect = hash === actualHash;
  const restorationCorrect = restoration === (restoredId ? 'id' : 'none');
  const score = Number(hashCorrect) + Number(restorationCorrect);
  const selectedCount = Number(Boolean(hash)) + Number(Boolean(restoration));
  const showReader = submitted && stepIndex === 3;
  function reset() { setHash(''); setRestoration(''); setSubmitted(false); setHintOpen(false); setStepIndex(0); }
  function check(event: FormEvent) { event.preventDefault(); setSubmitted(true); setStepIndex(0); }

  return <>
    <ol className="prediction-progress" aria-label="练习流程">
      {['阅读源码', '作出预测', '核对过程'].map((title, index) => {
        const active = submitted ? 2 : selectedCount ? 1 : 0;
        return <li key={title} className={index <= active ? 'reached' : ''} aria-current={index === active ? 'step' : undefined}><span>{index + 1}</span>{title}</li>;
      })}
    </ol>
    <div className="prediction-workbench">
      <div className="prediction-code-area">
        <div className="prediction-section-heading"><span>01</span><h2>读这一条执行路径</h2><small>历史固定源码</small></div>
        <div className="prediction-scenario">
          <p>从已保存的审阅记录开始，初始地址是 <code>{sample.initial_hash}</code>。</p>
          <ol>{sample.steps.map(action => <li key={action}>{action}</li>)}</ol>
        </div>
        {submitted && <ExecutionWalkthrough {...{version, stepIndex}} onStep={setStepIndex} />}
        {!showReader && <CodeFragment path={version.path} code={version.code} start={version.start_line}
          highlighted={!submitted ? [] : stepIndex === 0 ? [56, 57, 58] : [59, 60, 61, 62]} />}
        <details className="prediction-reader" open={showReader}>
          <summary>刷新时，代码怎样读取记录 ID？</summary>
          <CodeFragment path={version.reader_path} code={version.reader} start={version.reader_start_line} highlighted={showReader ? [93, 94, 95, 97] : []} />
        </details>
      </div>
      <aside className="prediction-answer-area" aria-label="预测与反馈">
        <div className="prediction-section-heading"><span>02</span><h2>先写下你的判断</h2><small>已选 {selectedCount} / 2</small></div>
        <p className="prediction-answer-intro">不用猜作者的意图，按代码实际写入和读取的值判断。</p>
        <form className="prediction-form" onSubmit={check}>
          <PredictionChoices title="返回审阅后，地址中的 hash 是什么？" name="prediction-hash" value={hash}
            onChange={value => {setHash(value); setSubmitted(false);}} options={[
              {value: '#review', label: '只保留审阅入口', detail: '#review'},
              {value: sample.initial_hash, label: '保留原记录地址', detail: '#review/原记录 ID'},
            ]} />
          <PredictionChoices title="刷新后，初始化能否读回原记录 ID？" name="prediction-restoration" value={restoration}
            onChange={value => {setRestoration(value); setSubmitted(false);}} options={[
              {value: 'id', label: '能读回原记录 ID', detail: '重新打开同一条记录'},
              {value: 'none', label: '读不到记录 ID', detail: '无法从当前地址恢复该记录'},
            ]} />
          <button className="prediction-hint-trigger" type="button" aria-expanded={hintOpen} aria-controls="prediction-hint" onClick={() => setHintOpen(value => !value)}><Lightbulb size={15} />{hintOpen ? '收起提示' : '给我一个提示'}</button>
          {hintOpen && <p className="prediction-hint" id="prediction-hint">把“组件是否还在”和“地址里有没有 ID”分开追踪。刷新会重新初始化，再检查读取方拿到了什么。</p>}
          <div className="prediction-actions">
            <button className="primary-button" type="submit" disabled={!hash || !restoration}><Check size={15} />核对预测</button>
            <button className="text-button" type="button" onClick={reset}><RotateCcw size={14} />重新预测</button>
          </div>
        </form>
        {submitted && <section className={`prediction-result ${score === 2 ? 'correct' : 'needs-review'}`} aria-label="预测核对结果">
          <div className="prediction-result-title"><CircleCheck size={19} /><p role="status">两项预测答对 {score} / 2 项。</p></div>
          <div className="prediction-result-item"><span>{hashCorrect ? '✓ 地址判断正确' : '回看地址写入'}</span><p>返回后为 <code>{actualHash}</code></p></div>
          <div className="prediction-result-item"><span>{restorationCorrect ? '✓ 恢复判断正确' : '回看初始化读取'}</span><p>刷新后{restoredId ? '能读回原记录 ID' : '读不到记录 ID'}。</p></div>
          <p className="prediction-takeaway">{version.explanation}</p>
          <p className="prediction-next-help">切换执行步骤，对照高亮的源码和值。</p>
          <button type="button" className="text-button" onClick={onNextVersion}>换一个版本再预测<ArrowRight size={14} /></button>
        </section>}
      </aside>
    </div>
    <details className="prediction-origin">
      <summary>案例来源与核对依据</summary>
      <p>{sample.source_label}（{sample.source_date}）。这段历史代码与当前工作区代码分开保存。</p>
      <p>结果来自本地导航逻辑的执行记录，使用状态、ref 和地址测试桩，只核对页面切换及刷新读取；不代表完整浏览器运行。练习不调用模型。</p>
      <p>样例指纹 <code>{version.input_sha256.slice(0, 12)}</code>。源码路径和行号见上方代码。</p>
    </details>
  </>;
}

export function PredictionExercise({onClose}: {onClose: () => void}) {
  const [versionIndex, setVersionIndex] = useState(0);
  const version = sample.versions[versionIndex];
  return <section className="prediction-exercise" id="prediction-panel" aria-label="代码预测练习">
    <div className="prediction-heading">
      <div><span className="eyebrow">PREDICT & CHECK</span><h1>代码预测练习</h1><p>{sample.title}</p></div>
      <button type="button" className="text-button" onClick={onClose}><ArrowLeft size={15} />返回项目资料</button>
    </div>
    <div className="prediction-version-bar">
      <div className="prediction-versions" role="group" aria-label="选择代码版本">
        {sample.versions.map((item, index) => <button type="button" key={item.id} aria-pressed={versionIndex === index} onClick={() => setVersionIndex(index)}>{item.label}</button>)}
      </div>
      <span className="prediction-kind"><span />固定导航案例 · 本地核对</span>
    </div>
    <PredictionAttempt key={version.id} version={version} onNextVersion={() => setVersionIndex(value => (value + 1) % sample.versions.length)} />
  </section>;
}
