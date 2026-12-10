import { useState } from "react";
import { useI18n } from "../i18n";
import { useApi } from "../state";
import type { AttemptRow, HistoryResp, ModeInfo } from "../types";
import { Badge, Empty, fmtDur, fmtNum, fmtTime, Field, Load, PageHeader, Panel, ResultBadge } from "../components/ui";

function parseDetails(a: AttemptRow): { notes?: Record<string, unknown>; ttfs?: number[] } {
  try {
    return JSON.parse(a.details || "{}");
  } catch {
    return {};
  }
}

export default function History() {
  const { t, pick, lang } = useI18n();
  const [mode, setMode] = useState("");
  const modes = useApi<ModeInfo[]>("/api/modes");
  const h = useApi<HistoryResp>("/api/stats/history", { limit: 200, mode: mode || undefined });
  const modeName = (id: string) => {
    const m = modes.data?.find((x) => x.id === id);
    return m ? pick(m, "name") : id;
  };

  return (
    <>
      <PageHeader
        title={t("nav_history")}
        actions={
          <Field label={t("hi_filter")}>
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="">{t("hi_all_modes")}</option>
              {(modes.data ?? []).map((m) => (
                <option key={m.id} value={m.id}>
                  {pick(m, "name")}
                </option>
              ))}
            </select>
          </Field>
        }
      />
      <Load state={h}>
        {(d) => (
          <>
            <Panel title={`${t("hi_attempts")} (${d.attempts.length})`}>
              {d.attempts.length === 0 ? (
                <Empty>{t("hi_empty")}</Empty>
              ) : (
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>{t("ended")}</th>
                        <th>{t("mode")}</th>
                        <th>{t("map")}</th>
                        <th>{t("scenario")}</th>
                        <th>{t("difficulty")}</th>
                        <th>{t("profile")}</th>
                        <th>{t("result")}</th>
                        <th>K/D</th>
                        <th>{t("damage")}</th>
                        <th>{t("duration")}</th>
                        <th>{t("ttfs_short")}</th>
                        <th>{t("hi_notes")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.attempts.map((a) => {
                        const det = parseDetails(a);
                        return (
                          <tr key={a.id}>
                            <td className="mono muted">{a.id}</td>
                            <td className="small nowrap">{fmtTime(a.ended, lang)}</td>
                            <td>{modeName(a.mode)}</td>
                            <td>{a.map}</td>
                            <td className="mono small">{a.scenario}</td>
                            <td>
                              {a.difficulty}
                              {a.difficulty_rating != null && <span className="muted small"> ({fmtNum(a.difficulty_rating, 0)})</span>}
                            </td>
                            <td className="small">
                              {a.profile ? (
                                <>
                                  {a.profile} <Badge tone="info">{t("bot")}</Badge>
                                </>
                              ) : (
                                "—"
                              )}
                            </td>
                            <td>
                              <ResultBadge result={a.result} />
                            </td>
                            <td className="mono">
                              {a.kills}/{a.deaths}
                            </td>
                            <td className="mono">{a.damage}</td>
                            <td className="mono">{fmtDur(a.duration)}</td>
                            <td className="mono">{det.ttfs?.length ? det.ttfs.map((x) => fmtNum(x, 3)).join(", ") : "—"}</td>
                            <td className="mono small">{det.notes && Object.keys(det.notes).length ? Object.entries(det.notes).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join(" ") : "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <Panel title={`${t("hi_sessions")} (${d.sessions.length})`}>
              {d.sessions.length === 0 ? (
                <Empty>{t("hi_sessions_empty")}</Empty>
              ) : (
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>{t("hi_session")}</th>
                        <th>{t("started")}</th>
                        <th>{t("ended")}</th>
                        <th>{t("mode")}</th>
                        <th>{t("map")}</th>
                        <th>{t("difficulty")}</th>
                        <th>{t("attempts")}</th>
                        <th>{t("wins")}</th>
                        <th>{t("tr_settings")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.sessions.map((s) => (
                        <tr key={s.id}>
                          <td className="mono">{s.id}</td>
                          <td className="small nowrap">{fmtTime(s.started, lang)}</td>
                          <td className="small nowrap">{s.ended ? fmtTime(s.ended, lang) : <Badge tone="accent">{t("hi_in_progress")}</Badge>}</td>
                          <td>{modeName(s.mode)}</td>
                          <td>{s.map}</td>
                          <td>{s.difficulty}</td>
                          <td className="mono">{s.attempts}</td>
                          <td className="mono">{s.wins ?? 0}</td>
                          <td className="mono small">{settingsText(s.settings)}</td>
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
    </>
  );
}

function settingsText(raw: string): string {
  try {
    const o = JSON.parse(raw || "{}") as Record<string, unknown>;
    const e = Object.entries(o).filter(([k]) => k !== "cache_dir");
    return e.length ? e.map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join(" ") : "—";
  } catch {
    return raw;
  }
}
