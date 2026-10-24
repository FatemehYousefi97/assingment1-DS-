# Mini Banking Transaction Server — Bonus 1

## شروع سریع

این پروژه شامل پیاده‌سازی Primary–Backup، تست‌های
Regression و ابزارهای نمایش عملی تراکنش‌های بانکی است.

### 1. ساخت تنظیمات محلی

پس از استخراج ZIP، از پوشه mini-banking:

cp config/server.example.env config/server.env
cp config/client.example.env config/client.env
cp config/cluster.example.env config/cluster.env

این فایل‌ها نمونه هستند. قبل از اجرای واقعی Cluster،
آدرس‌ها، نقش سرورها و تنظیمات هر ماشین را اصلاح کنید.

### 2. اجرای تست‌های Regression

python3 -m unittest discover -s tests -p 'test_*.py' -v

نتیجه تأییدشده: 160 تست موفق، Exit Code صفر.

### 3. اجرای دموهای ACID

از ریشه پروژه:

PYTHONPATH="$PWD" python3 demos/bonus1_atomicity_demo.py

PYTHONPATH="$PWD" python3 demos/bonus1_durability_demo.py

هر دو دمو از دیتابیس موقت استفاده می‌کنند.
نتیجه تأییدشده: PASS برای هر دو.

### 4. نمایش زنده و تست‌های شبکه

راهنمای کامل فارسی:

demos/README_FA.md

این فایل شامل Live Monitor، Failover،
Error Handling و آزمایش 500 تراکنش است.

### 5. هشدار اجرای تراکنش واقعی

دموی 500 برداشت در حالت عادی Dry Run است.
گزینه --execute باعث ارسال برداشت‌های واقعی
به سرور فعال می‌شود و فقط باید آگاهانه استفاده شود.

### 6. محدوده اعتبارسنجی

تست‌های Regression و دموهای Atomicity و Durability
روی پروژه استخراج‌شده از ZIP موفق بوده‌اند.

سناریوهای واقعی Process-level Crash و
Primary–Backup باید جداگانه ارزیابی شوند.

این بسته مربوط به Bonus 1 است.
Bonus 2 و Network Partition جزو این مرحله نیستند.
