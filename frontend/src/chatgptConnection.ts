import { useCallback, useEffect, useRef, useState } from 'react';
import { api, apiDelete, apiPut, ApiError, errorMessage } from './api';
import { pollUntil } from './pollUntil';
import { inEditor, openChatGPTSignIn, showChatGPTWelcome } from './workbenchHost';
import { readStored, store } from './sessionStorage';

type Account = {id: string; email: string; signed_in: boolean; plan_enabled: boolean};
type ConnectionStatus = {
  available: boolean;
  connecting: boolean;
  active_profile: string | null;
  catalog_revision?: string;
  notice: string;
  profiles: Account[];
};
export type ChatGPTModel = {id: string; name: string};
export type ChatGPTSelection = {profile_id: string; model: string};
const connectionPath = '/settings/chatgpt';
const welcomeKey = (profile: string) => 'yuema.chatgpt.welcome.' + profile;

async function beginSignIn(profileId?: string, consent = false) {
  if (inEditor) return openChatGPTSignIn(profileId, consent);
  const tab = window.open('about:blank', '_blank');
  if (!tab) throw new Error('浏览器拦截了授权窗口，请允许鉴微打开弹窗后重试。');
  tab.opener = null;
  try {
    const result = await api<{authorization_url: string}>(connectionPath + '/sign-in', {profile_id: profileId, consent});
    const url = new URL(result.authorization_url);
    if (url.origin !== 'https://auth.openai.com' || url.pathname !== '/api/accounts/authorize' || url.username || url.password) {
      throw new Error('ChatGPT 授权地址不在官方登录域名。');
    }
    if (tab.closed) {
      await apiDelete(connectionPath + '/sign-in');
      return;
    }
    tab.location.replace(url.href);
  } catch (cause) {
    tab.close();
    throw cause;
  }
}

export function useChatGPTConnection(enabled: boolean) {
  const [status, setStatus] = useState<ConnectionStatus | null>(null);
  const [catalog, setCatalog] = useState<{profile: string; models: ChatGPTModel[]} | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [modelsError, setModelsError] = useState('');
  const [revision, setRevision] = useState(0);
  const [welcomeProfile, setWelcomeProfile] = useState<string | null>(null);
  const request = useRef(0);
  const connected = status?.profiles.find(profile => profile.id === status.active_profile);
  const connecting = enabled && !!status?.connecting;

  const reload = useCallback(async () => {
    const number = ++request.current;
    try {
      const next = await api<ConnectionStatus>(connectionPath);
      if (number === request.current) setStatus(next);
      return next;
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 404)) throw cause;
      if (number === request.current) setStatus(null);
      return null;
    }
  }, []);

  const refreshStatus = useCallback(() => {
    if (enabled) void reload().catch(cause => setError(errorMessage(cause)));
  }, [enabled, reload]);

  useEffect(() => {
    if (!enabled) {
      request.current += 1;
      setStatus(null);
      return;
    }
    refreshStatus();
    const visible = () => {if (!document.hidden) refreshStatus();};
    window.addEventListener('focus', refreshStatus);
    document.addEventListener('visibilitychange', visible);
    return () => {
      window.removeEventListener('focus', refreshStatus);
      document.removeEventListener('visibilitychange', visible);
    };
  }, [enabled, refreshStatus]);
  useEffect(() => {
    if (connecting) return pollUntil(reload, next => !!next?.connecting, cause => setError(errorMessage(cause)), 1000);
  }, [connecting, reload]);

  const catalogProfile = enabled && !connecting && connected?.plan_enabled ? connected.id : null;
  useEffect(() => {
    setCatalog(null);
    setModelsError('');
    if (!catalogProfile) {setLoading(false); return;}
    let current = true;
    setLoading(true);
    void api<{models: ChatGPTModel[]}>(connectionPath + '/models?profile_id=' + encodeURIComponent(catalogProfile))
      .then(data => {if (current) setCatalog({profile: catalogProfile, models: data.models});})
      .catch(cause => {if (current) setModelsError(errorMessage(cause));})
      .finally(() => {if (current) setLoading(false);});
    return () => {current = false;};
  }, [catalogProfile, revision, status?.catalog_revision]);

  useEffect(() => {
    if (!catalogProfile) return;
    if (inEditor) void showChatGPTWelcome(catalogProfile).catch(() => {});
    else if (!readStored(welcomeKey(catalogProfile))) setWelcomeProfile(catalogProfile);
  }, [catalogProfile]);

  async function change(operation: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await operation();
      await reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return {
    available: enabled && !!status?.available, connecting, connected, profiles: status?.profiles ?? [],
    notice: status?.notice, error, modelsError, busy, loading,
    models: catalog && catalog.profile === catalogProfile ? catalog.models : [],
    welcome: welcomeProfile === catalogProfile && !!welcomeProfile,
    dismissWelcome: () => {
      if (welcomeProfile) store(welcomeKey(welcomeProfile), 'shown');
      setWelcomeProfile(null);
    },
    refreshStatus,
    signIn: (profileId?: string, consent = false) => change(() => beginSignIn(profileId, consent)),
    cancel: () => change(() => apiDelete(connectionPath + '/sign-in')),
    select: (profile_id: string) => change(() => apiPut(connectionPath + '/account', {profile_id})),
    signOut: (profile_id: string) => change(() => api(connectionPath + '/sign-out', {profile_id})),
    refreshModels: () => setRevision(value => value + 1),
  };
}
