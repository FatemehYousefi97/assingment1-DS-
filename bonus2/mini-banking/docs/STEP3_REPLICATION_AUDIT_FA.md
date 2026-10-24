# مرحله سوم — ممیزی محدود پروتکل Replication

## مسیر Commit در کد
1. Primary، درخواست مالی را با قفل سطح فرایند سریالی می‌کند.
2. `replicate` روی Backup فراخوانی می‌شود؛ Backup با `BEGIN IMMEDIATE` در SQLite مانده حساب و ردیف `operations` را اتمی و پایدار می‌کند.
3. ACK موفق Backup فقط پس از بازگشت `process_banking_request` ارسال می‌شود.
4. Primary همان تراکنش را با SQLite محلی اعمال می‌کند؛ پاسخ‌های دو طرف مقایسه می‌شوند.
5. Success به Client پس از Commit محلی و تطابق جواب‌ها بازگردانده می‌شود.
6. در Timeout یا پاسخ نامعتبر Backup، Primary به `REPLICATION_UNCERTAIN` رفته و از پذیرش عملیات بعدی خودداری می‌کند.

## پنجره‌های خرابی
| نقطه | Backup | Primary | Recovery در مدل Crash-Stop |
|---|---|---|---|
| قبل از Replication | بدون تغییر | بدون تغییر | Retry پس از Promotion اعمال یک‌باره |
| پس از Commit روی Backup و قبل از ACK | اعمال‌شده | بدون تغییر | Primary Fail-Closed؛ پس از Crash واقعی A، Retry با همان ID تکراری شناخته می‌شود |
| پس از ACK و پیش از Commit Primary | اعمال‌شده | بدون تغییر | Promotion، نتیجه پایدار Backup را بازمی‌گرداند |
| پس از Commit Primary و پیش از Response | اعمال‌شده | اعمال‌شده | Retry همان ID بدون اعمال مجدد |
| پاسخ گم‌شده | اعمال‌شده | اعمال‌شده یا نامشخص | با شناسه ثابت Retry؛ نتیجه از `operations` پایدار |

## تغییرات مرحله سوم
فقط در `server/cluster.py` نقاط Fault Injection از طریق `BANKING_TEST_CRASH_POINT` اضافه شده‌اند. متغیر پیش‌فرض تنظیم نشده است و هیچ رفتار بانکی تولیدی تغییر نکرده است. فایل `tests_manual/test_step3_crash_windows.py` آزمون مستقل Crash-Process است، اما در این اجرا تا انتهای موفق نرسید و نتایج آن نباید PASS معرفی شوند.

## شواهد واقعی همین اجرا
- `tests/test_banking.py`، `tests/test_database.py` و `tests/test_transactions.py`: 47 passed, Exit 0 (ثبت در `reports/STEP3_REGRESSION_SUBSET.log`).
- `tests_manual/test_step3_crash_windows.py`: FAILED/TIMEOUT در انتظار listener بکاپ قبل از تزریق Crash؛ شواهد برای پنجره‌های Crash کافی نیست.
- 160 تست کامل، 24 تست Bootstrap Recovery، 8 تست Safety و سناریوی 600: در این مرحله مجدداً با خروجی موفق نهایی اجرا نشده‌اند.

## محدودیت‌ها
- ادعای تضمین کامل No-Loss/No-Duplicate هنوز نیازمند اجرای موفق Fault Injection در تمام مرزهای Commit است.
- Network Partition، Fencing و Split Brain در دامنه این مرحله نیستند؛ Timeout قلب‌تپش تشخیص قطعی Crash نیست.
- نصب واقعی روی سه VM بررسی نشده است.
