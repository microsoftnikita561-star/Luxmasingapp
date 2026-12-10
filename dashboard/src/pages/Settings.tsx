import { useEffect, useState } from "react";
import { api } from "../api";
import { useI18n, type Lang } from "../i18n";
import { errText, useApi, useToast } from "../state";
import { Field, fmtValue, KV, Load, PageHeader, Panel } from "../components/ui";

// Keys the backend accepts in POST /api/settings (app.py EDITABLE).
const EDITABLE = ["bridge_port", "api_port", "server_port", "default_map", "language", "awpy_data_version"] as const;
const NUMERIC = new Set(["bridge_port", "api_port", "server_port"]);

export default function Settings() {
  const { t, lang, setLang } = useI18n();
  const toast = useToast();
  const cfg = useApi<Record<string, unknown>>("/api/settings");
  const maps = useApi<{ map: string; display_name: string }[]>("/api/maps");
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!cfg.data) return;
    const f: Record<string, string> = {};
    for (const k of EDITABLE) f[k] = cfg.data[k] == null ? "" : String(cfg.data[k]);
    setForm(f);
  }, [cfg.data]);

  const changed = () => {
    const out: Record<string, string | number> = {};
    for (const k of EDITABLE) {
      const cur = cfg.data?.[k] == null ? "" : String(cfg.data[k]);
      if ((form[k] ?? "") !== cur) out[k] = NUMERIC.has(k) ? Number(form[k]) : form[k];
    }
    return out;
  };

  const save = async () => {
    const body = changed();
    if (!Object.keys(body).length) {
      toast.push("info", t("se_nochange"));
      return;
    }
    for (const k of Object.keys(body)) {
      if (NUMERIC.has(k) && !(Number.isInteger(body[k]) && (body[k] as number) > 0 && (body[k] as number) < 65536)) {
        toast.push("error", `${t("error")}: ${k}`);
        return;
      }
    }
    setBusy(true);
    try {
      const r = await api.post<{ saved: string[]; note: string }>("/api/settings", body);
      toast.push("ok", t("se_saved", { keys: r.saved.join(", "), note: r.note }));
      if (typeof body.language === "string" && (body.language === "ru" || body.language === "en")) setLang(body.language);
      cfg.reload();
    } catch (e) {
      toast.push("error", `${t("error")}: ${errText(e, t("network_error"))}`);
    } finally {
      setBusy(false);
    }
  };

  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));

  return (
    <>
      <PageHeader title={t("se_title")} sub={t("se_note")} />
      <div className="grid grid-2">
        <Panel title={t("se_ui_lang")}>
          <div className="seg" role="group" aria-label={t("lang")}>
            {(["ru", "en"] as Lang[]).map((l) => (
              <button key={l} className={l === lang ? "on" : ""} onClick={() => setLang(l)} aria-pressed={l === lang}>
                {l === "ru" ? "Русский" : "English"}
              </button>
            ))}
          </div>
        </Panel>
        <Panel title={t("nav_settings")}>
          <Load state={cfg}>
            {() => (
              <>
                <div className="form-grid">
                  {EDITABLE.map((k) => (
                    <Field key={k} label={<span className="mono">{k}</span>}>
                      {k === "language" ? (
                        <select value={form[k] ?? ""} onChange={(e) => set(k, e.target.value)}>
                          <option value="ru">ru</option>
                          <option value="en">en</option>
                        </select>
                      ) : k === "default_map" ? (
                        <select value={form[k] ?? ""} onChange={(e) => set(k, e.target.value)}>
                          {!(maps.data ?? []).some((m) => m.map === form[k]) && <option value={form[k] ?? ""}>{form[k] || "—"}</option>}
                          {(maps.data ?? []).map((m) => (
                            <option key={m.map} value={m.map}>
                              {m.display_name} ({m.map})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input type={NUMERIC.has(k) ? "number" : "text"} value={form[k] ?? ""} onChange={(e) => set(k, e.target.value)} />
                      )}
                    </Field>
                  ))}
                </div>
                <div className="row gap mt">
                  <button className="btn btn-primary" onClick={save} disabled={busy}>
                    {busy && <span className="spinner" aria-hidden />}
                    {t("save")}
                  </button>
                </div>
              </>
            )}
          </Load>
        </Panel>
      </div>
      <Panel title={t("se_readonly")}>
        <Load state={cfg}>
          {(c) => (
            <KV
              rows={Object.entries(c)
                .filter(([k]) => !(EDITABLE as readonly string[]).includes(k))
                .map(([k, v]) => [<span className="mono small">{k}</span>, <span className="mono small break">{fmtValue(v)}</span>])}
            />
          )}
        </Load>
      </Panel>
    </>
  );
}
