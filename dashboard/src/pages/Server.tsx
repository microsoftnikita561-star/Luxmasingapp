import { useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { useApi, useStatus } from "../state";
import type { MapInfo } from "../types";
import { ActionButton, Badge, Dot, Empty, Field, KV, ObjectTable, PageHeader, Panel } from "../components/ui";

const FLAGS = ["steamcmd", "cs2_exe", "metamod", "css", "plugin", "gameinfo", "metamod_in_gameinfo", "installed", "running"] as const;
const DRIVERS = ["auto", "backend", "fields", "kinematic"] as const;

export default function ServerPage() {
  const { t } = useI18n();
  const { status, refresh } = useStatus();
  const log = useApi<{ lines: string[] }>("/api/server/log", { n: 200 }, 3000);
  const maps = useApi<MapInfo[]>("/api/maps");
  const [map, setMap] = useState("");
  const [driver, setDriver] = useState<(typeof DRIVERS)[number]>("auto");

  if (!status) return <div className="loading">{t("loading")}</div>;
  const s = status.server;
  const p = status.plugin;
  const pluginOff = !p.connected;
  const probe = p.probe ?? {};

  return (
    <>
      <PageHeader title={t("nav_server")} />
      <div className="grid grid-2">
        <Panel title={<><Dot ok={s.running} /> {t("ov_server")}: {s.running ? t("ov_running") : t("ov_stopped")}</>}>
          <div className="flags">
            {FLAGS.map((k) => (
              <Badge key={k} tone={s[k] ? "ok" : "bad"}>
                {s[k] ? "✓" : "✗"} {k}
              </Badge>
            ))}
          </div>
          <KV rows={[[t("srv_pid"), s.pid ?? "—"]]} />
          <div className="form-row">
            <Field label={t("srv_map")}>
              <select value={map} onChange={(e) => setMap(e.target.value)}>
                <option value="">{t("default_opt")}</option>
                {(maps.data ?? []).map((m) => (
                  <option key={m.map} value={m.map}>
                    {m.display_name} ({m.map})
                  </option>
                ))}
              </select>
            </Field>
            <ActionButton variant="primary" disabled={s.running} onRun={() => api.post("/api/server/start", undefined, { map: map || undefined })} ok={t("srv_started")} after={refresh}>
              {t("srv_start")}
            </ActionButton>
            <ActionButton variant="danger" disabled={!s.running} onRun={() => api.post("/api/server/stop")} ok={t("srv_stopped_ok")} after={refresh}>
              {t("srv_stop")}
            </ActionButton>
          </div>
        </Panel>
        <Panel title={t("srv_paths")}>
          <KV rows={Object.entries(s.paths).map(([k, v]) => [k, <span className="mono small break">{v}</span>])} />
        </Panel>
      </div>

      <div className="grid grid-2">
        <Panel title={<><Dot ok={p.connected} /> {t("srv_plugin_actions")}</>}>
          {pluginOff && <div className="banner banner-warn small">{t("srv_plugin_need")}</div>}
          <div className="row gap wrap">
            <ActionButton disabled={pluginOff} onRun={() => api.post("/api/plugin/probe")} ok={t("srv_sent", { a: "probe" })}>
              {t("srv_probe")}
            </ActionButton>
            <ActionButton disabled={pluginOff} onRun={() => api.post("/api/plugin/export_map")} ok={t("srv_sent", { a: "export_map" })}>
              {t("srv_export_map")}
            </ActionButton>
          </div>
          <div className="form-row">
            <Field label={t("srv_driver")}>
              <select value={driver} onChange={(e) => setDriver(e.target.value as (typeof DRIVERS)[number])}>
                {DRIVERS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </Field>
            <ActionButton disabled={pluginOff} onRun={() => api.post("/api/plugin/driver", undefined, { driver })} ok={t("srv_sent", { a: `driver=${driver}` })}>
              {t("srv_set_driver")}
            </ActionButton>
          </div>
          <KV rows={[[t("ov_driver"), p.hello.driver ?? "—"], [t("ov_backend"), p.hello.backend ?? "—"]]} />
        </Panel>
        <Panel title={t("srv_probe_results")}>
          {Object.keys(probe).length === 0 ? (
            <Empty>{t("srv_probe_empty")}</Empty>
          ) : (
            <>
              {"recommended_driver" in probe && (
                <p>
                  {t("srv_recommended")}: <Badge tone="accent">{String(probe.recommended_driver)}</Badge>
                </p>
              )}
              <ObjectTable obj={probe} />
            </>
          )}
        </Panel>
      </div>

      <Panel title={t("srv_log")} actions={<button className="btn btn-ghost btn-sm" onClick={log.reload}>{t("refresh")}</button>}>
        {log.data && log.data.lines.length === 0 ? (
          <Empty>{t("srv_log_empty")}</Empty>
        ) : log.data ? (
          <pre className="log">{log.data.lines.join("\n")}</pre>
        ) : (
          <div className="loading">{t("loading")}</div>
        )}
      </Panel>
    </>
  );
}
