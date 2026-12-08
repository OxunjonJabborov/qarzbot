# Biznes qoidalari

Bu hujjat kodda (`src/qarzbot/services.py`) amalda ishlayotgan qoidalarni tavsiflaydi.
Har bir qoida testlar bilan tekshiriladi (`tests/`).

## Asosiy tamoyil

Qarz faqat **ikkala tomon rozi bo'lgandan keyin** kuchga kiradi. Bitta odam yozgan narsa
balansga ham, eslatmalarga ham ta'sir qilmaydi.

## A'zolik

- Bot **yopiq**. A'zo bo'lishning ikki yo'li bor:
  1. Bot egasining bir martalik taklif havolasi (`/invite`, 48 soat amal qiladi).
  2. Kimdir shu odamni qarz tomoni sifatida tanlagan va qarz hali ochiq. Odam /start bosganda
     a'zo bo'ladi. Bog'lanish Telegram ID orqali bo'ladi, uni soxtalashtirib bo'lmaydi.
- Hammaga ochiq rejim **hali yoqilmagan**: egasi avval huquqiy talablarni o'rganmoqchi.
- Faolsizlantirilgan a'zo hech narsa qila olmaydi, lekin uning moliyaviy tarixi saqlanib qoladi.

## Odamni tanlash va maxfiylik

- Odam Telegramning o'z kontakt tanlagichi bilan tanlanadi. Botga faqat Telegram ID va ism
  keladi. **Telefon raqami so'ralmaydi va saqlanmaydi.**
- Tanlovchi odamga o'z nomini berishi mumkin (masalan, «Shahriyor do'stim»). Bu nom **faqat
  tanlovchiga** ko'rinadi.
- A'zolar ro'yxati ham, qidiruv ham yo'q. Har kim faqat o'zi bilan qarz munosabatida bo'lgan
  odamlarni ko'radi. Qarzni faqat o'z kontaktiga yozish mumkin; soxta tugma bilan begona
  ID yuborilsa, rad etiladi.
- Botga hali kirmagan odamga bot hech qachon yozmaydi. Yaratuvchi unga havolani o'zi yuboradi.

## Qarz holatlari

```
PENDING ──tasdiqlash──▶ ACTIVE ──to'liq to'landi──▶ COMPLETED
   │  └─boshqa summa─▶ DISPUTED ──yaratuvchi qabul qildi──▶ ACTIVE
   │                       └──yaratuvchi rad etdi (sabab)──▶ REJECTED
   ├──rad etish (sabab)──▶ REJECTED
   └──yaratuvchi bekor qildi──▶ CANCELLED      (DISPUTED dan ham)
ACTIVE ──kreditor kechib yubordi──▶ FORGIVEN
```

| Amal | Kim qila oladi | Shart |
|---|---|---|
| Tasdiqlash / rad etish / boshqa summa | Ikkinchi tomon (yaratuvchi emas) | `PENDING` |
| Rad etish | — | **Sabab majburiy** (3–500 belgi) |
| Qarshi taklifni qabul qilish yoki rad etish | Yaratuvchi | `DISPUTED`, rad etish sababi majburiy |
| Bekor qilish | Yaratuvchi | `PENDING` yoki `DISPUTED` |
| Kechib yuborish | Faqat kreditor | `ACTIVE`; kutilayotgan to'lovlar va tuzatishlar bekor bo'ladi |
| Summani tuzatish | Istalgan tomon so'raydi, **ikkinchisi tasdiqlaydi** | `ACTIVE`, bir vaqtda bittadan ortiq emas, yangi summa to'langan va kutilayotgan to'lovlardan kam emas |

- Tasdiqlangan qarzni **hech kim bir tomonlama o'chira olmaydi**. Hech narsa bazadan
  o'chirilmaydi: rad etilgan, bekor qilingan va kechilgan qarzlar tarixda qoladi.
- Dastlab so'ralgan summa (`original_amount`) hech qachon o'zgarmaydi. Barcha takliflar va
  tuzatishlar `debt_proposals` jadvalida saqlanadi.
- Bir xil tomonlar, summa va valyuta bilan ikkinchi ochiq qarz rad etiladi. ⚠️ Bu qoida
  hali muhokamada.

## To'lovlar

- To'lovni qarzning istalgan tomoni yozadi, **ikkinchi tomon tasdiqlaydi**. Qoldiq faqat
  tasdiqdan keyin kamayadi.
- Tasdiqlangan va kutilayotgan to'lovlar yig'indisi qarz summasidan oshmaydi. Parallel
  so'rovlar qator qulfi bilan navbatga qo'yiladi.
- Qoldiq 0 bo'lganda qarz avtomatik `COMPLETED` bo'ladi.

## Eslatmalar

- Interval har safar tasodifiy tanlanadi: 2, 3 yoki 4 kun, 1 yoki 2 hafta, 1 yoki 2 kalendar oy.
- Faqat qarzdorga va faqat `ACTIVE` qarzlar bo'yicha yuboriladi. Qisman to'lovdan keyin ham davom etadi.
- Qarzdor o'z sozlamalarida eslatmalarni o'chirishi mumkin. ⚠️ Kreditor uchun eslatmani
  to'xtatish qoidasi hali hal qilinmagan.
- Kreditor qo'lda eslatma yuborishi mumkin, bir qarz bo'yicha kuniga bir marta.
- Botni bloklagan odamga xabar qayta-qayta yuborilmaydi.

## Hali hal qilinmagan

- Javobsiz so'rovlarning muddati (avtomatik `EXPIRED` bo'lsinmi?).
- Bir xil summali ikkinchi qarz qoidasi.
- Eslatmani kim to'xtata oladi.
- Hammaga ochiq rejim va unga oid huquqiy talablar (shaxsga doir ma'lumotlarni saqlash joyi).
