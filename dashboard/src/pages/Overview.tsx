import { useI18n } from "../i18n";
import { useApi, useStatus } from "../state";
import type { ModeInfo, Recommendation } from "../types";
import { Badge, Dot, Empty, fmtNum, fmtTime, KV, Load, Meter, PageHeader, Panel, ResultBadge, Stat } from "../components/ui";

export default function Overview() {
  const { t, lang, pick } = useI18n();
  const { status } = useStatus();
  const recs = useApi<Recommendation[]>("/api/stats/recommendations", undefined, 15000);
  const modes = useApi<ModeInfo[]>("/api/modes");
  const modeName = (id: string | null) => {
    const m = modes.data?.find((x) => x.id === id);
    return m ? pick(m, "name") : id ?? "—";
  };

  if (!status) return <div className="loading">{t("loading")}</div>;
  const { plugin, server, session, model, system, world } = status;
  const perf = session.runtime?.perf;
  const gpu = system.gpu;

  return (
    <>
      <PageHeader title={t("nav_overview")} sub={t("bots_note")} />
      <div className="grid grid-3">
        <Panel title={<><Dot ok={plugin.connected} /> {t("ov_plugin")}</>}>
          <div className="big-state">{plugin.connected ? t("ov_connected") : t("ov_disconnected")}</div>
          <KV
            rows={[
              [t("ov_since"), fmtTime(plugin.since, lang)],
              [t("ov_snapshots"), plugin.snapshots],
              [t("ov_snapshot_age"), plugin.snapshot_age_s == null ? "—" : `${plugin.snapshot_age_s} s`],
              [t("ov_rtt"), plugin.rtt_ms == null ? "—" : `${fmtNum(plugin.rtt_ms, 1)} ms`],
              [t("ov_driver"), plugin.hello.driver ?? "—"],
              [t("ov_backend"), plugin.hello.backend ?? "—"],
              [t("ov_plugin_ver"), plugin.hello.plugin ?? "—"],
            ]}
          />
        </Panel>
        <Panel title={<><Dot ok={server.running} /> {t("ov_server")}</>}>
          <div className="big-state">{server.running ? t("ov_running") : t("ov_stopped")}</div>
          <KV
            rows={[
              [t("srv_pid"), server.pid ?? "—"],
              [t("srv_flags"), <Badge tone={server.installed ? "ok" : "warn"}>{server.installed ? t("ov_installed") : t("ov_not_installed")}</Badge>],
              [t("map"), world.map ?? "—"],
            ]}
          />
        </Panel>
        <Panel title={t("ov_system")}>
          {system.psutil ? (
            <Empty>{system.psutil}</Empty>
          ) : (
            <div className="sys">
              <div className="sys-row">
                <span>{t("ov_cpu")}</span>
                <Meter value={system.cpu_percent ?? 0} max={100} />
                <span className="mono">{fmtNum(system.cpu_percent, 1)}%</span>
              </div>
              <div className="sys-row">
                <span>{t("ov_ram")}</span>
                <Meter value={system.ram_used_gb ?? 0} max={system.ram_total_gb ?? 1} />
                <span className="mono">
                  {fmtNum(system.ram_used_gb)} / {fmtNum(system.ram_total_gb)} GB
                </span>
              </div>
              {gpu && "name" in gpu ? (
                <>
                  <div className="sys-row">
                    <span>{t("ov_gpu")}</span>
                    <Meter value={gpu.util_percent} max={100} />
                    <span className="mono">{fmtNum(gpu.util_percent, 0)}%</span>
                  </div>
                  <div className="sys-row">
                    <span>VRAM</span>
                    <Meter value={gpu.mem_used_mb} max={gpu.mem_total_mb} />
                    <span className="mono">
                      {fmtNum(gpu.mem_used_mb, 0)} / {fmtNum(gpu.mem_total_mb, 0)} MB
                    </span>
                  </div>
                  <div className="muted small">{gpu.name}</div>
                </>
              ) : (
                <div className="sys-row">
                  <span>{t("ov_gpu")}</span>
                  <span className="muted small">{gpu && "error" in gpu ? gpu.error : t("ov_no_gpu")}</span>
                </div>
              )}
            </div>
          )}
          <KV
            rows={[
              [t("ov_brain_rss"), system.brain_rss_mb != null ? `${fmtNum(system.brain_rss_mb, 1)} MB` : "—"],
              [t("ov_platform"), <span className="small">{system.platform} · Python {system.python}</span>],
            ]}
          />
        </Panel>
      </div>

      <div className="grid grid-2">
        <Panel title={t("ov_session")}>
          {session.status === "idle" && !session.mode ? (
            <Empty>{t("ov_no_session")}</Empty>
          ) : (
            <>
              <div className="row gap wrap">
                <Badge tone="accent">{session.status}</Badge>
                <Badge>{modeName(session.mode)}</Badge>
                <Badge>{session.map}</Badge>
                <Badge>{session.level ? pick(session.level, "name") : session.difficulty}</Badge>
              </div>
              {session.error && <div className="banner banner-bad small">{session.error}</div>}
              {session.attempt ? (
                <KV
                  rows={[
                    [t("scenario"), <span className="mono">{session.attempt.scenario}</span>],
                    [t("zone"), session.attempt.zone || "—"],
                    [t("phase"), session.attempt.phase],
                    [t("result"), <ResultBadge result={session.attempt.result} />],
                    [`${t("kills")} / ${t("deaths")}`, `${session.attempt.kills} / ${session.attempt.deaths}`],
                    [t("ttfs_short"), session.attempt.ttfs.length ? session.attempt.ttfs.map((x) => `${fmtNum(x, 3)} s`).join(", ") : "—"],
                  ]}
                />
              ) : (
                <Empty>{t("tr_no_attempt")}</Empty>
              )}
            </>
          )}
        </Panel>
        <Panel title={t("ov_latency")}>
          <div className="grid grid-2 tight">
            <div>
              <div className="sub-title">{t("ov_think")}</div>
              {perf && perf.updates > 0 ? (
                <div className="stats-row">
                  <Stat label="p50" value={`${fmtNum(perf.p50_ms, 2)} ms`} />
                  <Stat label="p95" value={`${fmtNum(perf.p95_ms, 2)} ms`} />
                  <Stat label={t("ov_updates")} value={perf.updates} sub={`p99 ${fmtNum(perf.p99_ms)} · max ${fmtNum(perf.max_ms)} ms`} />
                </div>
              ) : (
                <Empty>{t("ov_no_latency")}</Empty>
              )}
            </div>
            <div>
              <div className="sub-title">{t("ov_prior")}</div>
              {model && model.n > 0 ? (
                <div className="stats-row">
                  <Stat label="p50" value={`${fmtNum(model.p50_ms, 3)} ms`} />
                  <Stat label="p95" value={`${fmtNum(model.p95_ms, 3)} ms`} />
                  <Stat label={t("ov_samples")} value={model.n} sub={`${model.kind ?? ""} ${model.version ?? ""} ${(model.providers ?? []).join(", ")}`} />
                </div>
              ) : (
                <Empty>{t("ov_no_latency")}</Empty>
              )}
            </div>
          </div>
        </Panel>
      </div>

      {world.players && world.players.length > 0 && (
        <Panel title={t("ov_world")}>
          <div className="row gap wrap">
            <Badge>{world.map}</Badge>
            <Badge>
              {t("ov_round")} {world.round}
            </Badge>
            <Badge>
              {t("ov_phase")}: {world.phase}
            </Badge>
            {world.score && (
              <Badge>
                {t("ov_score")} {world.score[0]}:{world.score[1]}
              </Badge>
            )}
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("name")}</th>
                  <th>Team</th>
                  <th>HP</th>
                  <th>{t("zone")}</th>
                </tr>
              </thead>
              <tbody>
                {world.players.map((p) => (
                  <tr key={p.slot} className={p.alive ? "" : "dim"}>
                    <td>
                      {p.name} {p.bot ? <Badge tone="info">{t("bot")}</Badge> : <Badge tone="accent">{t("user")}</Badge>}
                    </td>
                    <td>{p.team}</td>
                    <td>{p.hp}</td>
                    <td>{p.place || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      <Panel title={t("ov_recs")}>
        <Load state={recs}>
          {(rs) =>
            rs.length === 0 ? (
              <Empty>{t("ov_no_recs")}</Empty>
            ) : (
              <ul className="recs">
                {rs.map((r, i) => (
                  <li key={i}>
                    <b>{modeName(r.mode)}</b>
                    {r.zone && <Badge>{r.zone}</Badge>}
                    <span className="muted">{pick(r, "reason")}</span>
                  </li>
                ))}
              </ul>
            )
          }
        </Load>
      </Panel>
    </>
  );
}
