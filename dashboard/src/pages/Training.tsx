import { useEffect, useMemo, useState, type ReactElement } from "react";
import { api } from "../api";
import { useI18n, type TFn } from "../i18n";
import { useApi, useStatus } from "../state";
import type { DemoRounds, DifficultyResp, MapInfo, ModeInfo, Profile, ScenarioItem } from "../types";
import { ActionButton, Badge, Empty, Field, fmtNum, fmtTime, fmtValue, KV, Load, PageHeader, Panel, ResultBadge } from "../components/ui";

type Kind =
  | { k: "enum"; options: string[] }
  | { k: "range"; min: number; max: number }
  | { k: "number"; placeholder: string }
  | { k: "place" }
  | { k: "demo" }
  | { k: "round" }
  | { k: "player" }
  | { k: "scenario" }
  | { k: "text" };

/** Interpret a mode's params description (modes/catalog.py) as a form control. */
function kindOf(key: string, spec: string): Kind {
  if (key === "zone") return { k: "place" };
  if (key === "demo_id") return { k: "demo" };
  if (key === "round") return { k: "round" };
  if (key === "player") return { k: "player" };
  if (key === "scenario") return { k: "scenario" };
  if (spec.includes("|")) return { k: "enum", options: spec.split("|") };
  const r = /^(\d+)-(\d+)$/.exec(spec.trim());
  if (r) return { k: "range", min: +r[1], max: +r[2] };
  if (/^\d+$/.test(spec.trim())) return { k: "number", placeholder: spec.trim() };
  if (key === "seed" || spec === "seconds") return { k: "number", placeholder: spec };
  return { k: "text" };
}

function isNumericKind(k: Kind) {
  return k.k === "range" || k.k === "number" || k.k === "round";
}

export default function Training() {
  const { t, pick } = useI18n();
  const { status, refresh } = useStatus();
  const modes = useApi<ModeInfo[]>("/api/modes");
  const maps = useApi<MapInfo[]>("/api/maps");
  const diff = useApi<DifficultyResp>("/api/difficulty");
  const profiles = useApi<Profile[]>("/api/profiles");
  const [modeId, setModeId] = useState<string>("");
  const [map, setMap] = useState<string>("");
  const [difficulty, setDifficulty] = useState<string>("");
  const [profile, setProfile] = useState<string>("");
  const [vals, setVals] = useState<Record<string, string>>({});

  const mode = modes.data?.find((m) => m.id === modeId);
  const needsDemos = !!mode && "demo_id" in mode.params;
  const needsScen = !!mode && "scenario" in mode.params;
  const demoRounds = useApi<DemoRounds[]>(needsDemos ? "/api/demo_rounds" : null);
  const scenarios = useApi<ScenarioItem[]>(needsScen ? "/api/scenarios" : null);

  const navMaps = useMemo(() => (maps.data ?? []).filter((m) => m.has_nav).sort((a, b) => a.priority - b.priority), [maps.data]);
  useEffect(() => {
    if (!map && navMaps.length) setMap(navMaps[0].map);
  }, [navMaps, map]);
  useEffect(() => {
    if (!difficulty && diff.data) setDifficulty(diff.data.levels.some((l) => l.id === "faceit10") ? "faceit10" : diff.data.levels[0]?.id ?? "");
  }, [diff.data, difficulty]);
  useEffect(() => {
    if (!modeId && modes.data?.length) setModeId(modes.data[0].id);
  }, [modes.data, modeId]);

  const selectMode = (id: string) => {
    setModeId(id);
    setVals({});
  };
  const mapInfo = navMaps.find((m) => m.map === map);
  const demosForMap = (demoRounds.data ?? []).filter((d) => d.map === map);
  const demo = demosForMap.find((d) => d.demo_id === vals.demo_id);

  const payload = () => {
    const settings: Record<string, string | number> = {};
    if (mode)
      for (const [k, spec] of Object.entries(mode.params)) {
        const v = (vals[k] ?? "").trim();
        // "random" and empty mean: let the mode pick (the backend randomises only when the key is absent).
        if (!v || v === "random") continue;
        settings[k] = isNumericKind(kindOf(k, spec)) ? Number(v) : v;
      }
    if (profile) settings.profile = profile;
    return { mode: modeId, map, difficulty, settings };
  };

  const session = status?.session;
  const active = !!session && session.status !== "idle";

  return (
    <>
      <PageHeader title={t("nav_training")} sub={t("bots_note")} />
      <div className="grid grid-train">
        <Panel title={t("tr_modes")}>
          <Load state={modes}>
            {(ms) => (
              <div className="mode-list">
                {ms.map((m) => (
                  <button key={m.id} className={`mode-card ${m.id === modeId ? "on" : ""}`} onClick={() => selectMode(m.id)} aria-pressed={m.id === modeId}>
                    <div className="mode-card-head">
                      <b>{pick(m, "name")}</b>
                      <Badge tone={m.round_based ? "info" : "neutral"}>{m.round_based ? t("tr_round_based") : t("tr_practice")}</Badge>
                    </div>
                    <p>{pick(m, "description")}</p>
                    {Object.keys(m.params).length > 0 && <div className="mode-params mono">{Object.keys(m.params).join(" · ")}</div>}
                  </button>
                ))}
              </div>
            )}
          </Load>
        </Panel>

        <div className="stack">
          <Panel title={mode ? `${t("tr_settings")}: ${pick(mode, "name")}` : t("tr_settings")}>
            {!mode ? (
              <Empty>{t("tr_pick_mode")}</Empty>
            ) : (
              <>
                <div className="form-grid">
                  <Field label={t("map")}>
                    <select value={map} onChange={(e) => setMap(e.target.value)}>
                      {navMaps.length === 0 && <option value="">{t("tr_no_maps")}</option>}
                      {navMaps.map((m) => (
                        <option key={m.map} value={m.map}>
                          {m.display_name} ({m.map})
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label={t("difficulty")}>
                    <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
                      {(diff.data?.levels ?? []).map((l) => (
                        <option key={l.id} value={l.id}>
                          {pick(l, "name")}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label={t("tr_profile_fixed")}>
                    <select value={profile} onChange={(e) => setProfile(e.target.value)}>
                      <option value="">{t("tr_profile_mixed")}</option>
                      {(profiles.data ?? []).map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} [{p.provenance}]
                        </option>
                      ))}
                    </select>
                  </Field>
                  {Object.entries(mode.params).map(([k, spec]) => (
                    <ParamInput
                      key={`${mode.id}:${k}`}
                      name={k}
                      spec={spec}
                      value={vals[k] ?? ""}
                      onChange={(v) => setVals((o) => ({ ...o, [k]: v, ...(k === "demo_id" ? { round: "", player: "" } : {}) }))}
                      places={mapInfo?.places ?? []}
                      demos={demosForMap}
                      demo={demo}
                      scenarios={(scenarios.data ?? []).filter((s) => !map || s.map === map)}
                      t={t}
                    />
                  ))}
                </div>
                {Object.keys(mode.params).length === 0 && <p className="muted small">{t("tr_no_params")}</p>}
                <div className="row gap wrap mt">
                  <ActionButton variant="primary" disabled={!map || !difficulty} onRun={() => api.post("/api/session/start", payload())} ok={t("tr_started")} after={refresh}>
                    ▶ {t("tr_start")}
                  </ActionButton>
                  <ActionButton disabled={!active} onRun={() => api.post("/api/session/skip")} ok={t("tr_skipped")} after={refresh}>
                    ⏭ {t("tr_skip")}
                  </ActionButton>
                  <ActionButton variant="danger" disabled={!active} onRun={() => api.post("/api/session/stop")} ok={t("tr_stopped")} after={refresh}>
                    ■ {t("tr_stop")}
                  </ActionButton>
                </div>
              </>
            )}
          </Panel>

          <Panel title={t("tr_live")}>
            {!session ? (
              <div className="loading">{t("loading")}</div>
            ) : (
              <>
                <div className="row gap wrap">
                  <Badge tone={active ? "accent" : "neutral"}>{session.status}</Badge>
                  {session.mode && <Badge>{pick(modes.data?.find((m) => m.id === session.mode) ?? { name: session.mode }, "name")}</Badge>}
                  {session.map && <Badge>{session.map}</Badge>}
                  {session.level && <Badge>{pick(session.level, "name")}</Badge>}
                </div>
                {session.error && (
                  <div className="banner banner-bad small">
                    {t("tr_session_error")}: {session.error}
                  </div>
                )}
                {session.attempt ? (
                  <KV
                    rows={[
                      [t("scenario"), <span className="mono">{session.attempt.scenario}</span>],
                      [t("zone"), session.attempt.zone || "—"],
                      [t("phase"), session.attempt.phase],
                      [t("result"), <ResultBadge result={session.attempt.result} />],
                      [`${t("kills")} / ${t("deaths")}`, `${session.attempt.kills} / ${session.attempt.deaths}`],
                      [t("ttfs_short"), session.attempt.ttfs.length ? session.attempt.ttfs.map((x) => `${fmtNum(x, 3)} s`).join(", ") : "—"],
                      ...Object.entries(session.attempt.notes ?? {}).map(([k, v]) => [k, <span className="mono">{fmtValue(v)}</span>] as [string, ReactElement]),
                    ]}
                  />
                ) : (
                  <Empty>{t("tr_no_attempt")}</Empty>
                )}
                {session.runtime && Object.keys(session.runtime.bots).length > 0 && (
                  <>
                    <div className="sub-title mt">{t("tr_bots")}</div>
                    <div className="table-wrap">
                      <table className="table">
                        <thead>
                          <tr>
                            <th>slot</th>
                            <th>{t("profile")}</th>
                            <th>{t("difficulty")}</th>
                            <th>{t("tr_state")}</th>
                            <th>{t("tr_attention")}</th>
                            <th>{t("tr_confidence")}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(session.runtime.bots).map(([slot, b]) => (
                            <tr key={slot}>
                              <td>
                                {slot} <Badge tone="info">{t("bot")}</Badge>
                              </td>
                              <td>{b.profile}</td>
                              <td>{b.level}</td>
                              <td>{b.state}</td>
                              <td>{fmtNum(b.attention, 3)}</td>
                              <td>{fmtNum(b.confidence, 3)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </>
            )}
          </Panel>

          <Panel title={t("tr_recent")}>
            <SessionHistory />
          </Panel>
        </div>
      </div>
    </>
  );
}

function SessionHistory() {
  const { t, lang } = useI18n();
  const { status } = useStatus();
  const h = status?.session.history ?? [];
  if (!h.length) return <Empty>{t("tr_no_recent")}</Empty>;
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>{t("time")}</th>
            <th>{t("scenario")}</th>
            <th>{t("result")}</th>
            <th>{t("ttfs_short")}</th>
          </tr>
        </thead>
        <tbody>
          {[...h].reverse().map((x, i) => (
            <tr key={i}>
              <td>{fmtTime(x.t, lang)}</td>
              <td className="mono">{x.scenario}</td>
              <td>
                <ResultBadge result={x.result} />
              </td>
              <td>{x.ttfs.length ? x.ttfs.map((v) => fmtNum(v, 3)).join(", ") : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ParamInput(props: {
  name: string;
  spec: string;
  value: string;
  onChange: (v: string) => void;
  places: string[];
  demos: DemoRounds[];
  demo: DemoRounds | undefined;
  scenarios: ScenarioItem[];
  t: TFn;
}) {
  const { name, spec, value, onChange, t } = props;
  const kind = kindOf(name, spec);
  const dflt = <option value="">{t("default_opt")}</option>;
  let control: ReactElement;
  switch (kind.k) {
    case "enum":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          {dflt}
          {kind.options.map((o) => (
            <option key={o} value={o}>
              {o === "random" ? t("random_opt") : o}
            </option>
          ))}
        </select>
      );
      break;
    case "range": {
      const opts: number[] = [];
      for (let i = kind.min; i <= kind.max; i++) opts.push(i);
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          {dflt}
          {opts.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      );
      break;
    }
    case "number":
      control = <input type="number" value={value} placeholder={kind.placeholder} onChange={(e) => onChange(e.target.value)} />;
      break;
    case "place":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t("random_opt")}</option>
          {props.places.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
      );
      break;
    case "demo":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{props.demos.length ? "—" : t("tr_demo_none")}</option>
          {props.demos.map((d) => (
            <option key={d.demo_id} value={d.demo_id}>
              {d.file}
            </option>
          ))}
        </select>
      );
      break;
    case "round":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={!props.demo}>
          <option value="">—</option>
          {(props.demo?.rounds ?? []).map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      );
      break;
    case "player":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={!props.demo}>
          {dflt}
          {(props.demo?.players ?? []).map((p) => (
            <option key={p.steamid} value={p.steamid}>
              {p.name}
            </option>
          ))}
        </select>
      );
      break;
    case "scenario":
      control = (
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{props.scenarios.length ? "—" : t("tr_scen_none")}</option>
          {props.scenarios.map((s) => (
            <option key={s.file} value={s.file}>
              {s.name} ({s.players})
            </option>
          ))}
        </select>
      );
      break;
    default:
      control = <input type="text" value={value} placeholder={spec} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <Field label={<span className="mono">{name}</span>} hint={spec}>
      {control}
    </Field>
  );
}
