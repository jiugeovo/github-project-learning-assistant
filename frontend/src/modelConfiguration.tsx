import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { api, apiPut, errorMessage } from './api';
import { useChatGPTConnection } from './chatgptConnection';
import type { Health, ModelSettings, ModelSettingsUpdate } from './types';

function useConfiguration() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthReady, setHealthReady] = useState(false);
  const [healthError, setHealthError] = useState(false);
  const [model, setModel] = useState<ModelSettings | null>(null);
  const [modelError, setModelError] = useState('');
  const [modelChanging, setModelChanging] = useState(false);
  const started = useRef(false);
  const changing = useRef(false);
  const chatgpt = useChatGPTConnection(!!health?.chatgpt_available && health.mode === 'live');

  const refreshHealth = useCallback(async () => {
    try {
      const current = await api<Health>('/health');
      setHealth(current);
      setHealthError(false);
      return current;
    } catch {
      setHealthError(true);
      return null;
    } finally {
      setHealthReady(true);
    }
  }, []);

  const loadSettings = useCallback(async () => {
    const saved = await api<ModelSettings>('/settings/model');
    setModel(saved);
    setModelError('');
    return saved;
  }, []);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void refreshHealth();
    void loadSettings().catch(() => setModelError('无法读取模型配置，请在设置中重试。'));
  }, [refreshHealth, loadSettings]);

  async function saveSettings(update: ModelSettingsUpdate) {
    const saved = await apiPut<ModelSettings>('/settings/model', update);
    setModel(saved);
    setModelError('');
    setHealth(current => current ? {
      ...current,
      model_configured: saved.mode === 'offline' || Boolean(saved.base_url && saved.model),
    } : current);
    return saved;
  }

  async function selectModel(name: string) {
    if (!model || name === model.model || changing.current) return;
    changing.current = true;
    setModelChanging(true);
    setModelError('');
    try {
      await saveSettings({base_url: model.base_url, model: name, timeout: model.timeout});
    } catch (cause) {
      setModelError(errorMessage(cause));
    } finally {
      changing.current = false;
      setModelChanging(false);
    }
  }

  const modelAvailable = !!health && (health.mode === 'offline' || health.model_configured);
  return {health, healthReady, healthError, model, modelError, modelChanging, modelAvailable,
    refreshHealth, loadSettings, saveSettings, selectModel, chatgpt};
}

const ModelConfiguration = createContext<ReturnType<typeof useConfiguration> | null>(null);

function ChatGPTWelcome({onClose}: {onClose: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {if (!dialog.current?.open) dialog.current?.showModal();}, []);
  return <dialog ref={dialog} className="chatgpt-welcome" aria-label="已授权使用 ChatGPT 套餐" onClose={onClose}>
    <h2>已授权使用 ChatGPT 套餐</h2>
    <p>在对话或审阅中选择 ChatGPT 模型并提交，会使用此账号的套餐额度。可在模型设置管理用量。</p>
    <form method="dialog"><button type="submit" className="primary-button">知道了</button></form>
  </dialog>;
}

export function ModelConfigurationProvider({children}: {children: ReactNode}) {
  const config = useConfiguration();
  return <ModelConfiguration.Provider value={config}>
    {children}
    {config.chatgpt.welcome && <ChatGPTWelcome onClose={config.chatgpt.dismissWelcome}/>}
  </ModelConfiguration.Provider>;
}

export function useModelConfiguration() {
  const config = useContext(ModelConfiguration);
  if (!config) throw new Error('ModelConfigurationProvider is required');
  return config;
}
