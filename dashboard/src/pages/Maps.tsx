import { useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { useApi, useStatus } from "../state";
import type { MapInfo } from "../types";
import { ActionButton, Badge, Empty, KV, Load, PageHeader, Panel } from "../components/ui";

export default function Maps() {
  const { t } = useI18n();
  const { status } = useStatus();
  const maps = useApi<MapInfo[]>("/api/maps");
  const [open, setOpen] = useState<string | null>(null);
  const pluginOn = !!status?.plugin.connected;
  const current = status?.world.map ?? status?.plugin.hello.map;

  return (
    <>
      <PageHeader title={t("nav_maps")} sub={!pluginOn ? t("srv_plugin_need") : undefined} />
      <Load state={maps}>
        {(ms) =>
          ms.length === 0 ? (
            <Empty>{t("mp_empty")}</Empty>
          ) : (
            <div className="grid grid-cards">
              {[...ms]
                .sort((a, b) => a.priority - b.priority)
                .map((m) => (
                  <Panel
                    key={m.map}
                    className={m.map === current ? "panel-current" : ""}
                    title={
                      <>
                        {m.display_name} <span className="muted mono small">{m.map}</span>
                      </>
                    }
                    actions={m.map === current ? <Badge tone="accent">{t("mp_current")}</Badge> : <Badge>{m.status}</Badge>}
                  >
                    <div className="flags">
                      <Badge tone={m.has_nav ? "ok" : "bad"}>
                        {m.has_nav ? "✓" : "✗"} {t("mp_nav")}
                      </Badge>
                      <Badge tone={m.has_stats ? "ok" : "neutral"}>
                        {m.has_stats ? "✓" : "–"} {t("mp_has_stats")}
                      </Badge>
                      <Badge tone={m.has_in_game_export ? "ok" : "neutral"}>
                        {m.has_in_game_export ? "✓" : "–"} {t("mp_ingame")}
                      </Badge>
                    </div>
                    <KV
                      rows={[
                        [t("mp_areas"), m.areas],
                        [t("mp_places"), m.places.length],
                        [t("mp_spawns"), m.spawns.T !== undefined ? `T ${m.spawns.T} · CT ${m.spawns.CT ?? 0}` : "—"],
                        [t("mp_model"), m.model ? <span className="mono small break">{m.model}</span> : <span className="muted">{t("mp_no_model")}</span>],
                        [t("mp_source"), <span className="small">{m.nav_source}</span>],
                        [t("mp_priority"), m.priority],
                      ]}
                    />
                    {m.places.length > 0 && (
                      <>
                        <button className="btn btn-ghost btn-sm" onClick={() => setOpen(open === m.map ? null : m.map)} aria-expanded={open === m.map}>
                          {open === m.map ? t("hide") : `${t("mp_places")} (${m.places.length})`}
                        </button>
                        {open === m.map && (
                          <div className="chips">
                            {m.places.map((p) => (
                              <span key={p} className="chip">
                                {p}
                              </span>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                    {m.notes && <p className="muted small">{m.notes}</p>}
                    <ActionButton disabled={!pluginOn} onRun={() => api.post("/api/plugin/change_map", undefined, { map: m.map })} ok={t("mp_change_sent", { m: m.map })} title={!pluginOn ? t("srv_plugin_need") : undefined}>
                      {t("mp_change")}
                    </ActionButton>
                  </Panel>
                ))}
            </div>
          )
        }
      </Load>
    </>
  );
}
