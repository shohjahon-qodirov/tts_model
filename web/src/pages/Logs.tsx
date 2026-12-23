import { useCallback, useEffect, useState } from "react";
import { adminApi, ApiError, AuditLog, RequestLog, User } from "../api";
import { Icon, PageHeader, fmtTime } from "../ui";
import { EMOTIONS } from "./Studio";

const ACTIONS: Record<string, string> = {
  login: "Kirdi",
  login_failed: "Kirish xatosi",
  logout: "Chiqdi",
  password_changed: "Parol o'zgartirildi",
  token_created: "Token yaratildi",
  token_deleted: "Token o'chirildi",
  user_created: "Foydalanuvchi qo'shildi",
  user_updated: "Foydalanuvchi o'zgartirildi",
  user_deleted: "Foydalanuvchi o'chirildi",
  voice_added: "Ovoz qo'shildi",
  voice_deleted: "Ovoz o'chirildi",
};

export default function Logs({ isAdmin, onUnauthorized }: { isAdmin: boolean; onUnauthorized: () => void }) {
  const [tab, setTab] = useState<"requests" | "audit">("requests");
  return (
    <div className="page">
      <PageHeader
        title="Loglar"
        subtitle={isAdmin ? "Barcha foydalanuvchilarning so'rovlari va tizimdagi harakatlar." : "Sizning so'rovlaringiz tarixi."}
      >
        {isAdmin && (
          <div className="segmented">
            <button className={tab === "requests" ? "on" : ""} onClick={() => setTab("requests")}>
              So'rovlar
            </button>
            <button className={tab === "audit" ? "on" : ""} onClick={() => setTab("audit")}>
              Audit
            </button>
          </div>
        )}
      </PageHeader>
      {tab === "requests" ? <RequestsLog isAdmin={isAdmin} onUnauthorized={onUnauthorized} /> : <AuditLogView onUnauthorized={onUnauthorized} />}
    </div>
  );
}

function useFail(onUnauthorized: () => void, setError: (s: string) => void) {
  return useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized, setError],
  );
}

function RequestsLog({ isAdmin, onUnauthorized }: { isAdmin: boolean; onUnauthorized: () => void }) {
  const [items, setItems] = useState<RequestLog[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [f, setF] = useState({ user: "", status: "", source: "", q: "" });
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState("");
  const fail = useFail(onUnauthorized, setError);

  useEffect(() => {
    if (isAdmin) adminApi.users().then(setUsers).catch(fail);
  }, [isAdmin, fail]);

  const load = useCallback(
    (before: number | null) =>
      adminApi
        .requests({ ...f, before })
        .then((r) => {
          setItems((prev) => (before && prev ? [...prev, ...r.items] : r.items));
          setNext(r.next);
        })
        .catch(fail),
    [f, fail],
  );

  useEffect(() => {
    setItems(null);
    load(null);
  }, [load]);

  useEffect(() => {
    const t = window.setTimeout(() => setF((v) => ({ ...v, q: search })), 350);
    return () => window.clearTimeout(t);
  }, [search]);

  return (
    <>
      <div className="filters">
        <div className="search">
          <Icon name="list" size={16} />
          <input placeholder="Matn bo'yicha qidirish…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        {isAdmin && (
          <div className="select compact">
            <select value={f.user} onChange={(e) => setF({ ...f, user: e.target.value })} aria-label="Foydalanuvchi">
              <option value="">Barcha foydalanuvchilar</option>
              {users.map((u) => (
                <option key={u.id}>{u.username}</option>
              ))}
              <option value="api-key">api-key (eski kalit)</option>
            </select>
          </div>
        )}
        <div className="select compact">
          <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} aria-label="Holat">
            <option value="">Barcha holatlar</option>
            <option value="ok">Muvaffaqiyatli</option>
            <option value="error">Xato</option>
          </select>
        </div>
        <div className="select compact">
          <select value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })} aria-label="Manba">
            <option value="">Panel va API</option>
            <option value="panel">Panel</option>
            <option value="api">API</option>
          </select>
        </div>
        <button className="btn secondary" onClick={() => load(null)}>
          <Icon name="refresh" size={16} />
          Yangilash
        </button>
      </div>

      {error && <div className="alert error">{error}</div>}

      <section className="panel table-panel">
        {items === null ? (
          <div className="empty">
            <span className="spinner" />
          </div>
        ) : items.length === 0 ? (
          <div className="empty">
            <span className="empty-icon">
              <Icon name="list" size={26} />
            </span>
            <p>Hech narsa topilmadi.</p>
          </div>
        ) : (
          <table className="table logs">
            <thead>
              <tr>
                <th>Vaqt</th>
                {isAdmin && <th>Foydalanuvchi</th>}
                <th>Manba</th>
                <th>Matn</th>
                <th>Ohang · ovoz</th>
                <th className="num">Ovoz</th>
                <th className="num">Sintez</th>
                <th>Holat</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id} className="clickable" onClick={() => setOpen(open === r.id ? null : r.id)}>
                  <td className="muted nowrap">{fmtTime(r.ts)}</td>
                  {isAdmin && <td className="strong">{r.username}</td>}
                  <td>
                    <span className={`chip-sm ${r.source}`}>{r.source === "panel" ? "Panel" : "API"}</span>
                    {r.token_name && <div className="muted tiny">{r.token_name}</div>}
                  </td>
                  <td className={`text-cell ${open === r.id ? "open" : ""}`}>
                    <span>{r.text}</span>
                    {open === r.id && (
                      <div className="muted tiny">
                        {r.chars} belgi · tezlik {r.speed}× · IP {r.ip}
                      </div>
                    )}
                  </td>
                  <td className="nowrap">
                    {EMOTIONS[r.emotion ?? ""]?.emoji} {EMOTIONS[r.emotion ?? ""]?.label ?? r.emotion}
                    <div className="muted tiny">
                      {r.voice}
                      {r.model === "chatterbox" ? " · Chatterbox" : ""}
                    </div>
                  </td>
                  <td className="num">{r.audio_seconds ? `${r.audio_seconds.toFixed(1)} s` : "—"}</td>
                  <td className="num">{r.cached ? <span className="chip-sm cache">kesh</span> : r.synth_seconds ? `${r.synth_seconds.toFixed(0)} s` : "—"}</td>
                  <td>
                    {r.status === "ok" ? (
                      <span className="status-pill ok">
                        <Icon name="check" size={13} /> OK
                      </span>
                    ) : (
                      <span className="status-pill err" title={r.error ?? ""}>
                        ✕ Xato
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {next && (
        <button className="btn secondary load-more" onClick={() => load(next)}>
          Ko'proq yuklash
        </button>
      )}
    </>
  );
}

function AuditLogView({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [items, setItems] = useState<AuditLog[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [action, setAction] = useState("");
  const [error, setError] = useState("");
  const fail = useFail(onUnauthorized, setError);

  const load = useCallback(
    (before: number | null) =>
      adminApi
        .audit({ before, action })
        .then((r) => {
          setItems((prev) => (before && prev ? [...prev, ...r.items] : r.items));
          setNext(r.next);
        })
        .catch(fail),
    [action, fail],
  );
  useEffect(() => {
    setItems(null);
    load(null);
  }, [load]);

  return (
    <>
      <div className="filters">
        <div className="select compact">
          <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Harakat">
            <option value="">Barcha harakatlar</option>
            {Object.entries(ACTIONS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <button className="btn secondary" onClick={() => load(null)}>
          <Icon name="refresh" size={16} />
          Yangilash
        </button>
      </div>
      {error && <div className="alert error">{error}</div>}
      <section className="panel table-panel">
        {items === null ? (
          <div className="empty">
            <span className="spinner" />
          </div>
        ) : items.length === 0 ? (
          <div className="empty">
            <p>Hech narsa topilmadi.</p>
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Vaqt</th>
                <th>Foydalanuvchi</th>
                <th>Harakat</th>
                <th>Tafsilot</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a) => (
                <tr key={a.id}>
                  <td className="muted nowrap">{fmtTime(a.ts)}</td>
                  <td className="strong">{a.username}</td>
                  <td>
                    <span className={`chip-sm act ${a.action.includes("fail") || a.action.includes("deleted") ? "warn" : ""}`}>
                      {ACTIONS[a.action] ?? a.action}
                    </span>
                  </td>
                  <td>{a.detail}</td>
                  <td className="muted">{a.ip}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {next && (
        <button className="btn secondary load-more" onClick={() => load(next)}>
          Ko'proq yuklash
        </button>
      )}
    </>
  );
}
