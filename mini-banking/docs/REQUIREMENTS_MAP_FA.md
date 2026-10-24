# نگاشت الزامات Assignment 1 به مراحل پروژه — تا زیرمرحله ۱۰

مرجع: Assignment 1: Mini Banking Transaction Server، صفحات ۱ تا ۳ و تحلیل فاز اول. این جدول وضعیت **کد تحویلی** تا Step 10 را بیان می‌کند؛ اجرای نهایی روی VMهای دانشجو باید جداگانه تأیید شود.

| الزام صورت مسئله | زیرمرحله | وضعیت تا Step 10 |
| --- | --- | --- |
| Balance/Deposit/Withdraw | ۶ | سه عملیات واقعی متصل به SQLite پیاده شده‌اند. |
| TCP Sockets | ۳ و ۵ | JSON Lines، اعتبارسنجی و پاسخ‌های ساخت‌یافته برقرارند. |
| Several concurrent clients | ۴ | Thread مستقل برای هر Connection پذیرفته‌شده. |
| Maximum simultaneous clients | ۴ | `BoundedSemaphore` و خطای `SERVER_BUSY`. |
| Shared state | ۲ و ۶ | SQLite فایل مشترک؛ Connection اختصاصی هر Worker. |
| Lost update / negative balance | ۶ و ۷ | قفل SQLite Writer، قیود DB و تست‌های هم‌زمان با تطبیق ledger. |
| Atomicity | ۶ و ۷ | UPDATE و INSERT در یک BEGIN IMMEDIATE؛ تزریق خطا و مرگ فرایند قبل از COMMIT آزموده شده. |
| Consistency | ۲، ۶ و ۷ | CHECK، کنترل منطق بانک و حسابرسی read-only سه حساب seed شده. |
| Isolation | ۷ | WAL snapshot، انتظار Writer دوم، تست ۱۲۰ واریز و چندین برداشت هم‌زمان. |
| Durability | ۷ و ۱۰ | WAL + synchronous FULL و آزمون قطع فرایند؛ سناریوی Stop/Resume دادهٔ Demo در ۱۰ آماده شده و اجرای آن روی VM دانشجو باید جداگانه تأیید شود. |
| Six required error scenarios | ۵، ۶ و ۸ | اعتبارسنجی، خطای بانک، timeout، خطای framing، خطای Worker و پاسخ امن در مرحله ۸ تست شدند. |
| Request/response logs | ۸ و ۹ | در ۸ ثبت JSONL چندنخی با شناسه درخواست و کد نتیجه پیاده شد؛ در ۹ rotation/retention برحسب تعداد فایل و گزارش عملیاتی read-only اجرا شدند. |
| Distinct Server/Client VMs | ۳ تا ۶ و ۱۰ | تست واقعی TCP و عملیات بانکی بین دو VM در محیط دانشجو موفق؛ بررسی نهایی در ۱۰. |
| Demo read-only آماده‌سازی | ۹ | ابزار مستقل روی Ubuntu Client برای Balance و خطا و concurrent reads، بدون تغییر دیتابیس. |
| Final report and demo | ۱۰ | اسکریپت‌ها، گزارش نهایی، راهنمای ویدئو و بسته نصب آماده‌اند؛ ضبط واقعی فیلم و تأیید روی VM دانشجو باقی است. |

**تست‌های نسخه Step 10:** ۱۵۵ تست خودکار در محیط ساخت (شامل HOTFIX1 با ۱۴۷ تست مرحله قبل)؛ ۸ سناریوی منتخب پروب ACID؛ audit زنده صرفاً خواندنی و مخصوص حساب‌های seeded.

**اختیاری:** backup server / leader election / split-brain و سایر Bonusهای PDF هنوز انجام نشده‌اند.

**ایزوله‌سازی مرحله ۱۰:** `scripts.final_demo_server` از دیتابیس `data/presentation_demo_bank.db` با حساب نشانه استفاده می‌کند؛ `scripts.final_demo_client` قبل از هر نوشتن، حساب نشانه را از TCP بررسی می‌کند. `scripts.final_demo_report` دیتابیس نمایشی را صرفاً خواندنی ممیزی می‌کند.
