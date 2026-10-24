# فاز ۲ — زیرمرحله هشتم: Error Handling و JSON Lines Logging

## پیش‌نیاز و محدوده

مراحل ۱ تا ۷ تکمیل شده‌اند. سرور نسخه ۷ هنگام نصب PATCH باید ابتدا با `Ctrl+C` متوقف شود. دیتابیس زنده `data/bank.db`، تنظیمات محرمانهٔ `config/*.env` و محیط `.venv` را حذف یا overwrite نکنید.

این مرحله **ساختار تراکنش‌های بانکی را تغییر نمی‌دهد** و به داده‌های اولیه دست نمی‌زند؛ هدف، مدیریت امن خطاها و ثبت وقایع عملیاتی است. با اجرای `error_probe.py` فقط درخواست‌های READ-ONLY یا نامعتبر ارسال می‌شوند و موجودی `A1003=30` تغییر نمی‌کند (به شرط عدم انجام تراکنش خارجی دیگر).

## چه خطاهایی را تشخیص می‌دهیم؟

| وضعیت | Error Code | محل مدیریت |
|---|---|---|
| JSON یا کلید تکراری | `INVALID_JSON` | `server/protocol.py` |
| شناسه درخواست حذف‌شده | `INVALID_REQUEST_ID` | `server/protocol.py` |
| مقدار منفی و نامعتبر | `INVALID_AMOUNT` | `server/protocol.py` |
| عملیات ناشناخته | `INVALID_ACTION` | `server/protocol.py` |
| حساب موجود نیست | `ACCOUNT_NOT_FOUND` | `server/banking_service.py` |
| برداشت بیشتر از موجودی | `INSUFFICIENT_FUNDS` | `server/banking_service.py` |
| درخواست طولانی | `REQUEST_TOO_LARGE` | `server/client_handler.py` |
| حذف LF پایانی | `INCOMPLETE_REQUEST` | `server/client_handler.py` |
| Client خاموش/کند | `REQUEST_TIMEOUT` | `server/client_handler.py` |
| ظرفیت پنج Worker پر | `SERVER_BUSY` | `server/tcp_server.py` |
| قفل طولانی SQLite | `DATABASE_BUSY` | `server/banking_service.py` |
| خطای دیگر SQLite | `DATABASE_ERROR` | `server/client_handler.py` |
| استثنای غیرمنتظره | `INTERNAL_ERROR` | `server/client_handler.py` / `tcp_server.py` |

پاسخ خطا در قالب ثابت است:

```json
{"status":"error","error":{"code":"INVALID_AMOUNT","message":"amount must be a positive 64-bit integer in units"},"request_id":"r-001"}
```

برای خطای پردازش داخلی، پیام خطای واقعی دیتابیس/پایتون به Client فرستاده نمی‌شود. در صورت امکان `request_id` حفظ می‌شود تا Client بتواند با **همان شناسه** درخواست نامطمئن را دوباره امتحان کند؛ برای تراکنشی که ممکن است قبل از ارسال پاسخ COMMIT شده باشد، شناسهٔ جدید نسازید.

## ثبت رویدادها در JSONL

فایل `LOG_PATH` از `config/server.env` خوانده می‌شود؛ نمونهٔ پیش‌فرض `logs/server.jsonl` است. هر خط یک شیء JSON مستقل دارد:

```json
{"timestamp":"2026-10-18T13:00:00.000Z","level":"INFO","event":"request_finished","request_id":"s8-ok","action":"balance","status":"success","duration_ms":1.2,"bytes_received":64,"delivered":true}
```

- `request_finished`: اتمام پردازش درخواست با نتیجه/کد خطا و مدت زمان.
- `server_started` و `server_stopped`: چرخهٔ عمر سرور.
- `connection_rejected`: رد اتصال ششم توسط Semaphore.
- `handler_exception` و `database_exception`: خطاهای داخلی بدون انتشار متن استثنا.
- `response_send_failed` و `client_disconnected`: قطع ارتباط یا خطای ارسال.

**اصول امنیتی:** هیچ‌گونه متن خام درخواست، `account`، مبلغ، موجودی، رمز عبور یا متن پیام استثنا در فایل رویداد ثبت نمی‌شود. شناسهٔ درخواست در Log وجود دارد و ممکن است شامل اطلاعاتی باشد که Client در آن گذاشته؛ فقط شناسه‌های تصادفی/غیرشخصی به کار ببرید. فایل جدید در Unix با مجوز `0600` ایجاد می‌شود. در این مرحله rotation و حذف خودکار فایل‌های قدیمی وجود ندارد؛ این‌ها در مرحله ۹ بررسی می‌شوند.

## نصب و تست روی MacBook و Ubuntu Server

### ۱. توقف سرور قبلی

در ترمینالی که `[STEP 7] TCP listening` را نشان می‌دهد، `Ctrl+C` بزن و منتظر `Server stopped` بمان.

### ۲. نصب PATCH روی مک

در **ترمینال محلی VS Code مک** در ریشهٔ پروژه:

```bash
unzip -o "$HOME/Downloads/mini-banking-phase2-step8-PATCH.zip" -d .
python -m unittest discover -s tests -v
```

انتظار: `Ran 128 tests ... OK`.

### ۳. انتقال، تست و اجرای نسخه جدید روی Ubuntu Server

در ترمینال مک:

```bash
rsync -av \
  --exclude='.venv/' --exclude='data/' --exclude='logs/' \
  --exclude='*.zip' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.git/' --exclude='.DS_Store' \
  --exclude='config/server.env' --exclude='config/client.env' \
  ./ fatemeh@172.20.10.3:/home/fatemeh/mini-banking/
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m unittest discover -s tests -v'
```

انتظار: `Ran 128 tests ... OK`. سپس سرور را روی Ubuntu Server با دستور زیر روشن و ترمینال را باز نگه دار:

```bash
ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m server.main'
```

### ۴. پروب خطاها از Ubuntu Client مستقل

در Ubuntu Client، تنها فایل پروب را منتقل کن:

```bash
scp fatemeh@172.20.10.3:/home/fatemeh/mini-banking/scripts/error_probe.py ~/error_probe.py
python3 ~/error_probe.py --host 172.20.10.3 --port 5000
```

انتظار: `PASS: 9/9 read-only TCP error cases; live bank balances unchanged`.

### ۵. مشاهده گزارش فایل Log در Ubuntu Server

از ترمینال مک:

```bash
ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.log_report'
```

خروجی باید شامل `PASS [JSONL parse]` و خلاصهٔ کدهای خطا باشد. گزارش، موجودی یا مبلغ را نمایش نمی‌دهد و فقط فایل Log را می‌خواند.

## محدودیت‌های مرحله هشتم

- `logs/server.jsonl` با تراکنش SQLite **اتمیک نیست**؛ در صورت قطع فرایند ممکن است تراکنشی Commit شده باشد ولی رویدادش ثبت نشده باشد. منبع حقیقت مالی `accounts` و `operations` است، نه Log عملیاتی.
- TCP بدون TLS/احراز هویت برای اینترنت عمومی **امن نیست**؛ فقط در محیط آزمایشگاهی شبکهٔ خصوصی استفاده شود.
- لاگ پایهٔ ساخت‌یافته در مرحله ۸ اضافه شد؛ rotation، retention و ابزار جامع عیب‌یابی در مرحله ۹ کامل خواهند شد.

## سه سؤال کوییزی

۱. تفاوت خطاهای پروتکل (`INVALID_JSON`) با خطاهای تجاری (`INSUFFICIENT_FUNDS`) چیست؟
۲. چرا پاسخ `INTERNAL_ERROR` نباید شامل متن خام Exception یا مسیر دیتابیس باشد؟
۳. اگر واریز در SQLite Commit شود اما نوشتن Log یا پاسخ TCP شکست بخورد، چرا Client باید همان `request_id` را تکرار کند؟
