# فاز دوم — زیرمرحله نهم: Log Rotation، Diagnostics و آماده‌سازی Demo

## چه چیزی اضافه شد؟

**۱. محدودیت حجم و نگهداری Log:** هر رویداد یک JSON در یک خط مستقل است. فایل `logs/server.jsonl` اکنون با رسیدن به آستانهٔ حجمی rotate می‌شود؛ فایل فعال و سه نسخهٔ بایگانی `.1` تا `.3` حفظ می‌شوند. مقدار پیش‌فرض `LOG_MAX_BYTES=1048576` و `LOG_BACKUP_COUNT=3` است. این دو کلید در `config/server.env` **اختیاری‌اند**؛ نبودشان باعث خطا نمی‌شود. با تغییر تنظیمات، **سرور باید restart شود**؛ چند فرایند هم‌زمان نباید در یک مسیر log مشترک بنویسند.

**۲. حفاظت از لاگ:** هنگام ساخت فایل اولیه و بعد از rotation، در Unix فایل با permission `0600` ایجاد می‌شود. رویدادها با قفل داخلی logger از چند Thread به‌صورت مرتب نوشته می‌شوند؛ همچنان متن خام درخواست، حساب، مبلغ و موجودی در log قرار نمی‌گیرد. قانون retention **براساس تعداد backup** است، نه عمر روزانه؛ اگر لاگ‌های قدیمی بعد از سه چرخش حذف شوند، بازسازی کل تاریخچه از فایل log ممکن نیست. `operations` در SQLite مرجع اصلی تراکنش مالی است.

**۳. گزارش سرور:** `python -m scripts.log_report` فایل فعال و backupها را read-only خلاصه می‌کند. `python -m scripts.log_report --json` خروجی JSON قابل پردازش تولید می‌کند. `python -m scripts.operational_report` صحت کانفیگ، حسابرسی read-only SQLite و امنیت فایل لاگ را چک می‌کند؛ هیچ TCP request یا تراکنش جدیدی ایجاد نمی‌شود. داده‌های حساس در گزارش چاپ نمی‌شوند، اما در صورت خرابی داده‌های ledger ممکن است audit شناسهٔ درخواست مشکل‌دار را در خطا چاپ کند؛ تنها در ترمینال مطمئن اجرا شود.

**۴. Demo TCP ایمن:** `scripts/demo_readonly.py` مخصوص کپی به Ubuntu Client است و فقط موجودی حساب‌های A1001/A1002/A1003 را می‌خواند، درخواست‌های نامعتبر می‌فرستد و پاسخ چند Client هم‌زمان را مقایسه می‌کند. **هیچ درخواست deposit/withdraw معتبر در آن نیست.** برای فیلم شامل تغییر موجودی، در مرحله دهم از دیتابیس نمایشی جداگانه و سناریوی قابل تکرار استفاده می‌کنیم.

## اجرای مرحله‌ای همراه استاد

- **پیش از نصب PATCH، در ترمینال سرور مرحله هشتم `Ctrl+C` بزن.** تا زمانی که server زنده است فایل Python فعال را تعویض نکن.
- روی ترمینال محلی Mac VS Code و داخل پوشه mini-banking: `unzip -o "$HOME/Downloads/mini-banking-phase2-step9-PATCH.zip" -d .`
- تست Mac: `python -m unittest discover -s tests -v`؛ انتظار **۱۴۷ تست، OK**.
- انتقال از Mac به Ubuntu Server با دستور `rsync -av` که `.venv/`, `data/`, `logs/`, `config/server.env`, `config/client.env`, `__pycache__/`, `*.pyc`, `.git/` را exclude می‌کند.
- تست روی Ubuntu Server: `ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m unittest discover -s tests -v'`؛ انتظار **۱۴۷ تست، OK**.
- راه‌اندازی Server در ترمینال اول: `ssh -t fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m server.main'`؛ ترمینال روشن بماند.
- برای اتصال از Ubuntu Client در ترمینال دیگر: `scp fatemeh@172.20.10.3:/home/fatemeh/mini-banking/scripts/demo_readonly.py ~/demo_readonly.py` و سپس `python3 ~/demo_readonly.py --host 172.20.10.3 --port 5000`.
- مشاهده وضعیت/لاگ روی Ubuntu Server در ترمینال دیگری با `ssh fatemeh@172.20.10.3 'cd ~/mini-banking && .venv/bin/python -m scripts.operational_report'`.

این مراحل را در چت **یک دستور در هر گام** اجرا می‌کنیم. IPها مربوط به VMهای آزمایشگاهی فعلی هستند؛ اگر شبکه عوض شده باشد باید به‌روز شوند.

## آزمون، محدوده و محدودیت‌ها

- ۱۲۸ تست مرحله هشتم بدون بازنویسی منطق بانکی نگه داشته شدند؛ ۱۷ تست جدید شامل rotation/permissions/sanitization/configuration، read-only diagnostics، و TCP concurrent demo اضافه شد.
- `server.jsonl` حتی با Rotation **اتمیک با SQLite نیست**؛ اگر SQLite commit شده ولی log ثبت نشده، request_id و بانک مبنا هستند.
- اجرای موازی **دو پردازش Server** که یک log path مشترک دارند پشتیبانی نمی‌شود؛ محدودیت thread-safe به یک پردازش مربوط است.
- آزمایش TCP با داده‌های ساختگی روی شبکهٔ آزمایشگاهی انجام می‌شود؛ TLS و authentication پیاده‌سازی نشده‌اند.
- تنظیمات log جدید در فایل نمونه تعریف شده‌اند و برای `config/server.env` شخصی الزامی نیستند.

## سه پرسش کوییزی

۱. تفاوت Log Rotation و Log Retention چیست و چرا تعداد فایل‌های backup را محدود می‌کنیم؟
۲. چرا لاگ رویدادها نمی‌تواند جایگزین ledger مالی SQLite شود؟
۳. چطور می‌توانیم چند درخواست هم‌زمان Client را تست کنیم بدون اینکه موجودی واقعی حساب تغییر کند؟

## HOTFIX1 — درخواست‌های هم‌زمان روی Ubuntu

در یک TCP server با `MAX_CLIENTS=5` حتی اگر سمت Client فقط ۴ Thread داشته باشیم،
ممکن است پاسخ قبلی رسیده باشد ولی Thread سرور هنوز `Semaphore` را آزاد نکرده باشد.
در این حالت `SERVER_BUSY` رفتار معتبر و مورد انتظار پروتکل است. کلاینت Demo و کلاینت
تست ACID این خطای **موقت** را حداکثر ۱۶ تلاش با تأخیر تدریجی تکرار می‌کنند.
هر بار **همان `request_id`** ارسال می‌شود. خطاهای دیگر retry نمی‌شوند و اگر بعد از
تلاش‌های محدود همچنان `SERVER_BUSY` باشد، آزمون شکست می‌خورد؛ موفقیت صوری ثبت نمی‌شود.
دو تست رگرسیون جدید اضافه شده است و مجموع تست‌ها به **۱۴۷** رسیده است.
هیچ تغییری در منطق عملیات مالی، داده‌های SQLite یا `MAX_CLIENTS` سرور انجام نشده است.
