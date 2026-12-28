# SMOF — معماری بازیابی‌محور حل مسائل ریاضی

این نسخه برای یک هدف محوری بازطراحی شده است: **حل مسئله به‌دلیل سقف تعداد تلاش‌ها، حلقه‌های LangGraph، تعداد Tool Call، تعداد بازنگری Analyzer/Planner یا تکرار شکست مشابه متوقف نشود.**

گردانندهٔ اصلی چرخه، State را حفظ می‌کند و تا یکی از این وضعیت‌ها ادامه می‌دهد:

1. پاسخ نهایی از قرارداد پذیرش عبور کند و وضعیت `completed` ثبت شود.
2. Requesty به‌طور صریح اتمام اعتبار/سهمیه/اعتبار مالی را گزارش کند و وضعیت `requesty_exhausted` ثبت شود.
3. کاربر اجرای مسئله را متوقف کند یا برای رفع ابهام ضروری از او سؤال شود.

خطای شبکه، Timeout، HTTP 429 عمومی، پاسخ خالی/ناقص، JSON نامعتبر، شکست ابزار، خطای اجرای کد، نظر `STOP` یا `INCONCLUSIVE` ارزیاب، به‌تنهایی پایان چرخه نیستند.

## معماری

LangGraph در هر بار اجرا دقیقاً یک Agent را اجرا می‌کند و State را برمی‌گرداند. سپس حلقهٔ بیرونی Python همان State را به اجرای بعدی می‌دهد. بنابراین `recursion_limit` گراف به سقف عمر حل مسئله تبدیل نمی‌شود.

Agentهای اصلی:

- `Problem Analyzer`: تفسیر مستقل مسئله و بازنگری نامحدود در صورت نیاز.
- `Implementation Planner`: انتخاب روش، کتابخانه و APIهای نصب‌شده.
- `Context7 Documentation Research`: جست‌وجوی مستندات نسخهٔ نصب‌شده؛ شکست آن غیرمسدودکننده است.
- `Code Generator`: تولید و اصلاح پیاده‌سازی اجرایی.
- `Alternative Code Generator`: حل‌کنندهٔ دوم برای تغییر روش، نه صرفاً patch کردن کد قبلی.
- `Python Executor`: اجرای کد و تبدیل خطاها به شواهد قابل بررسی.
- `Independent Verifier`: استخراج مستقل جواب از صورت مسئله و مقایسهٔ امن با `RESULT_JSON`.
- `Code Reviewer`: بازبینی مستقل اولیه و بازبینی زمینه‌مند.
- `Recovery Strategist`: ارزیاب زبانی برای انتخاب Agent بعدی؛ در صورت شکست خودش، مسیر جایگزین قطعی Python فعال می‌شود.
- `Answer Generator`: تولید پاسخ فقط پس از عبور از قرارداد پذیرش.

## نصب و اجرا در Windows / PowerShell

ابتدا از پوشهٔ پروژهٔ فعلی نسخهٔ پشتیبان بگیر. سپس فایل ZIP را Extract کن. در PowerShell وارد پوشهٔ استخراج‌شده شو و نصب را اجرا کن:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\install.ps1 -ProjectRoot "D:\multi_agent_orchestration_reasoning\math_agent"
```

Installer قبل از جایگزینی فایل‌ها، نسخهٔ فعلی هر فایل را در پوشهٔ `_backups` ذخیره می‌کند. در صورت شکست بررسی نحوی یا تست‌ها، فایل‌های جایگزین‌شده را Rollback می‌کند.

برای نصب وابستگی‌های اصلی در همان Python/venv پروژه:

```powershell
python -m pip install -r requirements.txt
```

`REQUESTY_API_KEY` را در Environment Variables ویندوز تنظیم کن. کلید را داخل کد یا فایل لاگ قرار نده.

**ترمینال اول — Model Server:**

```powershell
python model_server.py --model requesty
```

**ترمینال دوم — Workflow:**

```powershell
python main.py
```

## تفکیک مدل‌ها برای واگذاری وظایف

به‌صورت پیش‌فرض تمام Agentها از مدل اصلی استفاده می‌کنند. برای تعیین مدل‌های متفاوت می‌توان از پارامترهای زیر استفاده کرد:

```powershell
python model_server.py --model requesty `
  --requesty-model "nemotron-3-nano-omni-30b-a3b-reasoning" `
  --blind-reviewer-model "gemma-4-31b-it" `
  --contextual-reviewer-model "nemotron-3.5-lightning-30b-a3b" `
  --verifier-model "gemma-4-31b-it" `
  --recovery-model "nemotron-3.5-lightning-30b-a3b" `
  --alternative-solver-model "nemotron-3.5-lightning-30b-a3b"
```

پارامترهای مستقل دیگر: `--analyzer-model`، `--planner-model`، `--code-generator-model` و `--answer-model`. `--reviewer-model` نیز می‌تواند مدل پیش‌فرض هر دو مرحلهٔ Reviewer باشد؛ overrideهای Blind/Contextual بر آن اولویت دارند.

مدل سفارشی باید از طریق Requesty و تنظیمات آن قابل دسترسی باشد. نام مدل نادرست، API Key نامعتبر یا ناسازگاری تنظیمات خودکار به معنی اتمام اعتبار نیست؛ سیستم به مسیر بازیابی می‌رود و برای رفع مشکل محیطی ممکن است نیاز به دخالت اپراتور باشد.

## رفتار خطا و پایان چرخه

- HTTP 429 عمومی و rate limit: قابل‌بازیابی؛ به‌صورت exponential backoff با سقف تأخیر ۴۵ ثانیه صبر می‌کند و سپس دوباره ادامه می‌دهد. سقف تعداد Retry وجود ندارد.
- HTTP 5xx، Timeout، قطع ارتباط، SSE ناقص، پاسخ خالی و JSON نامعتبر: به رخداد خطا تبدیل و به Recovery Strategist/Agent جایگزین واگذار می‌شود.
- HTTP 402 یا پیام‌های روشن مانند `insufficient_quota`، `insufficient_credits`، `credits exhausted` یا `no balance`: سیگنال صریح اتمام اعتبار تلقی و چرخه متوقف می‌شود.
- HTTP 401/403، درخواست نامعتبر یا تنظیم نادرست: به‌اشتباه اتمام اعتبار تلقی نمی‌شود؛ چرخه ادامه می‌دهد، اما ممکن است تا اصلاح API Key/تنظیمات پیشرفت عملی نکند.
- خطای ابزار و شکست اجرای Python: در State ثبت و برای اصلاح به Agent بعدی داده می‌شود.
- `STOP` و `INCONCLUSIVE` از Reviewer: پایان نیستند؛ به Recovery Strategist واگذار می‌شوند.
- پاسخ فقط زمانی پذیرفته می‌شود که اجرای موفق، گزارش Verifier معتبر، ارزیابی Reviewer سازگار و Acceptance Contract برقرار باشند.

تشخیص اتمام اعتبار به پاسخ واقعی Requesty وابسته است. اگر Requesty اعتبار تمام‌شده را با پیام جدید یا ناشناخته‌ای گزارش کند که قابل تشخیص نباشد، سیستم ممکن است آن را خطای قابل‌بازیابی بداند و ادامه دهد. در آن حالت باید الگوی پیام به `provider_errors.py` افزوده شود.

## تنظیمات توکن خروجی

در صورت عدم تعیین `--max-new-tokens`، سرور از سقف خروجیِ پیکربندی‌شده برای مدل‌های انتخاب‌شده استفاده می‌کند و برای هر مدل، سقف همان خانواده را اعمال می‌کند. این سقف هر درخواست، محدودیت کاتالوگ مدل/ارائه‌دهنده است و با سقف تعداد تلاش‌های حل مسئله تفاوت دارد. می‌توان برای آزمایش سقف پایین‌تری را صریحاً تعیین کرد:

```powershell
python model_server.py --model requesty --max-new-tokens 8000
```

## تست‌ها

از ریشهٔ پروژه:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

تست‌های موجود حلقه‌های بیش از ۲۰ تلاش و ۲۰۰ گام، انتقال خطا به Recovery، جلوگیری از پذیرفتن جواب نامعتبر، تشخیص اتمام اعتبار Requesty، تفکیک rate limit از quota exhaustion، انتقال سیگنال اتمام اعتبار بین Agentها، مسیریابی مدل‌های جداگانه و Tool Calling بدون سقف دور/تعداد را پوشش می‌دهند.

## مرزهای فنی و امنیت

«بدون سقف تعداد تلاش» به معنی منابع نامحدود سیستم‌عامل نیست. هر درخواست مدل باید در محدودیت خروجی همان مدل جا شود؛ هر درخواست HTTP باید در محدودهٔ transport سرور باشد؛ و هر اجرای Python یک Timeout و سقف خروجی مستقل دارد. این محدودیت‌ها چرخه را خاتمه نمی‌دهند: شکست هر تلاش به شواهد تبدیل می‌شود و چرخه می‌تواند روش یا Agent دیگری را امتحان کند.

Executor یک Sandbox واقعی سیستم‌عامل نیست. `python -I`، پوشهٔ موقت و حذف متغیرهای محیطی حساس، دسترسی کد تولیدشده به فایل‌ها یا شبکه را به‌طور کامل مسدود نمی‌کنند. برای اجرای کد تولیدشده روی میزبان دارای اطلاعات حساس، از Windows Sandbox، حساب کاربری محدود یا Container جداگانه استفاده کن.

اجرای واقعی End-to-End با کلید Requesty و محیط Windows/Pinokio کاربر باید پس از نصب انجام شود. تست‌های داخل بسته، تست واحد و تست مسیرهای شبیه‌سازی‌شده‌اند و جایگزین تست آنلاین Requesty یا اجرای واقعی LangGraph در محیط مقصد نیستند.

```powershell
npx -p @mermaid-js/mermaid-cli mmdc -i .\b.mmd -o .\b.svg -b transparent
```