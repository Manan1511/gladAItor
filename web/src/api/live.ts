import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { ApiError } from "./client";

const RETRY_MS = 5000;

const listeners = new Set<() => void>();
let disconnect: (() => void) | undefined;

/**
 * Call `changed` whenever something this browser may see has changed, and after every
 * (re)connection, because changes may have been missed. Returns a function that stops it.
 *
 * The whole page shares one connection: a browser allows six per site, over all its tabs.
 */
export function onChange(changed: () => void): () => void {
  listeners.add(changed);
  disconnect ??= connectTo(() => {
    for (const listener of listeners) listener();
  });
  return () => {
    listeners.delete(changed);
    if (listeners.size > 0) return;
    disconnect?.();
    disconnect = undefined;
  };
}

function connectTo(changed: () => void): () => void {
  let source: EventSource;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const connect = () => {
    source = new EventSource("/api/events");
    source.onmessage = changed;
    source.onerror = () => {
      // The browser reconnects by itself after a dropped line, but not after a refusal.
      if (source.readyState !== EventSource.CLOSED) return;
      retry = setTimeout(() => {
        changed();
        connect();
      }, RETRY_MS);
    };
  };
  connect();
  return () => {
    clearTimeout(retry);
    source.close();
  };
}

export interface Live<T> {
  /** The last good answer. It stays while a later request fails. */
  data: T | null;
  error: ApiError | null;
  reload: () => void;
}

/** Load data for a page and keep it up to date: `useLive(api.standings)`. */
export function useLive<T>(load: () => Promise<T>): Live<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const latestRef = useRef(0);

  const reload = useCallback(() => {
    const mine = ++latestRef.current;
    load().then(
      (answer) => {
        if (mine !== latestRef.current) return; // a newer request has been sent
        setData(answer);
        setError(null);
      },
      (problem: unknown) => {
        if (mine !== latestRef.current) return;
        setError(problem instanceof ApiError ? problem : new ApiError(0, "Something went wrong."));
      },
    );
  }, [load]);

  useEffect(() => {
    reload();
    const stop = onChange(reload);
    return () => {
      latestRef.current += 1; // ignore answers that arrive after the page part is gone
      stop();
    };
  }, [reload]);

  return { data, error, reload };
}
