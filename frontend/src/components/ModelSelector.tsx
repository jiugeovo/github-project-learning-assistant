import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Settings2 } from 'lucide-react';
import type { ModelSettings } from '../types';

export function ModelSelector({settings, busy, error, onSelect, onManage}: {
  settings: ModelSettings | null; busy: boolean; error: string;
  onSelect: (model: string) => Promise<void>; onManage: () => void;
}) {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const models = [...new Set([...(settings?.models ?? []), ...(settings?.model ? [settings.model] : [])])];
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
      <span>{settings?.mode === 'offline' ? '离线样例' : settings?.model || '选择模型'}</span><ChevronDown size={13} />
    </button>
    {open && <div id="composer-model-menu" className="model-menu" role="menu" aria-label="模型选择">
      <div className="model-menu-heading">{settings?.source_name || '当前模型来源'}<small>选择后用于下一次问答</small></div>
      {models.map(model => <button type="button" role="menuitemradio" aria-checked={settings?.model === model}
        key={model} onClick={() => {setOpen(false); void onSelect(model); trigger.current?.focus();}}>
        <span>{model}</span>{settings?.model === model && <Check size={14} />}
      </button>)}
      {!models.length && <p>先在设置中添加兼容服务和模型。</p>}
      {settings?.mode === 'offline' && <p>当前为固定样例，模型选择会保存，回答仍为演示内容。</p>}
      <button type="button" role="menuitem" className="manage-model-source" onClick={() => {setOpen(false); onManage();}}><Settings2 size={14} />管理模型来源</button>
    </div>}
    {error && <p className="model-picker-error" role="alert">{error}</p>}
  </div>;
}
