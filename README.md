# qarzbot

Kichik, yopiq guruh uchun Telegram qarz daftari. Qarz faqat ikkala tomon tasdiqlagandan keyin
kuchga kiradi. To'lovlar alohida yoziladi, eslatmalar tasodifiy oraliqda yuboriladi.

> Holat: **DEVELOPMENT READY**. Qarz oqimi hali qayta loyihalanmoqda, `docs/CLAUDE_AUDIT.md` ga qarang.

## Texnologiyalar

Python 3.12, aiogram 3, SQLAlchemy 2 (async), PostgreSQL, Alembic, pytest, Docker Compose.

## Ishga tushirish (Docker)

```bash
cp .env.example .env        # BOT_TOKEN, OWNER_TELEGRAM_ID, POSTGRES_PASSWORD ni to'ldiring
docker compose up -d --build
docker compose logs -f bot
```

Bot konteyneri ishga tushganda avval `alembic upgrade head` (migratsiyalar), keyin botni o'zi ishga tushadi.

## Ishga tushirish (Dockersiz)

```bash
python -m venv .venv
.venv/Scripts/activate      # Linux/macOS: source .venv/bin/activate
pip install -e ".[test]"
export DATABASE_URL=postgresql+asyncpg://qarzbot:PAROL@localhost:5432/qarzbot
export BOT_TOKEN=...  OWNER_TELEGRAM_ID=...
alembic upgrade head
python -m qarzbot.main
```

## Android telefonda ishlatish (tekin)

Termux orqali eski Android telefonda doim ishlaydigan qilib o'rnatish, avtomatik ishga tushirish
va kunlik zaxira nusxa: [docs/TELEFON.md](docs/TELEFON.md). Skriptlar `deploy/android/` papkasida.

## Testlar

```bash
pytest                       # SQLite xotirada, tez
TEST_DATABASE_URL=postgresql+asyncpg://.../qarzbot_test pytest   # parallel to'lov testi ham
```

`TEST_DATABASE_URL` ko'rsatgan bazadagi barcha jadvallar o'chirib qayta yaratiladi.
Uni hech qachon haqiqiy ma'lumotli bazaga yo'naltirmang.

## Sxema o'zgarishi

Modelni o'zgartirgandan keyin:

```bash
alembic revision --autogenerate -m "nima o'zgardi"
alembic upgrade head
```

## Tuzilma

```
src/qarzbot/
  config.py       sozlamalar (env)
  models.py       jadvallar
  services.py     biznes mantiq (har bir moliyaviy amal shu yerda tekshiriladi)
  handlers.py     Telegram handlerlar
  middlewares.py  faqat faol a'zolarni o'tkazadi
  reminders.py    eslatmalarni rejalash va xabarlarni yuborish (outbox)
migrations/       Alembic
tests/
```
