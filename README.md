# EXAM SCANNER — Asrorxo'ja Education imtihon tekshirish tizimi

Telegram bot + Mini App + FastAPI + PostgreSQL + OpenCV OMR. 60 yoki 90 savollik titul varag'ini telefon kamerasi bilan
skanerlaydi, javoblarni admin kaliti bilan solishtiradi, noaniqlarini **taxmin qilmasdan** admin review'ga yuboradi.

> ## Holat (halol hisobot)
> **Shu muhitda haqiqatan ishga tushirib tekshirildi** (SQLite bilan): OMR yadrosi, API (e2e: 90 va 60 talik oqim, parallel skanlar),
> admin/ruxsat tizimi, o'quvchi ID ni qo'lda kiritish, ommaviy qo'shish, **Telegram bot handlerlari** (soxta Telegram sessiyasi orqali),
> alembic migratsiyasi (eski bazadan ham, yangi bazadan ham). Buyruq: `python -m unittest discover -s tests -t .` (hammasi shu yerda o'tgan).
> **Tekshirilmagan:** haqiqiy Telegram serveri bilan ishlash, PostgreSQL/Redis (compose orqali birinchi ishga tushirishda sinab ko'ring),
> Mini App'ning brauzerdagi ko'rinishi (JS faqat `node --check` dan o'tgan), real telefon suratlarida OMR aniqligi (faqat sintetik rasmlar).
> "Hech qanday zaiflik yo'q" deb kafolat berib bo'lmaydi — pastdagi "Xavfsizlik" bo'limida nimalar qilingani va nimalar qolgani yozilgan.

## Kim foydalana oladi (muhim)
* **Botdan va Mini App'dan FAQAT adminlar foydalanadi.** Boshqalar bot yozsa — "faqat adminlar uchun" xabari va o'z Telegram ID si
  ko'rsatiladi (admin shu raqam bilan ularni qo'sha oladi). Guruh/kanallarda bot hech narsa qilmaydi va ulardan chiqib ketadi.
* **Egalar** — `.env` dagi `ADMIN_TELEGRAM_IDS` (doimiy, bot orqali o'chirib bo'lmaydi). **Oddiy adminlar** — bazada.
  Istalgan admin botda «👮 Adminlar» → «➕ Admin qo'shish» orqali yangi admin qo'sha oladi (Telegramdan tanlab yoki ID yozib).
  Adminni **faqat egalar** o'chira oladi. Barcha qo'shish/o'chirishlar audit logga yoziladi, egalarga xabar boradi.
* **O'quvchi ID ni bot BERMAYDI — admin kiritadi.** «➕ O'quvchi qo'shish»: ID (4 xona) → ism → telefon. «👥 O'quvchilar» → «📥 Ko'plab qo'shish»:
  matn (`0101 Ali Valiyev +998...`) yoki .xlsx/.csv fayl. O'quvchilar ro'yxatdan o'tmaydi va botga kirmaydi; titullarini admin skanerlaydi.
  ID takrorlanmaydi; skan/natijasi bor o'quvchining ID si o'zgartirilmaydi; o'quvchi o'chirilmaydi, faqat faolsizlantiriladi.
* Titulda bazada yo'q yoki faolsizlantirilgan ID chiqsa — taxmin qilinmaydi, skan «tekshiruv»ga tushadi. Bir o'quvchining ikkinchi
  titulini tizim jim almashtirmaydi: admin tasdiqlasagina eskisi almashtiriladi (yoki testda «qayta skanerlashga ruxsat» yoqiladi).

## Yangilashda (eski o'rnatilgan bo'lsa)
1. `.env` ni saqlab qoling (`ADMIN_TELEGRAM_IDS` endi "egalar"). `.env.example` dagi yangi qatorlarga qarang.
2. `docker compose up -d --build` — `alembic upgrade head` (0002) `admins` jadvalini yaratadi va `users.student_code` ni NULL qilib bo'ladigan qiladi.
3. Eski o'quvchilar va ularning ID lari saqlanadi. Eski tizimda admin hisoblariga avtomatik berilgan ID lar (masalan 0001) qolishi mumkin —
   «👥 O'quvchilar» orqali ko'rib, kerak bo'lsa tahrirlang.

## Tez start (Docker)
```bash
cp .env.example .env          # BOT_TOKEN, ADMIN_TELEGRAM_IDS, WEBAPP_URL (HTTPS!), parollarni to'ldiring
docker compose up -d --build
```
Mini App HTTPS talab qiladi: Nginx/Caddy yoki `cloudflared tunnel --url http://localhost:8000` orqali `WEBAPP_URL` ni bering.
BotFather'da botni yarating; Mini App tugmasi botning o'zi tomonidan o'rnatiladi.

## Lokal (Docker'siz)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
sudo apt install tesseract-ocr poppler-utils
export AUTO_CREATE_TABLES=1 DATABASE_URL=sqlite+aiosqlite:///./dev.db BOT_TOKEN=... ADMIN_TELEGRAM_IDS=... WEBAPP_URL=https://...
uvicorn backend.main:app --port 8000        # API + Mini App + worker
python -m bot.main                          # bot (alohida terminal)
```
Productionda: `alembic upgrade head` (PostgreSQL), `AUTO_CREATE_TABLES=0`.

## Test turlari: 60 talik va 90 talik
Admin «Yangi test yaratish» ni bosganda avval **60 talikmi yoki 90 talikmi** deb so'raladi, so'ng tanlangan turga mos javoblar kaliti
(60 talik = 3 blok × 20, 90 talik = 3 blok × 30) ochiladi. Test turi `tests.n_questions` ga yoziladi va keyin hamma joyda ishlatiladi:
skanerlash (mos titul shabloni), tekshirish, reyting, review, Excel/CSV/PDF eksport, correction. Ikki titulda markerlar, ID gridlari
va bloklarning joylashuvi bir xil — faqat javoblar soni farq qiladi. API: `POST /api/admin/tests {"n_questions": 60|90}`,
`GET /api/admin/template.pdf?questions=60|90`.

## Titul varag'i
`python -m scripts.generate_template` (ikkala tur) yoki admin → Yana → «Titul 60 talik / 90 talik» → `exports/titul_varagi_60.pdf`, `titul_varagi_90.pdf`. Chop eting (A4, 100% masshtab,
"fit to page" o'chirilgan). Logo va orqa fondagi matematik formulalar `omr/sheet_pdf.py` da.
**Real titul namunangiz bo'lsa:** koordinatalar `omr/template.py` / JSON (`TEMPLATE_PATH` — 90 talik, `TEMPLATE_PATH_60` — 60 talik) orqali o'zgaradi; registratsiya markerlari kerak
(bo'lmasa marker aniqlash moduli kengaytiriladi).

## Qarorlar (sozlanadi: admin → Sozlamalar)
fill = doira ichidagi qoralik (yoritilish tekislangandan keyin). `>= 0.35` bo'yalgan, `<= 0.15` bo'sh, orasida **UNCERTAIN**.
Ikki bo'yalgan → MULTIPLE_MARK. Ikkinchi doira birinchining ≥50% bo'lsa → UNCERTAIN. Noaniq/ko'p belgi → review navbati; admin hal qilmaguncha natija yo'q.
ID: har ustun alohida o'qiladi. **O'quvchi ID — 4 xonali** (`STUDENT_ID_DIGITS=4`, 0001–9999, **admin kiritadi**).
Nazorat raqami (Luhn) standart holatda **o'chiq** (yoqilsa admin kiritgan ID ham Luhn ga mos bo'lishi shart);
kerak bo'lsa `STUDENT_ID_CHECKSUM=1`. Nazorat raqamisiz noto'g'ri o'qilgan ID boshqa o'quvchiniki bo'lib qolmasligi uchun ism OCR
solishtiruvi va `ID_OWNER_MISMATCH` tekshiruvi ishlaydi. Tituldagi test ID (4 xona) ham o'qilib, tanlangan test bilan solishtiriladi.

## Xavfsizlik
Har so'rovda initData serverda HMAC bilan tekshiriladi (`backend/initdata.py`), so'ng foydalanuvchi admin ekani bazadan tekshiriladi; frontend yuborgan role e'tiborga olinmaydi. Bot: har bir xabar/tugma `AdminGate` dan o'tadi (xatolikda ruxsat berilmaydi). So'rov hajmi cheklangan, `/metrics` tokeni doimiy vaqtda solishtiriladi, fayl yo'llari papka ichida ekani tekshiriladi, bot xabarlarida HTML ekranlanadi, docker konteynerlar root emas, API faqat 127.0.0.1 da.
Autentifikatsiya `Authorization` sarlavhasida (cookie yo'q → CSRF xavfi yo'q). Frontend `innerHTML` ishlatmaydi (XSS). Rate limit (Redis yoki xotira),
rasm hajmi/formati cheklangan va qayta kodlanadi, fayl nomlari serverda yaratiladi, audit log (`admin_actions`), CSP va xavfsizlik sarlavhalari.
Skaner oqimida to'g'ri javoblar test yakunlangunga qadar ko'rsatilmaydi.

## Masshtab
Async API; skanlar DB-navbat (`SELECT … FOR UPDATE SKIP LOCKED`) orqali bir nechta worker jarayonida ishlanadi (`docker compose up --scale worker=4`),
qayta ishga tushganda "osilib qolgan" skanlar qayta navbatga qo'yiladi. Idempotency-Key + rasm SHA-256 → takroriy yuborish ikki marta hisoblanmaydi.
Bitta skan ≈ 0.3–0.7 s CPU (3000 px). Skanlarni faqat adminlar yuklaydi, shuning uchun yuklama kichik; kerak bo'lsa worker sonini oshiring.
Backup: `pg_dump` + `storage/` va `exports/` nusxasi (cron). Monitoring: JSON log, `/health`, `/metrics` (X-Metrics-Token).

## Testlar
```bash
python -m unittest discover -s tests -t .      # hammasi (OMR, auth, ID, API e2e, bot)
python -m scripts.make_synthetic_dataset ds 40 && python -m scripts.evaluate_omr ds
```
Real dataset: `ground_truth.json` formatiga qarang (`scripts/evaluate_omr.py`). Chegaralarni FALSE POSITIVE = 0 ga yaqin bo'lguncha kalibrlang.

## Papkalar
`omr/` skaner · `backend/` API, modellar, servislar, worker · `bot/` aiogram · `frontend/static/` Mini App · `database/migrations/` alembic ·
`scripts/` yordamchi · `tests/` testlar · `config/settings.py` sozlamalar.
