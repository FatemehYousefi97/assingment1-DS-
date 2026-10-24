# Phase 2 — زیرمرحله چهارم: Threading و BoundedSemaphore

## هدف آموزشی

در زیرمرحله سوم سرور تنها یک Client را در هر لحظه پردازش می‌کرد. در این مرحله
برای هر اتصال پذیرفته‌شده یک Worker Thread ایجاد می‌کنیم؛ ولی تعداد کلاینت‌های
فعال باید از `MAX_CLIENTS` که از `config/server.env` خوانده می‌شود بیشتر نشود.

**محدوده:** فقط Concurrency لایه شبکه. هنوز `balance/deposit/withdraw` اجرا
نمی‌شوند؛ پیام کامل پاسخ `NOT_IMPLEMENTED` دریافت می‌کند. تضمین نهایی ACID
موجودی حساب‌ها در مرحله ۷ انجام می‌شود.

## مفهوم‌ها

- **Thread:** مسیر اجرایی جداگانه داخل همان Process. این پروژه غالباً I/O-bound است.
- **Main Thread / Accept Loop:** اتصال‌های TCP را با `accept()` می‌پذیرد.
- **Worker Thread:** فقط یک درخواست از همان اتصال می‌خواند، یک پاسخ می‌فرستد، اتصال را می‌بندد.
- **Semaphore:** شمارنده مجوز ورود هم‌زمان. قبل از ساخت Worker باید مجوز گرفته شود.
- **BoundedSemaphore:** افزون بر کنترل ظرفیت، آزادکردن بیش‌ازحد مجوزها را خطا می‌داند.
- **`finally`:** آزادسازی منابع حتی درصورت exception. برای جلوگیری از نشت permit حیاتی است.
- **`listen(backlog)`:** اندازه صف درخواست‌های منتظر TCP؛ محدودیت Workerهای فعال نیست.

مثلاً اگر `MAX_CLIENTS=2`، دو Client با درخواست ناقص منتظر پاسخ باشند،
درخواست سوم بدون ایجاد Worker با خطای ساخت‌یافته `SERVER_BUSY` رد می‌شود.
به‌محض اتمام یکی از دو Worker، permit او آزاد شده و Client بعدی می‌تواند وارد شود.

## شرح الگوریتم فایل `server/tcp_server.py`

1. ایجاد listener، `bind()` و `listen()`؛ گرفتن `settings.max_clients` از config.
2. ساخت `threading.BoundedSemaphore(settings.max_clients)`.
3. `accept()` یک Socket تازه برای Client برمی‌گرداند.
4. `permits.acquire(blocking=False)`؛ اگر موفق بود `Thread.start()`.
5. Thread در `with connection` تابع `handle_client` را اجرا می‌کند.
6. در `finally` و پس از پایان رسیدگی، `permits.release()` اجرا می‌شود.
7. اگر ظرفیت تکمیل شده باشد، **بدون Worker** پاسخ `SERVER_BUSY` و سپس Close.
8. اگر Worker خطای پیش‌بینی‌نشده داشته باشد، در صورت امکان `INTERNAL_ERROR`
   برمی‌گردد، اتصال بسته می‌شود و سایر Clientها قطع نمی‌شوند.
9. هنگام توقف کنترل‌شده، سرور منتظر پایان Workerهای موجود می‌ماند؛ هر Worker
   حداکثر تا Timeout تعیین‌شده برای خواندن درخواست منتظر می‌ماند.

## گام ۱ — توقف نسخه قدیمی روی Ubuntu Server

در ترمینالی که روی SSH سرور قبلاً `python -m server.main` اجرا شده،
`Ctrl+C` را بزن. نسخه Sequential قبلی باید متوقف شود؛ برای جلوگیری از تداخل
دو Process روی پورت ۵۰۰۰، تا انتقال PATCH آن را دوباره اجرا نکن.

## گام ۲ — اعمال PATCH در پروژه اصلی macOS

ترمینال جدید **محلی مک** در VS Code باز کن؛ prompt باید `Fatima@Fatemehs-MacBook-Air`
باشد، نه `fatemeh@server` یا `fatemeh@client`.

```bash
cd "/Users/Fatima/Documents/ترم ۳/assingment1 DS /mini-banking"
unzip -o "$HOME/Downloads/mini-banking-phase2-step4-PATCH.zip" -d .
source .venv/bin/activate
python -m unittest discover -s tests -v
```

قبل از اجرای ZIP، مطمئن شو در پوشه پروژه هستی (`pwd`). انتظار: ۴۶ تست و `OK`.
اگر چند تست CLI به دلیل تنظیمات محلی شکست خوردند، اول با
`python -m scripts.initialize_project` تنظیمات محلی را بررسی/ایجاد کن.

## گام ۳ — انتقال سورس اصلاح‌شده مک به VM اصلی Server

دستورات زیر باید **روی مک** اجرا شوند، نه داخل SSH:

```bash
rsync -av \
  --exclude='.venv/' --exclude='data/' --exclude='logs/' \
  --exclude='*.zip' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.git/' --exclude='.DS_Store' \
  --exclude='config/server.env' --exclude='config/client.env' \
  ./ fatemeh@172.20.10.3:/home/fatemeh/mini-banking/
```

بدین‌ترتیب نه پایگاه داده Ubuntu حذف می‌شود، نه `config/server.env` و نه محیط مجازی.
از `--delete` استفاده نکن.

## گام ۴ — تست و راه‌اندازی سرور در Ubuntu VM

در ترمینال **SSH سرور**:

```bash
cd ~/mini-banking
source .venv/bin/activate
python -m unittest discover -s tests -v
python -m server.main
```

انتظار بعد از ۴۶ تست موفق:

```text
[STEP 4] Banking operations not enabled. Press Ctrl+C to stop.
[STEP 4] TCP listening on 0.0.0.0:5000 (threaded; max_clients=5)
```

اگر `MAX_CLIENTS` در فایل محلی متفاوت است، همان عدد چاپ خواهد شد.

## گام ۵ — انتقال پروب فقط به Client VM

در ترمینال محلی **macOS** و داخل پوشه پروژه:

```bash
scp scripts/concurrency_probe.py fatemeh@172.16.119.137:~/concurrency_probe.py
```

سپس در Terminal متصل به **SSH کلاینت**:

```bash
python3 concurrency_probe.py --host 172.20.10.3 --port 5000 --max-clients 5
```

در این تست ۵ اتصال عمداً پیام کامل نمی‌فرستند و Workerها را موقتاً اشغال می‌کنند؛
اتصال ششم باید `SERVER_BUSY` بگیرد. سپس پیام‌های ناقص را کامل می‌کنیم و
به‌جای واریز/برداشت واقعی، `NOT_IMPLEMENTED` می‌گیریم. انتظار:

```text
EXCESS CLIENT: {'status': 'error', 'error': {'code': 'SERVER_BUSY', ...}}
PASS: 5 active workers; additional client rejected with SERVER_BUSY
```

اگر `MAX_CLIENTS` روی سرور ۲ است، مقدار `--max-clients 2` را وارد کن.
در صورت فعال بودن کلاینت‌های دیگر، ابتدا اتصال‌های اضافی را ببند و تست را تکرار کن.

## گام ۶ — تست پایداری کدهای قبلی

در Ubuntu سرور (می‌توانی در یک SSH دوم، بدون توقف listener، اجرا کنی):

```bash
python -m unittest tests.test_concurrency -v
python -m unittest tests.test_network -v
```

برای اجرای همه تست‌ها، طبق گام ۴ به‌صورت یک‌جا ۴۶ تست را اجرا کردیم.

## سه سؤال کوییزی

۱. `threading.Thread` چه تفاوتی با `threading.BoundedSemaphore` دارد؟

۲. چرا `listen(5)` به معنی «حداکثر پنج Client فعال» نیست؟

۳. چرا permit باید در `finally` آزاد شود؟ اگر این کار را نکنیم چه مشکلی پیش می‌آید؟

## نکات ایمنی و مرز پیاده‌سازی

- پورت ۵۰۰۰ تنها روی شبکه آزمایشگاهی قابل دسترس باشد. این برنامه احراز هویت، TLS
  و امنیت یک بانک واقعی را ندارد؛ آن را روی اینترنت عمومی در دسترس قرار نده.
- SQLite روی Ubuntu حفظ می‌شود؛ مرحله ۴ هیچ `UPDATE` یا `INSERT` بانکی انجام نمی‌دهد.
- `SERVER_BUSY` فقط در سطح ظرفیت اتصالات کنترل می‌شود؛ محدودیت writerهای SQLite
  موضوع دیگری است و در مرحله ۷ بررسی خواهد شد.
- موفقیت تست Threading به معنی اثبات تراکنش ACID نیست.
- نصب پکیج اضافی لازم نیست؛ همه ابزارها از Standard Library Python هستند.
