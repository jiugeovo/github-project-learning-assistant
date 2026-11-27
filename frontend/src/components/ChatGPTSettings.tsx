import { useModelConfiguration } from '../modelConfiguration';
import { inEditor, openChatGPTUsage } from '../workbenchHost';

export function ChatGPTSettings({busy}: {busy: boolean}) {
  const {chatgpt} = useModelConfiguration();
  if (!chatgpt.available) return null;
  const disabled = busy || chatgpt.busy;
  const account = chatgpt.connected;

  return <fieldset className="chatgpt-settings">
    <legend>ChatGPT 套餐</legend>
    {!inEditor && <p>授权后可在对话和审阅的输入框选择此账号可用的模型。</p>}
    {account && <label className="settings-field">ChatGPT 账号
      <select value={account.id} disabled={disabled || chatgpt.connecting} onChange={event => void chatgpt.select(event.target.value)}>
        {chatgpt.profiles.map((profile, index) => <option key={profile.id} value={profile.id}>{profile.email} · 账号 {index + 1}</option>)}
      </select>
    </label>}
    {account && !chatgpt.connecting && <p role="status">
      {account.plan_enabled ? (chatgpt.loading ? '正在读取可用模型…' : `已授权使用套餐 · ${chatgpt.models.length} 个可选模型`)
        : account.signed_in ? '已登录，等待套餐授权' : '账号已退出'}
    </p>}
    {chatgpt.connecting && <p role="status">请在浏览器完成 ChatGPT 授权。</p>}
    {(chatgpt.error || chatgpt.modelsError) && <p className="settings-message error" role="alert">{chatgpt.error || chatgpt.modelsError}</p>}
    {chatgpt.notice && !chatgpt.connecting && <p role="status">{chatgpt.notice}</p>}
    <div className="chatgpt-controls">
      {chatgpt.connecting ? <button type="button" disabled={disabled} onClick={() => void chatgpt.cancel()}>取消连接</button> : <>
        {!account && <button type="button" data-oai-siwc-button="" disabled={disabled} onClick={() => void chatgpt.signIn()}>Continue with ChatGPT</button>}
        {account && <>
          <button type="button" data-oai-siwc-button="" disabled={disabled} onClick={() => void chatgpt.signIn(account.id, account.signed_in && !account.plan_enabled)}>
            {account.signed_in ? (account.plan_enabled ? '重新连接' : '授权使用套餐') : 'Continue with ChatGPT'}
          </button>
          <button type="button" data-oai-siwc-button="" disabled={disabled} onClick={() => void chatgpt.signIn()}>添加其他账号</button>
          {account.signed_in && <button type="button" disabled={disabled} onClick={() => void chatgpt.signOut(account.id)}>退出账号</button>}
          {account.plan_enabled && <button type="button" onClick={() => void openChatGPTUsage().catch(() => {})}>管理 ChatGPT 用量</button>}
          {chatgpt.modelsError && account.plan_enabled && <button type="button" disabled={disabled} onClick={chatgpt.refreshModels}>重新读取模型</button>}
        </>}
      </>}
    </div>
  </fieldset>;
}
