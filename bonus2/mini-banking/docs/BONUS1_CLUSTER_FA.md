# Bonus 1 — Primary/Backup Cluster (نسخه آزمایشی)

## دامنه و محدودیت
این پیاده‌سازی برای آزمایش crash-stop روی شبکه آزمایشگاهی قابل اعتماد است؛ در برابر network partition / split-brain تضمین ایمنی نمی‌دهد. برگشت خودکار سرور A به کلاستر پیاده نشده و قبل از راه‌اندازی مجدد باید رویه reconciliation انجام شود. از این پروژه برای داده مالی واقعی استفاده نکنید.

## استقرار سه VM
کل پروژه را روی Server A و Server B و client VM کپی کنید. Python >= 3.11 لازم است. برای هر سرور، فایل config/server.env را از config/server.example.env بسازید. کلیدهای SERVER_HOST, SERVER_PORT, DB_PATH و LOG_PATH را تنظیم کنید؛ SERVER_PORT در هر VM باید همان CLIENT_PORT در cluster.env باشد. برای هر سرور مسیر DB_PATH مستقل استفاده کنید. در هر سرور یک بار، صرفاً روی دیتابیس تازه و آزمایشی، `python3 -m scripts.seed_database` اجرا کنید؛ هرگز روی دیتابیس عملیاتیِ از پیش دارای داده seed/reset انجام ندهید. موجودی اولیه هر دو دیتابیس باید یکسان باشد.

روی A فایل config/cluster.env را با این نمونه بسازید (IP ها را با IP واقعی VM ها جایگزین کنید):
```
NODE_ID=A
CLUSTER_ROLE=PRIMARY
CLIENT_HOST=0.0.0.0
CLIENT_PORT=5000
PEER_HOST=0.0.0.0
PEER_PORT=5001
OTHER_HOST=10.0.0.12
OTHER_PEER_PORT=5001
CLUSTER_SECRET=REPLACE_WITH_SAME_LONG_RANDOM_SECRET_ON_BOTH
HEARTBEAT_INTERVAL=0.3
FAILURE_TIMEOUT=2.5
REPLICATION_TIMEOUT=1.2
RECONNECT_TIMEOUT=0.25
```
روی B مشابه همین است ولی `NODE_ID=B`, `CLUSTER_ROLE=BACKUP`, `OTHER_HOST=10.0.0.11` (IP سرور A). برای peer پورت 5001 و client پورت 5000 را در فایروال دو VM باز کنید. `SERVER_HOST=0.0.0.0` و `SERVER_PORT=5000` در server.env تنظیم شود.

ابتدا روی B، سپس A اجرا کنید:
```
python3 -m server.cluster --config config/cluster.env
```
روی VM کلاینت (با IPهای واقعی):
```
python3 -m client.cluster_client --servers 10.0.0.11:5000 10.0.0.12:5000 --action balance --account A1001
python3 -m client.cluster_client --servers 10.0.0.11:5000 10.0.0.12:5000 --action deposit --account A1001 --amount 50 --request-id demo-unique-001
```
Request ID را در retry همان عملیات ثابت نگه دارید؛ برای تراکنش جدید شناسه جدید بدهید. هنگام اجرای درخواست‌های پیوسته، پردازش A را kill کنید؛ پس از timeout، B باید primary شود. وضعیت هر سرور را می‌توان با درخواست JSON `{"kind":"cluster_status"}` مشاهده کرد.

## نحوه کار
در زمان عادی A درخواست مالی را با request_id ثابت روی B اعمال و به صورت durable ثبت می‌کند؛ سپس همان درخواست را روی دیتابیس محلی اعمال و پاسخ می‌دهد. B هنگام promote عملیات جدید را روی دیتابیس خودش انجام می‌دهد و درخواست تکراری را از جدول پایدار عملیات بازیابی می‌کند. در صورت ابهام replication، A برای writeهای بعدی fail closed می‌شود.

## محدودیت مهم
این روش 2PC/consensus نیست؛ اگر crash/partition به مدل crash-stop با شبکه قابل‌اعتماد محدود نباشد، امکان وضعیت ناسازگار وجود دارد. تست خاموشی VM واقعی، crash injection در همه مرزهای commit، simultaneous clients و restore/rejoin روی 3 VM باید جدا اجرا شود. پایش heartbeat تضمین تمایز partition از crash نیست.

## مرحله دوم: Initial State Synchronization

- Primary هنگام راه‌اندازی تا قبل از دریافت تأیید پایدار Snapshot در حالت `BOOTSTRAPPING` و `healthy=false` است؛ درخواست‌های مالی را با `SERVER_UNAVAILABLE` رد می‌کند.
- با قفل `Cluster.lock` درخواست‌های همان فرایند را متوقف و با `sqlite3.Connection.backup()` یک تصویر سازگار SQLite در پوشه موقت تولید می‌کند؛ انتقال با SHA-256 بررسی می‌شود. **در این مدت نباید سرور بانکی مستقل دیگری همان دیتابیس Primary را تغییر دهد.**
- Backup داده دریافتی را در فایل موقت جداگانه می‌نویسد؛ `integrity_check`، نسخه Schema، ستون‌های اصلی، نوع/موجودی حساب‌ها و سوابق عملیات را اعتبارسنجی می‌کند. اگر سوابق Backup زیرمجموعه سازگار Snapshot نباشند، وضعیت `FAILED` می‌شود و جایگزینی صورت نمی‌گیرد. همچنین وضعیت قدیمی غیر Seed و Promotion Marker مانع نصب هستند.
- نصب با یک `BEGIN IMMEDIATE` انجام می‌شود: حساب‌ها و تمام سطرهای `operations` همراه با `cluster_bootstrap.ready=1` اتمی Commit می‌شوند. `cluster_state.promoted` هرگز با Snapshot بازنویسی نمی‌شود. هر خطا باعث Rollback است؛ WAL و دیتابیس زنده مستقیماً با فایل جدید جایگزین نمی‌شوند.
- Backup قبل از READY اجازه Promotion یا Replication ندارد. READY بعد از Restart برای Backup ارتقانیافته حفظ می‌شود؛ برای Backup عادی تا همگام‌سازی مجدد غیرفعال است.
- Primary پس از تأیید Hash و READY روی Backup فعال می‌شود. در صورت شکست Bootstrap سیستم Fail Closed است و نیاز به راه‌اندازی مجدد پس از رفع علت دارد.
- این پروتکل *quorum/fencing در network partition* ارائه نمی‌کند؛ Bonus 2 هنوز اجرا نشده است. محدودیت دیگر: اندازه تصویر دریافتی حداکثر تقریباً ۹ مگابایت است (مناسب تکلیف دانشگاهی). Snapshotها شامل جداول مالی و نسخه Schema هستند؛ Markerهای محلی کلاستر عمداً حفظ می‌شوند.

### تست‌های مرحله دوم

```bash
python -m unittest tests_manual.test_initial_sync_safety -v
python tests_manual/test_initial_sync.py
```

این تست‌ها در پوشه‌های موقت پایگاه داده مستقل می‌سازند و هیچ دیتابیس عملیاتی را Reset نمی‌کنند.

## مرحله ۲.۱ — بازیابی ACK گم‌شده Bootstrap

Primary در صورت قطع اتصال یا Timeout در حین دریافت پاسخ نصب Snapshot، همان Payload و همان Digest را حداکثر سه بار ارسال می‌کند. Backup پس از نصب موفق فقط در صورت برابری کامل Digest با نشانگر پایدار و برابری دقیق تمام سطرهای accounts و operations با Snapshot اعتبارسنجی‌شده، ACK تکراری بازمی‌گرداند. پاسخ تکراری هیچ نوشتن جدیدی انجام نمی‌دهد. اگر Backup ارتقا یافته باشد یا رکورد جدید، موجودی متفاوت، تاریخچه ناسازگار یا Digest متفاوت ببیند، درخواست رد می‌شود و داده‌های موجود حفظ می‌شوند. پیام ردشده READY قبلی را از بین نمی‌برد. Restart شدن Primary پس از Promotion همچنان با NOT_BACKUP متوقف می‌شود. طراحی برای Network Partition و Split Brain ضمانت ندارد.

### وضعیت آزمون محیط ساخت

تست‌های مستقل RecoveryTests: ۱۶ تست، Exit Code صفر. تست ۸گانه پیشین: ۸ تست، Exit Code صفر. اجرای مجدد پذیرش یکپارچه در این محیط قبل از رسیدن به مرحله اتصال و Failover، هنگام اجرای subprocess ساخت دیتابیس نمونه با TimeoutExpired پس از ۱۰ ثانیه متوقف شد. موفقیت سناریوی ۶۰۰/۷۰۰ در همین نسخه مجدداً اثبات نشده است و اجرای مستقل روی Ubuntu VM ضروری است.

تلاش تکمیلی: مقداردهی اولیه دیتابیس‌های موقت مستقیماً با تابع initialize_database موفق شد و وضعیت اولیه A=600/B=500 تأیید شد؛ ولی فرایند تست هنگام انتظار برای Listener سرور B با Timeout متوقف شد. بنابراین سناریوی End-to-End هنوز نیازمند اجرای مجدد در محیط مناسب است.
