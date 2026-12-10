import { useState, type ReactNode } from "react";
import { useI18n } from "../i18n";
import { errText, useToast, type ApiState } from "../state";

// ------------------------------------------------------------------ formatting
export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return Number.isInteger(v) ? String(v) : v.toFixed(digits);
}
export function fmtPct(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}
export function fmtTime(ts: number | null | undefined, lang: string): string {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString(lang === "ru" ? "ru-RU" : "en-GB", {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}
export function fmtDur(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s - m * 60)}s`;
}
export function fmtValue(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") return fmtNum(v, 4);
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

// ------------------------------------------------------------------ layout
export function Panel(props: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; id?: string }) {
  return (
    <section className={`panel ${props.className ?? ""}`} id={props.id}>
      {(props.title || props.actions) && (
        <header className="panel-head">
          {props.title && <h2>{props.title}</h2>}
          {props.actions && <div className="panel-actions">{props.actions}</div>}
        </header>
      )}
      <div className="panel-body">{props.children}</div>
    </section>
  );
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="muted">{sub}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export type Tone = "ok" | "bad" | "warn" | "info" | "neutral" | "accent";

export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Dot({ ok }: { ok: boolean | null | undefined }) {
  return <span className={`dot ${ok ? "dot-ok" : ok === false ? "dot-bad" : "dot-idle"}`} aria-hidden />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Stat({ label, value, sub }: { label: ReactNode; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

export function KV({ rows, compact }: { rows: [ReactNode, ReactNode][]; compact?: boolean }) {
  return (
    <dl className={`kv ${compact ? "kv-compact" : ""}`}>
      {rows.map(([k, v], i) => (
        <div key={i} className="kv-row">
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Meter({ value, max = 1 }: { value: number; max?: number }) {
  const f = Math.max(0, Math.min(1, max ? value / max : 0));
  return (
    <div className="meter" role="progressbar" aria-valuenow={Math.round(f * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div className="meter-fill" style={{ width: `${f * 100}%` }} />
    </div>
  );
}

/** Labelled form control. Use `group` when the children are several inputs (checkbox lists). */
export function Field({ label, children, hint, group }: { label: ReactNode; children: ReactNode; hint?: ReactNode; group?: boolean }) {
  if (group)
    return (
      <div className="field" role="group">
        <span className="field-label">{label}</span>
        {children}
        {hint && <span className="field-hint">{hint}</span>}
      </div>
    );
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

/** Renders loading / error / content for a useApi state. */
export function Load<T>({ state, children }: { state: ApiState<T>; children: (data: T) => ReactNode }) {
  const { t } = useI18n();
  if (state.data !== undefined) return <>{children(state.data)}</>;
  if (state.error !== undefined)
    return (
      <div className="load-error">
        {t("load_error", { err: errText(state.error, t("network_error")) })}{" "}
        <button className="btn btn-ghost btn-sm" onClick={state.reload}>
          {t("retry")}
        </button>
      </div>
    );
  return <div className="loading">{t("loading")}</div>;
}

/** Button that runs an async API call, shows busy state and toasts success / error. */
export function ActionButton(props: {
  onRun: () => Promise<unknown>;
  ok?: string | ((r: unknown) => string);
  children: ReactNode;
  variant?: "primary" | "danger" | "ghost" | "default";
  disabled?: boolean;
  confirm?: string;
  small?: boolean;
  title?: string;
  after?: (r: unknown) => void;
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (props.confirm && !window.confirm(props.confirm)) return;
    setBusy(true);
    try {
      const r = await props.onRun();
      const msg = typeof props.ok === "function" ? props.ok(r) : props.ok ?? t("ok");
      toast.push("ok", msg);
      props.after?.(r);
    } catch (e) {
      toast.push("error", `${t("error")}: ${errText(e, t("network_error"))}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <button
      type="button"
      className={`btn btn-${props.variant ?? "default"} ${props.small ? "btn-sm" : ""} ${busy ? "is-busy" : ""}`}
      onClick={run}
      disabled={props.disabled || busy}
      title={props.title}
      aria-busy={busy}
    >
      {busy && <span className="spinner" aria-hidden />}
      {props.children}
    </button>
  );
}

export function ResultBadge({ result }: { result: string | null | undefined }) {
  const { t } = useI18n();
  if (!result) return <Badge>—</Badge>;
  const tone: Tone = result === "win" ? "ok" : result === "loss" ? "bad" : "warn";
  const label = result === "win" ? t("result_win") : result === "loss" ? t("result_loss") : result === "timeout" ? t("result_timeout") : result;
  return <Badge tone={tone}>{label}</Badge>;
}

/** Generic key/value table for objects whose shape the backend does not fix (probe results, calibration...). */
export function ObjectTable({ obj }: { obj: Record<string, unknown> }) {
  const { t } = useI18n();
  const entries = Object.entries(obj);
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>{t("key")}</th>
            <th>{t("value")}</th>
          </tr>
        </thead>
        <tbody>
          {entries.map(([k, v]) => (
            <tr key={k}>
              <td className="mono">{k}</td>
              <td>
                {typeof v === "boolean" ? (
                  <Badge tone={v ? "ok" : "bad"}>{v ? t("yes") : t("no")}</Badge>
                ) : v !== null && typeof v === "object" ? (
                  <pre className="json">{JSON.stringify(v, null, 1)}</pre>
                ) : (
                  <span className="mono break">{fmtValue(v)}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
