import { useEffect, useState, type ReactElement } from "react";
import { useI18n, type Lang, type TKey } from "./i18n";
import { errText, useStatus } from "./state";
import { Dot } from "./components/ui";
import Overview from "./pages/Overview";
import ServerPage from "./pages/Server";
import Training from "./pages/Training";
import Maps from "./pages/Maps";
import Profiles from "./pages/Profiles";
import Difficulty from "./pages/Difficulty";
import Demos from "./pages/Demos";
import AiTraining from "./pages/AiTraining";
import Stats from "./pages/Stats";
import History from "./pages/History";
import Settings from "./pages/Settings";
import Diagnostics from "./pages/Diagnostics";

interface Route {
  id: string;
  label: TKey;
  icon: string;
  page: () => ReactElement;
}

const ROUTES: Route[] = [
  { id: "overview", label: "nav_overview", icon: "M3 12l9-8 9 8v8a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z", page: Overview },
  { id: "server", label: "nav_server", icon: "M4 5h16v5H4zM4 14h16v5H4zM7 7.5h.01M7 16.5h.01", page: ServerPage },
  { id: "training", label: "nav_training", icon: "M12 3v4M12 17v4M3 12h4M17 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", page: Training },
  { id: "maps", label: "nav_maps", icon: "M9 4l-6 2v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14", page: Maps },
  { id: "profiles", label: "nav_profiles", icon: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0", page: Profiles },
  { id: "difficulty", label: "nav_difficulty", icon: "M4 20V14M10 20V9M16 20V4M22 20H2", page: Difficulty },
  { id: "demos", label: "nav_demos", icon: "M12 3v12M7 10l5 5 5-5M4 21h16", page: Demos },
  { id: "ai", label: "nav_ai", icon: "M9 3h6v4H9zM5 7h14v12H5zM9 12h.01M15 12h.01M9 16h6", page: AiTraining },
  { id: "stats", label: "nav_stats", icon: "M4 19l5-6 4 3 7-9", page: Stats },
  { id: "history", label: "nav_history", icon: "M12 7v5l3 2M12 21a9 9 0 1 0-9-9", page: History },
  { id: "settings", label: "nav_settings", icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12l2-1-1-3-2 .2-1.5-1.5L16.7 4l-3-1-1 2h-1.4l-1-2-3 1 .2 2.7L6 8.2 4 8l-1 3 2 1v1.4l-2 1 1 3 2-.2 1.5 1.5L7.3 20l3 1 1-2h1.4l1 2 3-1-.2-2.7 1.5-1.5 2 .2 1-3-2-1z", page: Settings },
  { id: "diagnostics", label: "nav_diagnostics", icon: "M3 12h4l3-8 4 16 3-8h4", page: Diagnostics },
];

function currentRoute(): string {
  const h = window.location.hash.replace(/^#\/?/, "");
  return ROUTES.some((r) => r.id === h) ? h : "overview";
}

export default function App() {
  const { t, lang, setLang } = useI18n();
  const { status, online, error } = useStatus();
  const [route, setRoute] = useState(currentRoute);
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    const on = () => {
      setRoute(currentRoute());
      setNavOpen(false);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const R = ROUTES.find((r) => r.id === route) ?? ROUTES[0];
  const Page = R.page;
  const plugin = status?.plugin.connected;
  const session = status?.session;

  return (
    <div className={`shell ${navOpen ? "nav-open" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark" aria-hidden>
            <svg viewBox="0 0 24 24">
              <path d="M12 2C7 2 4 6 4 11v10l3-2 2.5 2 2.5-2 2.5 2 2.5-2 3 2V11c0-5-3-9-8-9z" />
              <circle cx="9" cy="11" r="1.6" className="eye" />
              <circle cx="15" cy="11" r="1.6" className="eye" />
            </svg>
          </div>
          <div>
            <div className="brand-name">{t("app_title")}</div>
            <div className="brand-sub">{t("app_sub")}</div>
          </div>
        </div>
        <nav aria-label="sections">
          {ROUTES.map((r) => (
            <a key={r.id} href={`#/${r.id}`} className={`nav-item ${r.id === route ? "active" : ""}`} aria-current={r.id === route ? "page" : undefined}>
              <svg viewBox="0 0 24 24" aria-hidden>
                <path d={r.icon} />
              </svg>
              <span>{t(r.label)}</span>
            </a>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="conn">
            <Dot ok={online} /> API {online === undefined ? "…" : online ? "online" : "offline"}
          </div>
          <div className="conn">
            <Dot ok={online ? !!plugin : undefined} /> {t("ov_plugin")}: {online ? (plugin ? t("ov_connected") : t("ov_disconnected")) : "—"}
          </div>
          {session && session.status !== "idle" && (
            <div className="conn">
              <Dot ok /> {session.mode} · {session.map}
            </div>
          )}
          <div className="lang-switch" role="group" aria-label={t("lang")}>
            {(["ru", "en"] as Lang[]).map((l) => (
              <button key={l} className={l === lang ? "on" : ""} onClick={() => setLang(l)} aria-pressed={l === lang}>
                {l.toUpperCase()}
              </button>
            ))}
          </div>
          <div className="bots-note">{t("bots_note")}</div>
        </div>
      </aside>
      <div className="main">
        <div className="topbar">
          <button className="btn btn-ghost burger" onClick={() => setNavOpen((x) => !x)} aria-label="menu">
            ☰
          </button>
          <span className="topbar-title">{t(R.label)}</span>
        </div>
        {online === false && (
          <div className="banner banner-bad" role="alert">
            <b>{t("offline_title")}.</b> {t("offline_body", { err: errText(error, t("network_error")) })}
          </div>
        )}
        <main className="content" key={route}>
          <Page />
        </main>
      </div>
      <div className="scrim" onClick={() => setNavOpen(false)} />
    </div>
  );
}
