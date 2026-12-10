import { useState } from "react";
import { useI18n, type TKey } from "../i18n";
import { useApi } from "../state";
import type { GroupRow, ModeInfo, ProgressRow, Recommendation, StatsSummary, TtfsPoint } from "../types";
import { LineChart, StackedBars } from "../components/charts";
import { Badge, Empty, fmtDur, fmtNum, fmtPct, Load, PageHeader, Panel, Stat } from "../components/ui";

const PERIODS = ["day", "week", "month", "all"] as const;
const BUCKETS = ["day", "week", "month"] as const;

function GroupTable({ rows, label }: { rows: GroupRow[]; label: (k: string) => string }) {
  const { t } = useI18n();
  if (!rows.length) return <Empty>{t("st_empty")}</Empty>;
  return (
    <div className="table-wrap">
      <table className="table num">
        <thead>
          <tr>
            <th>{t("key")}</th>
            <th>{t("attempts")}</th>
            <th>{t("wins")}</th>
            <th>{t("win_rate")}</th>
            <th>{t("avg_duration")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{r.key ? label(r.key) : "—"}</td>
              <td className="mono">{r.n}</td>
              <td className="mono">{r.w ?? 0}</td>
              <td className="mono">{r.n ? fmtPct((r.w ?? 0) / r.n) : "—"}</td>
              <td className="mono">{fmtDur(r.d)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Stats() {
  const { t, pick, lang } = useI18n();
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>("all");
  const [bucket, setBucket] = useState<(typeof BUCKETS)[number]>("day");
  const sum = useApi<StatsSummary>("/api/stats/summary", { period });
  const prog = useApi<ProgressRow[]>("/api/stats/progress", { bucket });
  const ttfs = useApi<TtfsPoint[]>("/api/stats/ttfs");
  const recs = useApi<Recommendation[]>("/api/stats/recommendations");
  const modes = useApi<ModeInfo[]>("/api/modes");
  const modeName = (id: string) => {
    const m = modes.data?.find((x) => x.id === id);
    return m ? pick(m, "name") : id;
  };
  const dateFmt = (x: number) => new Date(x * 1000).toLocaleString(lang === "ru" ? "ru-RU" : "en-GB", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });

  return (
    <>
      <PageHeader
        title={t("nav_stats")}
        actions={
          <div className="seg" role="group" aria-label={t("st_period")}>
            {PERIODS.map((p) => (
              <button key={p} className={p === period ? "on" : ""} onClick={() => setPeriod(p)} aria-pressed={p === period}>
                {t(`st_${p}` as TKey)}
              </button>
            ))}
          </div>
        }
      />
      <Load state={sum}>
        {(s) => (
          <>
            <Panel title={`${t("st_summary")} · ${t(`st_${s.period}` as TKey)}`}>
              {s.summary.attempts === 0 ? (
                <Empty>{t("st_empty")}</Empty>
              ) : (
                <div className="stats-row">
                  <Stat label={t("attempts")} value={s.summary.attempts} />
                  <Stat label={t("wins")} value={s.summary.wins} />
                  <Stat label={t("win_rate")} value={fmtPct(s.summary.win_rate)} />
                  <Stat label={t("avg_duration")} value={fmtDur(s.summary.avg_duration_s)} />
                  <Stat label={`${t("ttfs_short")} (${t("st_median")})`} value={s.summary.ttfs_median_s != null ? `${fmtNum(s.summary.ttfs_median_s, 3)} s` : "—"} sub={`n = ${s.summary.ttfs_n}`} />
                </div>
              )}
            </Panel>
            <div className="grid grid-2">
              <Panel title={t("st_by_mode")}>
                <GroupTable rows={s.by_mode} label={modeName} />
              </Panel>
              <Panel title={t("st_by_difficulty")}>
                <GroupTable rows={s.by_difficulty} label={(k) => k} />
              </Panel>
              <Panel title={t("st_by_zone")}>
                <GroupTable rows={s.by_zone} label={(k) => k} />
              </Panel>
              <Panel title={t("st_by_profile")}>
                <GroupTable rows={s.by_profile} label={(k) => k} />
              </Panel>
            </div>
            <Panel title={t("st_hardest")}>
              {s.hardest.length === 0 ? (
                <Empty>{t("st_hardest_empty")}</Empty>
              ) : (
                <div className="table-wrap">
                  <table className="table num">
                    <thead>
                      <tr>
                        <th>{t("mode")}</th>
                        <th>{t("scenario")}</th>
                        <th>{t("zone")}</th>
                        <th>{t("attempts")}</th>
                        <th>{t("win_rate")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {s.hardest.map((h, i) => (
                        <tr key={i}>
                          <td>{modeName(h.mode)}</td>
                          <td className="mono small">{h.scenario}</td>
                          <td>{h.zone || "—"}</td>
                          <td className="mono">{h.n}</td>
                          <td className="mono">{fmtPct(h.wr)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </>
        )}
      </Load>
      <div className="grid grid-2">
        <Panel
          title={t("st_progress")}
          actions={
            <div className="seg" role="group" aria-label={t("st_bucket")}>
              {BUCKETS.map((b) => (
                <button key={b} className={b === bucket ? "on" : ""} onClick={() => setBucket(b)} aria-pressed={b === bucket}>
                  {t(`st_${b}` as TKey)}
                </button>
              ))}
            </div>
          }
        >
          <Load state={prog}>
            {(rows) =>
              rows.length === 0 ? (
                <Empty>{t("st_empty")}</Empty>
              ) : (
                <StackedBars
                  title={t("st_progress")}
                  buckets={rows.map((r) => r.bucket)}
                  stacks={[
                    { label: t("wins"), values: rows.map((r) => r.w ?? 0) },
                    { label: t("st_losses"), values: rows.map((r) => r.n - (r.w ?? 0)) },
                  ]}
                  extra={(i) => (
                    <div className="tooltip-row">
                      {t("win_rate")}: <b>{fmtPct(rows[i].n ? (rows[i].w ?? 0) / rows[i].n : null)}</b>
                    </div>
                  )}
                />
              )
            }
          </Load>
        </Panel>
        <Panel title={t("st_ttfs_chart")}>
          <Load state={ttfs}>
            {(pts) =>
              pts.length === 0 ? (
                <Empty>{t("st_empty")}</Empty>
              ) : (
                <LineChart title={t("st_ttfs_chart")} xFormat={dateFmt} yFormat={(y) => `${fmtNum(y, 3)} s`} series={[{ label: t("ttfs_short"), points: pts.map((p) => ({ x: p.t, y: p.value })) }]} />
              )
            }
          </Load>
        </Panel>
      </div>
      <Panel title={t("st_recs")}>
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
