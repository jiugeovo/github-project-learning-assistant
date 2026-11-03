import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, Dispatch, SetStateAction } from "react";
import { Settings2, X, LoaderCircle, CircleAlert, Check } from "lucide-react";
import { api, apiPut, errorMessage } from "../api";
import type { ModelSettings, ModelSettingsUpdate, Health } from "../types";
export function ModelSettingsPanel({ busy, onHealth, onSettings, settingsOpen, setSettingsOpen }: {
  busy: boolean; onHealth: Dispatch<SetStateAction<Health | null>>;
  onSettings: (settings: ModelSettings) => void;
  settingsOpen: boolean; setSettingsOpen: (open: boolean) => void;
}) {
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [settingsDraft, setSettingsDraft] = useState<ModelSettings | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [clearApiKey, setClearApiKey] = useState(false);
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsError, setSettingsError] = useState("");
  const [settingsNotice, setSettingsNotice] = useState("");
  const settingsDialog = useRef<HTMLElement>(null);
  const endpointChanged = !!modelSettings && !!settingsDraft && settingsDraft.base_url.trim().replace(/\/$/, "") !== modelSettings.base_url.replace(/\/$/, "");
  async function openModelSettings() {
    setSettingsLoading(true);
    setSettingsError("");
    setSettingsNotice("");
    try {
      const saved = await api<ModelSettings>("/settings/model");
      setModelSettings(saved);
      onSettings(saved);
      setSettingsDraft({ ...saved });
      setApiKeyInput("");
      setClearApiKey(false);
    } catch (cause) {
      setSettingsError(errorMessage(cause));
    } finally {
      setSettingsLoading(false);
    }
  }

  function resetModelSettings() {
    if (!modelSettings) return;
    setSettingsDraft({ ...modelSettings });
    setApiKeyInput("");
    setClearApiKey(false);
    setSettingsError("");
    setSettingsNotice("");
  }

  async function saveModelSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settingsDraft || settingsSaving) return;
    if (endpointChanged && modelSettings?.api_key_configured && !apiKeyInput.trim() && !clearApiKey) { setSettingsError("服务地址已改变，请重新填写密钥或选择无密钥。"); return; }
    setSettingsSaving(true);
    setSettingsError("");
    setSettingsNotice("");
    const enteredApiKey = apiKeyInput.trim();
    const payload: ModelSettingsUpdate = {
      base_url: settingsDraft.base_url.trim(),
      model: settingsDraft.model.trim(),
      timeout: Number(settingsDraft.timeout),
      source_name: settingsDraft.source_name?.trim() ?? '',
      models: settingsDraft.models ?? [],
      ...(enteredApiKey ? { api_key: enteredApiKey } : clearApiKey ? { clear_api_key: true } : {}),
    };
    try {
      const saved = await apiPut<ModelSettings>("/settings/model", payload);
      setModelSettings(saved);
      onSettings(saved);
      setSettingsDraft({ ...saved });
      setApiKeyInput("");
      setClearApiKey(false);
      onHealth((current) => current ? {
        ...current,
        model_configured: saved.mode === "offline" || Boolean(saved.base_url && saved.model),
      } : current);
      setSettingsNotice("模型设置已保存。");
    } catch (cause) {
      setSettingsError(errorMessage(cause));
    } finally {
      setSettingsSaving(false);
    }
  }

  useEffect(() => {
    if (settingsOpen) void openModelSettings();
  }, [settingsOpen]);

  useEffect(() => {
    if (!settingsOpen) return;
    const closeOnEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !settingsSaving) setSettingsOpen(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [settingsOpen, settingsSaving]);

  useEffect(() => {
    if (!settingsOpen || settingsLoading) return;
    settingsDialog.current?.querySelector<HTMLElement>("input, button")?.focus();
  }, [settingsOpen, settingsLoading]);

  function containSettingsFocus(event: KeyboardEvent<HTMLElement>) {
    if (event.key !== "Tab") return;
    const controls = [...(settingsDialog.current?.querySelectorAll<HTMLElement>(
      'button:not(:disabled), input:not(:disabled), textarea:not(:disabled)',
    ) ?? [])].filter((control) => control.offsetParent !== null);
    if (!controls.length) return;
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return <><button type="button" className="settings-trigger" aria-label="模型设置" title="管理模型来源" onClick={() => setSettingsOpen(true)}><Settings2 size={16} /><span>设置</span></button>
    {settingsOpen && (
      <div className="settings-backdrop" onMouseDown={(event) => {
        if (event.target === event.currentTarget && !settingsSaving) setSettingsOpen(false);
      }}>
        <section ref={settingsDialog} className="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title" aria-busy={settingsLoading || settingsSaving} onKeyDown={containSettingsFocus}>
          <div className="settings-heading">
            <div>
              <span className="eyebrow">LOCAL SERVICE</span>
              <h2 id="settings-title">模型设置</h2>
            </div>
            <button type="button" className="icon-button" aria-label="关闭模型设置" onClick={() => setSettingsOpen(false)} disabled={settingsSaving}>
              <X size={17} />
            </button>
          </div>
          {settingsLoading ? (
            <div className="settings-loading" role="status"><LoaderCircle size={17} className="spin" />读取本机配置…</div>
          ) : settingsDraft ? (
            <form className="settings-form" onSubmit={saveModelSettings}>
              {modelSettings?.config_error && <div className="settings-message error" role="alert">{modelSettings.config_error}</div>}
              <p className="settings-state">{modelSettings?.last_request === "succeeded" ? "最近请求成功" : modelSettings?.last_request === "failed" ? "最近请求失败，请检查配置" : "配置已保存状态不代表已连接；尚未验证"}</p>
              <div className={`settings-mode-status ${settingsDraft.mode}`}>
                <span className="status-dot" />
                <span><strong>{settingsDraft.mode === "offline" ? "当前为离线样例模式" : "当前为真实仓库模式"}</strong>
                  <small>{settingsDraft.mode === "offline"
                    ? "本次保存仅更新本地配置，不会请求模型服务。运行模式由启动参数控制。"
                    : "使用配置的模型，本地与远程端点均可。保存不发送请求。"}</small>
                </span>
              </div>
              <h3 className="settings-section-title">模型来源</h3>
              <label className="settings-field" htmlFor="model-source-name">
                <span>来源名称</span>
                <input id="model-source-name" maxLength={80} placeholder="例如 APINebula、我的本地模型"
                  value={settingsDraft.source_name ?? ''} onChange={event => setSettingsDraft({...settingsDraft, source_name: event.target.value})} />
              </label>
              <label className="settings-field" htmlFor="model-base-url">
                <span>API Base URL</span>
                <input id="model-base-url" type="url" autoComplete="url" placeholder="https://api.example.com/v1" required={settingsDraft.mode === "live"}
                  value={settingsDraft.base_url} onChange={(event) => setSettingsDraft({ ...settingsDraft, base_url: event.target.value })} />
              </label>
              <label className="settings-field" htmlFor="model-api-key">
                <span>API Key</span>
                <input id="model-api-key" type="password" autoComplete="new-password" placeholder={modelSettings?.api_key_configured ? "已保存密钥 · 留空则保留" : "输入服务商提供的 API Key"}
                  value={apiKeyInput} onChange={(event) => { setApiKeyInput(event.target.value); if (event.target.value) setClearApiKey(false); }} />
                <small>{modelSettings?.api_key_configured ? "密钥已保存在本机服务，不会回显；本机免鉴权服务可移除密钥。" : "密钥只发送到本机服务并保存在本地配置中；本机免鉴权服务可留空。"}</small>
                {(modelSettings?.api_key_configured || endpointChanged) && <button type="button" className={`settings-clear-key ${clearApiKey ? "selected" : ""}`} onClick={() => { setClearApiKey((value) => !value); setApiKeyInput(""); }}>
                  {clearApiKey ? "已选择无密钥" : endpointChanged ? "使用无密钥服务" : "移除已保存密钥"}
                </button>}
              </label>
              <label className="settings-field settings-timeout" htmlFor="model-timeout">
                <span>请求超时</span>
                <div><input id="model-timeout" type="number" min="1" max="300" step="1" required
                  value={settingsDraft.timeout} onChange={(event) => setSettingsDraft({ ...settingsDraft, timeout: Number(event.target.value) })} /><span>秒</span></div>
              </label>
              <h3 className="settings-section-title">可选模型</h3>
              <label className="settings-field" htmlFor="model-name">
                <span>默认模型</span>
                <input id="model-name" aria-label="模型名称" type="text" autoComplete="off" placeholder="例如 gpt-6.1-sol" required={settingsDraft.mode === "live"}
                  value={settingsDraft.model} onChange={(event) => setSettingsDraft({ ...settingsDraft, model: event.target.value })} />
                <small>填写服务商提供的模型 ID；日常使用可在问答输入框底部切换。</small>
              </label>
              <label className="settings-field" htmlFor="model-options">
                <span>可选模型列表</span>
                <textarea id="model-options" rows={3} maxLength={10000} placeholder="每行一个模型 ID"
                  value={(settingsDraft.models ?? []).join('\n')} onChange={event => setSettingsDraft({...settingsDraft, models: event.target.value.split('\n')})} />
                <small>每行一个当前来源支持的模型 ID。默认模型会自动加入列表，保存不调用模型。</small>
              </label>
              {settingsError && <div className="settings-message error" role="alert"><CircleAlert size={15} /><span>{settingsError}</span></div>}
              {settingsNotice && <div className="settings-message success" role="status"><Check size={15} /><span>{settingsNotice}</span></div>}
              <div className="settings-footer">
                <button type="button" className="settings-reset" onClick={resetModelSettings} disabled={settingsSaving || !modelSettings}>撤销修改</button>
                <div>
                  <button type="button" className="secondary-button" onClick={() => setSettingsOpen(false)} disabled={settingsSaving}>取消</button>
                  <button type="submit" className="primary-button" disabled={settingsSaving || busy || !settingsDraft || (settingsDraft.mode === "live" && (!settingsDraft.base_url.trim() || !settingsDraft.model.trim()))}>
                    {settingsSaving ? <LoaderCircle size={15} className="spin" /> : <Check size={15} />}
                    保存设置
                  </button>
                </div>
              </div>
            </form>
          ) : (
            <div className="settings-message error" role="alert"><CircleAlert size={15} /><span>{settingsError || "无法读取模型配置。"}</span><button type="button" className="text-button" onClick={() => void openModelSettings()}>重试</button></div>
          )}
        </section>
      </div>
    )}</>;
}
