import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Icon } from "./ui";
import Login from "./pages/Login";
import Studio from "./pages/Studio";
import Tokens from "./pages/Tokens";
import Docs from "./pages/Docs";
import Stats from "./pages/Stats";
import Logs from "./pages/Logs";
import Users from "./pages/Users";
import Voices from "./pages/Voices";
import SettingsPage from "./pages/Settings";
import { Me } from "./api";

type Route = "/studio" | "/stats" | "/logs" | "/users" | "/voices-admin" | "/settings" | "/tokens" | "/docs-api";
const ROUTES: { path: Route; label: string; icon: string; admin?: boolean; group: string }[] = [
  { path: "/studio", label: "Studiya", icon: "wave", group: "Ish" },
  { path: "/stats", label: "Statistika", icon: "chart", group: "Ish" },
  { path: "/logs", label: "Loglar", icon: "list", group: "Ish" },
  { path: "/users", label: "Foydalanuvchilar", icon: "users", admin: true, group: "Boshqaruv" },
  { path: "/voices-admin", label: "Ovozlar", icon: "mic", admin: true, group: "Boshqaruv" },
  { path: "/settings", label: "Tezlik sozlamalari", icon: "gauge", admin: true, group: "Boshqaruv" },
  { path: "/tokens", label: "API tokenlar", icon: "key", group: "Dasturchilar" },
  { path: "/docs-api", label: "API hujjatlari", icon: "book", group: "Dasturchilar" },
];

function currentRoute(): Route {
  const p = window.location.pathname as Route;
  return ROUTES.some((r) => r.path === p) ? p : "/studio";
}

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const user = me?.user;
  const [route, setRoute] = useState<Route>(currentRoute());
  const [ready, setReady] = useState<boolean | null>(null);
  const [activeModel, setActiveModel] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    api.me().then(setMe).catch(() => setMe(null));
    const onPop = () => setRoute(currentRoute());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    if (!user) return;
    const check = () =>
      api
        .health()
        .then((h) => {
          setReady(h.ok);
          setActiveModel(h.active_model ?? null);
        })
        .catch(() => setReady(false));
    check();
    const t = window.setInterval(check, 15000);
    return () => window.clearInterval(t);
  }, [user]);

  const go = useCallback((path: Route) => {
    window.history.pushState(null, "", path);
    setRoute(path);
    setMenuOpen(false);
  }, []);

  const onUnauthorized = useCallback(() => setMe(null), []);

  async function logout() {
    await api.logout().catch(() => {});
    setMe(null);
  }

  if (me === undefined)
    return (
      <div className="splash">
        <span className="spinner" />
      </div>
    );
  if (me === null || !user) return <Login onLogin={setMe} />;
  const isAdmin = me.role === "admin";
  const visible = ROUTES.filter((r) => !r.admin || isAdmin);
  const active = visible.some((r) => r.path === route) ? route : "/studio";
  const groups = [...new Set(visible.map((r) => r.group))];

  return (
    <div className={`shell ${menuOpen ? "menu-open" : ""}`}>
      <aside className="sidebar">
        <div className="sidebar-top">
          <Brand />
          <button className="icon-btn mobile-only" onClick={() => setMenuOpen((v) => !v)} aria-label="Menyu">
            <Icon name="menu" />
          </button>
        </div>
        <nav className="nav">
          {groups.map((g) => (
            <div key={g} className="nav-group">
              <span className="nav-label">{g}</span>
              {visible
                .filter((r) => r.group === g)
                .map((r) => (
                  <a
                    key={r.path}
                    href={r.path}
                    className={active === r.path ? "active" : ""}
                    onClick={(e) => {
                      e.preventDefault();
                      go(r.path);
                    }}
                  >
                    <Icon name={r.icon} />
                    {r.label}
                  </a>
                ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className={`model-status ${ready ? "ok" : ready === false ? "warn" : ""}`}>
            <span className="pulse" />
            <div>
              <strong>{ready ? "Model tayyor" : ready === false ? "Model yuklanmoqda" : "Tekshirilmoqda"}</strong>
              <small>
                {activeModel?.startsWith("loading:")
                  ? "Model almashmoqda…"
                  : `${activeModel === "chatterbox" ? "Chatterbox" : "Navoiy"} modeli · CPU`}
              </small>
            </div>
          </div>
          <div className="user-row">
            <span className="avatar">{user.slice(0, 1).toUpperCase()}</span>
            <span className="user-name">
              {user}
              <small>{isAdmin ? "Administrator" : "Foydalanuvchi"}</small>
            </span>
            <button className="icon-btn" onClick={logout} title="Chiqish" aria-label="Chiqish">
              <Icon name="logout" />
            </button>
          </div>
        </div>
      </aside>

      <main className="content">
        {active === "/studio" && <Studio onUnauthorized={onUnauthorized} />}
        {active === "/stats" && <Stats isAdmin={isAdmin} onUnauthorized={onUnauthorized} />}
        {active === "/logs" && <Logs isAdmin={isAdmin} onUnauthorized={onUnauthorized} />}
        {active === "/users" && isAdmin && <Users me={me} onUnauthorized={onUnauthorized} />}
        {active === "/voices-admin" && isAdmin && <Voices onUnauthorized={onUnauthorized} />}
        {active === "/settings" && isAdmin && <SettingsPage onUnauthorized={onUnauthorized} />}
        {active === "/tokens" && <Tokens isAdmin={isAdmin} onUnauthorized={onUnauthorized} onOpenDocs={() => go("/docs-api")} />}
        {active === "/docs-api" && <Docs onOpenTokens={() => go("/tokens")} />}
      </main>
    </div>
  );
}

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden>
        <i />
        <i />
        <i />
        <i />
        <i />
      </span>
      <span>
        <strong>Refo TTS</strong>
        <small>refo.uz</small>
      </span>
    </div>
  );
}
