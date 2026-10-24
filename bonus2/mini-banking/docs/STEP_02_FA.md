# Phase 2 — زیرمرحله دوم: طراحی و پیاده‌سازی پایگاه داده SQLite

**مرجع:** Assignment 1: Mini Banking Transaction Server، صفحات ۱ و ۲ و طراحی مرجع Phase 1. پروژه فقط حساب‌ها و موجودی‌های ساختگی دارد.

## ۰. آنچه این مرحله انجام می‌دهد و انجام نمی‌دهد

در این زیرمرحله موتور ذخیره‌سازی SQLite واقعاً پیاده‌سازی شده است: ایجاد دیتابیس، دو جدول، تنظیم WAL و FULL، اتصال‌های مستقل، ثبت نسخه Schema، ذخیره حساب‌های اولیه و تست محدودیت‌ها و بقای داده. **سرور TCP، پردازش واقعی Balance/Deposit/Withdraw، ثبت نتیجه هر درخواست بانکی و جلوگیری از Retry تکراری، هنوز پیاده‌سازی نشده‌اند** (مراحل ۳ تا ۹).

نکته: تابع `immediate_transaction` اکنون برای بوت‌استرپ و تست‌های پایگاه داده وجود دارد؛ در زیرمرحله ۷ در منطق واقعی عملیات بانکی به کار می‌رود.

## ۱. مفاهیم به زبان ساده

- **Database / پایگاه داده:** محل مشترک و پایدار اطلاعات همه حساب‌ها. بر خلاف `dict` پایتون، با خروج سرور داده‌های `COMMIT` شده از بین نمی‌روند.
- **Table / جدول:** یک ساختار منظم برای رکوردها؛ هر ردیف حساب یا نتیجه یک عملیات است.
- **Primary Key:** کلید یکتای رکورد. `account_id` و `request_id` کلیدهای اصلی هستند.
- **Constraint:** قانون پایگاه داده مثل `CHECK (balance_units >= 0)` که جلوی داده نامعتبر را می‌گیرد.
- **Transaction:** چند دستور که به عنوان یک واحد اعمال می‌شوند؛ یا همه با `COMMIT` تثبیت می‌شوند یا با `ROLLBACK` برمی‌گردند.
- **WAL:** روش Journal در SQLite که به خواننده اجازه می‌دهد هنگام نوشتن یک Writer، نسخه تأییدشده داده را ببیند (همچنان در هر لحظه یک Writer فعال است).
- **synchronous=FULL:** درخواست همگام‌سازی قوی‌تر نوشتن‌های Commit شده با ذخیره‌سازی پایدار. جایگزین Backup یا ضمانت سالم ماندن دیسک خراب نیست.
- **BEGIN IMMEDIATE:** به جای اینکه ابتدا بخوانیم و بعد برای نوشتن رقابت کنیم، از شروع تراکنش رزرو نوشتن را می‌گیریم. کاربرد بانکی این الگو در مرحله ۷ تکمیل می‌شود.

## ۲. Schema

### accounts

| فیلد | نوع | شرط |
| --- | --- | --- |
| account_id | TEXT | PRIMARY KEY, NOT NULL, غیرخالی |
| balance_units | INTEGER | NOT NULL، صحیح و نامنفی |
| created_at | TEXT | NOT NULL، زمان UTC |
| updated_at | TEXT | NOT NULL، زمان UTC |

اولین بار سه حساب ساختگی `A1001=1000`، `A1002=500`، `A1003=0` ایجاد می‌شوند. مبلغ‌ها **واحد صحیح شبیه‌سازی‌شده** هستند، نه پول واقعی.

### operations

| فیلد | نوع | توضیح |
| --- | --- | --- |
| request_id | TEXT | PRIMARY KEY، کلید جلوگیری از ثبت تکراری در گام‌های آینده |
| account_id | TEXT | شناسه درخواست‌شده؛ ممکن است حساب ناموجود باشد |
| action | TEXT | deposit / withdraw |
| amount_units | INTEGER | مقدار صحیح و مثبت |
| status | TEXT | success / error |
| balance_before | INTEGER / NULL | موجودی پیش از عملیات |
| balance_after | INTEGER / NULL | موجودی پس از عملیات |
| error_code | TEXT / NULL | خطا مثل INSUFFICIENT_FUNDS |
| created_at | TEXT | زمان ثبت |

**چرا عملیات FK سخت‌گیرانه به accounts ندارد؟** مطابق طراحی Phase 1، امکان ثبت خطای عملیات روی حساب ناشناخته (`Z9999`) را می‌خواهیم. منطق ثبت واریز/برداشت موفق بعداً وجود واقعی حساب را بررسی می‌کند.

`request_id` تنها در صورت استفاده صحیح سرویس بانکی مانع اعمال دوباره عملیات می‌شود؛ صرف وجود ستون یکتا به‌تنهایی Idempotency را پیاده‌سازی نمی‌کند.

### نسخه‌بندی Schema

SQLite امکان ذخیره `PRAGMA user_version` را دارد. مقدار ۰ یعنی بوت‌استرپ انجام نشده، و مقدار ۱ یعنی ساخت جداول و ثبت حساب‌های اولیه در یک تراکنش با موفقیت انجام شده‌اند. اجرای دوباره با نسخه ۱ **حساب‌ها را seed نمی‌کند**. نسخه بالاتر از ۱ فعلاً نیازمند مهاجرت و خطا است، نه تغییر خودکار دیتابیس.

## ۳. چگونه فایل به‌روزرسانی را بدون از دست‌دادن محیط فعلی جایگزین کنیم؟

بهتر است از فایل **PATCH** استفاده کنی: آن را در پوشه `mini-banking` استخراج کن یا از داخل Terminal همان پوشه دستور زیر را بزن:

```bash
unzip -o /path/to/mini-banking-phase2-step2-PATCH.zip
```

در این PATCH فقط فایل‌های کد و مستندات این مرحله موجودند؛ پوشه `.venv`، فایل‌های `config/server.env` و `config/client.env` و دیتابیس کاربر داخل آن نیستند.

نسخه **FULL** هم برای کسی که پروژه را از ابتدا Extract می‌کند آماده است. برای نسخه FULL در پروژه تازه، ابتدا `python -m scripts.initialize_project` را اجرا کن.

## ۴. اجرای گام‌به‌گام روی macOS

ترمینال VS Code را داخل پوشه `mini-banking` باز کن و از محیط Python قبلی استفاده کن:

```bash
source .venv/bin/activate
python --version
```

**گام ۱.** مطمئن شو فایل ماژول جدید وجود دارد:

```bash
ls -l server/database.py scripts/seed_database.py tests/test_database.py
```

**گام ۲.** ساخت پایگاه داده و داده‌های اولیه (برای بار اول):

```bash
python -m scripts.seed_database
```

خروجی مورد انتظار (اولین اجرا):

```text
[CREATED] Schema v1 + 3 fictional accounts
Schema version: 1
journal_mode=wal synchronous=2 (FULL=2) busy_timeout=5000ms
Table: accounts | Table: operations
  A1001: 1000
  A1002: 500
  A1003: 0
Total accounts: 3
Stored financial operations: 0
```

**گام ۳.** اجرای دوباره همان دستور:

```bash
python -m scripts.seed_database
```

باید `[PRESERVED] Existing schema and balances (not reseeded)` ببینی. اجرای مجدد نباید حتی اگر یک موجودی بعداً تغییر کرد، آن را بازنشانی کند.

**گام ۴.** فقط نمایش داده‌های بانک (بدون ایجاد یا تغییر):

```bash
python -m scripts.seed_database --show
```

**گام ۵.** تمام تست‌ها:

```bash
python -m unittest discover -s tests -v
```

در نسخه کنونی: **۳۵ تست** (۱۸ تست قبلی + ۱۷ تست SQLite) باید `OK` شوند. تست‌های دیتابیس از فایل‌های *موقت* مستقل استفاده می‌کنند و به `data/bank.db` واقعی دست نمی‌زنند.

## ۵. قطعات کلیدی کد

در `server/database.py`:

```python
conn = sqlite3.connect(
    settings.db_path,
    timeout=settings.db_busy_timeout_ms / 1000,
    isolation_level=None,
    check_same_thread=True,
)
conn.execute("PRAGMA synchronous = FULL")
```

`check_same_thread=True`: اتصال متعلق به همان Thread سازنده است؛ هر Worker اتصال مستقل می‌گیرد.

```python
conn.execute("BEGIN IMMEDIATE")
try:
    # SQL changes
    conn.commit()
except BaseException:
    if conn.in_transaction:
        conn.rollback()
    raise
```

این الگوی عمومی در `immediate_transaction` نوشته شده است. **برای عملیات واریز و برداشت آینده**، بررسی Request ID و موجودی، UPDATE و INSERT عملیات باید همگی در *یک* بلوک این تراکنش قرار گیرند؛ ارسال پاسخ موفق باید پس از خروج موفق از آن باشد.

## ۶. تست‌های مهم

- بازکردن DB قبل از initialize رد می‌شود، بدون اینکه بانک بی‌صدا ساخته شود.
- جدول‌ها و سه حساب اولیه واقعاً ساخته می‌شوند.
- WAL و FULL و timeout در اتصال بررسی می‌شوند.
- `CHECK` جلوی موجودی منفی و اعشاری را می‌گیرد.
- `request_id` تکراری و `amount_units=0` در جدول عملیات رد می‌شوند.
- Exception تزریق‌شده بعد از UPDATE و INSERT در `operations` و پیش از COMMIT باعث Rollback هر دو تغییر می‌شود.
- یک UPDATE در تراکنش موفق بعد از بستن و باز کردن اتصال دیده می‌شود.
- اجرای دوباره bootstrap موجودی تغییرکرده را بازنشانی نمی‌کند.

این تست‌ها اثبات کل ACID سیستم Client-Server نیستند؛ برای اثبات Isolation تحت Concurrency و Durability در crash/kill واقعی، در مراحل ۷ و ۱۰ آزمایش شبکه‌ای و Crash Recovery انجام می‌دهیم.

## ۷. سه سؤال آموزشی (فعلاً برای خودت پاسخ بده)

۱. چرا `accounts` و `operations` جدا هستند و چرا `request_id` باید یکتا باشد؟

۲. فرق `COMMIT` با `ROLLBACK` چیست؟ در صورت Exception بعد از `UPDATE` و قبل از `COMMIT` چه انتظاری داریم؟

۳. اگر دو Thread بخواهند به یک فایل `bank.db` دسترسی داشته باشند، چرا اتصال SQLite مستقل برای هر Worker می‌سازیم و `BEGIN IMMEDIATE` چه نقشی خواهد داشت؟

## ۸. مراحل بعد

- مرحله ۳: TCP Listener؛ مرحله ۴: Threading و BoundedSemaphore.
- مرحله ۵: JSON Lines و Validation.
- مرحله ۶: منطق `balance/deposit/withdraw` و مرحله ۷: تراکنش‌های صحیح تغییر موجودی همراه ثبت نتیجه و Idempotency.
- مرحله ۸: Error Handling؛ مرحله ۹: Logging؛ مرحله ۱۰: تست end-to-end و نمایش دو VM.

در این زیرمرحله فقط ابتدا اجرای دستور Seed، خروجی و سپس اجرای تست‌ها را تأیید کن. بدون تأیید وارد مرحله ۳ نمی‌شویم.
