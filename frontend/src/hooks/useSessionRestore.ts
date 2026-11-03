import { useEffect } from 'react';
import type { Dispatch, SetStateAction, MutableRefObject } from 'react';
import { api, errorMessage } from '../api';
import { readStored, store } from '../sessionStorage';
import type { Health, SessionDetail, Task } from '../types';

type Options = {
  serviceMode: MutableRefObject<string>;
  setHealth: Dispatch<SetStateAction<Health | null>>;
  setHealthError: Dispatch<SetStateAction<boolean>>;
  setError: Dispatch<SetStateAction<string>>;
  setWorkspaceTab: Dispatch<SetStateAction<'files' | 'source' | 'guide'>>;
  refreshHistory: () => Promise<void>;
  acceptSession: (session: SessionDetail) => void;
  trackTask: (task: Task) => void;
};
export function useSessionRestore({ serviceMode, setHealth, setHealthError, setError, setWorkspaceTab, refreshHistory, acceptSession, trackTask }: Options) {
  useEffect(() => {
    let cancelled = false;
    async function initialize() {
      const healthResult = await api<Health>("/health").catch(() => null);
      if (cancelled) return;
      setHealth(healthResult);
      setHealthError(!healthResult);
      serviceMode.current = healthResult?.mode ?? "live";
      const previousMode = readStored("yuema.last-mode");
      if (previousMode && previousMode !== serviceMode.current) {
        const address = new URL(window.location.href);
        address.searchParams.delete("session");
        window.history.replaceState(null, "", address);
      }
      store("yuema.last-mode", serviceMode.current);
      try {
        await refreshHistory();
        const id =
          new URL(window.location.href).searchParams.get("session") ||
          readStored(`yuema.${serviceMode.current}.session`);
        if (id) {
          const saved = await api<SessionDetail>(
            `/sessions/${encodeURIComponent(id)}`,
          );
          if (cancelled) return;
          acceptSession(saved);
          setWorkspaceTab(saved.learning?.current_path ? "source" : saved.guide ? "guide" : "files");
          if (saved.active_task) {
            const active =
              typeof saved.active_task === "string"
                ? await api<Task>(
                  `/tasks/${encodeURIComponent(saved.active_task)}`,
                )
                : saved.active_task;
            if (!cancelled) trackTask(active);
          } else if (
            saved.last_task?.status === "failed" ||
            saved.last_task?.status === "interrupted"
          ) {
            trackTask(saved.last_task);
          }
        }
        const pending = readStored(`yuema.${serviceMode.current}.pending-task`);
        if (pending && !cancelled) {
          try {
            const restored = await api<Task>(
              `/tasks/${encodeURIComponent(pending)}`,
            );
            if (!cancelled) trackTask(restored);
          } catch {
            store(`yuema.${serviceMode.current}.pending-task`, null);
          }
        }
      } catch (cause) {
        if (!cancelled) setError(errorMessage(cause));
      }
    }
    void initialize();
    return () => {
      cancelled = true;
    };
  }, [acceptSession, refreshHistory, trackTask]);

}
