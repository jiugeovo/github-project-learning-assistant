import type { TaskStatus } from './types';

export const isPending = (record?: {status: TaskStatus} | null) =>
  record?.status === 'queued' || record?.status === 'running';

export function pollUntil<T>(
  read: () => Promise<T>,
  receive: (value: T, isCurrent: () => boolean) => boolean | Promise<boolean>,
  onError?: (cause: unknown) => void,
  initialDelay = 0,
) {
  let active = true;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const isCurrent = () => active;

  async function poll() {
    try {
      const value = await read();
      if (active && await receive(value, isCurrent) && active) {
        timer = setTimeout(() => void poll(), 1000);
      }
    } catch (cause) {
      if (active) onError?.(cause);
    }
  }

  if (initialDelay) timer = setTimeout(() => void poll(), initialDelay);
  else void poll();
  return () => {
    active = false;
    if (timer) clearTimeout(timer);
  };
}
