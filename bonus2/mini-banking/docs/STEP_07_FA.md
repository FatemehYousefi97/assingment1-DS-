# Phase 2 — زیرمرحله هفتم: آزمون ACID، Isolation و بازیابی پس از قطع فرایند

**پیش‌نیاز:** مراحل ۱ تا ۶ انجام شده‌اند. پس از آزمایش واقعی مرحله ششم، ماندهٔ حساب نمایشی `A1003` به `30` رسیده است.

## هدف و مرز زیرمرحله

در مرحله ۶، عملیات واریز، برداشت و ثبت نتیجه در SQLite به‌صورت اتمیک پیاده شد.
در مرحله ۷ تضمین‌ها را با **تست‌های قابل تکرار، آزمایش رقابت چند Client، قطع ناگهانی فرایند و حسابرسی تاریخچه** بررسی می‌کنیم.
این مرحله روی فایل اصلی `data/bank.db` تراکنش آزمایشی جدیدی ایجاد نمی‌کند. پروب ACID، دیتابیس اصلی را فقط می‌خواند؛ تمام نوشتن‌ها و توقف‌های ناگهانی در فایل‌های موقت انجام می‌شوند.

## ACID در معماری فعلی

| ویژگی | پیاده‌سازی و شواهد آزمایش |
| --- | --- |
| Atomicity | `BEGIN IMMEDIATE`، `COMMIT` یا `ROLLBACK`؛ در تست، فرایند کودک قبل از commit متوقف می‌شود و نه حساب تغییر می‌کند نه ردیف عملیات باقی می‌ماند. |
| Consistency | قیود `CHECK` برای جلوگیری از ماندهٔ منفی؛ کنترل حساب و مبلغ؛ ابزار `audit_seeded_bank` مجموع اثر عملیات موفق را با ماندهٔ فعلی مقایسه می‌کند. |
| Isolation | SQLite یک Writer در هر لحظه، استفاده از connection جداگانه برای هر Thread، WAL برای خواندن snapshot، تست ۱۲۰ واریز و ۲۴ برداشت هم‌زمان. |
| Durability | پس از COMMIT و سپس خاتمه فوری فرایند کودک با `os._exit`، مانده و `request_id` از اتصال تازه خوانده می‌شوند؛ WAL و `synchronous=FULL` تنظیم شده‌اند. |

> توجه: `os._exit` شبیه‌سازی **مرگ فرایند** است، نه قطع فیزیکی برق یا آزمون سلامت دیسک. `FULL` دوام داده را مشروط به تضمین‌های فایل‌سیستم/سخت‌افزار می‌کند.

### مسیر تراکنش واریز/برداشت

```text
TCP request -> UTF-8/JSON validation
            -> connection اختصاصی Worker به SQLite
            -> BEGIN IMMEDIATE (قفل نویسنده)
            -> بررسی request_id از جدول operations
            -> بررسی حساب، مانده، محدودیت‌ها
            -> UPDATE accounts
            -> INSERT operations (در همان تراکنش)
            -> COMMIT
            -> پاسخ JSON به Client
```

اگر قبل از `COMMIT` استثنا یا مرگ فرایند رخ دهد، تراکنش کامل نشده و بازیابی، تغییرات ثبت‌نشده را اعمال نمی‌کند. اگر پاسخ شبکه پس از `COMMIT` به Client نرسد، تکرار همان `request_id` نتیجهٔ از پیش ثبت‌شده را بازمی‌گرداند؛ پول دوباره واریز/برداشت نمی‌شود.

## فایل‌های مرحله جدید

- `server/transaction_audit.py`: حسابرسی **صرفاً خواندنی** تاریخچه سه حساب نمونه که با seed اولیه ساخته شدند. فقط این سه حساب را پوشش می‌دهد؛ اگر مستقیماً با SQL مانده‌ها را ویرایش کرده باشید، مغایرت گزارش می‌کند.
- `tests/test_transactions.py`: تست فشار، قفل Writer، WAL snapshot، بررسی غلط‌های حسابرسی و Rollback.
- `tests/test_recovery.py`: تست توقف ناگهانی فرایند کودک پیش/پس از Commit و بازکردن مجدد DB.
- `tests/test_acid_network.py`: تست چند درخواست TCP هم‌زمان به سرور تستی روی loopback و دیتابیس موقت.
- `scripts/acid_probe.py`: ۸ تست نمایشی منتخب و حسابرسی بدون تغییر اطلاعات اصلی.

## نصب مرحله‌به‌مرحله — فقط در محیط خودت

### ۱. توقف نسخه ششم

در ترمینال VS Code که `[STEP 6] TCP listening` را نشان می‌دهد `Ctrl+C` بزن و منتظر `[STEP 6] Server stopped.` بمان.

### ۲. نصب PATCH روی MacBook

داخل ترمینال **محلی مک** که prompt آن `Fatima@Fatemehs-MacBook-Air mini-banking %` است و `.venv` فعال دارد:

```bash
unzip -o "$HOME/Downloads/mini-banking-phase2-step7-PATCH.zip" -d .
python -m unittest discover -s tests -v
```

**انتظار:** `Ran 110 tests ... OK`. دیتابیس macOS نیز در این تست‌ها تغییر نمی‌کند.

### ۳. انتقال به Ubuntu Server

همان ترمینال مک، از پوشهٔ ریشهٔ `mini-banking`:

```bash
rsync -av \
  --exclude='.venv/' \
  --exclude='data/' \
  --exclude='logs/' \
  --exclude='*.zip' \
  --exclude='__pycache__/' \
  --exclude='*.pyc' \
  --exclude='.git/' \
  --exclude='.DS_Store' \
  --exclude='config/server.env' \
  --exclude='config/client.env' \
  ./ fatemeh@172.20.10.3:/home/fatemeh/mini-banking/
```

سپس در همان ترمینال مک، تست‌ها را روی Linux اجرا کن:

```bash
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m unittest discover -s tests -v'
```

**انتظار:** `Ran 110 tests ... OK`.

### ۴. اجرای پروب ACID روی Ubuntu Server

این فرمان را در ترمینال محلی مک وارد کن؛ فرمان داخل SSH روی Ubuntu Server اجرا می‌شود:

```bash
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.acid_probe'
```

ابتدا حسابرسی **READ-ONLY** دیتابیس فعلی چاپ می‌شود و باید ماندهٔ `A1003=30` را نشان دهد (اگر پس از مرحله ششم هیچ تراکنش جدیدی روی آن انجام نشده باشد). سپس خروجی شامل این قسمت خواهد بود:

```text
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

اگر هنوز بانک اصلی آماده نشده است، می‌توان فقط آزمایش‌های ایزوله را اجرا کرد:

```bash
python -m scripts.acid_probe --skip-live-audit
```

### ۵. راه‌اندازی نسخه هفتم سرور

بعد از تأیید نتایج روی Ubuntu، از VS Code ترمینال جداگانه‌ای باز کن:

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m server.main'
```

خروجی مورد انتظار: `[STEP 7] Banking operations enabled` و `[STEP 7] TCP listening on 0.0.0.0:5000 (threaded; max_clients=5)`.

در Ubuntu Client می‌توان درخواست **صرفاً موجودی** فرستاد؛ موجودی با `balance` تغییر نمی‌کند. آزمون واریز/برداشت مرحله ششم قبلاً از ماشین مستقل Client انجام شده است.

## تست‌ها چه چیزی را ثابت نمی‌کنند؟

- شبیه‌سازی `os._exit` معادل قطعی اثبات مقاومت در برابر قطعی برق/خرابی سخت‌افزار نیست.
- SQLite WAL روی **یک** سرور، replication، failover خودکار و حل split-brain را پیاده‌سازی نمی‌کند (Bonusهای اختیاری).
- فایل دیتابیس را در هنگام اجرای سرور بدون طرح بکاپ سازگار با WAL به VM دیگری کپی نکن.
- تراکنش‌های مالی روی مسیر ذخیره‌سازی واحد اتمیک‌اند؛ محدودیت `BoundedSemaphore` جداگانه تعداد Connectionهای فعال را کنترل می‌کند.
- حسابرسی موجود فعلاً فقط برای همان سه حساب seed شده تعریف شده است و ابزار عمومی حسابداری برای واردکردن مانده‌های دستی نیست.

## سه سؤال پیشنهادی کوییز

۱. چرا `BEGIN IMMEDIATE` به جلوگیری از Lost Update در چند Thread کمک می‌کند و در مقابل از تعداد Readerها جلوگیری نمی‌کند؟
۲. اگر سرور پس از `COMMIT` ولی پیش از ارسال پاسخ خاموش شود، نقش `request_id` در درخواست تکراری چیست؟
۳. تفاوت Atomicity و Durability چیست و چرا قطع فرایند قبل/بعد از `COMMIT` نتایج متفاوتی می‌دهد؟
