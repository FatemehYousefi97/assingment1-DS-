# گزارش مرحله ۳.۱ — رفع ضعف Test Harness و اعتبارسنجی Crash

تاریخ اجرا: ۲۰۲۶/۱۰/۲۱ — محیط: یک سیستم Linux با دو پردازش جداگانه Server A و Server B، TCP loopback، و **دو SQLite مستقل در پوشه موقت برای هر تست**. اجرای واقعی روی سه VM انجام نشده است.

## یافته علت Timeout

- خطای تاریخی در `test_step3_crash_windows.py` از `eventually(lambda: status(1)['bootstrap'] == 'BOOTSTRAPPING')` گزارش شده بود؛ انتظار برای پاسخ Listener سرور B به Timeout رسید. هیچ خروجی stderr و اطلاعات returncode ثبت نشده بود.
- **این Timeout در ممیزی مجددِ سورس دست‌نخورده بازتولید نشد**: هر چهار Fault Point قدیمی با Exit Code 0 گذشتند. در نتیجه علت فیزیکی همان اجرای تاریخی (تصادم پورت، Exception، شرایط موقت محیط یا ...) به‌طور قطعی قابل تعیین نیست.
- نقص قطعی *تشخیص خطا* در Harness مشخص و اصلاح شد: انتظار کور بدون بررسی زودهنگام Exit Code کودک؛ جدانکردن دسترس‌پذیری TCP از READY منطقی؛ نبود لاگ stderr در پیام خطای Timeout؛ انتخاب پورت‌ها بدون تضمین متمایزبودن؛ پاک‌سازی ناکافی پس از شکست.
- تست مستقل «startup invalid config» ثابت کرد Harness جدید خروج زودهنگام را بلافاصله با Traceback و return code گزارش می‌کند، نه Timeout مبهم.

## اصلاحات محدود

- `tests_manual/test_step3_crash_windows.py`: Harness با `unittest`، پورت‌های متمایز، دو دیتابیس و تنظیمات مستقل، Log stdout/stderr و JSONL مستقل، deadline و probe جداگانه TCP/Bootstrap/Role، fail-fast و cleanup کامل.
- `server/cluster.py`: نقاط Fault Injection با متغیر `BANKING_TEST_CRASH_POINT`؛ `SIGKILL` واقعی به جای `os._exit(79)`؛ نقاط جدید قبل از Durable Replication، قبل/بعد از Commit Primary، قبل از Response؛ تست گم‌شدن ACK Bootstrap (فقط یک بار) و ACK Replication (صرفاً در حالت تست).
- `config/server.env` و `config/client.env`: پیکربندی نمونه محلی (127.0.0.1)، **باید روی ماشین‌های مجازی متناسب با IP واقعی تنظیم شود**؛ فایل‌های نمونه `.example.env` نیز حفظ شده‌اند.
- `data/.gitkeep`، `logs/.gitkeep`: بازگردانی پوشه‌های ضروری که در ZIP مبنا وجود نداشتند. هیچ DB تولیدی ساخته یا بسته‌بندی نشده است.
- **بدون تغییر:** `server/database.py`، `server/banking_service.py`، `client/cluster_client.py`.

## پنجره‌های خرابی — نتایج عملی همراه با بررسی مستقیم SQLite

| سناریو | A پس از خرابی | B پس از خرابی | نتیجه ثبت‌شده |
|---|---|---|---|
| SIGKILL قبل از Replication | ۵۰۰، بدون رکورد | ۵۰۰، بدون رکورد | PASS؛ B ارتقا و با Retry یک‌بار به ۶۰۰ رسید |
| SIGKILL روی B هنگام Replication، قبل از Durable | ۵۰۰ | ۵۰۰ | PASS؛ A فاقد Success و Fail-Closed |
| SIGKILL روی B بعد از Durable، پیش از ACK | ۵۰۰ | ۶۰۰، یک رکورد | PASS؛ A فاقد Success و Fail-Closed؛ بازیابی خودکار در این حالت اثبات نشده |
| SIGKILL روی A پیش از Commit Primary | ۵۰۰ | ۶۰۰، یک رکورد | PASS؛ B ارتقا، Retry همان نتیجه ۶۰۰ |
| SIGKILL روی A پس از ACK Backup، پیش از Commit Primary | ۵۰۰ | ۶۰۰ | PASS؛ B ارتقا، Retry بدون دو بار اعمال |
| SIGKILL روی A پس از Commit Primary | ۶۰۰ | ۶۰۰ | PASS؛ B ارتقا، Retry بدون دو بار اعمال |
| SIGKILL روی A پیش از Response Client | ۶۰۰ | ۶۰۰ | PASS؛ B ارتقا، Retry بدون دو بار اعمال |
| Response سمت Client گم شود، بدون Crash | ۶۰۰ | ۶۰۰ | PASS؛ درخواست مجدد Replay و موجودی ثابت |
| Request ID تکراری | ۶۰۰ | ۶۰۰ | PASS؛ تنها یک رکورد هر گره |
| Request ID یکسان، Payload متفاوت | ۶۰۰ | ۶۰۰ | PASS؛ `REQUEST_ID_CONFLICT`، بدون تغییر |
| گم‌شدن ACK در Replication بعد از Durable (B روشن است) | ۵۰۰، Fail-Closed | ۶۰۰ | PASS؛ B ارتقا و Retry قبلی را برگرداند |
| حالت سالم، دو عملیات | ۵۶۰ | ۵۶۰ | PASS؛ تاریخچه پایدار معنادار هر دو گره منطبق |
| عدم Success با خرابی B | ۵۰۰ | ۵۰۰ | PASS؛ درخواست‌های بعدی در A نیز رد شدند |
| TCP listener بدون READY | ۵۰۰ | ۵۰۰ | PASS؛ B تا Bootstrap آماده Promotion نیست |
| گم‌شدن ACK در Bootstrap | ۵۰۰ | ۵۰۰ | PASS؛ Bootstrap Retry با همان Digest و READY پایدار |
| خطای زودهنگام Startup B | — | — | PASS؛ تشخیص و Traceback فوری به جای انتظار تا Timeout |

در تست‌های SIGKILL، returncode فرایند هدف معادل `-SIGKILL` بررسی شد. وضعیت پایدار حساب‌ها، عملیات، Promotion Marker و `PRAGMA integrity_check` به‌صورت مستقیم از SQLite خوانده شد. `created_at` دو گره لزوماً برابر نیست؛ تطابق تاریخچه بر اساس شناسه درخواست، نوع عملیات، مبلغ، نتیجه و موجودی قبل/بعد بررسی شد.

## نتیجه اجراها

| گروه | نتیجه | Exit code |
|---|---|---:|
| Crash/Fault Tests | ۱۶ PASS، ۰ Fail | 0 |
| Bootstrap Recovery | ۲۴ PASS، ۰ Fail | 0 |
| Initial Sync Safety | ۸ PASS، ۰ Fail | 0 |
| موجودی ۶۰۰، Kill، Promotion، Retry بدون ۷۰۰ | PASS | 0 |
| Regression اصلی | ۱۶۰ PASS + ۵۸ Subtest موفق، ۰ Fail، ۰ Skip | 0 |

لاگ‌های واقعی در `reports/STEP3_1_*` موجودند؛ بار اول Regression روی ZIP مبنا ۴ Failure ناشی از نبود دو فایل تنظیمات و دو پوشه داشت، که با افزودن نمونه‌های بی‌خطر برطرف شد.

## هشدارها و محدودیت‌های باقیمانده

- در تست‌های قدیمی Snapshot، `ResourceWarning: unclosed database` مربوط به استفاده از `with sqlite3.connect(...)` در helper تست ثبت شد؛ این الگو **خود اتصال را نمی‌بندد**. لایه `database_connection` در سورس اصلی از `finally: conn.close()` استفاده می‌کند و در این مرحله تغییر داده نشد. این هشدارها در تست‌های جدید Harness با `contextlib.closing` رفع شده‌اند ولی helperهای قدیمی هنوز نیاز به نظافت دارند.
- **Availability بعد از Crash خود Backup، وقتی B تراکنشی را پایدار کرده اما ACK هنوز ارسال نشده، تضمین نشده است:** A به‌درستی Fail-Closed می‌شود؛ پیوستن مجدد خودکار و reconciliation امن هنوز وجود ندارد. این مورد نباید به‌عنوان بازیابی کامل علامت بخورد.
- Heartbeat به تنهایی مرز Crash-Stop و Network Partition را تشخیص نمی‌دهد. Quorum / Split Brain / Bonus 2 در این مرحله پیاده‌سازی نشده است.
- هیچ تست واقعی سه VM یا قطع شبکه فیزیکی اجرا نشده است.
- فایل‌های نمونه تنظیمات توسعه برای localhost هستند؛ برای VMها باید IP و secret امن پیکربندی شوند.

**جمع‌بندی:** رفع ابهام Timeout در Harness و تست‌های Process-level مرحله ۳.۱ با Exit Code صفر موفق شد. این به معنی تضمین Availability در همه Fault Modelها یا تکمیل Bonus 1 نیست.
