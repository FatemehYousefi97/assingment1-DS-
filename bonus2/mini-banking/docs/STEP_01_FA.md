# راهنمای عملی — Phase 2 / زیرمرحله اول

## هدف و حد و مرز

این بسته تنها بخش اول را کامل اجرا می‌کند: ساخت محیط Python، ایجاد تنظیمات شخصی، بررسی Packageها و SQLite و اجرای Unit Testهای محیط. فایل‌هایی که باید در مراحل ۲ تا ۱۰ تکمیل شوند از ابتدا در ساختار پوشه وجود دارند، ولی آگاهانه فعلاً پیاده‌سازی نشده‌اند.

## گام ۱: استخراج پروژه

فایل ZIP را Extract کن و پوشه `mini-banking` را در VS Code یا Terminal باز کن. دقت کن پوشه جاری همان پوشه‌ای باشد که `README.md` داخل آن قرار دارد.

**مک/لینوکس:** `pwd` و `ls`

**ویندوز پاورشل:** `Get-Location` و `Get-ChildItem`

## گام ۲: بررسی Python

**مک/لینوکس:** `python3 --version`

**ویندوز:** `py --version` یا `python --version`

نسخه 3.11 یا بالاتر لازم است. نیازی به نصب جداگانه socket, threading, sqlite3, json, logging, unittest نیست.

## گام ۳: ساخت محیط مجازی

**مک/لینوکس:**

```bash
python3 -m venv .venv
source .venv/bin/activate
python --version
```

**Windows PowerShell:**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
```

اگر نسخه 3.11 موجود نیست و 3.12 یا بالاتر داری، شماره دستور را تغییر بده. اگر Activation از طرف PowerShell ممنوع بود، مستقیماً `.\.venv\Scripts\python.exe -m scripts.initialize_project` را اجرا کن؛ این راه نیازی به تغییر Execution Policy ندارد.

**مفهوم:** venv بسته‌های Python را از پروژه‌های دیگر جدا می‌کند؛ VM ماشین مجازی جداگانه با IP مستقل است. برای تحویل نهایی باید Client و Server روی دو VM اجرا شوند.

## گام ۴: آماده کردن تنظیمات محلی

```bash
python -m scripts.initialize_project
```

باید دو فایل `config/server.env` و `config/client.env` ساخته شود. فایل‌های `*.example.env` الگوی داخل Git هستند. اجرای دوباره این دستور، فایل‌های موجود و محتوای حساب‌ها را حذف یا بازنویسی نمی‌کند.

مقادیر مهم: `SERVER_HOST=0.0.0.0` برای Bind سمت سرور؛ `SERVER_IP` باید هنگام استقرار، IP واقعی VM سرور باشد؛ `MAX_CLIENTS=5` نمونه است و بعداً برای BoundedSemaphore استفاده می‌شود.

**نکته:** فعلاً تنها ساختار تنظیمات و اعتبارسنجی پیاده‌سازی شده است. SQL یا Socket هنوز اجرا نمی‌شوند.

## گام ۵: بررسی محیط

```bash
python -m scripts.check_environment
```

خروجی مورد انتظار شامل ردیف‌های `[PASS]` و در پایان عبارت زیر است:

```
READY: Step 1 completed.
```

این آزمایش، SQLite درون حافظه را با `SELECT 1` بررسی می‌کند؛ فایل بانک ایجاد نمی‌کند.

## گام ۶: بررسی تنظیمات Client و Server

```bash
python -m server.main --check-config
python -m client.client --check-config
```

خروجی به ترتیب با `SERVER CONFIG OK` و `CLIENT CONFIG OK` شروع می‌شود. سرور در این مرحله Listening نمی‌کند؛ کلاینت هم اتصال TCP ایجاد نمی‌کند.

## گام ۷: اجرای تست‌ها

```bash
python -m unittest discover -s tests -v
```

همه تست‌ها باید OK شوند. این‌ها تست‌های محیط، تنظیمات، رفتار Initialization و CLI هستند. تست‌های ACID، Concurrency و Network در مراحل آینده نوشته خواهند شد.

## گام ۸: نکات کوییزی

- venv محیط وابستگی‌های Python است؛ VM یک سیستم‌عامل مستقل است.
- جداسازی ماژول‌های Network، Business Logic و Database اصل Separation of Concerns است.
- Threading و BoundedSemaphore به‌تنهایی ACID ایجاد نمی‌کنند؛ تراکنش‌های SQLite نیز لازم‌اند.
- TCP جریان بایت است؛ JSON Lines با `\n` مرز یک پیام را مشخص خواهد کرد.
- `0.0.0.0` آدرس Bind سرور است، نه مقصدی که Client به آن متصل می‌شود.

## پرسش‌های کوییز (پاسخ را خودت بده)

1. تفاوت venv و VM چیست؟
2. اگر همه منطق بانک را داخل فایل TCP Server قرار دهیم، چه مشکلی پیش می‌آید؟
3. آیا MAX_CLIENTS به‌تنهایی از Race Condition موجودی جلوگیری می‌کند؟ چرا؟

## نگاشت مسیر به PDF

فایل `docs/REQUIREMENTS_MAP_FA.md` نشان می‌دهد الزامات صفحات ۱ تا ۳ PDF در کدام مرحله پیاده‌سازی و تست خواهند شد.
