import { useRef, useState } from "react";
import { api, uploadDemo } from "../api";
import { useI18n } from "../i18n";
import { errText, useApi, useToast } from "../state";
import type { DemoFile, DemoInfo, DemoRounds } from "../types";
import { ActionButton, Badge, Empty, Load, Meter, PageHeader, Panel } from "../components/ui";

export default function Demos() {
  const { t } = useI18n();
  const toast = useToast();
  const demos = useApi<DemoFile[]>("/api/demos");
  const rounds = useApi<DemoRounds[]>("/api/demo_rounds");
  const [validation, setValidation] = useState<DemoInfo[] | null>(null);
  const [upload, setUpload] = useState<{ name: string; pct: number } | null>(null);
  const [openRounds, setOpenRounds] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const onFiles = async (files: FileList | null) => {
    if (!files) return;
    for (const f of Array.from(files)) {
      if (!f.name.toLowerCase().endsWith(".dem")) {
        toast.push("error", `${t("dm_only_dem")}: ${f.name}`);
        continue;
      }
      setUpload({ name: f.name, pct: 0 });
      try {
        await uploadDemo(f, (x) => setUpload({ name: f.name, pct: Math.round(x * 100) }));
        toast.push("ok", t("dm_uploaded", { name: f.name }));
      } catch (e) {
        toast.push("error", `${t("error")} (${f.name}): ${errText(e, t("network_error"))}`);
      }
    }
    setUpload(null);
    if (input.current) input.current.value = "";
    demos.reload();
  };

  return (
    <>
      <PageHeader
        title={t("nav_demos")}
        actions={
          <>
            <input ref={input} type="file" accept=".dem" multiple hidden onChange={(e) => onFiles(e.target.files)} />
            <button className="btn btn-primary" onClick={() => input.current?.click()} disabled={!!upload}>
              ⬆ {t("dm_upload")}
            </button>
            <ActionButton
              onRun={() => api.post<DemoInfo[]>("/api/demos/validate")}
              ok={(r) => {
                const xs = r as DemoInfo[];
                return t("dm_validated", { ok: xs.filter((x) => x.valid).length, n: xs.length });
              }}
              after={(r) => setValidation(r as DemoInfo[])}
            >
              {t("dm_validate")}
            </ActionButton>
          </>
        }
      />
      {upload && (
        <Panel>
          <div className="small">{t("dm_uploading", { name: upload.name, pct: upload.pct })}</div>
          <Meter value={upload.pct} max={100} />
        </Panel>
      )}
      <Panel title={t("dm_list")}>
        <Load state={demos}>
          {(ds) =>
            ds.length === 0 ? (
              <Empty>{t("dm_empty")}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("file")}</th>
                      <th>{t("map")}</th>
                      <th>{t("size")}</th>
                      <th>demo_id</th>
                      <th>{t("parsed")}</th>
                      <th>{t("rows")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {ds.map((d) => (
                      <tr key={d.file}>
                        <td className="mono small">{d.file}</td>
                        <td>{d.map ?? "—"}</td>
                        <td>{d.size_mb} MB</td>
                        <td className="mono small">{d.demo_id}</td>
                        <td>
                          <Badge tone={d.parsed ? "ok" : "neutral"}>{d.parsed ? t("yes") : t("no")}</Badge>
                        </td>
                        <td className="mono">{d.rows?.toLocaleString() ?? "—"}</td>
                        <td>
                          <ActionButton small variant="danger" confirm={t("confirm_delete", { name: d.file })} onRun={() => api.del(`/api/demos/${encodeURIComponent(d.file)}`)} ok={t("dm_deleted", { name: d.file })} after={demos.reload}>
                            {t("delete")}
                          </ActionButton>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Load>
      </Panel>
      {validation && (
        <Panel title={t("dm_validation")} actions={<button className="btn btn-ghost btn-sm" onClick={() => setValidation(null)}>{t("hide")}</button>}>
          {validation.length === 0 ? (
            <Empty>{t("dm_empty")}</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("file")}</th>
                    <th>{t("status")}</th>
                    <th>{t("map")}</th>
                    <th>{t("dm_patch")}</th>
                    <th>{t("dm_server")}</th>
                    <th>{t("error")}</th>
                  </tr>
                </thead>
                <tbody>
                  {validation.map((v) => (
                    <tr key={v.path}>
                      <td className="mono small">{v.path.split(/[\\/]/).pop()}</td>
                      <td>
                        <Badge tone={v.valid ? "ok" : "bad"}>{v.valid ? t("dm_valid") : t("dm_invalid")}</Badge>
                      </td>
                      <td>{v.map_name || "—"}</td>
                      <td className="mono">{v.patch_version || "—"}</td>
                      <td className="small">{v.server_name || "—"}</td>
                      <td className="small">{v.error || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}
      <Panel title={t("dm_rounds")}>
        <Load state={rounds}>
          {(rs) =>
            rs.length === 0 ? (
              <Empty>{t("dm_rounds_empty")}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("file")}</th>
                      <th>{t("map")}</th>
                      <th>{t("dm_round_count")}</th>
                      <th>{t("dm_players")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rs.map((r) => (
                      <tr key={r.demo_id}>
                        <td className="mono small">
                          {r.file}
                          <div className="muted">{r.demo_id}</div>
                        </td>
                        <td>{r.map}</td>
                        <td>
                          {r.rounds.length}{" "}
                          <button className="btn btn-ghost btn-sm" onClick={() => setOpenRounds(openRounds === r.demo_id ? null : r.demo_id)}>
                            {openRounds === r.demo_id ? t("hide") : t("details")}
                          </button>
                          {openRounds === r.demo_id && <div className="chips">{r.rounds.map((n) => <span key={n} className="chip mono">{n}</span>)}</div>}
                        </td>
                        <td>
                          <div className="chips">
                            {r.players.map((p) => (
                              <span key={p.steamid} className="chip" title={p.steamid}>
                                {p.name}
                              </span>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Load>
      </Panel>
    </>
  );
}
