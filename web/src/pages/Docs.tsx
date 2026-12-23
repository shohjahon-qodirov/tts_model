import { ReactNode, useState } from "react";
import { CopyButton, Icon, PageHeader } from "../ui";
import { EMOTIONS } from "./Studio";

const BASE = window.location.origin;

type Lang = "curl" | "js" | "php" | "python";
const LANGS: { id: Lang; label: string }[] = [
  { id: "curl", label: "cURL" },
  { id: "js", label: "JavaScript" },
  { id: "php", label: "PHP" },
  { id: "python", label: "Python" },
];

const TTS_EXAMPLES: Record<Lang, string> = {
  curl: `curl -X POST ${BASE}/tts \\
  -H "Authorization: Bearer $NAVOIY_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"text": "Assalomu alaykum!", "emotion": "mehribon", "voice": "behzod"}' \\
  -o salom.wav`,
  js: `const res = await fetch("${BASE}/tts", {
  method: "POST",
  headers: {
    "Authorization": \`Bearer \${process.env.NAVOIY_TOKEN}\`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({ text: "Assalomu alaykum!", emotion: "mehribon" }),
});
if (!res.ok) throw new Error(await res.text());
const wav = Buffer.from(await res.arrayBuffer()); // Node.js
await fs.promises.writeFile("salom.wav", wav);`,
  php: `$ch = curl_init("${BASE}/tts");
curl_setopt_array($ch, [
    CURLOPT_POST => true,
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT => 600,
    CURLOPT_HTTPHEADER => [
        "Authorization: Bearer " . getenv("NAVOIY_TOKEN"),
        "Content-Type: application/json",
    ],
    CURLOPT_POSTFIELDS => json_encode([
        "text" => "Assalomu alaykum!",
        "emotion" => "mehribon",
    ]),
]);
$wav = curl_exec($ch);
if (curl_getinfo($ch, CURLINFO_HTTP_CODE) === 200) {
    file_put_contents("salom.wav", $wav);
}`,
  python: `import os, requests

r = requests.post(
    "${BASE}/tts",
    headers={"Authorization": f"Bearer {os.environ['NAVOIY_TOKEN']}"},
    json={"text": "Assalomu alaykum!", "emotion": "mehribon"},
    timeout=600,
)
r.raise_for_status()
open("salom.wav", "wb").write(r.content)`,
};

const JOB_EXAMPLES: Record<Lang, string> = {
  curl: `# 1) Vazifa yaratish
curl -X POST ${BASE}/api/jobs \\
  -H "Authorization: Bearer $NAVOIY_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"text": "Uzun matn…", "emotion": "xotirjam"}'
# => {"id": "Xy12…", "status": "queued", ...}

# 2) Holatini tekshirish (status "done" bo'lguncha)
curl ${BASE}/api/jobs/Xy12… -H "Authorization: Bearer $NAVOIY_TOKEN"

# 3) Audioni olish
curl ${BASE}/api/jobs/Xy12…/audio -H "Authorization: Bearer $NAVOIY_TOKEN" -o out.wav`,
  js: `const H = { "Authorization": \`Bearer \${TOKEN}\`, "Content-Type": "application/json" };
let job = await (await fetch("${BASE}/api/jobs", {
  method: "POST", headers: H,
  body: JSON.stringify({ text: "Uzun matn…", emotion: "xotirjam" }),
})).json();

while (job.status === "queued" || job.status === "running") {
  await new Promise((r) => setTimeout(r, 2000));
  job = await (await fetch(\`${BASE}/api/jobs/\${job.id}\`, { headers: H })).json();
}
if (job.status === "done") {
  const audioUrl = \`${BASE}/api/jobs/\${job.id}/audio\`; // token bilan yuklab oling
}`,
  php: `$h = ["Authorization: Bearer " . getenv("NAVOIY_TOKEN"), "Content-Type: application/json"];
$job = json_decode(http_post("${BASE}/api/jobs", $h,
    json_encode(["text" => "Uzun matn…", "emotion" => "xotirjam"])), true);

do {
    sleep(2);
    $job = json_decode(http_get("${BASE}/api/jobs/{$job['id']}", $h), true);
} while (in_array($job["status"], ["queued", "running"]));

if ($job["status"] === "done") {
    file_put_contents("out.wav", http_get("${BASE}/api/jobs/{$job['id']}/audio", $h));
}`,
  python: `import os, time, requests

H = {"Authorization": f"Bearer {os.environ['NAVOIY_TOKEN']}"}
job = requests.post("${BASE}/api/jobs", headers=H,
                    json={"text": "Uzun matn…", "emotion": "xotirjam"}).json()
while job["status"] in ("queued", "running"):
    time.sleep(2)
    job = requests.get(f"${BASE}/api/jobs/{job['id']}", headers=H).json()
if job["status"] == "done":
    wav = requests.get(f"${BASE}/api/jobs/{job['id']}/audio", headers=H).content`,
};

function Code({ code }: { code: string }) {
  return (
    <div className="code">
      <div className="code-actions">
        <CopyButton text={code} />
      </div>
      <pre>
        <code>{code}</code>
      </pre>
    </div>
  );
}

function Tabs({ examples }: { examples: Record<Lang, string> }) {
  const [lang, setLang] = useState<Lang>("curl");
  return (
    <div className="tabs">
      <div className="tab-list" role="tablist">
        {LANGS.map((l) => (
          <button key={l.id} role="tab" aria-selected={lang === l.id} className={lang === l.id ? "on" : ""} onClick={() => setLang(l.id)}>
            {l.label}
          </button>
        ))}
      </div>
      <Code code={examples[lang]} />
    </div>
  );
}

function Endpoint({ method, path, children }: { method: string; path: string; children: ReactNode }) {
  return (
    <div className="endpoint">
      <div className="endpoint-head">
        <span className={`method ${method.toLowerCase()}`}>{method}</span>
        <code>{path}</code>
      </div>
      <div className="endpoint-body">{children}</div>
    </div>
  );
}

const SECTIONS = [
  ["start", "Boshlash"],
  ["auth", "Avtorizatsiya"],
  ["tts", "Ovoz yaratish"],
  ["jobs", "Navbat (uzun matnlar)"],
  ["ref", "Ma'lumotnoma"],
  ["errors", "Xatolar"],
] as const;

export default function Docs({ onOpenTokens }: { onOpenTokens: () => void }) {
  return (
    <div className="page docs">
      <PageHeader title="API hujjatlari" subtitle="Refo TTS'ni o'z saytingiz yoki ilovangizga ulang.">
        <a className="btn secondary" href="/api/swagger" target="_blank" rel="noreferrer">
          Swagger
        </a>
        <button className="btn primary" onClick={onOpenTokens}>
          <Icon name="key" />
          Token olish
        </button>
      </PageHeader>

      <div className="docs-layout">
        <nav className="toc">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`} onClick={(e) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); }}>
              {label}
            </a>
          ))}
        </nav>

        <div className="docs-body">
          <section id="start" className="panel">
            <h2>Boshlash</h2>
            <p>Barcha so'rovlar shu manzilga yuboriladi:</p>
            <div className="inline-code-row">
              <code className="big">{BASE}</code>
              <CopyButton text={BASE} />
            </div>
            <ol className="steps">
              <li>
                <b>API tokenlar</b> sahifasida token yarating va uni serveringizda maxfiy o'zgaruvchi sifatida saqlang
                (masalan <code>NAVOIY_TOKEN</code>).
              </li>
              <li>
                <code>POST /tts</code> ga matn yuboring. Javob <b>24 kHz WAV</b> fayl bo'ladi.
              </li>
              <li>Bir xil matn, ohang va tezlik uchun natija keshlanadi: ikkinchi so'rov darhol qaytadi.</li>
            </ol>
            <div className="alert info">
              Token faqat backend (server) kodida ishlatilsin. Uni brauzerdagi JavaScript'ga qo'ymang, aks holda har kim ko'rib olishi mumkin.
            </div>
          </section>

          <section id="auth" className="panel">
            <h2>Avtorizatsiya</h2>
            <p>Tokenni quyidagi sarlavhalardan birida yuboring:</p>
            <Code code={`Authorization: Bearer nvt_xxxxxxxxxxxxxxxx\n# yoki\nx-api-key: nvt_xxxxxxxxxxxxxxxx`} />
            <p className="muted">Noto'g'ri yoki o'chirilgan token bilan so'rov <code>401</code> qaytaradi.</p>
          </section>

          <section id="tts" className="panel">
            <h2>Ovoz yaratish</h2>
            <Endpoint method="POST" path="/tts">
              <p>Matnni sintez qiladi va tayyor bo'lgach WAV faylni qaytaradi (sinxron).</p>
              <table className="table params">
                <thead>
                  <tr>
                    <th>Maydon</th>
                    <th>Turi</th>
                    <th>Tavsif</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td><code>text</code> <span className="req">majburiy</span></td>
                    <td>string</td>
                    <td>O'zbekcha matn, 2000 belgigacha. Kirill yozuvi lotinga o'giriladi, raqam va sanalar so'z bilan o'qiladi.</td>
                  </tr>
                  <tr>
                    <td><code>emotion</code></td>
                    <td>string</td>
                    <td>Ohang nomi yoki inglizcha tegi. Standart: <code>xotirjam</code>.</td>
                  </tr>
                  <tr>
                    <td><code>voice</code></td>
                    <td>string</td>
                    <td>Ovoz kodi. Ayol: <code>dilnoza</code>, <code>malika</code>, <code>gulnora</code>. Erkak: <code>behzod</code>, <code>sardor</code>, <code>jasur</code>. Admin qo'shgan ovozlar ham (<code>GET /api/voices</code>). Standart: <code>dilnoza</code>. Eski <code>ayol</code>/<code>erkak</code> kodlari ham ishlaydi.</td>
                  </tr>
                  <tr>
                    <td><code>model</code></td>
                    <td>string</td>
                    <td><code>navoiy</code> (standart, 10 ohang) yoki <code>chatterbox</code> (sekinroq; ohang faqat ifoda kuchini o'zgartiradi). Ro'yxat va holat: <code>GET /api/models</code>. Xotirada bir vaqtda bitta model turadi, boshqasiga o'tishda birinchi so'rov 2–3 daqiqa ko'proq kutadi.</td>
                  </tr>
                  <tr>
                    <td><code>speed</code></td>
                    <td>number</td>
                    <td>0.5 – 2.0. Standart: 1.0.</td>
                  </tr>
                </tbody>
              </table>
              <p className="muted">
                Javob sarlavhalari: <code>X-Cache</code> (hit/miss), <code>X-Audio-Seconds</code>, <code>X-Synth-Seconds</code>.
              </p>
              <Tabs examples={TTS_EXAMPLES} />
              <div className="alert warn">
                Server CPU'da ishlaydi: 1 soniya ovoz taxminan 8 soniyada tayyor bo'ladi. HTTP mijozingizda timeout'ni kamida 10 daqiqa qilib qo'ying
                yoki uzun matnlar uchun navbatdan foydalaning.
              </div>
            </Endpoint>
          </section>

          <section id="jobs" className="panel">
            <h2>Navbat (uzun matnlar)</h2>
            <p>So'rov darhol qaytadi, natijani esa keyinroq olasiz. Uzun matnlar va foydalanuvchi kutmaydigan holatlar uchun qulay.</p>
            <Endpoint method="POST" path="/api/jobs">
              <p><code>/tts</code> bilan bir xil maydonlar. Javob: vazifa obyekti (<code>id</code>, <code>status</code>).</p>
            </Endpoint>
            <Endpoint method="GET" path="/api/jobs/{id}">
              <p>
                <code>status</code>: <code>queued</code> → <code>running</code> → <code>done</code> yoki <code>error</code>. Shuningdek{" "}
                <code>queue_position</code>, <code>audio_seconds</code>, <code>synth_seconds</code>.
              </p>
            </Endpoint>
            <Endpoint method="GET" path="/api/jobs/{id}/audio">
              <p>Tayyor WAV fayl.</p>
            </Endpoint>
            <Tabs examples={JOB_EXAMPLES} />
          </section>

          <section id="ref" className="panel">
            <h2>Ma'lumotnoma</h2>
            <Endpoint method="GET" path="/api/emotions">
              <p>Ohanglar ro'yxati.</p>
            </Endpoint>
            <Endpoint method="GET" path="/api/voices">
              <p>Mavjud ovozlar: <code>name</code>, <code>label</code>, <code>gender</code> (female/male/other).</p>
            </Endpoint>
            <Endpoint method="GET" path="/health">
              <p>
                <code>{`{"ok": true}`}</code> bo'lsa model tayyor. Token talab qilinmaydi.
              </p>
            </Endpoint>
            <h3 className="subhead">Ohanglar</h3>
            <div className="emotion-ref">
              {Object.entries(EMOTIONS).map(([k, v]) => (
                <div key={k}>
                  <span>{v.emoji}</span>
                  <code>{k}</code>
                </div>
              ))}
            </div>
          </section>

          <section id="errors" className="panel">
            <h2>Xatolar</h2>
            <table className="table">
              <thead>
                <tr>
                  <th>Kod</th>
                  <th>Ma'nosi</th>
                </tr>
              </thead>
              <tbody>
                {[
                  ["400", "Noma'lum ohang yoki ovoz"],
                  ["401", "Token yo'q yoki noto'g'ri"],
                  ["413", "Matn 2000 belgidan uzun"],
                  ["422", "So'rov tanasi noto'g'ri (masalan text bo'sh)"],
                  ["503", "Model hali yuklanmoqda, birozdan keyin qayta urining"],
                ].map(([c, m]) => (
                  <tr key={c}>
                    <td><code>{c}</code></td>
                    <td>{m}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted">Xato javobi: <code>{`{"detail": "..."}`}</code></p>
          </section>
        </div>
      </div>
    </div>
  );
}
