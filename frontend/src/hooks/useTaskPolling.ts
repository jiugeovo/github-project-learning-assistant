import { useEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import { api, errorMessage } from '../api';
import { isPending, pollUntil } from '../pollUntil';
import { store } from '../sessionStorage';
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
    const id = task.id;
    return pollUntil(
      () => api<Task>(`/tasks/${encodeURIComponent(id)}`),
      async (next, isCurrent) => {
        setTask(next);
        setPollError('');
        if (isPending(next)) return true;
        store(`yuema.${mode.current}.pending-task`, null);
        if (next.status === 'succeeded') {
          setSyncing(true);
          try { await complete.current(next, isCurrent); }
          finally { if (isCurrent()) setSyncing(false); }
        }
        return false;
      },
      cause => setPollError(errorMessage(cause)),
    );
    // One immutable task ID owns one polling lifecycle.
  }, [task?.id, revision, mode, setTask]);
  return { pollError, syncing, retryPolling: () => setRevision(value => value + 1) };
}
