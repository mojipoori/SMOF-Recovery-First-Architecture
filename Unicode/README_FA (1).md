# اصلاح Unicode و UTF-8 در SMOF

این Patch برای نسخهٔ Recovery-First طراحی شده و چرخهٔ Agentها یا منطق Orchestrator را تغییر نمی‌دهد.

## چه چیزی اصلاح می‌شود؟

1. به دستور فرایند فرزند Executor گزینهٔ `-X utf8` اضافه می‌شود. این نکته ضروری است، چون Python در حالت `-I` متغیرهای محیطی `PYTHON*` را نادیده می‌گیرد.
2. یک bootstrap بسیار کوچک با `runpy`، پیش از اجرای کد تولیدشده، هر دو stream خروجی و خطا را با `reconfigure(encoding="utf-8", errors="backslashreplace")` تنظیم می‌کند. این کار داخل فایل تولیدشده تزریق نمی‌شود؛ بنابراین `from __future__ import ...` همچنان در جایگاه معتبر ابتدای فایل باقی می‌ماند.
3. خروجی/خطای استاندارد فرایند فرزند در UTF-8 باقی می‌ماند و خطاهای غیرقابل‌رمزگذاری غیرمنتظره به شکل `backslashreplace` گزارش می‌شوند.
3. Code Generator و Alternative Code Generator اجازهٔ استفاده از شناسه‌های Unicode و نمادهای یونانی را می‌دهند و `RESULT_JSON` را با `ensure_ascii=True` تولید می‌کنند.
4. Parser محدود ابزار ریاضی و Independent Verifier می‌توانند شناسه‌های Unicode معتبر Python را به‌عنوان Symbol بپذیرند؛ همچنان AST محدود و بدون `eval`/`sympify` عمومی استفاده می‌شود.
5. کپی ترمینال در Run Artifacts هنگام استفاده از code page قدیمی Windows دیگر نباید کل ثبت خروجی را با `UnicodeEncodeError` متوقف کند؛ فایل لاگ، متن Unicode اصلی را نگه می‌دارد.
7. تست‌های بازگشتی برای حروف یونانی، علائم ریاضی، Unicode identifier و JSON ASCII-safe افزوده می‌شوند.

## اعمال Patch در Windows PowerShell

ابتدا ZIP را استخراج کن. سپس:

```powershell
python .\apply_unicode_utf8_patch.py --project-root "D:\multi_agent_orchestration_reasoning\math_agent" --check-only
python .\apply_unicode_utf8_patch.py --project-root "D:\multi_agent_orchestration_reasoning\math_agent"
```

فایل‌های تغییرکرده پیش از جایگزینی در `_backups/unicode_utf8_patch_<timestamp>` ذخیره می‌شوند. اگر source anchor با نسخهٔ نصب‌شده مطابقت نداشته باشد، Patch قبل از تغییر فایل‌ها متوقف می‌شود.

## تست پس از اعمال

از ریشهٔ پروژه:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

سپس هر دو ترمینال را مجدداً اجرا کن: ابتدا Model Server و بعد `main.py`.

## نکتهٔ پروتکل

خروجی انسانی می‌تواند Unicode واقعی داشته باشد؛ اما خط `RESULT_JSON` باید با `ensure_ascii=True` نوشته شود. JSON پس از `json.loads` دوباره به رشته‌های Unicode اصلی تبدیل می‌شود. این کار بین خوانایی انسانی و پایداری انتقال ماشین‌خوان تفکیک ایجاد می‌کند.

## محدوده

Patch از `-X utf8` به‌عنوان تنظیم اصلی استفاده می‌کند و سپس با bootstrap تنظیم `stdout` و `stderr` را صریحاً بازپیکربندی می‌کند. متغیرهای `PYTHONUTF8` و `PYTHONIOENCODING` صرفاً تنظیمات دفاعی باقی می‌مانند، چون در حالت isolated به‌تنهایی قابل اتکا نیستند.
