import { FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, ApiToken, tokensApi } from "../api";
import { CopyButton, Icon, PageHeader, timeAgo } from "../ui";

export default function Tokens({ isAdmin, onUnauthorized, onOpenDocs }: { isAdmin: boolean; onUnauthorized: () => void; onOpenDocs: () => void }) {
  const [tokens, setTokens] = useState<ApiToken[] | null>(null);
  const [name, setName] = useState("");
  const [created, setCreated] = useState<ApiToken | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized],
  );

  const load = useCallback(() => tokensApi.list().then(setTokens).catch(fail), [fail]);
  useEffect(() => {
    load();
  }, [load]);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError("");
    try {
      const t = await tokensApi.create(name.trim());
      setCreated(t);
      setName("");
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    if (confirming !== id) {
      setConfirming(id);
      window.setTimeout(() => setConfirming((c) => (c === id ? null : c)), 4000);
      return;
    }
    setConfirming(null);
    try {
      await tokensApi.remove(id);
      if (created?.id === id) setCreated(null);
      load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="page">
      <PageHeader title="API tokenlar" subtitle={isAdmin ? "Barcha foydalanuvchilarning tokenlari. Har bir token bilan qilingan so'rov egasining nomidan loglanadi." : "Saytingiz yoki ilovangiz TTS API'ga shu tokenlar bilan murojaat qiladi."}>
        <button className="btn secondary" onClick={onOpenDocs}>
          <Icon name="book" />
          Hujjatlar
        </button>
      </PageHeader>

      <form className="panel token-create" onSubmit={create}>
        <div className="input-group grow">
          <label htmlFor="tname">Yangi token nomi</label>
          <input
            id="tname"
            placeholder="masalan: refo.uz backend"
            value={name}
            maxLength={60}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <button className="btn primary" disabled={!name.trim() || busy}>
          <Icon name="plus" />
          Token yaratish
        </button>
      </form>

      {created?.token && (
        <div className="panel token-reveal">
          <div className="token-reveal-head">
            <span className="check-circle">
              <Icon name="check" />
            </span>
            <div>
              <strong>“{created.name}” tokeni yaratildi</strong>
              <p className="muted">Uni hozir nusxalab oling: xavfsizlik uchun token qayta ko'rsatilmaydi.</p>
            </div>
          </div>
          <div className="token-box">
            <code>{created.token}</code>
            <CopyButton text={created.token} />
          </div>
        </div>
      )}

      {error && <div className="alert error">{error}</div>}

      <section className="panel table-panel">
        {tokens === null ? (
          <div className="empty">
            <span className="spinner" />
          </div>
        ) : tokens.length === 0 ? (
          <div className="empty">
            <span className="empty-icon">
              <Icon name="key" size={26} />
            </span>
            <p>Hali token yo'q. Yuqorida birinchi tokeningizni yarating.</p>
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Nomi</th>
                {isAdmin && <th>Egasi</th>}
                <th>Token</th>
                <th>Yaratilgan</th>
                <th>Oxirgi ishlatilgan</th>
                <th>So'rovlar</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {tokens.map((t) => (
                <tr key={t.id}>
                  <td className="strong">{t.name}</td>
                  {isAdmin && <td>{t.owner}</td>}
                  <td>
                    <code className="token-prefix">{t.prefix}…</code>
                  </td>
                  <td className="muted">{timeAgo(t.created)}</td>
                  <td className="muted">{timeAgo(t.last_used)}</td>
                  <td className="num">{t.uses}</td>
                  <td className="right">
                    <button className={`btn danger-ghost sm ${confirming === t.id ? "armed" : ""}`} onClick={() => remove(t.id)}>
                      <Icon name="trash" size={15} />
                      {confirming === t.id ? "Tasdiqlash" : "O'chirish"}
                    </button>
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
