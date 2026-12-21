import { useCallback, useEffect, useMemo, useState } from "react";
import { adminApi, ApiError, Stats as StatsT, User } from "../api";
import { PageHeader, fmtDuration, timeAgo } from "../ui";
import { EMOTIONS } from "./Studio";

const RANGES = [7, 14, 30, 90];

export default function Stats({ isAdmin, onUnauthorized }: { isAdmin: boolean; onUnauthorized: () => void }) {
  const [days, setDays] = useState(14);
  const [user, setUser] = useState("");
  const [users, setUsers] = useState<User[]>([]);
  const [data, setData] = useState<StatsT | null>(null);
  const [error, setError] = useState("");

  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) onUnauthorized();
      else setError(err instanceof ApiError ? err.message : "Xatolik yuz berdi.");
    },
    [onUnauthorized],
  );

  useEffect(() => {
    if (isAdmin) adminApi.users().then(setUsers).catch(fail);
  }, [isAdmin, fail]);

  useEffect(() => {
    setError("");
    adminApi.stats(days, user || undefined).then(setData).catch(fail);
  }, [days, user, fail]);

  const t = data?.totals;
  const synthesized = t ? t.requests - t.cached - t.errors : 0;

  return (
    <div className="page">
      <PageHeader
        title="Statistika"
        subtitle={isAdmin ? (user ? `${user} foydalanuvchisi bo'yicha` : "Barcha foydalanuvchilar bo'yicha") : "Sizning so'rovlaringiz bo'yicha"}
      />

      <div className="filters">
        <div className="segmented" role="group" aria-label="Davr">
          {RANGES.map((d) => (
            <button key={d} className={days === d ? "on" : ""} onClick={() => setDays(d)}>
              {d} kun
            </button>
          ))}
        </div>
        {isAdmin && (
          <div className="select compact">
            <select value={user} onChange={(e) => setUser(e.target.value)} aria-label="Foydalanuvchi">
              <option value="">Barcha foydalanuvchilar</option>
              {users.map((u) => (
                <option key={u.id} value={u.username}>
                  {u.username}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {error && <div className="alert error">{error}</div>}

      {t && (
        <div className="kpis">
          <Kpi label="So'rovlar" value={t.requests.toLocaleString()} note={`${t.errors} ta xato`} />
          <Kpi label="Yaratilgan ovoz" value={fmtDuration(t.audio_seconds)} note={`${t.chars.toLocaleString()} belgi`} />
          <Kpi
            label="Keshdan berildi"
            value={t.requests ? `${Math.round((t.cached / t.requests) * 100)}%` : "—"}
            note={`${t.cached} ta so'rov darhol qaytdi`}
          />
          <Kpi
            label="O'rtacha sintez"
            value={t.avg_synth ? `${t.avg_synth.toFixed(0)} s` : "—"}
            note={t.avg_rtf ? `1 s ovozga ${t.avg_rtf.toFixed(1)} s · ${synthesized} ta sintez` : "Hali sintez yo'q"}
          />
          {isAdmin && !user && <Kpi label="Faol foydalanuvchilar" value={String(t.users)} note={`oxirgi ${days} kun`} />}
        </div>
      )}

      {data && (
        <div className="stats-grid">
          <section className="panel">
            <h2 className="panel-title">Kunlik so'rovlar</h2>
            <DailyChart daily={data.daily} days={days} />
          </section>
          <section className="panel">
            <h2 className="panel-title">Ohanglar</h2>
            <EmotionBars rows={data.by_emotion} />
            {data.by_source.length > 0 && (
              <>
                <h3 className="subhead">Manba</h3>
                <div className="source-split">
                  {data.by_source.map((s) => (
                    <div key={s.source}>
                      <strong>{s.requests}</strong>
                      <span className="muted">{s.source === "panel" ? "Panel orqali" : "API orqali"}</span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        </div>
      )}

      {isAdmin && data && !user && data.by_user.length > 0 && (
        <section className="panel table-panel">
          <table className="table">
            <thead>
              <tr>
                <th>Foydalanuvchi</th>
                <th className="num">So'rovlar</th>
                <th className="num">Belgilar</th>
                <th className="num">Ovoz</th>
                <th className="num">Xatolar</th>
                <th>Oxirgi so'rov</th>
              </tr>
            </thead>
            <tbody>
              {data.by_user.map((u) => (
                <tr key={u.username} className="clickable" onClick={() => setUser(u.username)}>
                  <td className="strong">{u.username}</td>
                  <td className="num">{u.requests}</td>
                  <td className="num">{u.chars.toLocaleString()}</td>
                  <td className="num">{fmtDuration(u.audio_seconds)}</td>
                  <td className="num">{u.errors}</td>
                  <td className="muted">{timeAgo(u.last)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

function Kpi({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <strong className="kpi-value">{value}</strong>
      {note && <span className="kpi-note">{note}</span>}
    </div>
  );
}

function DailyChart({ daily, days }: { daily: StatsT["daily"]; days: number }) {
  const [hover, setHover] = useState<number | null>(null);
  // Fill missing days so the axis is continuous (Asia/Tashkent dates, UTC+5).
  const rows = useMemo(() => {
    const map = new Map(daily.map((d) => [d.day, d]));
    const out: StatsT["daily"] = [];
    const now = Date.now() + 5 * 3600 * 1000;
    for (let i = days - 1; i >= 0; i--) {
      const day = new Date(now - i * 86400000).toISOString().slice(0, 10);
      out.push(map.get(day) ?? { day, requests: 0, audio_seconds: 0, errors: 0 });
    }
    return out;
  }, [daily, days]);

  const max = Math.max(1, ...rows.map((r) => r.requests));
  const nice = niceMax(max);
  const W = 640;
  const H = 220;
  const pad = { l: 34, r: 8, t: 10, b: 26 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const step = iw / rows.length;
  const bw = Math.max(3, Math.min(28, step - 4));
  const ticks = [0, nice / 2, nice];
  const labelEvery = Math.ceil(rows.length / 8);

  if (rows.every((r) => r.requests === 0)) return <p className="muted chart-empty">Bu davrda so'rov bo'lmagan.</p>;

  const h = hover !== null ? rows[hover] : null;
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Kunlik so'rovlar soni" onMouseLeave={() => setHover(null)}>
        {ticks.map((t) => {
          const y = pad.t + ih - (t / nice) * ih;
          return (
            <g key={t}>
              <line x1={pad.l} x2={W - pad.r} y1={y} y2={y} className="grid" />
              <text x={pad.l - 6} y={y + 4} className="axis" textAnchor="end">
                {t}
              </text>
            </g>
          );
        })}
        {rows.map((r, i) => {
          const x = pad.l + i * step + (step - bw) / 2;
          const bh = (r.requests / nice) * ih;
          const y = pad.t + ih - bh;
          return (
            <g key={r.day}>
              <rect x={pad.l + i * step} y={pad.t} width={step} height={ih} fill="transparent" onMouseEnter={() => setHover(i)} />
              {r.requests > 0 && (
                <path
                  d={roundedTop(x, y, bw, bh, Math.min(4, bw / 2))}
                  className={`bar ${hover === i ? "hot" : ""}`}
                  pointerEvents="none"
                />
              )}
              {i % labelEvery === 0 && (
                <text x={x + bw / 2} y={H - 8} className="axis" textAnchor="middle">
                  {r.day.slice(8)}.{r.day.slice(5, 7)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {h && hover !== null && (
        <div className="tooltip" style={{ left: `${((pad.l + hover * step + step / 2) / W) * 100}%` }}>
          <strong>{h.day.split("-").reverse().join(".")}</strong>
          <span>{h.requests} ta so'rov</span>
          <span>{fmtDuration(h.audio_seconds)} ovoz</span>
          {h.errors > 0 && <span>{h.errors} ta xato</span>}
        </div>
      )}
    </div>
  );
}

function roundedTop(x: number, y: number, w: number, h: number, r: number) {
  r = Math.min(r, h);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

function niceMax(v: number) {
  if (v <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function EmotionBars({ rows }: { rows: StatsT["by_emotion"] }) {
  if (!rows.length) return <p className="muted chart-empty">Ma'lumot yo'q.</p>;
  const max = Math.max(...rows.map((r) => r.requests));
  return (
    <ul className="hbars">
      {rows.map((r) => {
        const meta = EMOTIONS[r.emotion ?? ""];
        return (
          <li key={r.emotion ?? "?"} title={`${meta?.label ?? r.emotion}: ${r.requests}`}>
            <span className="hbar-label">
              {meta?.emoji} {meta?.label ?? r.emotion}
            </span>
            <span className="hbar-track">
              <span className="hbar-fill" style={{ width: `${(r.requests / max) * 100}%` }} />
            </span>
            <span className="hbar-value">{r.requests}</span>
          </li>
        );
      })}
    </ul>
  );
}
