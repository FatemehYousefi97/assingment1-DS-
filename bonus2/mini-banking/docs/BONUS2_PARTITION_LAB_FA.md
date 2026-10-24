# راهنمای آزمایش واقعی Bonus 2 روی سه ماشین مجازی

## ۱. توپولوژی ایزوله

| VM | IP فعلی آزمایش قبلی | Bonus 2 | Bonus 1 موجود |
|---|---|---|---|
| Server A | 172.16.119.138 | 5100 / 5101 | 5000 / 5001 (متوقف) |
| Server B | 172.16.119.136 | 5100 / 5101 | 5000 / 5001 (در حال اجرا) |
| Client | 172.16.119.137 | اتصال به 5100 | بدون تغییر |

بررسی کنید هر ماشین IP خود را حفظ کرده باشد (`hostname -I`). اگر تغییر کرده،
در نمونه تنظیمات Bonus 2 مقدار `OTHER_HOST` و دستورات Client را اصلاح کنید.

این راهنما فرض می‌کند ZIP جدید در هر سه Ubuntu در مسیر **جدید و جداگانه** زیر Extract شده است:

`~/bonus2_lab/mini-banking`

**هرگز** روی پوشه `~/bonus1_step3_1/mini-banking` کپی یا تنظیمات قبلی را بازنویسی نکنید.

## ۲. تنظیمات جداگانه (فقط روی A و B)

روی هر دو Server در پوشه Bonus 2:

```bash
cd ~/bonus2_lab/mini-banking
cp config/bonus2_server.example.env config/server.env
```

روی A:

```bash
cp config/bonus2_cluster_A.example.env config/cluster.env
```

روی B:

```bash
cp config/bonus2_cluster_B.example.env config/cluster.env
```

**کلید `CLUSTER_SECRET` را با رشته‌ای تصادفی، مشترک و حداقل ۲۴ کاراکتری
در دو فایل cluster.env عوض کنید؛ کلید نمونه نباید برای استقرار واقعی باقی بماند.**
کلید در فیلم/گزارش نباید دیده شود. فایل `.env` در ZIP تحویل قرار ندارد.

فقط اولین بار در دیتابیس Bonus 2 جداگانه و جدید، روی هر دو VM:

```bash
python3 -m scripts.seed_database
```

این دستور فقط به `data/bonus2_bank.db` که در Bonus 2 server.env تعریف شده، می‌نویسد.
ابتدا مسیر را در `config/server.env` کنترل کنید؛ اگر از وجود دیتابیس قبلی مطمئن نیستید
هیچ `reset` یا `seed` انجام ندهید.

## ۳. اجرای سرورهای جدید بدون توقف Bonus 1

ترمینال جدید Server B، سپس ترمینال جدید Server A:

```bash
cd ~/bonus2_lab/mini-banking
python3 -m server.partition_safe --config config/cluster.env
```

**ترتیب: B سپس A.** تنها حالت `server.partition_safe` را برای سناریوی Network Partition اجرا کنید.

Client از VM سوم:

```bash
cd ~/bonus2_lab/mini-banking
python3 -m client.cluster_client --servers 172.16.119.138:5100 172.16.119.136:5100 --action balance --account A1001
```

از Client بدون ثبت مالی، با کد Python می‌توان وضعیت هر دو Node را دید:

```bash
python3 - <<'PY'
from server.cluster import wire_call
for name, ip in [('A','172.16.119.138'), ('B','172.16.119.136')]:
    print(name, wire_call(ip, 5100, {'kind':'cluster_status'}, 2))
PY
```

قبل از Partition: A `role=PRIMARY, writable=true, bootstrap=READY`، B
`role=BACKUP, writable=false, bootstrap=READY`.

## ۴. تولید بار هنگام قطع لینک

در Client، ترمینال مجزا و **فقط روی دیتابیس Bonus 2 آزمایشی**:

```bash
python3 -m scripts.bonus2_live_client --servers 172.16.119.138:5100 172.16.119.136:5100 --count 100 --workers 3 --interval 0.25 --execute
```

دقت: این دستور **۱۰۰ درخواست واقعی Deposit +1** به دیتابیس آزمایشی ارسال می‌کند.
بدون `--execute` هیچ تراکنشی ارسال نمی‌شود. شناسه هر درخواست یکتا است.
پیام `NOT_CONFIRMED` به معنی نبود قطعی اثر مالی نیست؛ بعداً Ledger را بررسی کنید.

## ۵. ایجاد Network Partition واقعی در دو ماشین زنده

**SSH را قطع نکنید.** در طول اجرای Client، روی ترمینال Server A:

```bash
cd ~/bonus2_lab/mini-banking
bash scripts/bonus2_link.sh block 172.16.119.136
```

و روی ترمینال Server B:

```bash
cd ~/bonus2_lab/mini-banking
bash scripts/bonus2_link.sh block 172.16.119.138
```

این اسکریپت با `sudo iptables` ترافیک peer روی TCP/5101 را DROP می‌کند؛
هر دو پردازش همچنان زنده‌اند و اتصال Client روی TCP/5100 باز می‌ماند.
**این اختلال واقعی در مسیر شبکهٔ بین VMهاست، نه SIGKILL یا توقف فرایند.**
اگر `iptables` نصب نباشد، اسکریپت خطا می‌دهد؛ اجرای آن را حدس نزنید.

پس از چند ثانیه، وضعیت هر دو Node باید نشان دهد:

- A: `healthy=false`, `writable=false` (یا درخواست نوشتن `SERVER_UNAVAILABLE`)
- B: `role=BACKUP`, `writable=false` و هرگز Primary نمی‌شود.
- هر دو Process زنده و قابل دسترس روی 5100 باقی می‌مانند.

این همان تصمیم محافظه‌کارانه Safety-First است: **از کارافتادن موقت پرداخت‌ها مجاز است؛
نوشتن مستقل روی دو سرور مجاز نیست.**

## ۶. Restore ارتباط و بازیابی خودکار

در هر دو سرور، دستور `restore` را با IP طرف مقابل اجرا کنید:

روی A:

```bash
bash scripts/bonus2_link.sh restore 172.16.119.136
```

روی B:

```bash
bash scripts/bonus2_link.sh restore 172.16.119.138
```

A به B متصل می‌شود، Snapshot را از B دریافت می‌کند و پس از تطبیق تاریخچه و SHA256،
به `healthy=true`, `writable=true` بازمی‌گردد. هیچ `reset` دستی لازم نیست.
اگر مغایرت پیدا کند، به‌جای خراب‌کردن دیتا به حالت Failed Closed می‌ماند.

پس از توقف بار و پایان همگام‌سازی، روی هر Server:

```bash
python3 -m scripts.bonus2_verify_local
```

خروجی `BUSINESS_DIGEST`, `BALANCES` و `OPERATIONS` در دو سرور باید
**برابر** باشد. فیلدهای زمانِ ثبت رکوردها عمداً از هش منطقی حذف شده‌اند
زیرا روی دو سرور می‌توانند متفاوت باشند.

بعد از Restore، یک Deposit جدید (ID جدید) از Client بفرستید و در هر دو دیتابیس
موجودی جدید را مشاهده کنید. همچنین Retry همان Request ID قبلی فقط یک اثر مالی دارد.

## ۷. آزمایش‌ها و شواهد لازم برای فیلم

- هنگام قطع ارتباط، هر دو VM سرور روشن و پردازش‌ها فعال نشان داده شوند.
- فقط ترافیک Peer TCP/5101 مسدود شود و Client بتواند هر دو پورت 5100 را ببیند.
- قبل، حین و بعد از Partition وضعیت role/healthy/writable نمایش داده شود.
- در زمان Partition هیچ سروری نوشتن مستقل را تأیید نکند.
- پس از Restore، A مجدداً writable شود و دو Audit Digest برابر باشند.
- در سناریوهای ACK گم‌شده، عملیاتِ B-only پیش از Resume به A منتقل شود؛ تست محلی موجود است.
- خطاها/Timeoutهای Client و محدودیت دسترس‌پذیری را در گزارش صادقانه توصیف کنید.

## ۸. محدوده ادعا و نکات ایمنی

1. Bonus 1: `python3 -m server.cluster` برای Crash-Stop / Failover خودکار.
2. Bonus 2: `python3 -m server.partition_safe` برای شبکهٔ نامطمئن / عدم Split-Brain.
3. Bonus 2 فعلی **Failover خودکار را هنگام Crash فدا می‌کند**؛ B هیچ‌وقت بر اساس Timeout ترفیع نمی‌یابد.
4. این راهکار Partition-Tolerant Availability، Majority Quorum یا تحمل خرابی arbitrary نیست.
5. تست برنامه‌ای با TCP relay محلی، تست **واقعی دو VM** را اثبات نمی‌کند.
6. Firewall باید بعد از آزمایش حتماً در هر دو VM `restore` شود.
7. بعد از Restart B، اگر همگام‌سازی مجدد به علت تاریخچه نامطمئن رد شد، به زور Reset نکنید؛ نیازمند رسیدگی اپراتور است.
8. برای گزارش دانشگاهی سقف **۵ صفحه A4** و برای ویدئو سقف **۵ دقیقه** در PDF اصلی نوشته شده است.
