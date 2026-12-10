import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "./api";
import type { Status } from "./types";

// ------------------------------------------------------------------ toasts
export type ToastKind = "ok" | "error" | "info";
interface Toast {
  id: number;
  kind: ToastKind;
  text: string;
}
interface ToastCtx {
  push: (kind: ToastKind, text: string) => void;
}
const ToastContext = createContext<ToastCtx | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const seq = useRef(0);
  const push = useCallback((kind: ToastKind, text: string) => {
    const id = ++seq.current;
    setItems((xs) => [...xs.slice(-4), { id, kind, text }]);
    window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), kind === "error" ? 7000 : 4000);
  }, []);
  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((x) => (
          <div key={x.id} className={`toast toast-${x.kind}`} onClick={() => setItems((xs) => xs.filter((y) => y.id !== x.id))}>
            {x.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastCtx {
  const c = useContext(ToastContext);
  if (!c) throw new Error("ToastProvider missing");
  return c;
}

export function errText(e: unknown, networkText: string): string {
  if (e instanceof ApiError) return e.status === 0 ? networkText : `${e.status}: ${e.message}`;
  if (e instanceof Error) return e.message;
  return String(e);
}

// ------------------------------------------------------------------ data hook
export interface ApiState<T> {
  data: T | undefined;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

/** GET `path` (with query); re-fetch on key change and every `intervalMs` if given. */
export function useApi<T>(path: string | null, query?: Record<string, string | number | undefined>, intervalMs?: number): ApiState<T> {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<unknown>(undefined);
  const [loading, setLoading] = useState<boolean>(path !== null);
  const [tick, setTick] = useState(0);
  const qkey = JSON.stringify(query ?? {});
  const reload = useCallback(() => setTick((x) => x + 1), []);

  useEffect(() => {
    if (path === null) return;
    const ctl = new AbortController();
    let alive = true;
    setLoading(true);
    api
      .get<T>(path, query, ctl.signal)
      .then((d) => {
        if (!alive) return;
        setData(d);
        setError(undefined);
      })
      .catch((e) => {
        if (!alive || (e instanceof DOMException && e.name === "AbortError")) return;
        setError(e);
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
      ctl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, qkey, tick]);

  useEffect(() => {
    if (!intervalMs || path === null) return;
    const h = window.setInterval(() => setTick((x) => x + 1), intervalMs);
    return () => window.clearInterval(h);
  }, [intervalMs, path]);

  return { data, error, loading, reload };
}

// ------------------------------------------------------------------ live status
interface StatusCtx {
  status: Status | undefined;
  online: boolean | undefined;
  error: unknown;
  refresh: () => void;
}
const StatusContext = createContext<StatusCtx | null>(null);

export function StatusProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | undefined>(undefined);
  const [online, setOnline] = useState<boolean | undefined>(undefined);
  const [error, setError] = useState<unknown>(undefined);
  const inflight = useRef(false);

  const refresh = useCallback(() => {
    if (inflight.current) return;
    inflight.current = true;
    api
      .get<Status>("/api/status")
      .then((s) => {
        setStatus(s);
        setOnline(true);
        setError(undefined);
      })
      .catch((e) => {
        setOnline(false);
        setError(e);
      })
      .finally(() => {
        inflight.current = false;
      });
  }, []);

  useEffect(() => {
    refresh();
    const h = window.setInterval(refresh, 1500);
    return () => window.clearInterval(h);
  }, [refresh]);

  return <StatusContext.Provider value={{ status, online, error, refresh }}>{children}</StatusContext.Provider>;
}

export function useStatus(): StatusCtx {
  const c = useContext(StatusContext);
  if (!c) throw new Error("StatusProvider missing");
  return c;
}
