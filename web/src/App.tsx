import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, Emotion, Job } from "./api";

const EMOTION_LABELS: Record<string, string> = {
  xotirjam: "Xotirjam",
  xursand: "Xursand",
  "g'amgin": "G'amgin",
  jahldor: "Jahldor",
  "qo'rqqan": "Qo'rqqan",
  hayratda: "Hayratda",
  pichirlab: "Pichirlab",
  mehribon: "Mehribon",
  charchagan: "Charchagan",
  kinoyali: "Kinoyali",
};

const label = (name: string) => EMOTION_LABELS[name] ?? name.charAt(0).toUpperCase() + name.slice(1);

export default function App() {
  const [user, setUser] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    api.me().then((r) => setUser(r.user)).catch(() => setUser(null));
  }, []);

  if (user === undefined) return <div className="splash">Yuklanmoqda…</div>;
  if (user === null) return <Login onLogin={setUser} />;
  return <Studio user={user} onLogout={() => setUser(null)} />;
}

function Login({ onLogin }: { onLogin: (u: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api.login(username, password);
      onLogin(r.user);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(
        status === 401
          ? "Login yoki parol noto'g'ri."
          : status === 429
            ? "Juda ko'p urinish. 15 daqiqadan keyin qayta urinib ko'ring."
            : "Server bilan bog'lanib bo'lmadi.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="login-card" onSubmit={submit}>
        <Brand />
        <p className="muted">O'zbekcha matnni ovozga aylantirish paneli</p>
        <label>
          Login
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
        </label>
        <label>
          Parol
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {error && <div className="error">{error}</div>}
        <button className="primary" disabled={busy}>
          {busy ? "Kirilmoqda…" : "Kirish"}
        </button>
      </form>
    </main>
  );
}

function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden>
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

function Studio({ user, onLogout }: { user: string; onLogout: () => void }) {
  const [emotions, setEmotions] = useState<Emotion[]>([]);
  const [voices, setVoices] = useState<string[]>([]);
  const [text, setText] = useState("Assalomu alaykum! Refo.uz saytiga xush kelibsiz.");
  const [emotion, setEmotion] = useState("xotirjam");
  const [voice, setVoice] = useState("default");
  const [speed, setSpeed] = useState(1);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [ready, setReady] = useState<boolean | null>(null);
  const [now, setNow] = useState(Date.now() / 1000);

  const handleAuth = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onLogout();
      else throw err;
    },
    [onLogout],
  );

  useEffect(() => {
    api.emotions().then(setEmotions).catch(() => {});
    api.voices().then(setVoices).catch(() => {});
    api.health().then((h) => setReady(h.ok)).catch(() => setReady(false));
    api.jobs().then(setJobs).catch(handleAuth);
  }, [handleAuth]);

  const active = jobs.some((j) => j.status === "queued" || j.status === "running");
  const pollRef = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!active) return;
    pollRef.current = window.setInterval(() => {
      api.jobs().then(setJobs).catch(handleAuth);
      setNow(Date.now() / 1000);
    }, 1500);
    return () => window.clearInterval(pollRef.current);
  }, [active, handleAuth]);

  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => setNow(Date.now() / 1000), 500);
    return () => window.clearInterval(t);
  }, [active]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const job = await api.createJob({ text: text.trim(), emotion, voice, speed });
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
      setSelected(job.id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return onLogout();
      setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    }
  }

  async function logout() {
    await api.logout().catch(() => {});
    onLogout();
  }

  const current = jobs.find((j) => j.id === selected) ?? jobs[0];
  const chars = text.trim().length;

  return (
    <div className="studio">
      <header className="topbar">
        <Brand />
        <div className="topbar-right">
          <span className={`status ${ready ? "ok" : ready === false ? "bad" : ""}`}>
            {ready ? "Model tayyor" : ready === false ? "Model yuklanmoqda" : "…"}
          </span>
          <span className="muted">{user}</span>
          <button className="ghost" onClick={logout}>
            Chiqish
          </button>
        </div>
      </header>

      <main className="grid">
        <form className="card compose" onSubmit={submit}>
          <div className="card-head">
            <h2>Matn</h2>
            <span className={`counter ${chars > 2000 ? "over" : ""}`}>{chars} / 2000</span>
          </div>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="O'qib beriladigan matnni kiriting…"
            rows={9}
          />

          <div className="field">
            <span className="field-label">Ohang</span>
            <div className="chips">
              {emotions.map((em) => (
                <button
                  type="button"
                  key={em.name}
                  className={`chip ${emotion === em.name ? "on" : ""}`}
                  onClick={() => setEmotion(em.name)}
                >
                  {label(em.name)}
                </button>
              ))}
            </div>
          </div>

          <div className="row">
            <label className="field">
              <span className="field-label">Ovoz</span>
              <select value={voice} onChange={(e) => setVoice(e.target.value)}>
                {voices.map((v) => (
                  <option key={v} value={v}>
                    {v === "default" ? "Standart" : v}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="field-label">Tezlik: {speed.toFixed(1)}×</span>
              <input
                type="range"
                min={0.5}
                max={2}
                step={0.1}
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
              />
            </label>
          </div>

          {error && <div className="error">{error}</div>}
          <div className="actions">
            <button className="primary" disabled={!chars || chars > 2000}>
              Ovozga aylantirish
            </button>
            <span className="muted small">
              Server CPU'da ishlaydi: 1 soniya ovoz uchun taxminan 8 soniya kutiladi. Natija keshlanadi.
            </span>
          </div>
        </form>

        <section className="card player">
          <div className="card-head">
            <h2>Natija</h2>
          </div>
          {current ? <JobView job={current} now={now} /> : <p className="muted">Hali hech narsa yaratilmadi.</p>}

          {jobs.length > 1 && (
            <>
              <h3>Tarix</h3>
              <ul className="history">
                {jobs.map((j) => (
                  <li key={j.id}>
                    <button className={j.id === current?.id ? "on" : ""} onClick={() => setSelected(j.id)}>
                      <span className={`dot ${j.status}`} />
                      <span className="history-text">{j.text}</span>
                      <span className="muted small">{label(j.emotion)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </main>
    </div>
  );
}

function JobView({ job, now }: { job: Job; now: number }) {
  if (job.status === "queued")
    return (
      <div className="pending">
        <Wave />
        <p>Navbatda{job.queue_position ? ` (oldinda ${job.queue_position} ta)` : ""}…</p>
      </div>
    );
  if (job.status === "running")
    return (
      <div className="pending">
        <Wave />
        <p>Ovoz yaratilmoqda… {Math.max(0, Math.round(now - (job.started ?? now)))} s</p>
      </div>
    );
  if (job.status === "error") return <div className="error">Xatolik: {job.error}</div>;
  return (
    <div className="done">
      <audio key={job.id} controls autoPlay src={api.audioUrl(job.id)} />
      <div className="meta">
        <span>{label(job.emotion)}</span>
        {job.audio_seconds != null && <span>{job.audio_seconds.toFixed(1)} s ovoz</span>}
        {job.synth_seconds != null && <span>{job.synth_seconds.toFixed(0)} s da yaratildi</span>}
        {job.cached && <span>keshdan</span>}
        <a href={api.audioUrl(job.id)} download={`navoiy-${job.id}.wav`}>
          WAV yuklab olish
        </a>
      </div>
      <p className="quote">{job.text}</p>
    </div>
  );
}

function Wave() {
  return (
    <span className="wave" aria-hidden>
      {Array.from({ length: 12 }).map((_, i) => (
        <i key={i} style={{ animationDelay: `${i * 0.08}s` }} />
      ))}
    </span>
  );
}
