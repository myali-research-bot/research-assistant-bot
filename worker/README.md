# الميني آب — النشر

**التوكن المطلوب:** GitHub fine-grained token، على ريبو المخزن **بس**، صلاحية **Contents: Read and write** — مفيش أي صلاحية تانية.

**الأسرار الأربعة (في Cloudflare → Workers → Settings → Variables → Secrets):**

| الاسم | وظيفته |
|---|---|
| `BOT_TOKEN` | بيتحقق بيه من `initData` على السيرفر (HMAC-SHA256). مابيوصلش للشاشة أبدًا. |
| `STORE_REPO` | `owner/repo` بتاع المخزن اللي البوت بيكتب فيه. |
| `STORE_TOKEN` | التوكن اللي فوق: قراءة وكتابة على نفس الريبو بس. |
| `STORE_BRANCH` | الفرع (افتراضيًا `main`). |

**أمر النشر:** `npx wrangler deploy` من جوه `worker/` بعد `npx wrangler login` مرة واحدة.
