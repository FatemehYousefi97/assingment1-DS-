# مرحله ۱۰ — اجرای نهایی دو ماشین مجازی و آماده‌سازی تحویل

**پروژه:** Assignment 1 — Mini Banking Transaction Server  
**پلتفرم:** Ubuntu Server + Ubuntu Client در VMware Fusion؛ مدیریت ترمینال از MacBook / VS Code  
**پروتکل:** UTF-8 JSON Lines روی TCP / پورت ۵۰۰۰

## چرا دیتابیس Demo مستقل است؟

پایگاه داده اصلی سرور `data/bank.db` شامل داده‌های مراحل قبل است (در آخرین تأیید، موجودی `A1003=30`). برای ضبط ویدئو نباید آن را reset کنیم. فایل `scripts/final_demo_server.py` **همان کلاس واقعی TCP/Threading/SQLite** را با تنظیمات مستقل راه‌اندازی می‌کند:

| نقش | دیتابیس SQLite | فایل لاگ |
|---|---|---|
| سرور اصلی | `data/bank.db` | `logs/server.jsonl` |
| سرور نمایشی | `data/presentation_demo_bank.db` | `logs/presentation_demo.jsonl` |

برای اطمینان بیشتر، Demo یک حساب نشانه با نام `DEMO_STEP10_PROOF` دارد. Client قبل از هر تراکنش موفق باید موجودی عددی `271828` برای آن حساب را از **همان سرور** بخواند؛ وگرنه فوراً متوقف می‌شود. سرور نمایشی و اصلی نباید هم‌زمان روی پورت ۵۰۰۰ اجرا شوند. هیچ فایل تنظیمات خصوصی تغییر داده نمی‌شود.

## اجرای مرحله‌به‌مرحله: Mac Terminal و دو Ubuntu VM

**قبل از اجرای دستورهای عملی، مرحله ۱۰ PATCH را روی Mac نصب و تمام ۱۵۵ تست را در Mac و Ubuntu بررسی کنید.** برای هر بلوک یک ترمینال مشخص است.

۱. **Mac VS Code، ترمینال Server قبلی:** به ترمینال `[STEP 9] TCP listening ...` بروید؛ `Ctrl+C` بزنید و خروجی `[STEP 9] Server stopped.` را ببینید.

۲. **Mac VS Code، ترمینال جدید Server:** اجرای کاملاً تازه فقط برای **شروع فیلم**:

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.final_demo_server --reset'
```

بعد از `[STEP 10] ISOLATED presentation server` و `[STEP 9] TCP listening on 0.0.0.0:5000` ترمینال را باز بگذارید. برچسب STEP 9 در Listener طبیعی است چون کد مشترک مرحله ۹ استفاده می‌شود.

۳. **Mac VS Code، ترمینال دیگر:** اتصال به **Ubuntu Client**:

```bash
ssh fatemeh@172.16.119.137
```

۴. **داخل Ubuntu Client (`fatemeh@client:~$`)** فقط یک بار فایل Client نهایی را کپی کنید:

```bash
scp fatemeh@172.20.10.3:/home/fatemeh/mini-banking/scripts/final_demo_client.py ~/final_demo_client.py
```

۵. **داخل Ubuntu Client** اجرای عملیات واقعی فقط روی بانک نمایشی:

```bash
python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --run-transactions
```

باید خروجی `PASS: full two-VM banking presentation completed; demo bank only` ظاهر شود؛ در صورت FAIL ویدئو را موفق تلقی نکنید.

۶. **داخل Ubuntu Client** بررسی دفترکل و SQLite در سرور، بدون واریز یا برداشت:

```bash
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.final_demo_report'
```

نتیجه مورد انتظار: `PASS [SQLite + ledger continuity]` و موجودی سه حساب `1000,500,162`. انتظار می‌رود ۱۴ تراکنش موفق، یک برداشت ردشده و فقط ۱۵ رکورد ledger وجود داشته باشد؛ درخواست‌های تکراری نباید رکورد جدید بسازند.

۷. **Mac VS Code، ترمینال Demo Server:** `Ctrl+C`؛ پیام توقف را مشاهده کنید.

۸. **Mac VS Code، همان ترمینال Server:** **بدون reset** دوباره متصل شوید:

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.final_demo_server --resume'
```

۹. **داخل Ubuntu Client** بررسی پایداری اطلاعات پس از توقف/راه‌اندازی مجدد:

```bash
python3 ~/final_demo_client.py --host 172.20.10.3 --port 5000 --verify-restart
```

خروجی باید `PASS [durability + idempotency]` باشد. بازپخش Request قدیمی، نتیجه ثبت‌شده را می‌دهد ولی موجودی جاری همچنان `162` می‌ماند.

۱۰. برای پایان ارائه، Demo Server را با `Ctrl+C` متوقف کنید. سپس اگر به سرور اصلی نیاز دارید آن را دوباره با دستور قدیمی اجرا کنید:

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m server.main'
```

## اعداد مورد انتظار Demo

| آزمون | قبل | بعد | توضیح |
|---|---:|---:|---|
| A1003 نخستین Balance | — | 0 | فقط خواندن |
| Deposit 200 | 0 | 200 | تراکنش واقعی SQLite |
| تکرار همان request_id | 200 | 200 | Idempotency؛ پاسخ replayed=True |
| همان request_id با مبلغ متفاوت | 200 | 200 | REQUEST_ID_CONFLICT |
| Withdraw 50 | 200 | 150 | تراکنش واقعی SQLite |
| برداشت 999 | 150 | 150 | INSUFFICIENT_FUNDS |
| ۱۲ واریز هم‌زمان × ۱ | 150 | 162 | ۴ Worker از Client؛ Thread/SQLite مستقل در Server |
| Restart/Resume | 162 | 162 | Durability |

حساب‌های A1001 و A1002 به ترتیب برابر ۱۰۰۰ و ۵۰۰ باقی می‌مانند. حساب `DEMO_STEP10_PROOF` فقط برای اثبات اتصال به سرور نمایشی است و بخشی از سه حساب بانکی اصلی تکلیف نیست.

## قواعد ایمنی و تکرار ضبط

- **فقط** از `--reset` زمانی استفاده کنید که Demo Server کاملاً متوقف شده باشد؛ دستور فقط فایل‌های SQLite مختص Demo را بازنشانی می‌کند.
- `--resume` برای بررسی دوام داده‌هاست؛ برخلاف `--reset` هیچ موجودی‌ای را به صفر برنمی‌گرداند.
- `--run-transactions` بعد از اجرای کامل، بدون `--reset` باید شکست بخورد (به‌منظور جلوگیری از اجرای مجدد تصادفی).
- اگر فایل Client روی Ubuntu Client از قبل وجود دارد، برای اطمینان از آخرین نسخه همان دستور `scp` را تکرار کنید.
- Demo Server و `server.main` هم‌زمان روی پورت ۵۰۰۰ قابل اجرا نیستند.
- `scripts.acid_probe` و `scripts.operational_report` برای **بانک اصلی** طراحی شده‌اند؛ برای دیتابیس Demo که حساب نشانه اضافی دارد از `scripts.final_demo_report` استفاده کنید.
- اگر اتصال قطع شد یا Server ناگهان بسته شد، با `--resume` و `--verify-restart` وضعیت واقعی را بررسی کنید؛ **بدون چک نتیجه، یک request_id جدید برای عملیات احتمالی Commitشده نسازید**.

## مفهوم‌های کوییز

1. **Client–Server:** Client درخواست JSON را با TCP می‌فرستد؛ Server عملیات را پردازش می‌کند و پاسخ JSON Lines می‌دهد.
2. **Concurrency:** چند Thread مستقل، روی دیتابیس SQLite مشترک با Connection اختصاصی کار می‌کنند.
3. **Atomicity:** UPDATE موجودی و INSERT دفترکل با BEGIN IMMEDIATE/COMMIT یک تراکنش‌اند.
4. **Isolation:** قفل writer و snapshotهای WAL مانع Lost Update در آزمون‌های اجراشده شدند.
5. **Durability:** پس از COMMIT و Restart، موجودی و نتایج ثبت‌شده باقی می‌مانند.
6. **Idempotency:** تکرار همان request_id یک واریز/برداشت تازه ایجاد نمی‌کند.
7. **SERVER_BUSY:** وقتی ۵ Client فعال ظرفیت را پر کردند، درخواست‌های اضافه رد و در سمت Client با تأخیر محدود و همان request_id تکرار می‌شوند.
8. **Logging:** JSONL برای رویدادهای عملیاتی است، نه دفترکل مالی؛ فایل‌ها محدود به ۱MiB و ۳ نسخهٔ پشتیبان‌اند.

## محدودیت‌ها

این پروژه یک شبیه‌سازی آموزشی در شبکه آزمایشگاهی است و احراز هویت/TLS ندارد؛ برای استفاده بانکی واقعی مناسب نیست. سناریوهای قطع فرایند و Restart تست شده‌اند، نه قطع واقعی برق. امکانات Bonus مانند Leader Election، Backup Server و Split-Brain Detection هنوز پیاده‌سازی نشده‌اند.
