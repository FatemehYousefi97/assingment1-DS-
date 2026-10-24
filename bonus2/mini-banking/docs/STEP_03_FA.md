# زیرمرحله ۳ — TCP Server و چرخه عمر اتصال‌ها

## هدف و محدوده

در این مرحله سرور از طریق Python `socket` روی IP و PORT موجود در `config/server.env` شروع به گوش‌دادن می‌کند. سپس یک اتصال را می‌پذیرد، از آن **یک خط بایت** (پایان‌یافته با LF یا `\n`) می‌خواند، **یک پاسخ JSON Lines** می‌فرستد و اتصال را می‌بندد. **هنوز هیچ عملیات بانکی واقعی اجرا نمی‌شود**؛ در پاسخ به درخواست کامل کد `NOT_IMPLEMENTED` می‌آید. تغییر موجودی فقط در زیرمرحله‌های ۶ و ۷ انجام خواهد شد.

این نسخه عمداً **Single-Threaded** است: اگر Client اول درخواستش را ناقص بفرستد، Client بعدی تا پایان Timeout اول منتظر می‌ماند. زیرمرحله ۴ با Threading و BoundedSemaphore همین محدودیت را رفع می‌کند.

## تقسیم مسئولیت‌ها

- `server/main.py`: خواندن تنظیمات و راه‌اندازی برنامه؛ `--check-config` قبلی همچنان کار می‌کند
- `server/tcp_server.py`: `socket()`, `bind()`, `listen()`, `accept()` و بستن اتصال با `with`
- `server/client_handler.py`: خواندن حداکثر یک خط، کنترل حداکثر بایت و Timeout، ارسال یک پاسخ
- `scripts/tcp_probe.py`: Client آزمایشی مستقل برای اطمینان از صحت ارتباط؛ Client اصلی بعداً توسعه می‌یابد
- `tests/test_network.py`: شش تست واقعی با Socket روی Loopback و پورت موقت

## گام صفر: پیش‌نیازها

VS Code را روی پوشه **mini-banking** باز کن و از Terminal آن مطمئن شو `pwd` با `mini-banking` تمام می‌شود. سپس:

```bash
source .venv/bin/activate
python -m server.main --check-config
```

در صورتی که PATCH را دریافت کرده‌ای، آن را در **همان پوشه پروژه** استخراج کن (نه پوشه Home):

```bash
unzip -o "$HOME/Downloads/mini-banking-phase2-step3-PATCH.zip" -d .
head -n 3 server/tcp_server.py
```

اگر نسخه ZIP را با نام دیگری ذخیره کرده‌ای، مسیر را مطابق آن تغییر بده.

## گام ۱: سرور را راه‌اندازی کن

```bash
python -m server.main
```

خروجی نمونه:

```text
[STEP 3] Banking operations not enabled. Press Ctrl+C to stop.
[STEP 3] TCP listening on 0.0.0.0:5000 (sequential)
```

ترمینال را باز بگذار. طبیعی است که برنامه بعد از چاپ این پیام منتظر بماند؛ سرور برنامه‌ای طولانی‌مدت است.

`0.0.0.0` به‌معنی گوش‌دادن روی رابط‌های IPv4 سرور است؛ Client **نباید** آن را به‌عنوان آدرس مقصد بفرستد. در تست موقت روی **همان Mac** می‌توان از `127.0.0.1` استفاده کرد؛ اما در دمو و تحویل PDF، Server و Client باید **روی دو VM جدا** باشند و Client به IP واقعی VM سرور وصل شود.

## گام ۲: Client آزمایشی را اجرا کن

در VS Code یک Terminal **جدید** بساز (`Terminal → New Terminal`)؛ سرور را در ترمینال اول باز بگذار:

```bash
source .venv/bin/activate
python -m scripts.tcp_probe --host 127.0.0.1 --port 5000
```

پاسخ مورد انتظار:

```text
Response: {'status': 'error', 'error': {'code': 'NOT_IMPLEMENTED', ...}}
PASS: TCP connection + one JSON-Line response worked (banking not implemented yet)
```

این **پاسخ خطا درست** است و یعنی اتصال TCP و دریافت/ارسال پیام کار می‌کند، نه اینکه برداشت یا واریز انجام شده باشد.

سرور را با `Ctrl+C` در ترمینال اول متوقف کن. اگر پورت ۵۰۰۰ توسط برنامه دیگری استفاده می‌شود، `SERVER_PORT` را در **فایل محلی** `config/server.env` عوض کن (مثلاً ۵۰۰۱) و همان پورت را در `tcp_probe` مشخص کن.

## گام ۳: تست‌های TCP

```bash
python -m unittest tests.test_network -v
python -m unittest discover -s tests -v
```

انتظار این نسخه: **۶ تست TCP** و **۴۱ تست کل**. تست‌ها Socket واقعی را فقط روی 127.0.0.1 باز می‌کنند و از پورت‌های موقت استفاده می‌کنند؛ موجودی `data/bank.db` را تغییر نمی‌دهند.

## مفاهیم کوییز

**Socket / bind / listen / accept**: با `socket()` نقطه انتهایی TCP ساخته می‌شود. `bind()` آن را به IP و PORT سرور وصل می‌کند. `listen()` سرور را آماده می‌کند. `accept()` یک ارتباط **جدید** به‌همراه آدرس Client برمی‌گرداند. Socket شنونده و Socket پذیرفته‌شده دو شیء متفاوت هستند.

**چرا recv() یک Request کامل نیست؟** TCP مرز پیام را حفظ نمی‌کند. داده ممکن است در چند بخش برسد؛ تا دیدن LF جمع می‌کنیم. در این مرحله JSON داخل درخواست را اعتبارسنجی نمی‌کنیم (مرحله ۵).

**تفاوت Backlog و MAX_CLIENTS**: پارامتر `listen(backlog)` طول صف تقریبی اتصالات در انتظار است؛ تعداد Worker هم‌زمان را محدود نمی‌کند. محدودیت فعال‌ها با `BoundedSemaphore` در مرحله ۴ پیاده می‌شود.

**Threading**: در مرحله ۳ هنوز برای پردازش Clientها Thread نمی‌سازیم. فقط تست‌ها سرور را در یک Thread آزمایشی اجرا می‌کنند تا بتوانند هم‌زمان Client تست را به آن وصل کنند؛ این به‌معنی Thread-per-Connection بودن برنامه نیست.

## سه سؤال پایان مرحله

1. فرق Socket شنونده‌ای که از `socket()` و `listen()` می‌سازیم با Socket برگشتی از `accept()` چیست؟
2. چرا نمی‌توان فرض کرد یک بار `recv(4096)` دقیقاً یک JSON کامل به ما می‌دهد؟
3. آیا `listen(MAX_CLIENTS)` تضمین می‌کند حداکثر همین تعداد Client هم‌زمان پردازش شوند؟ اگر نه، راهکار مرحله بعد چیست؟

## محدودیت‌های صادقانه مرحله ۳

- هنوز Thread-per-Connection و کنترل ظرفیت وجود ندارند.
- هنوز JSON parsing/validation رسمی و شش خطای بانکی اجباری پیاده نشده‌اند.
- هنوز `balance`، `deposit`، `withdraw`، idempotency و Structured Logging فعال نیستند.
- `NOT_IMPLEMENTED` علامت موفقیت **اتصال** است، نه موفقیت **تراکنش مالی**.
- آزمایش Localhost صرفاً برای توسعه است؛ PDF اجرای واقعی روی دو VM را الزام کرده است.
