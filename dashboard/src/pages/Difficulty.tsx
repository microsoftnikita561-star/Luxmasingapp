import { useI18n, type TKey } from "../i18n";
import { useApi } from "../state";
import type { DifficultyResp, Level, RatingRow } from "../types";
import { LineChart } from "../components/charts";
import { Empty, fmtNum, fmtPct, Load, ObjectTable, PageHeader, Panel, Stat } from "../components/ui";

const COLS: [keyof Level, TKey][] = [
  ["reaction_mult", "df_reaction"],
  ["aim_noise_mult", "df_aim"],
  ["fitts_mult", "df_fitts"],
  ["detect_mult", "df_detect"],
  ["temperature", "df_temp"],
  ["coordination", "df_coord"],
  ["mistake_rate", "df_mistake"],
  ["counter_strafe_mult", "df_cs"],
  ["rating", "df_rating"],
];

export default function Difficulty() {
  const { t, pick, lang } = useI18n();
  const d = useApi<DifficultyResp>("/api/difficulty");
  const ratings = useApi<RatingRow[]>("/api/stats/ratings");
  const dateFmt = (x: number) => new Date(x * 1000).toLocaleString(lang === "ru" ? "ru-RU" : "en-GB", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });

  return (
    <>
      <PageHeader title={t("nav_difficulty")} sub={t("df_note")} />
      <Load state={d}>
        {(data) => (
          <>
            <Panel title={t("df_levels")}>
              <div className="table-wrap">
                <table className="table num">
                  <thead>
                    <tr>
                      <th>{t("name")}</th>
                      {COLS.map(([k, l]) => (
                        <th key={k}>{t(l)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.levels.map((l) => (
                      <tr key={l.id}>
                        <td>
                          <b>{pick(l, "name")}</b> <span className="mono muted small">{l.id}</span>
                        </td>
                        {COLS.map(([k]) => (
                          <td key={k} className="mono">
                            {typeof l[k] === "number" ? (l[k] as number).toFixed(k === "rating" ? 0 : 3) : "—"}
                          </td>
                        ))}
                      </tr>
                    ))}
                    <tr className="row-accent">
                      <td>
                        <b>{t("df_current_level")}</b>
                      </td>
                      {COLS.map(([k]) => (
                        <td key={k} className="mono">
                          {typeof data.current_adaptive_level[k] === "number" ? (data.current_adaptive_level[k] as number).toFixed(k === "rating" ? 0 : 3) : "—"}
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>
            </Panel>
            <div className="grid grid-2">
              <Panel title={t("df_adaptive")}>
                <div className="stats-row">
                  <Stat label={t("df_user_rating")} value={fmtNum(data.adaptive.user_rating, 0)} />
                  <Stat label={t("df_bot_rating")} value={fmtNum(data.adaptive.bot_rating, 0)} />
                  <Stat label={t("df_n")} value={data.adaptive.n} />
                  <Stat label={t("df_target")} value={fmtPct(data.adaptive.target_win)} />
                </div>
              </Panel>
              <Panel title={t("df_calibration")}>
                {data.calibration == null ? (
                  <Empty>{t("df_not_calibrated")}</Empty>
                ) : typeof data.calibration === "object" && !Array.isArray(data.calibration) ? (
                  <ObjectTable obj={data.calibration as Record<string, unknown>} />
                ) : (
                  <pre className="log">{JSON.stringify(data.calibration, null, 1)}</pre>
                )}
              </Panel>
            </div>
          </>
        )}
      </Load>
      <Panel title={t("df_ratings_chart")}>
        <Load state={ratings}>
          {(rs) =>
            rs.length === 0 ? (
              <Empty>{t("df_no_ratings")}</Empty>
            ) : (
              <LineChart
                title={t("df_ratings_chart")}
                xFormat={dateFmt}
                yFormat={(y) => fmtNum(y, 0)}
                series={[
                  { label: t("df_user_rating"), points: rs.map((r) => ({ x: r.t, y: r.user_rating })) },
                  { label: t("df_bot_rating"), points: rs.map((r) => ({ x: r.t, y: r.bot_rating })) },
                ]}
              />
            )
          }
        </Load>
      </Panel>
    </>
  );
}
