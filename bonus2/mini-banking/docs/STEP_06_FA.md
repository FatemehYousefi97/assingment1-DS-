# Phase 2 — زیرمرحله ششم: عملیات واقعی بانکی (SQLite)

## ۱. هدف

در مرحله ۵، فقط JSON اعتبارسنجی می‌شد. در مرحله ۶، درخواست معتبر از طریق
`server/client_handler.py` به `server/banking_service.py` و سپس SQLite
می‌رسد. سه عمل `balance`، `deposit`، `withdraw` واقعاً اجرا می‌شوند.

**واحد پول:** همان واحد صحیح (`balance_units`) دیتابیس؛ مثلاً ۱۰۰ یعنی صد
واحد آزمایشی، نه لزوماً تومان یا دلار. تمام اعداد صحیح‌اند؛ از `float`
استفاده نمی‌کنیم.

## ۲. معماری

```text
Ubuntu Client VM
   |  JSON + LF / TCP:5000
   v
Ubuntu Server VM
   tcp_server.py        Thread + BoundedSemaphore(5)
       |
   client_handler.py    دریافت JSON Line و parse_request
       |
   banking_service.py   منطق بانک، خطاها و request_id
       |
   database.py          Connection مستقل برای هر Worker
       |
   data/bank.db         جدول accounts + جدول operations
```

## ۳. عملیات و پاسخ‌ها

درخواست موجودی:

```json
{"request_id":"demo-balance-1","action":"balance","account":"A1001"}
```

پاسخ اولیه (اگر هنوز با عملیات قبلی تغییر نکرده باشد):

```json
{"status":"success","request_id":"demo-balance-1","action":"balance","account":"A1001","balance":1000}
```

واریز ۵۰ واحد:

```json
{"request_id":"demo-deposit-1","action":"deposit","account":"A1001","amount":50}
```

پاسخ، با فرض موجودی قبلی ۱۰۰۰:

```json
{"status":"success","request_id":"demo-deposit-1","action":"deposit","account":"A1001","balance":1050,"amount":50,"balance_before":1000,"replayed":false}
```

برداشت ۲۰ واحد با `request_id` جدید:

```json
{"request_id":"demo-withdraw-1","action":"withdraw","account":"A1001","amount":20}
```

موجودی نهایی در این مثال ۱۰۳۰ است. **موجودی واقعی در هر اجرا از دیتابیس
خوانده می‌شود و ممکن است با این مثال متفاوت باشد.**

## ۴. خطاهای بانکی

- `ACCOUNT_NOT_FOUND`: قالب شناسه درست است ولی حساب در دیتابیس موجود نیست.
- `INSUFFICIENT_FUNDS`: موجودی برای برداشت کافی نیست؛ مبلغ کم نمی‌شود.
- `BALANCE_OVERFLOW`: واریز باعث گذر از سقف INTEGER در SQLite می‌شود.
- `REQUEST_ID_CONFLICT`: شناسه قبلی با عمل یا پارامترهای متفاوت تکرار شده است.
- `DATABASE_BUSY`: قفل پایگاه داده در مهلت پیکربندی آزاد نشد؛ با **همان** شناسه دوباره تلاش کن.
- خطاهای `INVALID_JSON` و `INVALID_AMOUNT` و ... مرحله پنجم همچنان برقرارند.

پیغام کمبود موجودی برای شناسه جدید، نمونه:

```json
{"status":"error","error":{"code":"INSUFFICIENT_FUNDS","message":"Insufficient funds for withdrawal"},"request_id":"demo-too-much"}
```

## ۵. چرا از همین مرحله BEGIN IMMEDIATE لازم است؟

Threading به‌تنهایی هم‌زمانی *پردازش* را فراهم می‌کند، نه ایمنی عملیات روی
موجودی مشترک. اگر دو Worker هم‌زمان موجودی ۱۰۰۰ را بخوانند و هر دو بر
اساس ۱۰۰۰ آن را تغییر دهند، ممکن است یکی از به‌روزرسانی‌ها از بین برود
(Lost Update). برای همین در نسخه مرحله ۶:

۱. هر Worker اتصال SQLite جدا باز می‌کند.
۲. برای عملیات مالی از `BEGIN IMMEDIATE` استفاده می‌کند؛ در هر لحظه
نهایتاً یک Writer می‌تواند وارد بخش تغییر موجودی شود.
۳. وجود `request_id` در جدول `operations` بررسی می‌شود.
۴. نتیجه تراکنش و تغییر موجودی در **یک تراکنش** درج/ذخیره می‌شوند.
۵. `COMMIT` نتیجه را ثبت می‌کند؛ در صورت خطا `ROLLBACK` اعمال می‌شود.

برای درخواست **همان** واریز با همان `request_id`، موجودی دوباره افزایش
نمی‌یابد و پاسخ `replayed=true` برمی‌گردد؛ اما استفاده دوباره از همان ID
برای عمل متفاوت، `REQUEST_ID_CONFLICT` است. موجودی‌گیری `balance` read-only
است و در جدول عملیات مالی ثبت نمی‌شود.

همه نتایج مالی موفق و خطاهای تجاری در جدول `operations` ثبت می‌شوند. اگر
ارتباط شبکه بعد از `COMMIT` قطع شود، Client باید همان `request_id` را
تکرار کند، نه شناسه جدید بسازد. پیام `DATABASE_BUSY` در صورت Timeout قفل
ثبت مالی نمی‌شود و قابل تلاش مجدد است.

**مرحله ۷:** آزمون عمیق‌تر Atomicity، Consistency، Isolation، Durability،
بار هم‌زمان بالا و تزریق خرابی. مرحله ۸: تکمیل سناریوهای جامع مدیریت
خطا و مرحله ۹: Logging درخواست/پاسخ.

## ۶. نصب و تست گام‌به‌گام

**ابتدا سرور Step 5 را در ترمینال SSH خودش با Ctrl+C متوقف کن.**

### روی مک — در ترمینال VS Code که پرامپت `Fatima@Fatemehs-MacBook-Air` دارد

```bash
cd "/Users/Fatima/Documents/ترم ۳/assingment1 DS /mini-banking"
unzip -o "$HOME/Downloads/mini-banking-phase2-step6-PATCH.zip" -d .
python -m unittest discover -s tests -v
```

خروجی مورد انتظار: `Ran 86 tests` و `OK` (زمان اجرا ممکن است متفاوت باشد).

### انتقال از Mac به Server VM

```bash
rsync -av \
  --exclude='.venv/' --exclude='data/' --exclude='logs/' \
  --exclude='*.zip' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.git/' --exclude='.DS_Store' \
  --exclude='config/server.env' --exclude='config/client.env' \
  ./ fatemeh@172.20.10.3:/home/fatemeh/mini-banking/
```

**از `--delete` استفاده نکن.** دیتابیس `data/bank.db` باید باقی بماند.

### تست و روشن‌کردن Ubuntu Server

از ترمینال مک:

```bash
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m unittest discover -s tests -v'
```

سپس در ترمینال SSH متصل به Server VM (یا در ترمینال مک با SSH -t):

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m server.main'
```

پیغام موفق:

```text
[STEP 6] Banking operations enabled. Press Ctrl+C to stop.
[STEP 6] TCP listening on 0.0.0.0:5000 (threaded; max_clients=5)
```

در صورت نبود دیتابیس، سرور با `DATABASE ERROR` متوقف می‌شود. اگر دیتابیس
قبلاً با `scripts.seed_database` ایجاد شده، **مجدداً آن را صفر نکن**؛
اجرای initializer مجدد نباید مانده حساب‌ها را بازنشانی کند.

### Ubuntu Client VM — آزمایش ۹ سناریوی واقعی

در ترمینال Client VM (`fatemeh@client:~$`):

```bash
scp fatemeh@172.20.10.3:/home/fatemeh/mini-banking/scripts/banking_probe.py ~/banking_probe.py
python3 ~/banking_probe.py --host 172.20.10.3 --port 5000
```

انتظار: ۹ خط `PASS` و در پایان `PASS: 9/9 real banking cases`.
**هشدار:** هر اجرای موفق این تست، حساب آزمایشی `A1003` را در مجموع
۳۰ واحد افزایش می‌دهد (`+50` و سپس `-20`). با تکرار تست، موجودی نیز
۳۰ واحد دیگر افزایش می‌یابد؛ این طبیعی است و شناسه‌های هر اجرا جدیدند.

## ۷. سه سؤال کوییزی

۱. با وجود Threading چرا `BEGIN IMMEDIATE` برای موجودی مشترک لازم است؟
۲. اگر Client بعد از ارسال واریز پاسخ نگیرد، چرا باید همان `request_id`
را دوباره بفرستد؟
۳. چرا تغییر موجودی و ثبت عملیات باید با یک `COMMIT` انجام شوند؟

> این پروژه صرفاً آموزشی است؛ TLS، احراز هویت و مجوزهای دسترسی ندارد.
> آن را فقط در شبکه آزمایشگاهی خصوصی VMها اجرا کن، نه روی اینترنت عمومی.
