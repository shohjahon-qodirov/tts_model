import { FormEvent, useCallback, useEffect, useState } from "react";
import { adminApi, api, ApiError, Voice } from "../api";
import { Icon, PageHeader, PlayButton, timeAgo } from "../ui";

const GENDER: Record<string, string> = { female: "Ayol", male: "Erkak", other: "Boshqa" };

export default function Voices({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [voices, setVoices] = useState<Voice[] | null>(null);
  const [form, setForm] = useState({ name: "", label: "", gender: "female", consent: false });
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<string | null>(null);

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized],
  );
  const load = useCallback(() => api.voices().then(setVoices).catch(fail), [fail]);
  useEffect(() => {
    load();
  }, [load]);

  async function upload(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) return setError("Fayl 8 MB dan katta bo'lmasin.");
    setBusy(true);
    setError("");
    setOk("");
    try {
      const b64 = await new Promise<string>((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result));
        r.onerror = reject;
        r.readAsDataURL(file);
      });
      const res = await adminApi.uploadVoice({ ...form, audio_base64: b64 });
      setOk(`“${form.label}” ovozi qo'shildi (${res.seconds} s).`);
      setForm({ name: "", label: "", gender: "female", consent: false });
      setFile(null);
      load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove(v: Voice) {
    if (confirm !== v.name) {
      setConfirm(v.name);
      window.setTimeout(() => setConfirm((c) => (c === v.name ? null : c)), 4000);
      return;
    }
    setConfirm(null);
    try {
      await adminApi.deleteVoice(v.name);
      load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="page">
      <PageHeader title="Ovozlar" subtitle="Model ovozni qisqa namuna yozuvdan nusxalaydi. Bu yerda tanlanadigan ovozlarni boshqarasiz." />

      <div className="voices-layout">
        <section className="panel">
          <h2 className="panel-title">Mavjud ovozlar</h2>
          {voices === null ? (
            <div className="empty">
              <span className="spinner" />
            </div>
          ) : (
            <ul className="voice-list">
              {voices.map((v) => (
                <li key={v.name}>
                  <span className={`voice-avatar ${v.gender}`}>
                    <Icon name={v.gender === "male" ? "male" : v.gender === "female" ? "female" : "mic"} size={18} />
                  </span>
                  <span className="voice-text">
                    <strong>{v.label}</strong>
                    <small>
                      <code>{v.name}</code> · {GENDER[v.gender]} · {v.builtin ? "o'rnatilgan" : `${v.added_by ?? ""}, ${timeAgo(v.created ?? null)}`}
                    </small>
                  </span>
                  <PlayButton src={api.voiceSample(v.name)} label="Namuna" />
                  {!v.builtin && (
                    <button className={`btn danger-ghost sm ${confirm === v.name ? "armed" : ""}`} onClick={() => remove(v)}>
                      <Icon name="trash" size={14} />
                      {confirm === v.name ? "Tasdiqlash" : "O'chirish"}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <form className="panel upload" onSubmit={upload}>
          <h2 className="panel-title">Yangi ovoz qo'shish</h2>
          <label className={`dropzone ${file ? "has-file" : ""}`}>
            <input type="file" accept="audio/wav,audio/x-wav,audio/flac,audio/ogg,.wav,.flac,.ogg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <Icon name="upload" size={22} />
            {file ? (
              <span>
                <strong>{file.name}</strong>
                <small>{(file.size / 1024).toFixed(0)} KB</small>
              </span>
            ) : (
              <span>
                <strong>WAV, FLAC yoki OGG faylni tanlang</strong>
                <small>5–15 soniya, bitta odam, shovqinsiz, aniq talaffuz</small>
              </span>
            )}
          </label>
          <div className="two-col">
            <div className="input-group">
              <label htmlFor="vl">Nomi (panelda)</label>
              <input id="vl" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} placeholder="masalan: Diktor Aziza" required />
            </div>
            <div className="input-group">
              <label htmlFor="vn">Kodi (API uchun)</label>
              <input
                id="vn"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, "") })}
                placeholder="aziza"
                pattern="[a-z0-9_\-]{2,32}"
                required
              />
            </div>
          </div>
          <div className="input-group">
            <label>Jinsi</label>
            <div className="segmented full">
              {Object.entries(GENDER).map(([k, v]) => (
                <button type="button" key={k} className={form.gender === k ? "on" : ""} onClick={() => setForm({ ...form, gender: k })}>
                  {v}
                </button>
              ))}
            </div>
          </div>
          <label className="checkbox">
            <input type="checkbox" checked={form.consent} onChange={(e) => setForm({ ...form, consent: e.target.checked })} />
            <span>Ovoz egasi uning ovozidan sun'iy nutq yaratish uchun foydalanishga rozilik bergan.</span>
          </label>
          {error && <div className="alert error">{error}</div>}
          {ok && <div className="alert info">{ok}</div>}
          <button className="btn primary" disabled={!file || !form.consent || busy}>
            {busy ? <span className="spinner sm" /> : <Icon name="upload" />}
            Yuklash
          </button>
        </form>
      </div>
    </div>
  );
}
