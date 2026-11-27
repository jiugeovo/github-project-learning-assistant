import { useRef } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { apiPut } from '../../api';
import type { LearningState, SessionDetail } from '../../types';

/** Serialize progress writes and keep a late response in its original session. */
export function useLearningProgress(session: SessionDetail | null, setSession: Dispatch<SetStateAction<SessionDetail | null>>,
  refreshHistory: () => Promise<void>, onPositionSaved: () => void) {
  const activeSessionId = useRef<string | null>(null);
  activeSessionId.current = session?.id ?? null;
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const revision = useRef(0);

  return async function saveLearning(update: Partial<LearningState>) {
    if (!session) return;
    const id = session.id;
    const request = ++revision.current;
    const previous = session.learning;
    if (previous) setSession(current => current?.id === id ? { ...current, learning: { ...current.learning!, ...update } } : current);
    const pending = queue.current.then(() => apiPut<LearningState>(`/sessions/${encodeURIComponent(id)}/learning`, update));
    queue.current = pending.catch(() => {});
    let learning: LearningState;
    try { learning = await pending; }
    catch (cause) {
      if (request === revision.current) setSession(current => current?.id === id ? { ...current, learning: previous } : current);
      throw cause;
    }
    if (activeSessionId.current === id && request === revision.current) setSession(current => current?.id === id ? { ...current, learning } : current);
    if ('current_path' in update && activeSessionId.current === id) onPositionSaved();
    if ('title' in update || 'archived' in update) await refreshHistory();
  };
}
