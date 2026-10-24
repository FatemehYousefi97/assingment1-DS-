# Phase 2 — زیرمرحله پنجم: استانداردسازی JSON و اعتبارسنجی درخواست‌ها

## ۱. هدف و مرز زیرمرحله

در مرحله چهارم ارتباط TCP با چند Worker هم‌زمان پیاده شد؛ ولی درخواست‌ها صرفاً
به‌صورت بایت خوانده می‌شدند و مستقل از محتوای آنها، `NOT_IMPLEMENTED` برمی‌گشت.
در زیرمرحله پنجم، پیام LF-terminated به متن UTF-8 و سپس JSON تبدیل می‌شود؛
ساختار، فیلدها، نوع داده‌ها و محدوده مقادیر بررسی می‌شود. **هیچ درخواست بانکی
در این مرحله به SQLite وصل نمی‌شود و موجودی تغییر نمی‌کند.** فقط درخواست معتبر
`NOT_IMPLEMENTED` می‌گیرد. اجرای واقعی عملیات در مرحله ششم و تضمین هم‌زمانی
تراکنش‌ها در مرحله هفتم انجام می‌شود.

## ۲. قرارداد پیام‌ها (JSON Lines over TCP)

هر اتصال TCP **حداکثر یک درخواست** و **دقیقاً یک پاسخ** دارد. درخواست و پاسخ
هرکدام یک JSON UTF-8 در یک خط هستند که با `\n` خاتمه می‌یابند.

درخواست مجاز `balance`:

```json
{"request_id":"req-001","action":"balance","account":"A1001"}
```

درخواست مجاز `deposit` یا `withdraw`:

```json
{"request_id":"req-002","action":"deposit","account":"A1001","amount":100}
```

فیلدهای ضروری:
- `request_id`: رشته ASCII از ۱ تا ۶۴ کاراکتر؛ حروف/اعداد و `. _ : -` مجازند،
  کاراکتر نخست باید حرف یا عدد باشد. شناسه برای تطبیق درخواست/پاسخ و idempotency
  مراحل بعد آماده شده است.
- `action`: دقیقاً یکی از `balance`، `deposit`، `withdraw`، با حروف کوچک.
- `account`: شناسه حساب ۱ تا ۳۲ کاراکتر؛ حروف/اعداد و `_ -` مجازند.
- `amount`: فقط برای `deposit` و `withdraw`، عدد صحیح مثبت (نه boolean، اعشار
  یا رشته عددی)، حداکثر `2^63 - 1` به واحد صحیح بانکی. **واحد پول یا سنت
  خودکار تبدیل نمی‌شود.** این تصمیم با فیلد `balance_units INTEGER` پایگاه داده
  منطبق است؛ از محاسبه با اعداد float جلوگیری می‌کند.

کلید اضافی، فیلد ناقص و کلید تکراری رد می‌شوند. JSON نباید `NaN` یا `Infinity`
داشته باشد. اعتبارسنجی بدون `eval`، بدون اجرای فرمان و بدون دسترسی به دیتابیس انجام می‌شود.

## ۳. قالب پاسخ

درخواست معتبر، تا پیش از مرحله ۶:

```json
{"status":"error","error":{"code":"NOT_IMPLEMENTED","message":"Protocol accepted; banking operations start in Step 6"},"request_id":"req-001"}
```

درخواست نامعتبر مثلاً مبلغ منفی:

```json
{"status":"error","error":{"code":"INVALID_AMOUNT","message":"amount must be a positive 64-bit integer in units"},"request_id":"req-002"}
```

وقتی `request_id` معتبر قابل استخراج نباشد، در پاسخ تکرار نمی‌شود. تعداد
Responseها **یک عدد** است و بعد اتصال بسته می‌شود.

### کدهای خطای این مرحله

| کد | معنا |
| --- | --- |
| `INVALID_ENCODING` | بایت‌ها UTF-8 معتبر نیستند |
| `INVALID_JSON` | JSON خراب، کلید تکراری، NaN/Infinity |
| `INVALID_REQUEST` | ریشه JSON شیء نیست، فیلد اضافه یا ضروری ناموجود |
| `INVALID_REQUEST_ID` | شناسه درخواست موجود نیست یا قالب آن نادرست است |
| `INVALID_ACTION` | نوع عملیات ناشناخته یا مقدار action نامعتبر |
| `INVALID_ACCOUNT` | قالب شناسه حساب نامعتبر است (وجود حساب بررسی نمی‌شود) |
| `INVALID_AMOUNT` | مبلغ غیرمثبت، غیردرست یا خارج از دامنه SQLite |
| `NOT_IMPLEMENTED` | درخواست معتبر است ولی عملیات بانکی هنوز وصل نشده |
| `REQUEST_TIMEOUT` | پیام کامل پیش از Timeout نرسید |
| `INCOMPLETE_REQUEST` | اتصال پیش از LF بسته شد |
| `REQUEST_TOO_LARGE` | پیام از MAX_REQUEST_BYTES بزرگ‌تر است |
| `SERVER_BUSY` | ظرفیت BoundedSemaphore تکمیل شده است |

**توجه:** شش مورد خطای *تجاری/بانکی* الزام‌شده در صورت‌مسئله هنوز جایگزین این
کدهای اعتبارسنجی نشده‌اند؛ عملیات و بررسی حساب/موجودی در مراحل ۶ تا ۸ کامل می‌شوند.

## ۴. مسئولیت فایل‌ها

- `server/protocol.py`: `parse_request()` و شیء immutable به نام `BankRequest`،
  خطای کنترل‌شده `ProtocolError` و قالب خطاها.
- `server/client_handler.py`: خواندن LF، کنترل حجم و Timeout، اجرای parser،
  فرستادن پاسخ JSON با `sendall()`؛ هیچ اتصال پایگاه داده‌ای ندارد.
- `server/tcp_server.py`: Threading و Semaphore مرحله چهارم، بدون تغییر در معماری.
- `tests/test_validation.py`: تست‌های واحد parser، مستقل از TCP.
- `tests/test_protocol_network.py`: تست‌های واقعی روی Socket لوپ‌بک، شامل
  تداوم خدمت بعد از پیام خراب و نبودن عملیات دیتابیس.
- `scripts/protocol_probe.py`: آزمایش هفت سناریو از Client VM با Python استاندارد.
- `scripts/concurrency_probe.py`: با پروتکل جدید هماهنگ شده است و درخواست
  معتبر `balance` می‌فرستد.

## ۵. مراحل نصب بر روی مک و Ubuntu VM

### الف) مک — Terminal محلی داخل VS Code

قبل از انتقال نسخه جدید، **سرور Step 4 را در ترمینال SSH خودش با Ctrl+C
متوقف کن.** ترمینال مک با `Fatima@Fatemehs-MacBook-Air` قابل تشخیص است.

```bash
cd "/Users/Fatima/Documents/ترم ۳/assingment1 DS /mini-banking"
unzip -o "$HOME/Downloads/mini-banking-phase2-step5-PATCH.zip" -d .
python -m unittest discover -s tests -v
```

انتظار: `Ran 72 tests` و `OK` (در این نسخه).

### ب) انتقال سورس از Mac به Server VM

در Terminal **محلی مک**، از پوشه mini-banking اجرا کن:

```bash
rsync -av \
  --exclude='.venv/' --exclude='data/' --exclude='logs/' \
  --exclude='*.zip' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.git/' --exclude='.DS_Store' \
  --exclude='config/server.env' --exclude='config/client.env' \
  ./ fatemeh@172.20.10.3:/home/fatemeh/mini-banking/
```

این انتقال **بدون `--delete`** است؛ دیتابیس، محیط مجازی و فایل‌های خصوصی
Ubuntu را دستکاری نمی‌کند.

### ج) اجرای تست و روشن‌کردن سرور در Ubuntu

در ترمینال SSH متصل به **Server VM**:

```bash
cd ~/mini-banking
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m server.main
```

انتظار: `Ran 72 tests`، `OK` و پیام:

```text
[STEP 5] TCP listening on 0.0.0.0:5000 (threaded; max_clients=5)
```

سرور باید در ترمینال خودش روشن بماند. اگر نسخه قبل هنوز روی پورت ۵۰۰۰
اجرا می‌شود، آن را در ترمینال قبلی با Ctrl+C متوقف کن و سپس این نسخه را اجرا کن.

### د) آزمایش روی Ubuntu Client VM

بعد از استقرار نسخه جدید روی Ubuntu Server، فایل تک‌فایلی تست را در ترمینال
**Client VM** از Server دریافت کن:

```bash
scp fatemeh@172.20.10.3:/home/fatemeh/mini-banking/scripts/protocol_probe.py ~/protocol_probe.py
```

در Client VM:

```bash
python3 ~/protocol_probe.py --host 172.20.10.3 --port 5000
```

انتظار: هفت `PASS` و در پایان:

```text
PASS: 7/7 protocol cases across the two VMs; no banking operations performed
```

## ۶. نکات برای کوییز

۱. چرا TCP مرز یک پیام JSON را تشخیص نمی‌دهد و چه نقشی LF (`\n`) دارد؟
۲. فرق JSON syntactic validation و business validation چیست؟ مثلاً اگر شناسه
   حساب از نظر ظاهری معتبر باشد ولی حساب واقعاً وجود نداشته باشد چه مرحله‌ای
   باید بررسی کند؟
۳. چرا `amount` باید `int` مثبت باشد و `bool` و `float` را رد می‌کنیم؟

**نکته ایمنی:** این نمونه آموزشی بدون TLS و احراز هویت است؛ تنها در شبکه
آزمایشگاهی VMها استفاده شود و به اینترنت عمومی متصل نشود.
