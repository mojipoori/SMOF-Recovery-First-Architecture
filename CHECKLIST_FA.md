# چک‌لیست نصب و پذیرش SMOF Recovery-First

## پیش از نصب
- [ ] هر دو ترمینال Model Server و Math Agent را متوقف کن.
- [ ] نسخهٔ پشتیبان از پوشهٔ پروژه داشته باش.
- [ ] مسیر `ProjectRoot` را هنگام اجرای Installer درست وارد کن.
- [ ] کلید `REQUESTY_API_KEY` در Environment Variables تنظیم باشد و در لاگ/کد درج نشده باشد.

## نصب
- [ ] `install.ps1` را با مسیر واقعی پروژه اجرا کن.
- [ ] وجود Backup در `_backups/smof_recovery_*` را بررسی کن.
- [ ] وابستگی‌های اصلی را با `python -m pip install -r requirements.txt` نصب/تکمیل کن.
- [ ] `python -m compileall -q .` بدون خطا اجرا شود.
- [ ] `python -m unittest discover -s tests -v` تمام تست‌ها را پاس کند.

## پیکربندی مدل
- [ ] Model Server با `python model_server.py --model requesty` اجرا شود.
- [ ] `/health` مدل و قابلیت tool calling را نشان دهد.
- [ ] در صورت تمایل برای Analyzer/Planner/Generator/Blind Reviewer/Contextual Reviewer/Verifier/Recovery/Alternative Solver/Answer مدل جدا تعریف شود.
- [ ] مطمئن شو overrideها مدل‌های واقعاً قابل‌دسترسی در Requesty هستند.

## پذیرش چرخه بازیابی
- [ ] خطای ساختگی یک Agent به `recovery_controller` برود، نه Failure Handler.
- [ ] اجرای بیش از ۲۰ تولید کد امکان‌پذیر باشد.
- [ ] اجرای بیش از ۲۰۰ مرحلهٔ Orchestrator امکان‌پذیر باشد.
- [ ] شکست یکسان بیش از ۴ بار باعث توقف نشود.
- [ ] Planner و Analyzer بتوانند بیش از سقف‌های قبلی بازنگری کنند.
- [ ] Tool Calling بیش از ۵ دور و بیش از ۱۰ فراخوانی ادامه پیدا کند.
- [ ] HTTP 429 عمومی به‌عنوان rate limit قابل‌بازیابی شناخته شود.
- [ ] HTTP 5xx و قطع SSE به Recovery برسند.
- [ ] پیام صریح `insufficient_quota`/`insufficient_credits`/`no credits remaining` وضعیت `requesty_exhausted` بسازد.
- [ ] سیگنال اتمام اعتبار توسط Analyzer/Planner/Verifier/Reviewer/Recovery بلعیده نشود.
- [ ] پیشنهاد Recovery برای Agent بدون پیش‌نیاز رد شود.
- [ ] Verifier نامعتبر مستقیم وارد حلقهٔ خودش نشود.
- [ ] پاسخ نادرست با `verification_status=FAILED` هرگز به Answer Generator نرسد.
- [ ] `INCONCLUSIVE` فقط به معنی نبود شواهد کافی باشد و به‌اشتباه `VERIFIED` نشود.
- [ ] Answer Generator با خطا به Recovery برگردد.

## اجرای واقعی
- [ ] Model Server را با Requesty واقعی اجرا کن.
- [ ] Math Agent را با `python main.py` اجرا کن.
- [ ] یک مسئلهٔ ساده مانند `What is 2 + 2?` را حل کن.
- [ ] یک مسئلهٔ نمادین مانند مشتق یا انتگرال را آزمایش کن.
- [ ] خطای اجرای کنترل‌شده را تزریق کن و مسیر اصلاح کد را ببین.
- [ ] گزارش `runs/<problem-id>/result.json` و `llm_calls.jsonl` را بررسی کن.
- [ ] اتمام اعتبار را فقط در محیط تست/با پاسخ واقعی و صریح Provider بررسی کن؛ عمداً اعتبار حساب اصلی را مصرف نکن.

## محدودیت‌ها و ملاحظات
- [ ] هیچ تضمین ریاضی با صرف موفقیت اجرای Python یا نظر یک LLM صادر نشود.
- [ ] Verifier فعلی مقایسه‌گر عمومی ماتریس/اثبات/جواب چندبخشی نیست.
- [ ] Timeout و سقف خروجی Executor متعلق به هر تلاش‌اند؛ با Retry کل چرخه اشتباه نشوند.
- [ ] Executor Sandbox سیستم‌عامل نیست؛ کد را روی میزبان حساس بدون ایزوله‌سازی OS اجرا نکن.
- [ ] تست‌های واحد جایگزین End-to-End واقعی با Requesty و LangGraph در محیط Windows/Pinokio نیستند.
