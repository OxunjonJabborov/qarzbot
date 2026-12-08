# Botni telefonda ishlatish (Samsung Galaxy A12)

Bu yo'riqnoma botni doim yoniq turadigan Android telefonda tekin ishlatish uchun.
Samsung Galaxy A12 (SM-A125F, 4 GB RAM, Android 12) uchun yozilgan, boshqa Android telefonlarda
ham ishlaydi.

Telefonda Linux muhiti (**Termux**) ishga tushiriladi. Uning ichida PostgreSQL bazasi va bot
ishlaydi. Telefon qo'ng'iroq qilish va internet tarqatish uchun ishlatilaverishi mumkin, bot bunga
xalaqit bermaydi.

> ⚠️ **Bitta token bilan faqat bitta bot ishlaydi.** Telefonda ishga tushirishdan oldin noutbukdagi
> botni to'xtating. Aks holda loglarda `Conflict: terminated by other getUpdates request` chiqadi.

---

## 0. Tayyorgarlik

- Telefon **doim zaryadlovchiga ulangan** va internetga ega bo'lsin.
- Telegram'da **@BotFather** → `/mybots` → botingiz → **API Token**. Tokenni nusxalab qo'ying.
- O'zingizning Telegram ID raqamingiz kerak bo'ladi. Bilmasangiz, **@userinfobot** ga `/start` yozing.

## 1. Ilovalarni o'rnatish

Play Market'dagi Termux **eskirgan**, uni o'rnatmang. Ikkala ilovani ham F-Droid'dan oling:

1. Telefon brauzerida **f-droid.org** saytini oching va **F-Droid** ilovasini yuklab o'rnating.
   Telefon "noma'lum manbadan o'rnatish"ga ruxsat so'rasa, brauzer uchun ruxsat bering.
2. F-Droid ichida qidiring va o'rnating:
   - **Termux**
   - **Termux:Boot**
3. **Termux:Boot** ilovasini **bir marta oching va yoping.** Shundan keyin u telefon yonganda
   botni ishga tushira oladi.

## 2. Samsung batareya sozlamalari (eng muhim qism)

Samsung fon ilovalarini qattiq o'chiradi. Bu sozlamalarsiz bot bir necha soatdan keyin to'xtab
qolishi mumkin.

1. **Sozlamalar → Ilovalar → Termux → Batareya → Cheklanmagan** (Unrestricted).
   **Termux:Boot** uchun ham xuddi shunday qiling.
2. **Sozlamalar → Batareya va qurilmaga xizmat → Batareya → Fondan foydalanish cheklovlari**:
   - **"Ishlatilmayotgan ilovalarni uxlatish"** ni **o'chiring**.
   - **"Hech qachon uxlamaydigan ilovalar"** ro'yxatiga **Termux** va **Termux:Boot** ni qo'shing.
3. **Batareya → Qo'shimcha sozlamalar → Batareyani himoya qilish** ni yoqing. Zaryad 85% da
   to'xtaydi va doim ulangan batareya shishib ketmaydi.
4. **Qurilmaga xizmat → Avtomatik optimallash → Avtomatik qayta yoqish**: yoqilgan qolsa ham
   bo'ladi, bot telefon yonganda o'zi ishga tushadi.

Menyu nomlari One UI versiyasiga qarab biroz farq qilishi mumkin.

## 3. O'rnatish (bitta buyruq)

Termux'ni oching va quyidagi qatorni yozing yoki nusxalab joylang (uzoq bosing → **Paste**),
keyin Enter bosing:

```bash
pkg install -y git && git clone https://github.com/OxunjonJabborov/qarzbot.git ~/qarzbot && bash ~/qarzbot/deploy/android/install.sh
```

Skript o'zi bajaradi:

1. Termux paketlarini yangilaydi.
2. PostgreSQL bazasini yaratadi.
3. **Bot tokenini** va **Telegram ID**ingizni so'raydi. Ularni joylab, Enter bosasiz.
4. Ubuntu muhitini va Python 3.12 ni o'rnatadi.
5. Telefon yonganda avtomatik ishga tushirishni sozlaydi.
6. Botni ishga tushiradi.

Bu jarayon **20–40 daqiqa** davom etadi, internet tezligiga bog'liq. Bu vaqtda Termux'ni
yopmang. Oxirida `Tayyor!` yozuvi chiqadi.

Agar boshida `repository` yoki `mirror` haqida xato chiqsa, `termux-change-repo` buyrug'ini yozib,
boshqa serverni tanlang va o'rnatish buyrug'ini qayta yozing. Skriptni qayta ishga tushirish xavfsiz:
bajarilgan qadamlar o'tkazib yuboriladi, ma'lumot o'chirilmaydi.

## 4. Tekshirish

1. Telegram'da botga `/start` yozing. Menyu chiqishi kerak.
2. Termux'da holatni ko'ring:
   ```bash
   bash ~/qarzbot/deploy/android/status.sh
   ```
3. **Telefonni o'chirib yoqing.** 1–2 daqiqadan keyin bot o'zi ishlay boshlashi kerak. Termux
   bildirishnomasi paydo bo'ladi.

## 5. Kundalik boshqaruv

| Nima qilish | Buyruq |
|---|---|
| Holatni ko'rish | `bash ~/qarzbot/deploy/android/status.sh` |
| Botni to'xtatish | `bash ~/qarzbot/deploy/android/stop.sh` |
| Hammasini to'xtatish (baza bilan) | `bash ~/qarzbot/deploy/android/stop.sh --all` |
| Ishga tushirish | `bash ~/qarzbot/deploy/android/start.sh` |
| GitHub'dan yangilash | `bash ~/qarzbot/deploy/android/update.sh` |
| Loglarni jonli ko'rish (chiqish: Ctrl+C) | `tail -f ~/qarzbot-logs/bot.log` |
| Hozir zaxira olish | `bash ~/qarzbot/deploy/android/backup.sh` |

Termux bildirishnomasini surib yopmang, bot shu orqali ishlab turadi.

Bot biror sabab bilan to'xtab qolsa, 15 soniyadan keyin o'zi qayta ishga tushadi.

## 6. Zaxira nusxa

- Har kuni soat **03:00** da baza nusxasi `~/qarzbot-backups/` papkasiga saqlanadi.
  Oxirgi **14 ta** nusxa qoladi, eskilari o'chiriladi.
- Nusxa sizga, ya'ni bot egasiga, **Telegram orqali fayl bo'lib keladi**. Telefon sinsa yoki
  yo'qolsa ham ma'lumot saqlanib qoladi.
- Nusxada barcha foydalanuvchilarning qarz yozuvlari bor. U faqat sizning Telegram chatingizga
  keladi, uni boshqalarga yubormang. Telegram'ga yubormaslik uchun `~/qarzbot/.env` faylida
  `BACKUP_TO_TELEGRAM=0` qiling (`nano ~/qarzbot/.env`, saqlash: Ctrl+O, Enter, chiqish: Ctrl+X).
  Keyin botni to'xtatib, qayta ishga tushiring.

### Zaxiradan tiklash

1. Telegram'dagi `.dump` faylini telefonning **Download** papkasiga saqlang.
2. Termux'da bir marta `termux-setup-storage` yozib, ruxsat bering.
3. Shu buyruqlarni yozing. Fayl nomini o'zingiznikiga almashtiring:
   ```bash
   bash ~/qarzbot/deploy/android/stop.sh
   pg_restore -U postgres -d qarzbot --clean --if-exists --no-owner --role=qarzbot ~/storage/downloads/qarzbot-2026-12-09_0300.dump
   bash ~/qarzbot/deploy/android/start.sh
   ```
   ⚠️ Tiklash bazadagi hozirgi ma'lumotni zaxiradagisi bilan almashtiradi.

## 7. Muammolar

| Belgi | Sabab va yechim |
|---|---|
| Bot bir necha soatda o'zi to'xtaydi | 2-bo'limdagi batareya sozlamalarini qayta tekshiring. Yordam bermasa, quyidagi "Android 12 cheklovi"ga qarang. |
| Logda `Conflict: terminated by other getUpdates` | Bot boshqa joyda ham ishlayapti (masalan, noutbukda). Uni to'xtating. |
| `status.sh` da PostgreSQL TO'XTAGAN | `bash ~/qarzbot/deploy/android/start.sh` yozing. Xato bo'lsa: `tail ~/qarzbot-logs/postgres.log`. |
| Logda tarmoq xatolari | Internet uzilgan. Ulanish qaytgach, bot o'zi davom etadi. |

### Android 12 cheklovi (faqat bot o'zi to'xtab qolaversa)

Android 12 fonda ishlayotgan Termux jarayonlarini ba'zan o'chiradi. Buni noutbuk orqali bir marta
o'chirib qo'yish mumkin:

1. Telefonda: **Sozlamalar → Telefon haqida → Dastur haqida → "Yig'ish raqami"** ni 7 marta
   bosing. Shunda **Dasturchi sozlamalari** yoqiladi. U yerda **USB orqali tuzatish (USB debugging)**
   ni yoqing.
2. Noutbukka Google'ning rasmiy **Android SDK Platform-Tools** dasturini o'rnating, telefonni USB
   bilan ulang va telefonda chiqqan ruxsatni tasdiqlang.
3. Noutbukda shu buyruqni bajaring:
   ```
   adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent; /system/bin/device_config put activity_manager max_phantom_processes 2147483647"
   ```
4. Telefonni qayta yoqing.

## 8. Cheklovlar

- Bu haqiqiy server emas. Telefon o'chsa, Termux yopilsa yoki internet uzilsa, bot ham to'xtaydi.
  Ma'lumotlar yo'qolmaydi: qayta yonganda bot navbatdagi xabarlarni yetkazadi.
- Bot kuniga taxminan 10 MB mobil internet ishlatadi, ya'ni oyiga ~300 MB.
- To'ldirilayotgan forma (masalan, yangi qarz kiritish) bot qayta ishga tushsa, boshidan
  boshlanadi.
- Ma'lumotlar telefonda, ya'ni O'zbekistonda saqlanadi.
