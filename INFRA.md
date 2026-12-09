# إنفرا البوت: السيكرتس واللي بيقف لما واحد يبطل

## STORE_TOKEN

**لازم يكون PAT محدود على ريبو الستور بس (`myali-research-bot/research-bot-store`)
بصلاحية `contents: write`.** ممنوع توكن عام (classic) بصلاحيات على الريبو ده كمان.

الستور هو اللي بيتكتب فيه:

| الملف | مين بيكتبه | بيتأثر إيه لو التوكن بطل |
| --- | --- | --- |
| `state/video-bot-start.json` | `video_bot/record_start.py` | الدليل الحي للرن (head / run_id / API / حد الحجم / بصمة المالك) يفضل على قيم قديمة |
| `state/video-bot-users.json` | `video_bot/users_store.py` | إحصاء المستخدمين الخارجيين وآخر استخدام لكل واحد |
| `state/video-bot-last-delivery.json` | `video_bot/record_delivery.py` | سجل آخر تسليم (الحجم، النوع، السبب) |

**اللي بيكمل شغل عادي لو التوكن بطل:** التنزيل، الردود، `/start`، الأزرار، البلاغات
لصاحب البوت. كل كتابة في الستور بتفشل بهدوء وبتتسجل في اللوج بس — عشان كده
التوكن الباطل مش بيبان للمستخدم، لكن بيضيّع الإحصاء.

**إزاي تعرف إنه بطل:** لوج خطوة «تسجيل سطر التشغيل» بيطبع
`401 · رد GitHub: {"message": "Bad credentials"}`، أو لوج البوت بيطبع
`users_store: الكتابة في الستور فشلت: HTTP Error 401`.

**إزاي تتأكد إنه شغال بعد التبديل:** `state/video-bot-start.json` لازم يحمل
`run_id` آخر رن و`owner_fp`، و`state/video-bot-users.json` بيتحدث مع أول مستخدم جديد.

## السيكرتس التانية

`BOT_TOKEN` (توكن البوت)، `OWNER_ID` (معرّف صاحب البوت — مش مكتوب في الكود ولا في
الوركفلوهات)، `TELEGRAM_API_ID` / `TG_API_HASH` (سيرفر Bot API محلي)، `BACKUP_KEY`.
