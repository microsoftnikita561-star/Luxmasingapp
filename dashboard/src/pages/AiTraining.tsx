import { useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { useApi } from "../state";
import type { DemoFile, Metrics, ModelsResp, ModelVersion, TrainingStatus } from "../types";
import { ActionButton, Badge, Empty, Field, fmtNum, fmtPct, fmtTime, fmtValue, KV, Load, Meter, PageHeader, Panel } from "../components/ui";

const KINDS = ["mlp", "gru"] as const;
const SHOWN = new Set(["stage", "running", "exit_code", "epoch", "epochs", "train_loss", "val_loss", "message", "log", "started", "updated"]);

export default function AiTraining() {
  const { t, lang } = useI18n();
  const st = useApi<TrainingStatus>("/api/training/status", undefined, 2000);
  const models = useApi<ModelsResp>("/api/models");
  const demos = useApi<DemoFile[]>("/api/demos");
  const [epochs, setEpochs] = useState("30");
  const [kinds, setKinds] = useState<string[]>(["mlp", "gru"]);
  const [val, setVal] = useState<string[]>([]);
  const [resume, setResume] = useState(true);
  const running = !!st.data?.running;
  const ep = Number(epochs);
  const formOk = Number.isInteger(ep) && ep > 0 && kinds.length > 0;

  return (
    <>
      <PageHeader title={t("nav_ai")} />
      <div className="grid grid-2">
        <Panel title={t("ai_start_form")}>
          <div className="form-grid">
            <Field label={t("ai_epochs")}>
              <input type="number" min={1} value={epochs} onChange={(e) => setEpochs(e.target.value)} />
            </Field>
            <Field group label={t("ai_models")}>
              <div className="row gap">
                {KINDS.map((k) => (
                  <label key={k} className="check">
                    <input type="checkbox" checked={kinds.includes(k)} onChange={(e) => setKinds((xs) => (e.target.checked ? [...xs, k] : xs.filter((x) => x !== k)))} />
                    <span className="mono">{k}</span>
                  </label>
                ))}
              </div>
            </Field>
            <Field label={t("ai_resume")}>
              <label className="check">
                <input type="checkbox" checked={resume} onChange={(e) => setResume(e.target.checked)} />
                <span>{resume ? t("yes") : t("no")}</span>
              </label>
            </Field>
          </div>
          <Field group label={t("ai_val_demo")} hint={t("ai_val_auto")}>
            <div className="check-list">
              {(demos.data ?? []).length === 0 && <span className="muted small">{t("dm_empty")}</span>}
              {(demos.data ?? []).map((d) => (
                <label key={d.demo_id} className="check">
                  <input type="checkbox" checked={val.includes(d.demo_id)} onChange={(e) => setVal((xs) => (e.target.checked ? [...xs, d.demo_id] : xs.filter((x) => x !== d.demo_id)))} />
                  <span className="small">
                    {d.file} <span className="mono muted">{d.demo_id}</span>
                  </span>
                </label>
              ))}
            </div>
          </Field>
          <div className="row gap mt">
            <ActionButton
              variant="primary"
              disabled={running || !formOk}
              onRun={() => api.post<{ pid: number }>("/api/training/start", { epochs: ep, models: kinds, val_demo: val.length ? val : null, resume })}
              ok={(r) => t("ai_started", { pid: (r as { pid: number }).pid })}
              after={st.reload}
            >
              {t("ai_start")}
            </ActionButton>
            <ActionButton variant="danger" disabled={!running} onRun={() => api.post("/api/training/stop")} ok={t("ai_stopped")} after={st.reload}>
              {t("ai_stop")}
            </ActionButton>
          </div>
        </Panel>

        <Panel title={t("ai_status")}>
          <Load state={st}>
            {(s) => (
              <>
                <div className="row gap wrap">
                  <Badge tone={s.running ? "accent" : "neutral"}>{s.running ? t("ai_running") : t("ai_not_running")}</Badge>
                  <Badge>
                    {t("ai_stage")}: <span className="mono">{s.stage}</span>
                  </Badge>
                  {s.exit_code !== undefined && (
                    <Badge tone={s.exit_code === 0 ? "ok" : "bad"}>
                      {t("ai_exit")}: {s.exit_code}
                    </Badge>
                  )}
                </div>
                {s.epoch !== undefined && s.epochs !== undefined && (
                  <div className="mt">
                    <div className="small">
                      {t("ai_epoch")} {s.epoch} / {s.epochs}
                    </div>
                    <Meter value={s.epoch} max={s.epochs} />
                  </div>
                )}
                <KV
                  rows={[
                    [t("ai_train_loss"), <span className="mono">{fmtValue(s.train_loss)}</span>],
                    [t("ai_val_loss"), <span className="mono">{fmtValue(s.val_loss)}</span>],
                    [t("ai_message"), s.message ?? "—"],
                    [t("started"), fmtTime(s.started, lang)],
                    [t("ai_updated"), fmtTime(s.updated, lang)],
                  ]}
                />
                {Object.keys(s).some((k) => !SHOWN.has(k)) && (
                  <>
                    <div className="sub-title">{t("ai_other")}</div>
                    <KV rows={Object.entries(s).filter(([k]) => !SHOWN.has(k)).map(([k, v]) => [<span className="mono small">{k}</span>, <span className="mono small break">{fmtValue(v)}</span>])} />
                  </>
                )}
                {s.log && s.log.length > 0 && (
                  <>
                    <div className="sub-title">{t("ai_log")}</div>
                    <pre className="log short">{s.log.slice(-40).join("\n")}</pre>
                  </>
                )}
              </>
            )}
          </Load>
        </Panel>
      </div>

      <Load state={models}>
        {(m) => (
          <>
            <Panel title={t("ai_registry")} actions={<button className="btn btn-ghost btn-sm" onClick={models.reload}>{t("refresh")}</button>}>
              {m.registry.versions.length === 0 ? (
                <Empty>{t("ai_registry_empty")}</Empty>
              ) : (
                <div className="stack">
                  {[...m.registry.versions].reverse().map((v) => (
                    <ModelCard key={v.version} v={v} active={m.registry.active[v.map] === v.version} onActivated={models.reload} />
                  ))}
                </div>
              )}
            </Panel>
            <Panel title={t("ai_pretrained")}>
              <p className="small muted">{t("ai_pretrained_note")}</p>
              {m.pretrained.length === 0 ? <Empty>{t("ai_pretrained_empty")}</Empty> : m.pretrained.map((v) => <ModelCard key={v.version} v={v} active={!m.registry.active?.[v.map]} onActivated={models.reload} />)}
            </Panel>
          </>
        )}
      </Load>
    </>
  );
}

function ModelCard({ v, active, onActivated }: { v: ModelVersion; active?: boolean; onActivated?: () => void }) {
  const { t, lang } = useI18n();
  const res = Object.entries(v.results ?? {}) as [string, Metrics][];
  const best = v.best_kind ?? (res.length ? res.reduce((a, b) => (b[1].nll < a[1].nll ? b : a))[0] : undefined);
  return (
    <div className="model-card">
      <div className="row gap wrap between">
        <div className="row gap wrap">
          <b className="mono">{v.version}</b>
          <Badge>{v.map}</Badge>
          {v.pretrained && <Badge tone="info">pretrained</Badge>}
          {active && <Badge tone="ok">{t("active")}</Badge>}
          {v.created && <span className="muted small">{fmtTime(v.created, lang)}</span>}
        </div>
        {onActivated && !active && (
          <ActionButton small onRun={() => api.post("/api/models/activate", undefined, { map: v.map, version: v.pretrained ? "pretrained" : v.version })} ok={t("ai_activated", { v: v.version })} after={onActivated}>
            {t("ai_activate")}
          </ActionButton>
        )}
      </div>
      {v.split && (
        <p className="small muted">
          {t("ai_split", { tr: v.split.train_n ?? "—", va: v.split.val_n ?? "—", vd: (v.split.val_demos ?? []).join(", ") || "—" })}
        </p>
      )}
      <div className="sub-title">{t("ai_metrics")}</div>
      <div className="table-wrap">
        <table className="table num">
          <thead>
            <tr>
              <th>{t("ai_kind")}</th>
              <th>nll</th>
              <th>top1</th>
              <th>top3</th>
              <th>n</th>
            </tr>
          </thead>
          <tbody>
            {res.map(([k, r]) => (
              <tr key={k} className={k === best ? "row-accent" : ""}>
                <td className="mono">
                  {k} {k === best && <Badge tone="ok">{t("ai_best")}</Badge>}
                </td>
                <td className="mono">{fmtNum(r.nll, 4)}</td>
                <td className="mono">{fmtPct(r.top1, 1)}</td>
                <td className="mono">{fmtPct(r.top3, 1)}</td>
                <td className="mono">{r.n}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">{t("ai_metrics_note")}</p>
    </div>
  );
}
