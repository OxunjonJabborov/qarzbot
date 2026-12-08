# qarzbot — Audit hisoboti (1-bosqich)

- Ombor: https://github.com/OxunjonJabborov/qarzbot (`main`, commit `1538ec002d`, 2026-12-07)
- Usul: kod klon qilinmadi. Har bir fayl GitHub'dan to'g'ridan-to'g'ri o'qildi (7 ta `.py`, `pyproject.toml`, `.gitignore`, `README.md`).
- Testlar: omborda test yo'q, kod ham ishga tushirilmadi. Quyidagi xulosalarning hammasi kodni o'qishga asoslangan.
- Xulosa: **NOT READY**. Toza bazada bot ishga tushmaydi, `/pay` buyrug'i esa har doim xato beradi.

---

## 0. Tuzatishlar holati (2026-12-08, `fix/critical-high` branch'i)

| # | Holat | Nima qilindi |
|---|---|---|
| C1 | ✅ | Alembic sozlandi, `migrations/versions/0001_initial.py` yozildi. `alembic check` bilan modellarga to'liq mosligi tekshirildi. Docker konteyneri ishga tushganda `alembic upgrade head` bajariladi. |
| C2 | ✅ | `users.telegram_id` endi `BIGINT`. |
| C3 | ✅ | `/pay` tuzatildi. Summa `parse_amount` bilan tekshiriladi, xabar to'lovni tasdiqlashi kerak bo'lgan tomonga ketadi. Regressiya testi eski kodda yiqilishi tasdiqlandi. |
| H1 | ✅ | `debts.original_amount` ustuni va `debt_proposals` tarix jadvali qo'shildi. Audit matni o'zgartirishdan oldin tuziladi. |
| H2 | ✅ | `MembershipMiddleware` qo'shildi (`/start` dan tashqari hamma narsa faqat faol a'zolarga ochiq). Har bir moliyaviy servis `require_active()` ni chaqiradi. Handlerlarda `is_active` tekshiruvi bor. Soxtalashtirilgan callback ma'lumoti (L1) ham tekshiriladi. |
| H3 | ✅ | 72 ta test yozildi: 71 tasi o'tdi, 1 tasi o'tkazib yuborildi (PostgreSQL kerak). |
| H4 | ✅ | `Dockerfile`, `docker-compose.yml`, `.env.example`, `.dockerignore`, README qo'shildi. Docker build hali sinalmagan, chunki bu kompyuterda WSL yo'qligi sabab Docker ishlamaydi. |
| L2 | ✅ | `/pay abc` endi tushunarli xato qaytaradi. |

**2-bosqich: yangi qarz oqimi** (`docs/BUSINESS_RULES.md`)

| # | Holat | Nima qilindi |
|---|---|---|
| M1 | ⚠️ qisman | Yaratuvchi so'rovni bekor qila oladi. Avtomatik muddat hali hal qilinmagan. |
| M2 | ⏸ | Qoida o'z holicha qoldi, egasining qarori kutilmoqda. Ikki marta bosilganda qarz takrorlanmaydi: qarz yaratish tomonlar bo'yicha qulflanadi. |
| M3 | ⏸ | Egasining qarori kutilmoqda. |
| M4 | ✅ | Bot bloklangan bo'lsa (`TelegramForbiddenError`), xabar qayta yuborilmaydi. |
| M6 | ⚠️ qisman | Birinchi eslatma ham tasodifiy. Ekrandagi sanalar Asia/Tashkent bo'yicha, interval hisobi esa hali UTC. |
| M7 | ✅ | «📊 Balans»: valyuta kesimida, faqat tasdiqlangan qarzlar. |
| M8 | ✅ | Holat ustunlarida `CHECK` cheklovlari bor. |
| M9 | ✅ | Odam Telegram kontakt tanlagichi bilan tanlanadi, ID qo'lda yozilmaydi. |
| M10 | ✅ | Qo'lda eslatma: bir qarz bo'yicha kuniga bir marta. |
| L6 | ✅ | `notifications.ref_id` qo'shildi, ID endi `dedupe_key` dan parse qilinmaydi. |
| L9 | ✅ | Barcha matnlar o'zbekcha. |
| Yangi | ✅ | Rad etishda sabab majburiy. Qarzni kechib yuborish. Faol qarz summasini ikki tomon tasdig'i bilan tuzatish. |

Testlar: 130 ta. Ular ichida haqiqiy dispatcher orqali yuradigan 7 ta to'liq suhbat testi bor.

2026-12-08, PostgreSQL 19 (lokal): `alembic upgrade head` va `alembic check` muvaffaqiyatli o'tdi.
`TEST_DATABASE_URL` bilan **130 tasi o'tdi, birortasi ham o'tkazib yuborilmadi**, parallel to'lov
(qator qulfi) testi ham. Bot PostgreSQL bilan ishga tushdi. Docker build hali sinalmagan.

---

## 1. Ombor tuzilishi

```
.gitignore            (standart Python shabloni, .env bor)
README.md             (faqat "# qarzbot")
pyproject.toml        (aiogram 3.22, SQLAlchemy 2.0.44 async, asyncpg, alembic, pytest)
src/qarzbot/
  config.py      30 qator   env'dan sozlamalar
  database.py    14 qator   engine / session factory, create_schema
  main.py        48 qator   ishga tushirish, polling, reminder worker
  models.py     122 qator   User, Invitation, Debt, Payment, Notification, AuditLog
  services.py   347 qator   biznes mantiq
  reminders.py   93 qator   eslatmalarni rejalash va yuborish sikli
  handlers.py   543 qator   aiogram handlerlar, FSM, klaviaturalar
```

Quyidagilar umuman yo'q: `tests/`, `alembic/` (migratsiyalar), `Dockerfile`, `docker-compose.yml`, `.env.example`, hujjatlar.

## 2. Yaxshi qilingan joylar (saqlab qolinadi)

- Pul `Decimal` va `Numeric(18,2)` bilan hisoblanadi, `float` ishlatilmaydi. `parse_amount` kiritilgan summani tekshiradi.
- Taklif tokeni: `secrets.token_urlsafe(32)`, bazada faqat SHA-256 hash saqlanadi, muddati bor, bir martalik.
- Callback avtorizatsiyasi servis qatlamida: `decide_debt`, `propose_amount`, `decide_proposal`, `decide_payment` amal qiluvchining shu qarz tomoni ekanini va so'rovni o'zi yaratmaganini tekshiradi. Tugma bot yasagani uchun unga ishonib qolinmagan.
- Qatorlar `SELECT … FOR UPDATE` bilan qulflanadi, holat tekshiriladi (`status != PENDING`). Shu sabab qayta bosilgan callback ikkinchi yozuv yaratmaydi.
- To'lovlar alohida jadvalda. Balans faqat `CONFIRMED` to'lovlardan hisoblanadi. Kutilayotgan to'lovlar ham hisobga olingani uchun ortiqcha to'lov oldi olinadi (`services.py:249`).
- Eslatma va xabarlar bazadagi `notifications` jadvali (outbox) orqali ketadi: `dedupe_key` UNIQUE, qayta urinishlar va backoff bor, `skip_locked` ishlatilgan. Server qayta ishga tushganda yo'qolmaydi, APScheduler kerak emas.
- `AuditLog` jadvali bor, yozuvlar o'chirilmaydi (hard delete yo'q).
- `.env` fayli `.gitignore` da (153-qator). Git tarixida sir topilmadi: 5 ta commit, hammasi Copilot kodi.

---

## 3. Topilgan muammolar

### CRITICAL

**C1. Toza bazada jadvallar yaratilmaydi, bot ishga tushmaydi**
- Qayerda: `main.py:18-29`, `database.py:11`, `alembic/` papkasi yo'q.
- Nima noto'g'ri: `create_schema()` hech qayerda chaqirilmaydi, Alembic migratsiyalari esa umuman yozilmagan. `main()` birinchi bo'lib `users` jadvaliga so'rov yuboradi, natijada `relation "users" does not exist` xatosi chiqadi.
- Nega muhim: ilova umuman ishlamaydi.
- Tuzatish: Alembic'ni sozlash va `0001_initial` migratsiyasini yozish. Deploy paytida `alembic upgrade head` ishga tushirilishi kerak. `create_schema` faqat testlarda qoladi.

**C2. `telegram_id` 32-bitli `Integer`, Telegram ID'lari esa undan katta bo'lishi mumkin**
- Qayerda: `models.py:31`.
- Nima noto'g'ri: PostgreSQL'da `INTEGER` ning chegarasi 2 147 483 647. Telegram ID'lari 52 bitgacha boradi, yangi akkauntlarda bu chegaradan oshgan ID'lar ko'p uchraydi.
- Nega muhim: bunday foydalanuvchini ro'yxatdan o'tkazib bo'lmaydi (`integer out of range`). Egasining ID'si katta bo'lsa, bot ishga tushmaydi.
- Tuzatish: `BigInteger`. Baza hali yaratilmagani (C1) uchun buni migratsiyasiz, darhol to'g'rilash mumkin.

**C3. `/pay` har doim `TypeError` beradi, to'lovni umuman yozib bo'lmaydi**
- Qayerda: `handlers.py:503-512`.
- Nima noto'g'ri: `enqueue_notification(...)` ga 7 ta pozitsion argument berilgan (oxirida `"payment", "payment"`), funksiya esa ko'pi bilan 6 ta qabul qiladi (`services.py:292`). `TypeError` faqat `DomainError`/`ArithmeticError` ni ushlaydigan `except` dan o'tib ketadi. Tranzaksiya bekor qilinadi, foydalanuvchiga javob kelmaydi.
- Nega muhim: qisman va to'liq qaytarish funksiyasi butunlay ishlamaydi.
- Tuzatish: ortiqcha argumentni olib tashlash, `keyboard_type="payment"` ni nom bilan berish, test qo'shish.

### HIGH

**H1. Qarshi taklif qabul qilinganda asl summa izsiz o'chadi, audit yozuvi ham noto'g'ri**
- Qayerda: `services.py:209` va `214-223`.
- Nima noto'g'ri: `debt.amount = debt.proposed_amount` bilan asl summa ustidan yoziladi. Shundan keyin `proposed_amount = None` qilinadi va audit matni shu o'zgargan qiymatlardan tuziladi: `original_amount=<yangi summa>; proposed_amount=None`. Natijada asl summa hech qayerda qolmaydi. `propose_amount` audit yozuvida ham asl summa yo'q.
- Nega muhim: talablarda "previous proposals" tarixi va "confirmed records never silently overwritten" qoidasi bor, ular buziladi.
- Tuzatish: alohida `debt_proposals` jadvali (kim, qancha, qachon, natijasi) yoki kamida `original_amount` ustuni. Audit matni o'zgartirishdan oldin tuzilishi kerak.

**H2. Faolsizlantirilgan foydalanuvchi qarz va to'lovlarni tasdiqlay oladi**
- Qayerda: `handlers.py` 256, 290, 325, 355, 378, 415, 439, 475, 498, 532-qatorlar.
- Nima noto'g'ri: faqat `start`, `invite` va `add_debt_description` handlerlari `is_active` ni tekshiradi. Qolganlari `User.telegram_id == …` bo'yicha qidiradi va `is_active=False` foydalanuvchini ham qabul qiladi.
- Nega muhim: talabda "Only authorized members can use the bot" deyilgan.
- Tuzatish: aiogram middleware yozish. U foydalanuvchini bir marta topadi, faol emasligini tekshiradi va `actor` ni handlerga uzatadi. Shunda bu takroriy kod yo'qoladi va tekshiruvni unutib qo'yish imkoni qolmaydi.

**H3. Testlar umuman yo'q**
- Qayerda: `pyproject.toml` da `testpaths = ["tests"]` yozilgan, lekin `tests/` papkasi yo'q.
- Nega muhim: C3 kabi oddiy xatolar birinchi testdayoq ushlangan bo'lardi.
- Tuzatish: 5-bosqichdagi ro'yxat bo'yicha servis testlari (aiosqlite), ustiga PostgreSQL'da parallel to'lov testi.

**H4. Deploy infratuzilmasi va hujjatlar yo'q**
- `Dockerfile`, `docker-compose.yml`, `.env.example`, README yo'q. Botni qanday ishga tushirish noma'lum.

### MEDIUM

**M1. Javobsiz qolgan so'rovlarning muddati yo'q, yaratuvchi so'rovni bekor qila olmaydi.** `PENDING` va `DISPUTED` holatlari abadiy turib qoladi. Talab buni aniq hal qilishni so'raydi (§2.3). Muddat qancha bo'lishi biznes qarori, 5-bo'limga qarang.

**M2. Bir xil summali ikkinchi qarzni yozib bo'lmaydi** (`services.py:118-128`). Masalan, A B'ga 100 000 UZS qarz berdi, bu qarz faol. Keyin yana 100 000 berdi: ikkinchisi "dublikat" deb rad etiladi. Bu talablarda yo'q, o'ylab topilgan qoida. Takroriy yozuvga qarshi to'g'ri himoya idempotentlik kaliti bo'ladi (FSM sessiyasi yoki xabar ID'si).

**M3. Eslatmani to'xtatish faqat qarzdor uchun ishlaydi, chalkash.** `User.reminders_enabled` faqat qarzdorga tekshiriladi (`services.py:333`). Kreditor "Disable" bossa, unga tegishli qarzlar bo'yicha eslatmalar baribir ketaveradi. `Debt.reminders_enabled` ustuni bor, lekin uni o'zgartiradigan UI yoki handler yo'q.

**M4. Botni bloklagan foydalanuvchiga xabar 8 marta qayta yuboriladi.** `TelegramForbiddenError` boshqa xatolardan ajratilmaydi (`reminders.py:84`). Talab: "Do not send reminders to users who have blocked the bot". Bunday holatda `users.bot_blocked_at` belgilanishi va eslatmalar to'xtatilishi kerak, u `/start` bosganda esa qayta yoqilishi kerak.

**M5. Xabar bazadagi qulf va tranzaksiya ichida yuboriladi** (`reminders.py:34-93`). Telegram'ga 50 ta xabar ketadi, commit esa oxirida bo'ladi. Commit oldidan jarayon to'xtab qolsa, hammasi qayta yuboriladi (at-least-once). Ichki tarmoq kutishlari paytida qulf ham ushlab turiladi. Tuzatish: bitta tranzaksiyada `SENDING` holatiga o'tkazish, yuborish, keyin ikkinchi tranzaksiyada `SENT` qilish.

**M6. Birinchi eslatma tasodifiy emas, har doim +2 kun** (`services.py:164, 211`). Interval xabar yetkazilganda emas, navbatga qo'yilganda tanlanadi. `Settings.timezone` (Asia/Tashkent) hech qayerda ishlatilmaydi: oylarni qo'shish UTC bo'yicha bo'ladi, eslatma tunda kelishi mumkin.

**M7. "Shaxsiy balans hisoboti" yo'q.** Valyuta kesimida "menga qarzdorlar: jami / men qarzdorman: jami / sof" degan umumiy hisob yo'q, faqat 20 ta qarzning ro'yxati chiqadi.

**M8. Holatlar oddiy satr sifatida saqlanadi, CHECK cheklovi yoki `Enum` yo'q** (`models.py:64, 89, 105`). Xato yozilgan holat bazaga tushib qoladi. Holatdan holatga o'tish qoidalari ham hujjatlashtirilmagan.

**M9. Qarzni yozish uchun ikkinchi tomonning Telegram ID raqamini qo'lda kiritish kerak** (`handlers.py:157`). Xato kiritilsa, qarz boshqa a'zoga yozilib ketishi mumkin. Taklif: a'zolar ro'yxatidan tugma bilan tanlash.

**M10. Qo'lda eslatmani cheksiz yuborish mumkin.** `manual-reminder:{debt}:{message_id}` kaliti har yangi xabarda o'zgaradi, cheklov yo'q (`handlers.py:426`). Bu spamga olib kelishi mumkin.

### LOW

- **L1.** Callback ma'lumoti qo'lda o'zgartirilsa (`int(callback.data.rsplit…)`), `ValueError` ushlanmaydi, callback javobsiz qoladi (`handlers.py:243, 249, 276, 322, 352`).
- **L2.** `/pay 5 abc` buyrug'iga foydalanuvchi `[<class 'decimal.ConversionSyntax'>]` degan javob oladi (`handlers.py:501, 513`). `parse_amount` ishlatish kerak.
- **L3.** Summa tekshiruvi ikki joyda takrorlangan (`handlers.py:174` va `parse_amount`). Valyuta faqat "3 ta harf" bo'yicha tekshiriladi, ro'yxat (whitelist) yo'q.
- **L4.** FSM `MemoryStorage` da saqlanadi: qayta ishga tushganda yarim to'ldirilgan forma yo'qoladi. Kichik guruh uchun bu maqbul, lekin hujjatlashtirish kerak.
- **L5.** To'lov yozgan odam o'z to'lov so'rovini bekor qila olmaydi.
- **L6.** Eslatma tugmasi `payment_id` ni `dedupe_key` satridan ajratib oladi (`reminders.py:73`). Bu mo'rt: kalit formati o'zgarsa, buziladi.
- **L7.** A'zoni chiqarish yoki faolsizlantirish uchun buyruq yo'q (faqat bazada qo'lda qilish mumkin).
- **L8.** `invite` handleri egalik tekshiruvidan oldin `get_me()` ni chaqiradi. Egasi seed paytida "Bot owner" ismi bilan yaratiladi va bu ism keyin yangilanmaydi.
- **L9.** Foydalanuvchi ko'radigan matnlar inglizcha, ishlatuvchilar esa o'zbekcha gaplashadi.

---

## 4. Talablarga moslik

| Talab | Holat |
|---|---|
| Taklif orqali yopiq ro'yxatdan o'tish | ✅ (lekin C2 sabab ishlamay qolishi mumkin) |
| Faqat ruxsatli a'zolar | ⚠️ H2 |
| Qarz yaratish → ikkinchi tomon tasdiqlaydi | ✅ |
| Qarshi taklif → yaratuvchi tasdiqlaydi | ⚠️ ishlaydi, lekin tarix yo'qoladi (H1) |
| Rad etilganlar tarixda qoladi | ✅ |
| Muddati o'tgan so'rovlar | ❌ M1 |
| Qisman va to'liq to'lov | ❌ C3 (servis to'g'ri, handler buzuq) |
| Ortiqcha to'lovni bloklash | ✅ |
| To'lovni tasdiqlashning idempotentligi | ✅ |
| Tasodifiy eslatma intervallari (7 xil) | ⚠️ M6 |
| Eslatmani to'xtatish va davom ettirish | ⚠️ M3 |
| Qayta ishga tushishga chidamlilik | ✅ (outbox va bazadagi `next_reminder_at`) |
| Bloklagan foydalanuvchi | ⚠️ M4 |
| Balans hisoboti | ❌ M7 |
| Moliyaviy tarix | ⚠️ to'lovlar bor, qarz bo'yicha takliflar tarixi yo'q |
| Audit log | ✅ (H1 dagi noto'g'ri yozuv bundan mustasno) |
| Migratsiyalar, Docker, testlar | ❌ |

## 5. Siz qaror qilishingiz kerak bo'lgan masalalar

1. **To'lovni kim tasdiqlaydi?** Hozirgi kodda qoida aniq: to'lovni qarzning istalgan tomoni yozadi, *ikkinchi* tomon tasdiqlaydi. Balans faqat tasdiqdan keyin o'zgaradi. Bu qoida qoldiriladimi?
2. **Javobsiz so'rovlar muddati.** Variantlar: (a) N kundan keyin avtomatik `EXPIRED` holatiga o'tadi; (b) muddat yo'q, lekin yaratuvchi `CANCELLED` qila oladi; (c) ikkalasi ham.
3. **Qarshi takliflar zanjiri.** Hozir bitta raund bor: yaratuvchi qarshi taklifni rad etsa, qarz `REJECTED` bo'ladi. Yaratuvchi ham o'z navbatida yangi summa taklif qila olishi kerakmi?
4. **Bir xil summali qarzlar (M2).** Cheklovni olib tashlab, o'rniga idempotentlik kaliti qo'yilsinmi?
5. **Eslatmani to'xtatish kimning huquqi?** Kreditor (o'z qarzi bo'yicha), qarzdor yoki ikkalasi ham?

## 6. Yaxshilash rejasi (ustuvorlik bo'yicha)

1. C2 `BigInteger`, C1 Alembic va boshlang'ich migratsiya, C3 `/pay` tuzatish. Bu uchtasi botni ishlaydigan holatga keltiradi.
2. H2: avtorizatsiya middleware (`is_active`), L1 va L2: callback/kiritishni xavfsiz parse qilish.
3. H1: takliflar tarixi (`debt_proposals` jadvali va migratsiya).
4. M4 va M5: bloklangan foydalanuvchilar, xabarni ikki bosqichda yuborish. M6: birinchi eslatmani tasodifiy qilish va Toshkent vaqt mintaqasi.
5. 5-bo'limdagi qarorlar bo'yicha M1, M2, M3.
6. H3: testlar. H4: Docker Compose, `.env.example`, README va `docs/*`.
7. M7 balans hisoboti, M9 a'zoni tanlash, o'zbekcha matnlar.

Bazadagi o'zgarishlar: baza hali yaratilmaganga o'xshaydi (C1), shuning uchun boshlang'ich migratsiya hech qanday ma'lumotni yo'qotmaydi. Agar sizda allaqachon `create_all` bilan yaratilgan baza bo'lsa, ayting: unda `ALTER COLUMN … TYPE BIGINT` bilan alohida migratsiya yoziladi, ma'lumot o'chirilmaydi.
