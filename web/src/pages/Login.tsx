import { FormEvent, useState } from "react";
import { api, ApiError, Me } from "../api";
import { Brand } from "../App";
import { Icon } from "../ui";

export default function Login({ onLogin }: { onLogin: (u: Me) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api.login(username, password);
      onLogin(r);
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
      <section className="login-art" aria-hidden>
        <div className="login-art-inner">
          <Brand />
          <h2>
            O'zbek tilidagi matnni
            <br />
            jonli ovozga aylantiring.
          </h2>
          <p>10 xil ohang, Dilnoza va Behzod ovozlari, refo.uz uchun tayyor API.</p>
          <div className="bars">
            {Array.from({ length: 36 }).map((_, i) => (
              <i key={i} style={{ height: `${18 + Math.abs(Math.sin(i * 0.7)) * 70}%`, animationDelay: `${i * 0.05}s` }} />
            ))}
          </div>
        </div>
      </section>
      <section className="login-form-wrap">
        <form className="login-form" onSubmit={submit}>
          <div className="mobile-only">
            <Brand />
          </div>
          <h1>Xush kelibsiz</h1>
          <p className="muted">Panelga kirish uchun login va parolingizni kiriting.</p>
          <div className="input-group">
            <label htmlFor="u">Login</label>
            <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
          </div>
          <div className="input-group">
            <label htmlFor="p">Parol</label>
            <div className="input-with-btn">
              <input
                id="p"
                type={show ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                required
              />
              <button type="button" className="icon-btn" onClick={() => setShow((v) => !v)} aria-label="Parolni ko'rsatish">
                <Icon name={show ? "eyeOff" : "eye"} />
              </button>
            </div>
          </div>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary lg" disabled={busy}>
            {busy ? <span className="spinner sm" /> : null}
            {busy ? "Kirilmoqda" : "Kirish"}
          </button>
        </form>
      </section>
    </main>
  );
}
