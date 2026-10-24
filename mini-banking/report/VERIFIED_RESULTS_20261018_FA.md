# شواهد تأییدشدهٔ اجرای نهایی — ۱۸ اکتبر ۲۰۲۶

این فایل پس از دریافت خروجی‌های واقعی دانشجو از MacBook، Ubuntu Server و Ubuntu Client تنظیم شده است. خروجی‌های زیر *خروجی واقعی گزارش‌شده در گفتگو* هستند، نه بازسازی ساختگی. فیلم صفحه هنوز دریافت یا ضبط نشده است.

## تست‌های خودکار

| محیط | دستور | نتیجه گزارش‌شده |
|---|---|---|
| MacBook، VS Code Terminal | `python -m unittest discover -s tests -v` | `Ran 155 tests in 13.907s` سپس `OK` |
| Ubuntu Server از راه SSH | `.venv/bin/python -m unittest discover -s tests -v` | `Ran 155 tests in 12.910s` سپس `OK` |

هر هشت تست جدید مرحله ۱۰ همراه با ۱۴۷ تست قبلی با موفقیت انجام شدند.

## اجرای واقعی TCP از Ubuntu Client به Ubuntu Server

سرور اختصاصی Demo با دستور `python -m scripts.final_demo_server --reset` روی TCP 5000 و فایل `data/presentation_demo_bank.db` راه‌اندازی شد. سپس دستور Client زیر اجرا شد:

`python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --run-transactions`

خلاصهٔ عین خروجی‌های گزارش‌شده:

```
PASS [demo-only server proof]: isolated presentation database confirmed
PASS [initial balances]: {'A1001': 1000, 'A1002': 500, 'A1003': 0}
PASS [invalid JSON]: INVALID_JSON (server remains online)
PASS [deposit 200]: A1003 0 -> 200
PASS [exact same request_id]: replayed=True, only one deposit
PASS [request_id conflict]: different amount rejected
PASS [withdraw 50]: A1003 200 -> 150
PASS [insufficient funds]: rejected, balance still 150
PASS [concurrent deposits]: 12 independent TCP requests, 4 workers
PASS [final balances]: {'A1001': 1000, 'A1002': 500, 'A1003': 162}
PASS: full two-VM banking presentation completed; demo bank only
```

## Restart و Durability / Idempotency

سرور Demo با Ctrl+C متوقف شد؛ سپس با `--resume` (بدون reset) بالا آمد. دستور:

`python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --verify-restart`

خروجی:

```
PASS [demo-only server proof]: isolated presentation database confirmed
PASS [after-restart balances]: {'A1001': 1000, 'A1002': 500, 'A1003': 162}
PASS [durability + idempotency]: committed data and request IDs survived restart
PASS: restart verification completed; persisted replay made no new ledger entry
```

## حسابرسی دیتابیس Demo و اصلی

`python -m scripts.final_demo_report` در Ubuntu Server:

```
PASS [SQLite + ledger continuity]: demo transaction history verified
PASS [three demo account balances]: {'A1001': 1000, 'A1002': 500, 'A1003': 162}
PASS [demo proof]: correct isolated presentation DB
READ-ONLY: production bank.db untouched by this report
```

پس از توقف Demo، حسابرسی اصلی `python -m scripts.acid_probe`:

```
PASS [live READ-ONLY audit]: balances={'A1001': 1000, 'A1002': 500, 'A1003': 30}, success=2, business_errors=1
PASS [Atomic rollback]
PASS [Isolation and writer lock]
PASS [Concurrent 120 deposits]
PASS [Concurrent 24 withdrawals]
PASS [Idempotent simultaneous retry]
PASS [Crash before commit]
PASS [Crash after commit and safe replay]
PASS [TCP parallel transactions]
PASS: 8/8 isolated ACID demonstrations; live bank unchanged
```

در انتها `server.main` دوباره روی Ubuntu Server اجرا شد؛ پیام Listener با پورت ۵۰۰۰ و `max_clients=5` مشاهده شد.

## مرز ادعا

- آزمایش‌های Restart و crash شبیه‌سازی خرابی نرم‌افزاری بودند و معادل تست فیزیکی قطع برق نیستند.
- ساختار آموزشی فعلی فاقد TLS و احراز هویت است و نسخهٔ بانکی تولیدی محسوب نمی‌شود.
- قابلیت‌های اختیاری Replication، Leader Election و Split-Brain پیاده‌سازی نشده‌اند.
- **ویدئوی ضبط‌شده هنوز جزو بسته ZIP نیست و باید جداگانه توسط دانشجو ساخته شود.**
