import { useState } from "react";
import { api } from "../api";
import { useI18n, type TKey } from "../i18n";
import { errText, useApi, useToast } from "../state";
import type { ParamGroup, Profile, ProfileEvidence, Provenance } from "../types";
import { ActionButton, Badge, Empty, Field, fmtNum, KV, Load, PageHeader, Panel, type Tone } from "../components/ui";

const GROUPS = ["aim", "reaction", "cognition", "style"] as const;
type Group = (typeof GROUPS)[number];
const GROUP_LABEL: Record<Group, TKey> = { aim: "pf_group_aim", reaction: "pf_group_reaction", cognition: "pf_group_cognition", style: "pf_group_style" };
const PROV_TONE: Record<Provenance, Tone> = { demo_derived: "ok", experimental: "warn", template: "neutral", blend: "info" };

export function ProvBadge({ p }: { p: Provenance }) {
  const { t } = useI18n();
  return (
    <Badge tone={PROV_TONE[p] ?? "neutral"} title={t(`pf_prov_note_${p}` as TKey)}>
      {t(`pf_prov_${p}` as TKey)}
    </Badge>
  );
}

export default function Profiles() {
  const { t } = useI18n();
  const list = useApi<Profile[]>("/api/profiles");
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ base: Profile | null; isNew: boolean } | null>(null);

  return (
    <>
      <PageHeader
        title={t("nav_profiles")}
        sub={t("bots_note")}
        actions={
          <button className="btn btn-primary" onClick={() => setEditing({ base: null, isNew: true })} disabled={!list.data?.length}>
            + {t("pf_create")}
          </button>
        }
      />
      <div className="legend-row">
        {(["demo_derived", "experimental", "template", "blend"] as Provenance[]).map((p) => (
          <span key={p} className="legend-item">
            <ProvBadge p={p} /> <span className="muted small">{t(`pf_prov_note_${p}` as TKey)}</span>
          </span>
        ))}
      </div>
      {editing && list.data && (
        <ProfileEditor
          profiles={list.data}
          base={editing.base}
          isNew={editing.isNew}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            list.reload();
          }}
        />
      )}
      <Panel title={t("pf_list")}>
        <Load state={list}>
          {(ps) =>
            ps.length === 0 ? (
              <Empty>{t("pf_empty")}</Empty>
            ) : (
              <div className="profile-list">
                {ps.map((p) => (
                  <div key={p.id} className={`profile-row prov-${p.provenance}`}>
                    <div className="profile-main">
                      <div className="row gap wrap">
                        <b>{p.name}</b>
                        <span className="mono muted small">{p.id}</span>
                        <ProvBadge p={p.provenance} />
                        <Badge tone="info">{t("bot")}</Badge>
                      </div>
                      {p.description && <p className="small muted">{p.description}</p>}
                      {p.reference_player && (
                        <p className="small">
                          {t("pf_reference")}: <b>{p.reference_player}</b>
                        </p>
                      )}
                    </div>
                    <div className="row gap">
                      <button className="btn btn-ghost btn-sm" onClick={() => setOpen(open === p.id ? null : p.id)} aria-expanded={open === p.id}>
                        {open === p.id ? t("hide") : t("details")}
                      </button>
                      {p.provenance !== "demo_derived" && (
                        <button className="btn btn-sm" onClick={() => setEditing({ base: p, isNew: false })}>
                          {t("edit")}
                        </button>
                      )}
                      <ActionButton small variant="danger" confirm={t("confirm_delete", { name: p.name })} onRun={() => api.del(`/api/profiles/${encodeURIComponent(p.id)}`)} ok={t("pf_deleted", { id: p.id })} after={list.reload}>
                        {t("delete")}
                      </ActionButton>
                    </div>
                    {open === p.id && (
                      <div className="profile-details">
                        <Evidence p={p} />
                        <div className="grid grid-4 tight">
                          {GROUPS.map((g) => (
                            <div key={g}>
                              <div className="sub-title">{t(GROUP_LABEL[g])}</div>
                              <KV compact rows={Object.entries(p[g]).filter(([, v]) => typeof v !== "object").map(([k, v]) => [<span className="mono small">{k}</span>, <span className="mono">{typeof v === "number" ? fmtNum(v, 4) : String(v)}</span>])} />
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )
          }
        </Load>
      </Panel>
      {list.data && list.data.length > 0 && <BlendTool profiles={list.data} onDone={list.reload} />}
    </>
  );
}

function Evidence({ p }: { p: Profile }) {
  const { t } = useI18n();
  const e: ProfileEvidence = p.evidence ?? {};
  const fitted = Object.entries(e.fitted ?? {});
  const known = new Set(["note", "demos", "maps", "fitted", "matched_players", "identity_note", "not_fitted", "time_to_first_shot_fit", "components"]);
  const rest = Object.entries(e).filter(([k]) => !known.has(k));
  return (
    <div className="evidence">
      <div className="sub-title">
        {t("pf_evidence")} <ProvBadge p={p.provenance} />
      </div>
      <p className="small">{t(`pf_prov_note_${p.provenance}` as TKey)}</p>
      {e.note && <p className="small muted">“{e.note}”</p>}
      {e.identity_note && <p className="small muted">{e.identity_note}</p>}
      {(e.demos?.length ?? 0) > 0 && (
        <p className="small">
          {t("pf_demos")}: {e.demos!.map((d) => <span key={d} className="chip mono">{d}</span>)} {e.maps?.map((m) => <Badge key={m}>{m}</Badge>)}
        </p>
      )}
      {(e.matched_players?.length ?? 0) > 0 && (
        <p className="small">
          {t("pf_matched")}:{" "}
          {e.matched_players!.map((m) => (
            <span key={m.steamid + m.map} className="chip">
              {m.name} <span className="mono muted">{m.steamid}</span> {m.map}
            </span>
          ))}
        </p>
      )}
      {fitted.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("pf_fitted")}</th>
                <th>{t("value")}</th>
                <th>{t("pf_raw")}</th>
                <th>{t("pf_measurement")}</th>
                <th>{t("pf_rule")}</th>
                <th>{t("pf_samples")}</th>
              </tr>
            </thead>
            <tbody>
              {fitted.map(([k, f]) => (
                <tr key={k}>
                  <td className="mono">{k}</td>
                  <td className="mono">{fmtNum(f.value, 4)}</td>
                  <td className="mono">{fmtNum(f.raw, 4)}</td>
                  <td className="mono small">{f.measurement}</td>
                  <td className="small">{f.rule}</td>
                  <td className="mono">{f.samples}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(e.not_fitted?.length ?? 0) > 0 && (
        <p className="small">
          {t("pf_not_fitted")}:{" "}
          {e.not_fitted!.map((x) => (
            <Badge key={x} tone="warn">
              {x}
            </Badge>
          ))}
        </p>
      )}
      {e.time_to_first_shot_fit !== undefined && (
        <p className="small">
          {t("pf_ttfs_fit")}:{" "}
          {e.time_to_first_shot_fit ? (
            <span className="mono">
              μ={fmtNum(e.time_to_first_shot_fit.mu_s, 3)} s · σ={fmtNum(e.time_to_first_shot_fit.sigma_s, 3)} s · τ={fmtNum(e.time_to_first_shot_fit.tau_s, 3)} s · n={e.time_to_first_shot_fit.n}
            </span>
          ) : (
            <Badge tone="warn">{t("pf_not_fitted")}</Badge>
          )}
        </p>
      )}
      {(e.components?.length ?? 0) > 0 && (
        <p className="small">
          {t("pf_components")}:{" "}
          {e.components!.map((c) => (
            <span key={c.id} className="chip">
              {c.id} <span className="muted">({c.provenance})</span> × {fmtNum(c.weight, 2)}
            </span>
          ))}
        </p>
      )}
      {rest.map(([k, v]) => (
        <p key={k} className="small">
          <span className="mono">{k}</span>: <span className="mono">{JSON.stringify(v)}</span>
        </p>
      ))}
    </div>
  );
}

type Draft = Record<Group, Record<string, string>>;

function toDraft(p: Profile): Draft {
  const d = {} as Draft;
  for (const g of GROUPS) {
    d[g] = {};
    for (const [k, v] of Object.entries(p[g])) if (typeof v === "number") d[g][k] = String(v);
  }
  return d;
}

function ProfileEditor(props: { profiles: Profile[]; base: Profile | null; isNew: boolean; onClose: () => void; onSaved: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const editable = props.profiles.filter((p) => p.provenance !== "demo_derived");
  const firstBase = props.base ?? editable[0] ?? props.profiles[0];
  const [baseId, setBaseId] = useState(firstBase.id);
  const base = props.isNew ? props.profiles.find((p) => p.id === baseId) ?? firstBase : firstBase;
  const [id, setId] = useState(props.isNew ? "" : base.id);
  const [name, setName] = useState(props.isNew ? "" : base.name);
  const [desc, setDesc] = useState(props.isNew ? "" : base.description);
  const [prov, setProv] = useState<Provenance>(props.isNew ? "experimental" : base.provenance);
  const [ref, setRef] = useState(props.isNew ? "" : base.reference_player);
  const [draft, setDraft] = useState<Draft>(() => toDraft(base));
  const [busy, setBusy] = useState(false);

  const changeBase = (bid: string) => {
    setBaseId(bid);
    const b = props.profiles.find((p) => p.id === bid);
    if (b) setDraft(toDraft(b));
  };

  const save = async () => {
    const groups = {} as Record<Group, ParamGroup>;
    for (const g of GROUPS) {
      const out: ParamGroup = { ...base[g] };
      for (const [k, v] of Object.entries(draft[g])) {
        const n = Number(v);
        if (v.trim() === "" || !Number.isFinite(n)) {
          toast.push("error", `${t("error")}: ${g}.${k}`);
          return;
        }
        out[k] = n;
      }
      groups[g] = out;
    }
    const evidence: ProfileEvidence = props.isNew
      ? prov === "template"
        ? { note: "not fitted yet; no characteristics are attributed to the player", demos: [] }
        : { note: "values set by the user in the dashboard, not measured", copied_from: base.id }
      : base.evidence;
    const body = { id: id.trim(), name: name.trim() || id.trim(), provenance: prov, description: desc, reference_player: ref, ...groups, evidence };
    setBusy(true);
    try {
      await api.post("/api/profiles", body);
      toast.push("ok", t("pf_saved", { id: body.id }));
      props.onSaved();
    } catch (e) {
      toast.push("error", `${t("error")}: ${errText(e, t("network_error"))}`);
    } finally {
      setBusy(false);
    }
  };

  const provOptions: Provenance[] = props.isNew ? ["experimental", "template"] : [base.provenance];
  return (
    <Panel title={props.isNew ? t("pf_create") : t("pf_editing", { id: base.id })} className="panel-accent">
      <p className="small muted">{t("pf_demo_locked")}</p>
      <div className="form-grid">
        {props.isNew && (
          <Field label={t("pf_base")}>
            <select value={baseId} onChange={(e) => changeBase(e.target.value)}>
              {props.profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} [{p.provenance}]
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label={t("pf_id")}>
          <input value={id} onChange={(e) => setId(e.target.value)} disabled={!props.isNew} pattern="[A-Za-z0-9_\-]+" required />
        </Field>
        <Field label={t("pf_name")}>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("pf_provenance")}>
          <select value={prov} onChange={(e) => setProv(e.target.value as Provenance)} disabled={!props.isNew}>
            {provOptions.map((p) => (
              <option key={p} value={p}>
                {t(`pf_prov_${p}` as TKey)}
              </option>
            ))}
          </select>
        </Field>
        {prov === "template" && (
          <Field label={t("pf_reference")}>
            <input value={ref} onChange={(e) => setRef(e.target.value)} />
          </Field>
        )}
        <Field label={t("pf_desc")}>
          <input value={desc} onChange={(e) => setDesc(e.target.value)} />
        </Field>
      </div>
      <p className="small">
        <ProvBadge p={prov} /> {t(`pf_prov_note_${prov}` as TKey)}
      </p>
      <div className="grid grid-4 tight">
        {GROUPS.map((g) => (
          <fieldset key={g} className="param-group">
            <legend>{t(GROUP_LABEL[g])}</legend>
            {Object.entries(draft[g]).map(([k, v]) => (
              <label key={k} className="param">
                <span className="mono small">{k}</span>
                <input type="number" step="any" value={v} onChange={(e) => setDraft((d) => ({ ...d, [g]: { ...d[g], [k]: e.target.value } }))} />
              </label>
            ))}
            {g === "style" && Object.keys((base.style.preferred_places as Record<string, number>) ?? {}).length > 0 && (
              <p className="small muted">
                {t("pf_preferred_places")}: {Object.keys(base.style.preferred_places as Record<string, number>).length}
              </p>
            )}
          </fieldset>
        ))}
      </div>
      <div className="row gap mt">
        <button className="btn btn-primary" onClick={save} disabled={busy || !id.trim()}>
          {busy && <span className="spinner" aria-hidden />}
          {t("save")}
        </button>
        <button className="btn btn-ghost" onClick={props.onClose}>
          {t("cancel")}
        </button>
      </div>
    </Panel>
  );
}

function BlendTool({ profiles, onDone }: { profiles: Profile[]; onDone: () => void }) {
  const { t } = useI18n();
  const [w, setW] = useState<Record<string, string>>({});
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const comps: Record<string, number> = {};
  for (const [k, v] of Object.entries(w)) {
    const n = Number(v);
    if (v && Number.isFinite(n) && n > 0) comps[k] = n;
  }
  const ok = id.trim() && name.trim() && Object.keys(comps).length > 0;
  return (
    <Panel title={t("pf_blend")}>
      <div className="form-grid">
        <Field label={t("pf_id")}>
          <input value={id} onChange={(e) => setId(e.target.value)} />
        </Field>
        <Field label={t("pf_name")}>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
      </div>
      <div className="blend-grid">
        {profiles.map((p) => (
          <label key={p.id} className="param">
            <span className="small">
              {p.name} <ProvBadge p={p.provenance} />
            </span>
            <input type="number" min={0} step="0.1" placeholder={t("pf_blend_weight")} value={w[p.id] ?? ""} onChange={(e) => setW((o) => ({ ...o, [p.id]: e.target.value }))} />
          </label>
        ))}
      </div>
      {!ok && <p className="small muted">{t("pf_blend_need")}</p>}
      <ActionButton
        variant="primary"
        disabled={!ok}
        onRun={() => api.post("/api/profiles/blend", { id: id.trim(), name: name.trim(), components: comps })}
        ok={t("pf_blend_saved", { id: id.trim() })}
        after={() => {
          setW({});
          setId("");
          setName("");
          onDone();
        }}
      >
        {t("pf_blend_go")}
      </ActionButton>
    </Panel>
  );
}
