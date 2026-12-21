import { FormEvent, useCallback, useEffect, useState } from "react";
import { adminApi, ApiError, Me, User } from "../api";
import { Icon, PageHeader, fmtDuration, timeAgo } from "../ui";

function genPassword() {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
  const a = new Uint32Array(14);
  crypto.getRandomValues(a);
  return Array.from(a, (n) => chars[n % chars.length]).join("");
}

const ERRORS: Record<string, string> = {
  "username already exists": "Bunday login allaqachon bor.",
  "at least one active admin must remain": "Kamida bitta faol administrator qolishi kerak.",
  "you cannot delete yourself": "O'zingizni o'chira olmaysiz.",
};

export default function Users({ me, onUnauthorized }: { me: Me; onUnauthorized: () => void }) {
  const [users, setUsers] = useState<User[] | null>(null);
  const [form, setForm] = useState({ username: "", password: genPassword(), role: "user" });
  const [created, setCreated] = useState<{ username: string; password: string } | null>(null);
  const [reset, setReset] = useState<{ id: number; password: string } | null>(null);
  const [confirm, setConfirm] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? ERRORS[err.message] ?? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized],
  );
  const load = useCallback(() => adminApi.users().then(setUsers).catch(fail), [fail]);
  useEffect(() => {
    load();
  }, [load]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await adminApi.createUser(form);
      setCreated({ username: form.username, password: form.password });
      setForm({ username: "", password: genPassword(), role: "user" });
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function update(u: User, b: { role?: string; active?: boolean; password?: string }) {
    setError("");
    try {
      await adminApi.updateUser(u.id, b);
      load();
      return true;
    } catch (err) {
      fail(err);
      return false;
    }
  }

  async function remove(u: User) {
    if (confirm !== u.id) {
      setConfirm(u.id);
      window.setTimeout(() => setConfirm((c) => (c === u.id ? null : c)), 4000);
      return;
    }
    setConfirm(null);
    try {
      await adminApi.deleteUser(u.id);
      load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="page">
      <PageHeader title="Foydalanuvchilar" subtitle="Panelga kim kira olishini va qanday huquq bilan kirishini boshqaring." />

      <form className="panel user-create" onSubmit={create}>
        <div className="input-group">
          <label htmlFor="nu">Login</label>
          <input
            id="nu"
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value.replace(/\s/g, "") })}
            placeholder="masalan: operator1"
            pattern="[A-Za-z0-9_.\-]{3,40}"
            title="3–40 ta lotin harfi, raqam, _ . -"
            required
          />
        </div>
        <div className="input-group">
          <label htmlFor="np">Parol</label>
          <div className="input-with-btn">
            <input id="np" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} minLength={8} required />
            <button type="button" className="icon-btn" title="Yangi parol" aria-label="Yangi parol" onClick={() => setForm({ ...form, password: genPassword() })}>
              <Icon name="refresh" size={16} />
            </button>
          </div>
        </div>
        <div className="input-group">
          <label>Rol</label>
          <div className="segmented full">
            <button type="button" className={form.role === "user" ? "on" : ""} onClick={() => setForm({ ...form, role: "user" })}>
              Foydalanuvchi
            </button>
            <button type="button" className={form.role === "admin" ? "on" : ""} onClick={() => setForm({ ...form, role: "admin" })}>
              Administrator
            </button>
          </div>
        </div>
        <button className="btn primary" disabled={busy}>
          <Icon name="plus" />
          Qo'shish
        </button>
      </form>

      <div className="role-help">
        <div>
          <strong>Foydalanuvchi</strong>
          <span>Studiyadan foydalanadi, o'z tokenlari, o'z loglari va statistikasini ko'radi.</span>
        </div>
        <div>
          <strong>Administrator</strong>
          <span>Bundan tashqari barcha loglar, audit, statistika, foydalanuvchilar va ovozlarni boshqaradi.</span>
        </div>
      </div>

      {created && (
        <div className="panel token-reveal">
          <div className="token-reveal-head">
            <span className="check-circle">
              <Icon name="check" />
            </span>
            <div>
              <strong>{created.username} qo'shildi</strong>
              <p className="muted">Login va parolni foydalanuvchiga yuboring. Parol qayta ko'rsatilmaydi.</p>
            </div>
          </div>
          <div className="token-box">
            <code>
              {created.username} / {created.password}
            </code>
          </div>
        </div>
      )}

      {error && <div className="alert error">{error}</div>}

      <section className="panel table-panel">
        {users === null ? (
          <div className="empty">
            <span className="spinner" />
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Foydalanuvchi</th>
                <th>Rol</th>
                <th>Holat</th>
                <th className="num">So'rovlar</th>
                <th className="num">Ovoz</th>
                <th>Oxirgi kirish</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className={u.active ? "" : "dim"}>
                  <td>
                    <div className="user-cell">
                      <span className="avatar sm">{u.username.slice(0, 1).toUpperCase()}</span>
                      <span>
                        <strong>{u.username}</strong>
                        {u.username === me.user && <span className="you">siz</span>}
                        <div className="muted tiny">{u.tokens} ta token</div>
                      </span>
                    </div>
                  </td>
                  <td>
                    <div className="select compact">
                      <select value={u.role} onChange={(e) => update(u, { role: e.target.value })} aria-label="Rol">
                        <option value="user">Foydalanuvchi</option>
                        <option value="admin">Administrator</option>
                      </select>
                    </div>
                  </td>
                  <td>
                    <label className="switch">
                      <input type="checkbox" checked={!!u.active} onChange={(e) => update(u, { active: e.target.checked })} />
                      <span />
                      {u.active ? "Faol" : "O'chirilgan"}
                    </label>
                  </td>
                  <td className="num">{u.requests}</td>
                  <td className="num">{fmtDuration(u.audio_seconds)}</td>
                  <td className="muted">{timeAgo(u.last_login)}</td>
                  <td className="right nowrap">
                    {reset?.id === u.id ? (
                      <span className="reset-box">
                        <code>{reset.password}</code>
                        <button
                          className="btn primary sm"
                          onClick={async () => {
                            if (await update(u, { password: reset.password })) setReset(null);
                          }}
                        >
                          Saqlash
                        </button>
                        <button className="btn secondary sm" onClick={() => setReset(null)}>
                          Bekor
                        </button>
                      </span>
                    ) : (
                      <>
                        <button className="btn secondary sm" onClick={() => setReset({ id: u.id, password: genPassword() })}>
                          Parolni tiklash
                        </button>{" "}
                        {u.username !== me.user && (
                          <button className={`btn danger-ghost sm ${confirm === u.id ? "armed" : ""}`} onClick={() => remove(u)}>
                            <Icon name="trash" size={14} />
                            {confirm === u.id ? "Tasdiqlash" : "O'chirish"}
                          </button>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
