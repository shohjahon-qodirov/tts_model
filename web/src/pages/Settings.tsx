import { useCallback, useEffect, useState } from "react";
import { adminApi, ApiError, Quality, Settings } from "../api";
import { Icon, PageHeader } from "../ui";

const QUALITY: Record<Quality, { label: string; note: string }> = {
  fast: { label: "Tez", note: "Eng tez javob. Ovoz biroz soddaroq bo'lishi mumkin." },
  balanced: { label: "Muvozanat", note: "Tezlik va sifat o'rtasida." },
  high: { label: "Sifatli", note: "Modelning asl sozlamasi, eng sekin." },
};

export default function SettingsPage({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [threads, setThreads] = useState(0);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized],
  );

  useEffect(() => {
    adminApi
      .settings()
      .then((r) => {
        setS(r);
        setThreads(r.threads);
      })
      .catch(fail);
  }, [fail]);

  async function save(b: { quality?: Quality; threads?: number }) {
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      const r = await adminApi.updateSettings(b);
      setS(r);
      setThreads(r.threads);
      setSaved(true);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <PageHeader title="Tezlik sozlamalari" subtitle="Sintez tezligi va sifatini server imkoniyatiga moslang. O'zgarish darhol kuchga kiradi." />
      {error && <div className="alert error">{error}</div>}
      {saved && <div className="alert info">Saqlandi. Keyingi so'rovlar yangi sozlama bilan bajariladi.</div>}
      {!s ? (
        <div className="panel empty">
          <span className="spinner" />
        </div>
      ) : (
        <div className="settings-grid">
          <section className="panel settings-card">
            <h2 className="panel-title">Sifat rejimi</h2>
            <div className="quality-list">
              {(Object.keys(QUALITY) as Quality[]).map((q) => (
                <button
                  key={q}
                  type="button"
                  className={`quality ${s.quality === q ? "on" : ""}`}
                  disabled={busy}
                  onClick={() => s.quality !== q && save({ quality: q })}
                  aria-pressed={s.quality === q}
                >
                  <span className="quality-radio" />
                  <span className="quality-text">
                    <strong>{QUALITY[q].label}</strong>
                    <small>{QUALITY[q].note}</small>
                  </span>
                  <span className="chip-sm">{s.qualities[q]} qadam</span>
                </button>
              ))}
            </div>
            <p className="muted tiny">
              Matn, ohang va talaffuz hamma rejimda bir xil. Farq faqat ovozning akustik tafsilotida. Avval "Tez" rejimda tinglab ko'ring, yoqmasa "Sifatli"ga
              o'ting.
            </p>
          </section>

          <section className="panel settings-card">
            <h2 className="panel-title">Protsessor potoklari</h2>
            <div className="input-group">
              <label htmlFor="th">
                Potoklar <span className="badge">{threads}</span>
              </label>
              <input
                id="th"
                type="range"
                className="range"
                min={1}
                max={s.cpu.cores}
                value={threads}
                style={{ ["--p" as string]: `${((threads - 1) / Math.max(1, s.cpu.cores - 1)) * 100}%` }}
                onChange={(e) => setThreads(Number(e.target.value))}
              />
              <div className="range-ticks">
                <span>1</span>
                <span>{s.cpu.cores} (hammasi)</span>
              </div>
            </div>
            <p className="muted tiny">
              Ko'proq potok sintezni tezlashtiradi, lekin shu serverdagi boshqa saytlarga kamroq protsessor qoladi. Hozir ishlayotgani: {s.active_threads}.
            </p>
            <button className="btn primary" disabled={busy || threads === s.threads} onClick={() => save({ threads })}>
              {busy ? <span className="spinner sm" /> : <Icon name="check" />}
              Saqlash
            </button>
            <div className="cpu-box">
              <Icon name="gauge" size={18} />
              <span>
                <strong>{s.cpu.model || "Noma'lum protsessor"}</strong>
                <small>
                  {s.cpu.cores} yadro{s.cpu.avx512 ? " · AVX-512" : ""}
                  {s.cpu.amx ? " · AMX" : ""} · GPU yo'q
                </small>
              </span>
            </div>
          </section>

          <section className="panel settings-card">
            <h2 className="panel-title">Zaxira nusxa</h2>
            <p className="muted tiny">Foydalanuvchilar, tokenlar, loglar va sozlamalar bitta faylda. Serverni ko'chirishda yoki qayta o'rnatishda kerak bo'ladi.</p>
            <a className="btn secondary" href="/api/backup">
              <Icon name="download" />
              Zaxirani yuklab olish
            </a>
            <label className="btn secondary">
              <Icon name="upload" />
              Zaxiradan tiklash
              <input
                type="file"
                accept=".db"
                hidden
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f || !confirm("Joriy ma'lumotlar zaxiradagisi bilan almashtiriladi. Davom etasizmi?")) return;
                  const r = await fetch("/api/restore", { method: "POST", body: f, credentials: "same-origin" });
                  if (r.ok) setSaved(true);
                  else setError((await r.json().catch(() => ({ detail: "Xatolik" }))).detail);
                }}
              />
            </label>
          </section>
        </div>
      )}
    </div>
  );
}
