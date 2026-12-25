# Refo TTS (Navoiy TTS modeli asosida, refo.uz uchun)

[aisha-org/navoiy-tts](https://huggingface.co/aisha-org/navoiy-tts) modelini
(CosyVoice2-0.5B asosidagi o'zbekcha TTS) HTTP API sifatida ishga tushiradi.
GPU bo'lmasa CPU'da ishlaydi (sekinroq).

## CPU'da o'lchangan natija (4 vCPU, 2026-12-21)

| Matn | Audio | Sintez vaqti |
| --- | ---: | ---: |
| "Assalomu alaykum! Refo.uz saytiga xush kelibsiz." | 3.6 s | 21 s |
| 2 gaplik ob-havo matni (raqam, sana bilan) | 10.9 s | 56 s |

- CPU'da audio uzunligidan taxminan **5 barobar ko'p vaqt** ketadi.
- RAM: modellar mmap bilan yuklanadi, ONNX arena o'chirilgan. Jarayon ~3.8 GB atrofida turadi, shuning uchun 4 GB cheklov bilan ishlaydi (zaxira kam).
- Bir marta yaratilgan audio diskda keshlanadi, keyingi so'rov darhol qaytadi.

Real vaqtda ovoz kerak bo'lsa GPU server kerak. Oldindan tayyorlab
qo'yiladigan audio (maqolani o'qib berish va h.k.) uchun CPU yetadi.

## server01'da ishga tushirish

Serverdagi aniq sozlamalar (konteynerlar, portlar, xotira, sayt, DNS): [docs/deploy-server01.md](docs/deploy-server01.md).

Serverda swap yo'q. Zaxira uchun 4 GB swap qo'shish tavsiya etiladi:

```sh
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

So'ng:

```sh
git clone https://github.com/shohjahon-qodirov/tts_model.git /opt/navoiy-tts
cd /opt/navoiy-tts
echo "API_KEY=$(openssl rand -hex 24)" > .env   # refo.uz backend shu kalitni yuboradi
docker compose up -d --build
docker compose logs -f   # birinchi ishga tushishda ~5.7 GB model yuklanadi
```

API faqat serverning o'zida ochiq: `http://127.0.0.1:8100`. Tashqariga
chiqarish uchun panelda proxy sayt yarating (masalan `tts.refo.uz` →
`http://127.0.0.1:8100`).

## API

```sh
curl -X POST http://127.0.0.1:8100/tts \
  -H "content-type: application/json" -H "x-api-key: $API_KEY" \
  -d '{"text": "Assalomu alaykum!", "emotion": "warm", "speed": 1.0}' \
  -o out.wav
```

| Endpoint | Tavsif |
| --- | --- |
| `POST /tts` | `text`, `emotion` (standart `calm`), `voice` (standart `default`), `speed` (0.5–2). 24 kHz WAV qaytaradi. |
| `GET /emotions` | Uslublar: calm, happy, sad, angry, nervous, surprised, whispers, warm, tired, sarcastic |
| `GET /voices` | Mavjud ovozlar |
| `GET /health` | Model tayyorligi |

Javob sarlavhalari: `X-Cache` (hit/miss), `X-Audio-Seconds`, `X-Synth-Seconds`.

## Ovozlar (reference audio)

Model ovozni qisqa namunadan nusxalaydi. O'rnatilgan ovozlar: ayol `dilnoza`
(standart), `malika`, `gulnora`; erkak `behzod`, `sardor`, `jasur`. Dilnoza va
Behzod CosyVoice namuna yozuvlari (Apache-2.0), qolganlari ulardan balandlikni
o'zgartirib yasalgan sun'iy ovozlar (`scripts/make_builtin_voices.py`). Eski
`ayol`/`erkak`/`default` kodlari ham ishlaydi.
Administrator panelning "Ovozlar" sahifasida yangi ovoz yuklaydi (3–30 s,
bitta odam, shovqinsiz); fayllar `VOICES_DIR` (`/data/voices`) ga yoziladi.
So'rovda `"voice": "<kod>"` yuboriladi. Faqat ovoz egasi rozilik bergan
yozuvdan foydalaning: yuklash formasi rozilik belgisisiz qabul qilmaydi.

## Sozlamalar (`.env`)

| O'zgaruvchi | Standart | Tavsif |
| --- | --- | --- |
| `API_KEY` | bo'sh | Bo'lsa, `x-api-key` sarlavhasi talab qilinadi |
| `TORCH_THREADS` | 4 | CPU oqimlari soni |
| `MAX_CHARS` | 2000 | Bitta so'rovdagi matn chegarasi |

## Tuzilishi

- `Dockerfile`: CosyVoice (commit `074ca6dc`, Navoiy qo'llanmasidagi) + CPU PyTorch
- `scripts/download_models.py`: base model va Navoiy checkpoint'ini yuklaydi (faqat kerakli fayllar)
- `server/app.py`: FastAPI server, Navoiy LLM vaznlarini CosyVoice2'ga yuklaydi

Litsenziya: model va CosyVoice Apache-2.0.

## Panel orqali (SSH'siz) ishga tushirish

Panel faqat rasmiy Docker Hub image'larini ishga tushiradi. Shuning uchun
`python:3.10-slim-bookworm` image'i ishlatiladi. Konteyner shu repo'ni
yuklab olib, `scripts/bootstrap.sh` ni ishga tushiradi. Skript CosyVoice,
Python paketlari va modellarni `/data` volume'iga o'rnatadi, keyin API'ni
8000-portda ochadi. Birinchi ishga tushish ~15–30 daqiqa oladi, keyingilari
tez.

## Veb panel (login/parol)

`server/static` ichidagi React panel API bilan birga `/` manzilida ochiladi
(masalan `https://tts.refo.uz`). Login `PANEL_USER` (standart `admin`), parol
`PANEL_PASSWORD` dan olinadi. Parol berilmagan bo'lsa, bootstrap birinchi
ishga tushishda parol yaratib `/data/panel-password` ga yozadi va konteyner
logiga bir marta chiqaradi. 5 ta noto'g'ri urinishdan keyin IP 15 daqiqaga
bloklanadi.

Panel sintezni navbat orqali bajaradi (`POST /api/jobs`, keyin
`GET /api/jobs/{id}`), chunki CPU'da sintez proxy vaqt chegarasidan uzoq
davom etishi mumkin.

Panel kodini o'zgartirish: `cd web && npm install && npm run build`
(natija `server/static` ga yoziladi, uni commit qiling).

## Modellar

- `navoiy` (standart): aisha-org/navoiy-tts, 10 ohang.
- `chatterbox`: Abduqayum/uzbek-tts-natural-speech-chatterbox (MIT), o'zbek
  audiokitob ovozida o'qitilgan Chatterbox. torch 2.6 kerak, shuning uchun
  alohida venv (`/data/venv-cb`) va alohida jarayonda ishlaydi
  (`server/engines/chatterbox_worker.py`). Birinchi ishga tushishda fonda
  o'rnatiladi (`scripts/setup_chatterbox.sh`, log `/data/chatterbox-setup.log`).

**Alohida konteyner rejimi (server01'da shunday):** Chatterbox o'z konteynerida
(`ROLE=chatterbox`, 5 GB) doim yuklangan turadi; asosiy API (`CB_REMOTE=1`, 4 GB)
uni Docker tarmog'ida `/health` orqali topadi va ovoz namunasini so'rov bilan
yuboradi. Ikkala konteynerda bir xil `CB_SECRET` bo'lishi kerak.

**Bitta konteyner rejimi:** xotirada bir vaqtda bitta model turadi (8 GB limit). Boshqa model so'ralganda
joriysi bo'shatiladi va kerakligi yuklanadi, bu birinchi so'rovga 2–3 daqiqa
qo'shadi. So'rovda `"model": "chatterbox"`; ro'yxat `GET /api/models`.

## Rollar, loglar, statistika

Ma'lumotlar SQLite bazasida (`/data/navoiy.db`): foydalanuvchilar, tokenlar,
har bir sintez so'rovi logi va audit (kirish, token/foydalanuvchi/ovoz
o'zgarishlari). Birinchi ishga tushishda `PANEL_USER` administrator sifatida
yaratiladi. Rollar:

- `user`: studiya, o'z tokenlari, o'z loglari va statistikasi.
- `admin`: bundan tashqari barcha foydalanuvchilar loglari, audit, umumiy
  statistika, foydalanuvchilar va ovozlarni boshqarish.

## API tokenlar

Panelning "API tokenlar" sahifasida token yaratiladi (`nvt_...`). Token faqat
yaratilganda bir marta ko'rsatiladi; bazada faqat uning SHA-256 xeshi
saqlanadi. Token egasining nomidan ishlaydi va loglarda ko'rinadi. So'rovda `Authorization: Bearer <token>` yoki
`x-api-key: <token>` yuboriladi. `API_KEY` muhit o'zgaruvchisi ham ishlashda
davom etadi. To'liq hujjat panelning "API hujjatlari" sahifasida, Swagger esa
`/api/swagger` da.
