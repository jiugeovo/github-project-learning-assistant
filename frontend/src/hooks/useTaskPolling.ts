import { useEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import { api, errorMessage } from '../api';
import { isPending, store } from '../sessionStorage';
import type { Task } from '../types';

export function useTaskPolling(task: Task | null, setTask: Dispatch<SetStateAction<Task | null>>, mode: MutableRefObject<string>, onComplete: (task: Task, isCurrent: () => boolean) => Promise<void>) {
  const [pollError, setPollError] = useState('');
  const [syncing, setSyncing] = useState(false);
  const [revision, setRevision] = useState(0);
  const complete = useRef(onComplete);
  complete.current = onComplete;
  useEffect(() => {
    setPollError('');
    if (!task) { setSyncing(false); return; }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const id = task.id;
    async function poll() {
      try {
        const next = await api<Task>(`/tasks/${encodeURIComponent(id)}`);
        if (cancelled) return;
        setTask(next);
        setPollError('');
        if (isPending(next)) { timer = setTimeout(() => void poll(), 1000); return; }
        store(`yuema.${mode.current}.pending-task`, null);
        if (next.status !== 'succeeded') return;
        setSyncing(true);
        await complete.current(next, () => !cancelled);
      } catch (cause) { if (!cancelled) setPollError(errorMessage(cause)); }
      finally { if (!cancelled) setSyncing(false); }
    }
    void poll();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
    // One immutable task ID owns one polling lifecycle.
  }, [task?.id, revision, mode, setTask]);
  return { pollError, syncing, retryPolling: () => setRevision(value => value + 1) };
}
