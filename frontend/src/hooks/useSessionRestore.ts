import { useEffect, useState } from 'react';
import type { Dispatch, SetStateAction, MutableRefObject } from 'react';
import { api, errorMessage } from '../api';
import { readStored, store } from '../sessionStorage';
import { inEditor, replaceWorkbenchLocation, workbenchSessionId } from '../workbenchHost';
import type { SessionDetail, Task } from '../types';

type Options = {
  serviceMode: MutableRefObject<string>;
  mode: string | null;
  setError: Dispatch<SetStateAction<string>>;
  onRestored: (session: SessionDetail) => void;
  acceptSession: (session: SessionDetail) => void;
  trackTask: (task: Task) => void;
};
export function useSessionRestore({ serviceMode, mode, setError, onRestored, acceptSession, trackTask }: Options) {
  const [restoredMode, setRestoredMode] = useState<string | null>(null);
  useEffect(() => {
    if (mode === null) return;
    let cancelled = false;
    const currentMode = mode;
    async function initialize() {
      serviceMode.current = currentMode;
      const previousMode = readStored("yuema.last-mode");
      if (previousMode && previousMode !== currentMode) replaceWorkbenchLocation({session: null});
      store("yuema.last-mode", currentMode);
      try {
        const id =
          workbenchSessionId() ||
          (inEditor ? readStored(`yuema.${currentMode}.session`) : null);
        if (id) {
          const saved = await api<SessionDetail>(
            `/sessions/${encodeURIComponent(id)}`,
          );
          if (cancelled) return;
          acceptSession(saved);
          onRestored(saved);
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
        const pending = readStored(`yuema.${currentMode}.pending-task`);
        if (pending && !cancelled) {
          try {
            const restored = await api<Task>(
              `/tasks/${encodeURIComponent(pending)}`,
            );
            if (!cancelled) trackTask(restored);
          } catch {
            if (!cancelled) store(`yuema.${currentMode}.pending-task`, null);
          }
        }
      } catch (cause) {
        if (!cancelled) setError(errorMessage(cause));
      } finally {
        if (!cancelled) setRestoredMode(currentMode);
      }
    }
    void initialize();
    return () => {
      cancelled = true;
    };
  }, [mode, serviceMode, setError, acceptSession, trackTask, onRestored]);

  return mode === null || restoredMode !== mode;
}
