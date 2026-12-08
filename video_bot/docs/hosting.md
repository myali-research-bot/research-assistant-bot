# تشغيل البوت مجانًا

## الطريقة ١: GitHub Actions (البوت بيشتغل في لوب على GitHub)

الملف `.github/workflows/bot.yml` جاهز: كل رن بيشغّل البوت ٥ ساعات و٥٠ دقيقة، وبعدها بيعمل dispatch لرن جديد، والـ`concurrency` بيمنع اتنين يشتغلوا مع بعض، والـ`schedule` كل ٣٠ دقيقة بيلقط السلسلة لو اتقطعت. ومفيش أي أمر على جهازك.

**قبل ما تبدأ، اعرف حساب الدقايق:**

| نوع الريبو | الدقايق المجانية | يكفي ٢٤/٧؟ |
| --- | --- | --- |
| **عام (Public)** | غير محدودة على الـrunners العادية | ✅ أيوه |
| **خاص (Private)** | ٢٠٠٠ دقيقة شهريًا على خطة Free (١٢ دولار استخدام) | ❌ لأ — ٢٤/٧ = ٤٣٢٠٠ دقيقة شهريًا، فـ٢٠٠٠ دقيقة تكفي ٣٣ ساعة بس |

يعني: **ريبو عام = مجاني ٢٤/٧**، و**ريبو خاص = ٣٣ ساعة في الشهر** (أو تدفع ~0.006 دولار للدقيقة، و٢٤/٧ يطلع حوالي ٢٥٩ دولار شهريًا). لو لازم الريبو يكون خاص ومجانًا، استخدم طريقة Oracle تحت.

### الخطوات

1. اعمل ريبو جديد على GitHub (اسم مقترح: `video-bot`). خليه **عام** لو عايزه ٢٤/٧ مجانًا.
2. ارفع ملفات المشروع: **Add file → Upload files**، واسحب كل الملفات والفولدرات. **فولدر `.github` لازم يترفع** (فيه الـworkflow).
3. **Settings → Secrets and variables → Actions → New repository secret** وضيف:
   - `BOT_TOKEN` — التوكن من @BotFather.
4. اختياري بس مهم لو عايز ملفات لحد ٢٠٠٠ ميجا: ضيف كمان `TELEGRAM_API_ID` و`TELEGRAM_API_HASH` من `my.telegram.org`. من غيرهم البوت شغال عادي بس بحد ٥٠ ميجا.
6. لو ظهرلك إن الـActions مقفولة: **Settings → Actions → General → Allow all actions**.
7. **Actions** → اختار **bot** → **Run workflow** (مرة واحدة بس).
8. من هنا بيمشي لوحده. تقدر تتابع اللوج من نفس التبويب، وتوقف كل حاجة بـ**Cancel** أو بتعطيل الـworkflow.

**حاجات لازم تعرفها عن GitHub Actions:**
- كل job أقصى حاجة ٦ ساعات، عشان كده الرن ٥ ساعات و٥٠ دقيقة وبيسلّم.
- الـworkflows المجدولة بتتعطّل بعد ٦٠ يوم من غير أي نشاط في الريبو؛ سلسلة الـself-dispatch هي اللي بتحافظ عليه شغال، ولو اتقطعت Run workflow واحدة بترجّعه.
- سيرفرات GitHub IPs بتاعة datacenter، فاحتمال كبير يوتيوب وتيك توك يرفضوا الطلبات من السيرفر.
- مساحة القرص في الـrunner ١٤ جيجا، وده كافي لملف ٢ جيجا. الملف اللي اتبعت **مش بيتمسح على طول**: بيفضل في `keep/` عشان زراير «دقة أعلى» و«صوت» — لحد ١٢ ساعة أو لحد ما `keep/` يوصل ٣ جيجا (الأقدم بيتشال الأول). مجلدات التنزيل `job-*` بتتشال لما تعدّي ساعة من غير كتابة. ولو المساحة الحرة قلّت عن ١.٥ جيجا، البوت بيرفض أي تنزيل جديد ويقول للعميل السبب بدل ما يقع.

---


قبل ما تختار، اعرف الحاجة دي: أي سيرفر سحابي IP بتاعه "datacenter"، ويوتيوب وتيك توك وريديت بيرفضوا الطلبات من الـIPs دي أكتر من الـIP المنزلي. لو حصل، البوت بيقول للعميل الحقيقة بدل ما يطلب منه أي ملف.

---

## الطريقة ٢: على جهازك (أحسن IP)

1. سطّب Python 3.11 أو أحدث، وffmpeg، وDocker Desktop.
2. فك ضغط المشروع، وفي فولدر المشروع: `pip install -r requirements.txt`
3. اعمل ملف `.env` وحط فيه:
   ```
   TELEGRAM_BOT_TOKEN=التوكن
   TELEGRAM_API_ID=من my.telegram.org
   TELEGRAM_API_HASH=من my.telegram.org
   TG_API_URL=http://127.0.0.1:8081
   ```
4. شغّل سيرفر تليجرام المحلي: `docker compose up -d`
5. شغّل البوت: `python bot.py`

العيب الوحيد: الجهاز لازم يفضل شغال والبوت مفتوح.

---

## الطريقة ٣: Oracle Cloud Always Free (لو الريبو لازم يبقى خاص)

بيديك سيرفر دائم مجانًا: ٢ معالج و١٢ جيجا رام و٢٠٠ جيجا تخزين، من غير مدة محددة. محتاج كارت للتحقق وقت التسجيل (مش بيتخصم منه).

1. افتح `cloud.oracle.com/free` واعمل حساب. اختار home region قريب منك: `me-jeddah-1` أو `eu-frankfurt-1`.
2. من القائمة: **Compute → Instances → Create instance**.
3. الصورة (Image): **Canonical Ubuntu 22.04**. النوع (Shape): **Ampere → VM.Standard.A1.Flex**، وحدد **2 OCPU** و**12 GB**.
4. سيب الـboot volume على 47 جيجا (أو لحد 200).
5. نزّل مفتاح SSH أو الصق مفتاحك، وفعّل **Assign a public IPv4 address**.
6. اضغط **Create**. لو ظهرلك "Out of host capacity": جرّب Availability Domain تاني، أو أعد المحاولة بعد نص ساعة.
7. افتح بورت SSH لنفسك بس: **Networking → VCN → Security Lists → Default Security List → Add Ingress Rule** — Source CIDR = IP بتاعك متبوع بـ`/32`، وDestination Port = `22`. **مفتحش بورت 8081 خالص.**
8. اتصل بالسيرفر: `ssh -i key.pem ubuntu@IP`
9. سطّب اللي محتاجه:
   ```
   sudo apt update && sudo apt install -y ffmpeg unzip curl
   curl -fsSL https://get.docker.com | sudo sh
   ```
10. ارفع المشروع من جهازك: `scp -i key.pem telegram-video-bot.zip ubuntu@IP:~` وبعدها على السيرفر: `unzip telegram-video-bot.zip && cd telegram-video-bot`
11. اعمل `.env` بنفس الأربعة سطور اللي فوق.
12. شغّل سيرفر تليجرام المحلي: `sudo docker compose up -d`
13. جهّز البوت: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
14. شغّله كخدمة بتقوم لوحدها بعد أي ريستارت:
    ```
    sudo tee /etc/systemd/system/videobot.service >/dev/null <<'EOF'
    [Unit]
    Description=Telegram video bot
    After=network-online.target docker.service
    Wants=network-online.target

    [Service]
    WorkingDirectory=/home/ubuntu/telegram-video-bot
    ExecStart=/home/ubuntu/telegram-video-bot/.venv/bin/python bot.py
    Restart=always
    RestartSec=5
    User=ubuntu

    [Install]
    WantedBy=multi-user.target
    EOF
    sudo systemctl daemon-reload && sudo systemctl enable --now videobot
    ```
15. تابع اللوج: `journalctl -u videobot -f`
16. ابعت لينك للبوت وجرّب. الفيديوهات لحد ٢٠٠٠ ميجا هتعدي، والملف بيوصل زي ما هو.

لو حساب Oracle اتعمل ومش مستخدم ٣٠ يوم ممكن يتوقف، والبوت الشغال ٢٤/٧ عادةً مش بيدخل في الحالة دي.

---

## الطريقة ٤: Fly.io (رخيص بس مش مجاني فعليًا لحالتنا)

الحساب المجاني بيدي **٥ دولار استخدام شهريًا** بس، والأرقام الحقيقية:

- ماكينة ٥١٢ ميجا رام = **3.69 دولار/شهر**، ماكينة ١ جيجا = **6.70 دولار/شهر**.
- تخزين = **0.15 دولار/جيجا/شهر**.
- البوت محتاج **اتنين** شغالين مع بعض (البوت نفسه + سيرفر تليجرام المحلي) وذاكرة كافية، يعني تعدّي الـ٥ دولار.

يعني Fly مناسب لو عايز تجربة سريعة، لكن Oracle هو اللي بيديك سيرفر كامل مجانًا. لو رحت لـFly: `flyctl launch` بمشروع فيه Dockerfile، بعدها `fly volumes create` لبيانات سيرفر تليجرام، و`fly secrets set` للتوكن وapi_id/api_hash.

---

## نصايح ثابتة

- التوكن وapi_id/api_hash في `.env` بس، ومتعملهمش commit.
- سيرفر تليجرام المحلي يفضل على `127.0.0.1:8081` — متخليهوش مكشوف على الإنترنت.
- من غير سيرفر محلي، البوت شغال عادي لكن حد الملف ٥٠ ميجا.
