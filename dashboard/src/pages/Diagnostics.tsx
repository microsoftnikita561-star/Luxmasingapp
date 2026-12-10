import { useI18n } from "../i18n";
import { useApi, useStatus } from "../state";
import type { DiagnosticsResp } from "../types";
import { Badge, Empty, Load, PageHeader, Panel } from "../components/ui";

export default function Diagnostics() {
  const { t } = useI18n();
  const { status } = useStatus();
  const d = useApi<DiagnosticsResp>("/api/diagnostics");
  return (
    <>
      <PageHeader title={t("nav_diagnostics")} actions={<button className="btn" onClick={d.reload}>{t("refresh")}</button>} />
      <Load state={d}>
        {(data) => (
          <>
            <Panel title={`${t("dg_checks")} · ${t("dg_passed", { ok: data.checks.filter((c) => c.ok).length, n: data.checks.length })}`}>
              <ul className="checks">
                {data.checks.map((c, i) => (
                  <li key={i} className={c.ok ? "ok" : "fail"}>
                    <Badge tone={c.ok ? "ok" : "bad"}>{c.ok ? "OK" : "FAIL"}</Badge>
                    <span className="check-name">{c.name}</span>
                    <span className="mono small muted break">{c.detail}</span>
                  </li>
                ))}
              </ul>
            </Panel>
            <div className="grid grid-2">
              <Panel title={t("dg_bridge")}>
                {data.bridge_errors.length === 0 ? <Empty>{t("dg_bridge_empty")}</Empty> : <pre className="log short">{data.bridge_errors.join("\n")}</pre>}
              </Panel>
              <Panel title={t("dg_plugin_errors")}>
                {!status || status.plugin.errors.length === 0 ? <Empty>{t("dg_bridge_empty")}</Empty> : <pre className="log short">{status.plugin.errors.join("\n")}</pre>}
              </Panel>
            </div>
          </>
        )}
      </Load>
    </>
  );
}
