# راهنمای نمایش عملی Mini Banking — Bonus 1

## معماری آزمایش
سه ماشین مجازی مستقل:
- Server A: 172.16.119.138
- Server B: 172.16.119.136
- Client:   172.16.119.137

آدرس‌ها مربوط به محیط آزمایش فعلی هستند و در محیط دیگر باید تغییر کنند.

تمام دستورهای Python از پوشه اصلی mini-banking اجرا شوند.

## 1. نمایش زنده تراکنش‌ها
روی ماشین Server B:

python3 -u demos/bonus1_live_monitor_v2.py

مانیتور تغییرات جدید جدول operations را نمایش می‌دهد.
مانیتور فقط خواندنی است و دیتابیس را تغییر نمی‌دهد.

## 2. Atomicity — خطا و Rollback
روی ماشین Client:

PYTHONPATH="$PWD" python3 demos/bonus1_atomicity_demo.py

سناریو:
موجودی 1000، واریز آزمایشی 99، تزریق خطا.
نتیجه مورد انتظار: موجودی 1000 و Ledger برابر صفر.
آزمایش روی دیتابیس موقت اجرا می‌شود.

## 3. Durability — بقای Commit پس از SIGKILL
روی ماشین Client:

PYTHONPATH="$PWD" python3 demos/bonus1_durability_demo.py

سناریو:
موجودی 1000، واریز موفق 75، توقف ناگهانی پردازش.
نتیجه مورد انتظار: موجودی 1075 و یک رکورد Ledger.
آزمایش روی دیتابیس موقت اجرا می‌شود.

## 4. Concurrency — پانصد برداشت
ابتدا Live Monitor را روی سرور فعال اجرا کنید.
سپس روی Client:

PYTHONPATH="$PWD" python3 -u demos/bonus1_500_withdraw.py --servers 172.16.119.136:5000 172.16.119.138:5000

500 برداشت یک‌واحدی توسط 3 Worker هم‌زمان ارسال می‌شود.
موجودی هدف = موجودی اولیه منهای برداشت‌های ثبت‌شده.
برای اجرای موفق، موجودی اولیه باید حداقل 500 باشد.
این برنامه روی دیتابیس واقعی Cluster اثر مالی می‌گذارد.

## 5. Client-side Failover
روی Client:

python3 -m client.cluster_client \
  --servers 172.16.119.138:5000 172.16.119.136:5000 \
  --action balance --account A1001

وقتی A از دسترس خارج و B به Primary ارتقا یافته باشد،
Client باید بتواند از B پاسخ بگیرد.

## 6. نتایج تأییدشده آزمایش فعلی
- Atomicity: PASS
- Durability پس از SIGKILL پردازش آزمایشی: PASS
- 500 برداشت هم‌زمان: 500 موفق، صفر پاسخ ناموفق
- ممیزی SQLite: 500 شناسه یکتا و صفر شناسه گم‌شده
- موجودی پس از آزمایش 500 برداشت: 1129
- Failover: سرور A ناموجود و سرور B در نقش PRIMARY
- Error Handling: سناریوهای اصلی با موفقیت رد شدند

## ملاحظات
- آزمایش‌های دیتابیس موقت، جایگزین تست Crash واقعی Cluster نیستند.
- برنامه 500 برداشت، آدرس‌های محیط فعلی را در خود دارد.
- پس از Crash شدن A، تا زمان بازیابی آن افزونگی وجود ندارد.
- رفتار Network Partition / Split Brain مربوط به Bonus 2 است.

## 7. Error Handling — شش سناریوی خطا

روی ماشین Client، از پوشه اصلی پروژه:

PYTHONPATH="$PWD" python3 -u demos/bonus1_error_handling_demo.py \
  --host 172.16.119.136 --port 5000

این اسکریپت شش سناریو را بررسی می‌کند:
1. حساب ناموجود: ACCOUNT_NOT_FOUND
2. موجودی ناکافی: INSUFFICIENT_FUNDS
3. مبلغ صفر: INVALID_AMOUNT
4. عملیات ناشناخته: INVALID_ACTION
5. حذف فیلد account: INVALID_ACCOUNT
6. JSON خراب: INVALID_REQUEST

در پایان، موجودی قبل و بعد و سلامت سرور بررسی می‌شود.

نتیجه تأییدشده در آزمایش:
6/6 PASS
موجودی اولیه: 1129
موجودی نهایی: 1129
Server Healthy: True

نکته:
بعضی درخواست‌های نامعتبر پیش از ثبت در Ledger رد می‌شوند.
ثبت یک درخواست با وضعیت error به معنای اجرای عملیات مالی نیست.
آدرس --host باید مطابق IP سرور Primary فعال تنظیم شود.

## 8. اجرای ایمن و ممیزی نهایی 500 تراکنش

دستور بخش 4 بدون --execute فقط Dry Run است و هیچ
درخواست بانکی ارسال نمی‌کند.

برای اجرای واقعی باید گزینه --execute نیز اضافه شود.
این کار 500 برداشت جدید روی دیتابیس فعال انجام می‌دهد.
پیش از اجرا، موجودی کافی را بررسی کنید.

نتیجه اجرای اول:
Run ID: 97088bd7
500 برداشت موفق
موجودی: 1629 -> 1129

نتیجه اجرای دوم:
Run ID: fd8d8188
500 برداشت موفق
موجودی: 1129 -> 629

ممیزی مستقل SQLite اجرای دوم:
Ledger rows: 500
Unique request IDs: 500
Valid withdrawals: 500
Missing IDs: 0
Unexpected IDs: 0
Result: PASS

تعداد کل برداشت‌های موفق در دو اجرا: 1000
آخرین موجودی تأییدشده حساب A1001: 629

توجه: اعداد موجودی مربوط به آزمایش فعلی هستند.

## 9. راه‌اندازی پروژه پس از استخراج ZIP

فایل‌های تنظیمات اختصاصی ماشین‌های مجازی عمداً
در بسته تحویلی وجود ندارند.

از پوشه اصلی mini-banking، تنظیمات اولیه را بسازید:

cp config/server.example.env config/server.env
cp config/client.example.env config/client.env
cp config/cluster.example.env config/cluster.env

مقادیر آدرس IP، پورت و نقش سرورها را متناسب با
ماشین‌های مجازی خود تنظیم کنید.

فایل‌های نمونه صرفاً الگو هستند؛ برای راه‌اندازی واقعی
Primary-Backup باید تنظیمات Cluster بررسی شوند.

اجرای تست‌های Regression:

python3 -m unittest discover -s tests -p 'test_*.py' -v

نتیجه تأییدشده روی نسخه استخراج‌شده ZIP:
Ran 160 tests
OK
Exit Code: 0

توجه:
این دستور فقط تست‌های پوشه tests را اجرا می‌کند.
تست‌های مستقل Process-level Crash و آزمایش‌های
چندماشینه باید جداگانه اجرا و گزارش شوند.

## 10. اعتبارسنجی Atomicity و Durability از ZIP

نسخه استخراج‌شده Candidate در محیط موقت آزمایش شد.

Atomicity:
Balance before: 1000
Injected failure before COMMIT
Balance after: 1000
Ledger rows: 0
Result: PASS

Durability:
Balance before: 1000
Committed deposit: +75
Worker terminated by SIGKILL
Balance after reopen: 1075
Ledger rows: 1
Result: PASS

Both demo exit codes: 0

این دموها از دیتابیس موقت استفاده می‌کنند و
جایگزین تست Process-level Crash کلاستر نیستند.
