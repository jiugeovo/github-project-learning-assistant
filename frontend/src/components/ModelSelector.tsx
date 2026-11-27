import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Settings2 } from 'lucide-react';
import type { ChatGPTModel } from '../chatgptConnection';
import type { ModelSettings } from '../types';
import { inEditor } from '../workbenchHost';

export function ModelSelector({settings, busy, error, onSelect, onManage, chatgpt, taskLabel = '问答'}: {
  settings: ModelSettings | null; busy: boolean; error: string;
  chatgpt?: {models: ChatGPTModel[]; selected?: string; onSelect: (id: string) => void; loading?: boolean};
  onSelect: (model: string) => Promise<void>; onManage: () => void; taskLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const models = [...new Set([...(settings?.models ?? []), ...(settings?.model ? [settings.model] : [])])];
  const selectedChatGPT = chatgpt?.selected;
  const selectedName = selectedChatGPT ? chatgpt.models.find(model => model.id === selectedChatGPT)?.name || selectedChatGPT
    : settings?.mode === 'offline' ? '离线样例' : settings?.model || '选择模型';
  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => {if (!container.current?.contains(event.target as Node)) setOpen(false);};
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, [open]);
  useEffect(() => {if (busy) setOpen(false);}, [busy]);

  return <div className="composer-model" ref={container} onKeyDown={event => {
    if (event.key === 'Escape') {setOpen(false); trigger.current?.focus();}
    if (!open || !['ArrowDown','ArrowUp','Home','End'].includes(event.key)) return;
    event.preventDefault();
    const items = [...(container.current?.querySelectorAll<HTMLButtonElement>('.model-menu button:not(:disabled)') ?? [])];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowUp' ? items.length - 1 : 1)) % items.length;
    items[next]?.focus();
  }}>
    <button type="button" className="model-picker-trigger" ref={trigger} disabled={busy}
      aria-label="选择模型" aria-haspopup="menu" aria-expanded={open} aria-controls="composer-model-menu"
      onClick={() => setOpen(value => !value)}>
      <span>{selectedName}</span><ChevronDown size={13} />
    </button>
    {open && <div id="composer-model-menu" className="model-menu" role="menu" aria-label="模型选择">
      {(!inEditor || models.length > 0) && <div className="model-menu-heading">{settings?.source_name || '当前模型来源'}{!inEditor && <small>选择后用于下一次{taskLabel}</small>}</div>}
      {models.map(model => <button type="button" role="menuitemradio" aria-checked={!selectedChatGPT && settings?.model === model}
        key={model} onClick={() => {setOpen(false); void onSelect(model); trigger.current?.focus();}}>
        <span>{model}</span>{!selectedChatGPT && settings?.model === model && <Check size={14} />}
      </button>)}
      {!inEditor && !models.length && !chatgpt?.models.length && <p>先在设置中添加兼容服务和模型。</p>}
      {!!chatgpt?.models.length && <>
        <div className="model-menu-heading">ChatGPT 套餐{!inEditor && <small>使用已授权账号的额度</small>}</div>
        {chatgpt.models.map(model => <button key={model.id} type="button" role="menuitemradio" aria-checked={selectedChatGPT === model.id}
          onClick={() => {setOpen(false); chatgpt.onSelect(model.id); trigger.current?.focus();}}>
          <span>{model.name}</span>{selectedChatGPT === model.id && <Check size={14} />}
        </button>)}
      </>}
      {chatgpt?.loading && <p role="status">正在读取 ChatGPT 模型…</p>}
      {!inEditor && settings?.mode === 'offline' && <p>当前为固定样例，模型选择会保存，回答仍为演示内容。</p>}
      <button type="button" role="menuitem" className="manage-model-source" onClick={() => {setOpen(false); onManage();}}><Settings2 size={14} />管理模型来源</button>
    </div>}
    {error && <p className="model-picker-error" role="alert">{error}</p>}
  </div>;
}
