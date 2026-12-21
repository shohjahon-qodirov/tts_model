import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Icon } from "./ui";
import Login from "./pages/Login";
import Studio from "./pages/Studio";
import Tokens from "./pages/Tokens";
import Docs from "./pages/Docs";

type Route = "/studio" | "/tokens" | "/docs-api";
const ROUTES: { path: Route; label: string; icon: string }[] = [
  { path: "/studio", label: "Studiya", icon: "wave" },
  { path: "/tokens", label: "API tokenlar", icon: "key" },
  { path: "/docs-api", label: "API hujjatlari", icon: "book" },
];

function currentRoute(): Route {
  const p = window.location.pathname as Route;
  return ROUTES.some((r) => r.path === p) ? p : "/studio";
}

export default function App() {
  const [user, setUser] = useState<string | null | undefined>(undefined);
  const [route, setRoute] = useState<Route>(currentRoute());
  const [ready, setReady] = useState<boolean | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    api.me().then((r) => setUser(r.user)).catch(() => setUser(null));
    const onPop = () => setRoute(currentRoute());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    if (!user) return;
    const check = () => api.health().then((h) => setReady(h.ok)).catch(() => setReady(false));
    check();
    const t = window.setInterval(check, 15000);
    return () => window.clearInterval(t);
  }, [user]);

  const go = useCallback((path: Route) => {
    window.history.pushState(null, "", path);
    setRoute(path);
    setMenuOpen(false);
  }, []);

  const onUnauthorized = useCallback(() => setUser(null), []);

  async function logout() {
    await api.logout().catch(() => {});
    setUser(null);
  }

  if (user === undefined)
    return (
      <div className="splash">
        <span className="spinner" />
      </div>
    );
  if (user === null) return <Login onLogin={setUser} />;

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
          {ROUTES.map((r) => (
            <a
              key={r.path}
              href={r.path}
              className={route === r.path ? "active" : ""}
              onClick={(e) => {
                e.preventDefault();
                go(r.path);
              }}
            >
              <Icon name={r.icon} />
              {r.label}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className={`model-status ${ready ? "ok" : ready === false ? "warn" : ""}`}>
            <span className="pulse" />
            <div>
              <strong>{ready ? "Model tayyor" : ready === false ? "Model yuklanmoqda" : "Tekshirilmoqda"}</strong>
              <small>CosyVoice2 · Navoiy · CPU</small>
            </div>
          </div>
          <div className="user-row">
            <span className="avatar">{user.slice(0, 1).toUpperCase()}</span>
            <span className="user-name">{user}</span>
            <button className="icon-btn" onClick={logout} title="Chiqish" aria-label="Chiqish">
              <Icon name="logout" />
            </button>
          </div>
        </div>
      </aside>

      <main className="content">
        {route === "/studio" && <Studio onUnauthorized={onUnauthorized} />}
        {route === "/tokens" && <Tokens onUnauthorized={onUnauthorized} onOpenDocs={() => go("/docs-api")} />}
        {route === "/docs-api" && <Docs onOpenTokens={() => go("/tokens")} />}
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
        <strong>Navoiy TTS</strong>
        <small>refo.uz</small>
      </span>
    </div>
  );
}
