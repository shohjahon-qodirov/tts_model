import { FormEvent, KeyboardEvent, useCallback, useEffect, useState } from "react";
import { api, ApiError, ModelInfo, Emotion, Job, Voice } from "../api";
import { Icon, PageHeader, PlayButton, timeAgo } from "../ui";

export const EMOTIONS: Record<string, { label: string; emoji: string }> = {
  xotirjam: { label: "Xotirjam", emoji: "😌" },
  xursand: { label: "Xursand", emoji: "😄" },
  "g'amgin": { label: "G'amgin", emoji: "😢" },
  jahldor: { label: "Jahldor", emoji: "😠" },
  "qo'rqqan": { label: "Qo'rqqan", emoji: "😨" },
  hayratda: { label: "Hayratda", emoji: "😲" },
  pichirlab: { label: "Pichirlab", emoji: "🤫" },
  mehribon: { label: "Mehribon", emoji: "🥰" },
  charchagan: { label: "Charchagan", emoji: "😮‍💨" },
  kinoyali: { label: "Kinoyali", emoji: "😏" },
};
const emotionLabel = (n: string) => EMOTIONS[n]?.label ?? n;

const SAMPLES = [
  "Assalomu alaykum! Refo.uz saytiga xush kelibsiz.",
  "Buyurtmangiz qabul qilindi. Tez orada operatorimiz siz bilan bog'lanadi.",
  "Bugun 21-dekabr. Toshkentda havo harorati 5 daraja issiq bo'ladi.",
];
const MAX = 2000;
// server01 CPU (8 cores): seconds of work per second of audio, per model
const RTF: Record<string, number> = { navoiy: 6, chatterbox: 14 };
const CHARS_PER_SEC = 14;

const MODEL_STATUS: Record<ModelInfo["status"], string> = {
  active: "Tayyor",
  loading: "Yuklanmoqda",
  ready: "Xotirada emas",
  installing: "O'rnatilmoqda",
};

export default function Studio({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [emotions, setEmotions] = useState<Emotion[]>([]);
  const [voices, setVoices] = useState<Voice[]>([]);
  const [text, setText] = useState(SAMPLES[0]);
  const [emotion, setEmotion] = useState("xotirjam");
  const [voice, setVoice] = useState("dilnoza");
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState("navoiy");
  const [speed, setSpeed] = useState(1);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [now, setNow] = useState(Date.now() / 1000);

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
    },
    [onUnauthorized],
  );

  useEffect(() => {
    api.emotions().then(setEmotions).catch(fail);
    api.voices().then(setVoices).catch(fail);
    api.models().then(setModels).catch(fail);
    api.jobs().then(setJobs).catch(fail);
  }, [fail]);

  const active = jobs.some((j) => j.status === "queued" || j.status === "running");
  useEffect(() => {
    if (!active) return;
    const poll = window.setInterval(() => {
      api.jobs().then(setJobs).catch(fail);
      api.models().then(setModels).catch(fail);
    }, 1500);
    const tick = window.setInterval(() => setNow(Date.now() / 1000), 500);
    return () => {
      window.clearInterval(poll);
      window.clearInterval(tick);
    };
  }, [active, fail]);

  const chars = text.trim().length;
  const modelInfo = models.find((m) => m.name === model);
  const switching = modelInfo != null && modelInfo.status !== "active";
  const estimate = Math.max(3, Math.round((chars / CHARS_PER_SEC / speed) * (RTF[model] ?? 6)) + (switching ? 150 : 0));

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    if (!chars || chars > MAX || submitting) return;
    setError("");
    setSubmitting(true);
    try {
      const job = await api.createJob({ text: text.trim(), emotion, voice, speed, model });
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
      setSelected(job.id);
    } catch (err) {
      fail(err);
      setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    } finally {
      setSubmitting(false);
    }
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit();
  }

  const current = jobs.find((j) => j.id === selected) ?? jobs[0];

  return (
    <div className="page">
      <PageHeader title="Studiya" subtitle="Matnni yozing, ohangni tanlang va ovozni yarating." />

      <div className="studio-grid">
        <form className="panel compose" onSubmit={submit}>
          <div className="editor">
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKey}
              placeholder="O'qib beriladigan matnni shu yerga yozing…"
              maxLength={MAX + 500}
            />
            <div className="editor-bar">
              <div className="samples">
                {SAMPLES.map((s, i) => (
                  <button type="button" key={i} className="pill" onClick={() => setText(s)}>
                    Namuna {i + 1}
                  </button>
                ))}
                {text && (
                  <button type="button" className="pill ghost-pill" onClick={() => setText("")}>
                    Tozalash
                  </button>
                )}
              </div>
              <span className={`counter ${chars > MAX ? "over" : ""}`}>
                {chars.toLocaleString()} / {MAX.toLocaleString()}
              </span>
            </div>
          </div>

          {models.length > 1 && (
            <fieldset className="section">
              <legend>Model</legend>
              <div className="model-grid">
                {models.map((m) => (
                  <button
                    type="button"
                    key={m.name}
                    className={`model-card ${model === m.name ? "on" : ""}`}
                    onClick={() => m.status !== "installing" && setModel(m.name)}
                    disabled={m.status === "installing"}
                    aria-pressed={model === m.name}
                  >
                    <span className="model-head">
                      <strong>{m.label}</strong>
                      <span className={`chip-sm ${m.status === "active" ? "api" : m.status === "installing" ? "warn" : ""}`}>
                        {MODEL_STATUS[m.status]}
                      </span>
                    </span>
                    <small>{m.note}</small>
                  </button>
                ))}
              </div>
              {switching && modelInfo?.status !== "installing" && (
                <p className="muted tiny">Bu model hozir xotirada emas: birinchi so'rovda u yuklanadi (2–3 daqiqa ko'proq).</p>
              )}
            </fieldset>
          )}

          <fieldset className="section">
            <legend>Ohang{modelInfo && !modelInfo.emotions ? " (Chatterbox'da faqat ifoda kuchi sifatida)" : ""}</legend>
            <div className="emotion-grid">
              {emotions.map((em) => {
                const meta = EMOTIONS[em.name];
                return (
                  <button
                    type="button"
                    key={em.name}
                    className={`emotion ${emotion === em.name ? "on" : ""}`}
                    onClick={() => setEmotion(em.name)}
                    aria-pressed={emotion === em.name}
                  >
                    <span className="emoji">{meta?.emoji ?? "🎙️"}</span>
                    <span>{meta?.label ?? em.name}</span>
                  </button>
                );
              })}
            </div>
          </fieldset>

          <fieldset className="section">
            <legend>Ovoz</legend>
            <div className="voice-grid">
              {voices.map((v) => (
                <div
                  key={v.name}
                  role="button"
                  tabIndex={0}
                  className={`voice-card ${voice === v.name ? "on" : ""}`}
                  onClick={() => setVoice(v.name)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setVoice(v.name)}
                  aria-pressed={voice === v.name}
                >
                  <span className={`voice-avatar ${v.gender}`}>
                    <Icon name={v.gender === "male" ? "male" : v.gender === "female" ? "female" : "mic"} size={18} />
                  </span>
                  <span className="voice-text">
                    <strong>{v.label}</strong>
                    <small>{v.gender === "male" ? "Erkak" : v.gender === "female" ? "Ayol" : "Boshqa"}{v.builtin ? "" : " · maxsus"}</small>
                  </span>
                  <PlayButton src={api.voiceSample(v.name)} />
                </div>
              ))}
            </div>
          </fieldset>

          <div className="section">
            <div className="input-group">
              <label htmlFor="speed">
                Tezlik <span className="badge">{speed.toFixed(1)}×</span>
              </label>
              <input
                id="speed"
                className="range"
                type="range"
                min={0.5}
                max={2}
                step={0.1}
                value={speed}
                style={{ ["--p" as string]: `${((speed - 0.5) / 1.5) * 100}%` }}
                onChange={(e) => setSpeed(Number(e.target.value))}
              />
              <div className="range-ticks">
                <span>0.5× sekin</span>
                <span>1× oddiy</span>
                <span>2× tez</span>
              </div>
            </div>
          </div>

          {error && <div className="alert error">{error}</div>}

          <div className="compose-footer">
            <div className="hint">
              <Icon name="clock" size={16} />
              <span>
                Taxminan <b>{estimate} s</b> kutiladi · <kbd>Ctrl</kbd> + <kbd>Enter</kbd>
              </span>
            </div>
            <button className="btn primary lg" disabled={!chars || chars > MAX || submitting}>
              <Icon name="sparkle" />
              Ovozga aylantirish
            </button>
          </div>
        </form>

        <section className="panel result">
          <h2 className="panel-title">Natija</h2>
          {current ? (
            <JobView job={current} now={now} />
          ) : (
            <div className="empty">
              <span className="empty-icon">
                <Icon name="wave" size={26} />
              </span>
              <p>Hali hech narsa yaratilmadi. Chap tomonda matn yozib, “Ovozga aylantirish” tugmasini bosing.</p>
            </div>
          )}

          {jobs.length > 0 && (
            <>
              <h3 className="subhead">Tarix</h3>
              <ul className="history">
                {jobs.map((j) => (
                  <li key={j.id}>
                    <button className={j.id === current?.id ? "on" : ""} onClick={() => setSelected(j.id)}>
                      <span className={`dot ${j.status}`} />
                      <span className="history-main">
                        <span className="history-text">{j.text}</span>
                        <span className="history-meta">
                          {emotionLabel(j.emotion)} · {voiceLabel(voices, j.voice)} · {timeAgo(j.created)}
                          {j.audio_seconds ? ` · ${j.audio_seconds.toFixed(1)} s` : ""}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

function JobView({ job, now }: { job: Job; now: number }) {
  if (job.status === "queued" || job.status === "running") {
    const elapsed = job.started ? Math.max(0, Math.round(now - job.started)) : 0;
    return (
      <div className="pending">
        <span className="wave" aria-hidden>
          {Array.from({ length: 14 }).map((_, i) => (
            <i key={i} style={{ animationDelay: `${i * 0.07}s` }} />
          ))}
        </span>
        <strong>{job.status === "queued" ? "Navbatda" : "Ovoz yaratilmoqda"}</strong>
        <span className="muted">
          {job.status === "queued"
            ? job.queue_position
              ? `Oldinda ${job.queue_position} ta so'rov bor`
              : "Tez orada boshlanadi"
            : `${elapsed} s o'tdi`}
        </span>
      </div>
    );
  }
  if (job.status === "error") return <div className="alert error">Xatolik: {job.error}</div>;
  return (
    <div className="done">
      <audio key={job.id} controls autoPlay src={api.audioUrl(job.id)} />
      <div className="tags">
        {job.model && <span className="tag accent">{job.model === "chatterbox" ? "Chatterbox" : "Navoiy"}</span>}
        <span className="tag">{EMOTIONS[job.emotion]?.emoji} {emotionLabel(job.emotion)}</span>
        <span className="tag">{["erkak", "behzod"].includes(job.voice) ? "♂" : ["ayol", "dilnoza", "default"].includes(job.voice) ? "♀" : "🎙"} {job.voice.charAt(0).toUpperCase() + job.voice.slice(1)}</span>
        {job.audio_seconds != null && <span className="tag">{job.audio_seconds.toFixed(1)} s ovoz</span>}
        {job.synth_seconds != null && <span className="tag">{job.synth_seconds.toFixed(0)} s da tayyor</span>}
        {job.cached && <span className="tag accent">Keshdan</span>}
      </div>
      <blockquote>{job.text}</blockquote>
      <a className="btn secondary" href={api.audioUrl(job.id)} download={`refo-${job.id}.wav`}>
        <Icon name="download" />
        WAV yuklab olish
      </a>
    </div>
  );
}

function voiceLabel(voices: Voice[], name: string) {
  return voices.find((v) => v.name === name)?.label ?? name;
}
