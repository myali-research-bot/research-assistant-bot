"""مرايا مجانية: بترجّع لينك ميديا ننزّله بنفسنا لما الموقع يحجب السيرفر.

السبب: يوتيوب وإنستجرام بيرفضوا IP السيرفرات (bot-check / login wall). المرايا دي بتجيب البايتات
من عندها هي، وده مهم: روابط يوتيوب الموقّعة مربوطة بالـIP اللي طلبها، فلو استخرجناها من مكان
وتنزّلها من مكان تاني بترجع 403. عشان كده بنستخدم بس المرايا اللي بتعمل proxy للستريم.

مفيش أي مفتاح ولا خدمة مدفوعة. كل محاولة ليها مهلة قصيرة، والمرآة اللي بتفشل بتتحط في قايمة
سوداء مؤقتة عشان ما نضيّعش وقت كل طلب في نفس المرآة الميتة.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
INSTANCE_TIMEOUT = 8          # ثانية لكل مرآة
BLACKLIST_SECONDS = 30 * 60   # المرآة الميتة بتتشال من الطابور نص ساعة

# cobalt: بدون Turnstile (المرايا اللي عليها Turnstile مش بتنفع لبوت)
COBALT = [
    "https://api.rue-cobalt.xenon.zone",
    "https://cobaltapi.cjs.nz",
    "https://api.cobalt.tools",
]
INVIDIOUS = [
    "https://invidious.nerdvpn.de",
    "https://yt.chocolatemoo53.com",
    "https://invidious.tiekoetter.com",
    "https://inv.nadeko.net",
]
PIPED_LIST = "https://piped-instances.kavin.rocks/"

_DEAD: dict[str, float] = {}
_LIST_CACHE: dict[str, tuple[float, list[str]]] = {}


def _alive(host: str) -> bool:
    until = _DEAD.get(host)
    if until is None:
        return True
    if time.time() > until:
        _DEAD.pop(host, None)
        return True
    return False


def _kill(host: str, reason: str = "") -> None:
    _DEAD[host] = time.time() + BLACKLIST_SECONDS


def dead_hosts() -> dict[str, float]:
    return dict(_DEAD)


def _request(url: str, payload: dict | None = None, timeout: int = INSTANCE_TIMEOUT):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(4 * 1024 * 1024).decode("utf-8", "replace"))


def _video_id(url: str) -> str | None:
    """معرّف يوتيوب من أي شكل لينك."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host.endswith("youtu.be"):
        return parts.path.strip("/").split("/")[0] or None
    query = urllib.parse.parse_qs(parts.query)
    if "v" in query and query["v"]:
        return query["v"][0]
    bits = [bit for bit in parts.path.split("/") if bit]
    for marker in ("shorts", "embed", "live", "v"):
        if marker in bits:
            index = bits.index(marker)
            if index + 1 < len(bits):
                return bits[index + 1]
    return None


# --------------------------------------------------------------------------- cobalt
def _cobalt(url: str) -> dict | None:
    for host in COBALT:
        if not _alive(host):
            continue
        try:
            data = _request(host.rstrip("/") + "/", {"url": url})
        except Exception:  # noqa: BLE001
            _kill(host, "cobalt")
            continue
        status = (data or {}).get("status")
        link = (data or {}).get("url")
        if isinstance(link, str) and link.startswith("http") and status in ("tunnel", "redirect"):
            return {"link": link, "source": f"cobalt:{urllib.parse.urlsplit(host).hostname}",
                    "kind": "audio" if (data.get("audioOnly") or False) else "video"}
        _kill(host, f"cobalt:{status}")
    return None


# --------------------------------------------------------------------------- invidious
def _invidious(url: str) -> dict | None:
    video_id = _video_id(url)
    if not video_id:
        return None
    for host in INVIDIOUS:
        if not _alive(host):
            continue
        try:
            data = _request(f"{host.rstrip('/')}/api/v1/videos/{video_id}?local=true")
        except Exception:  # noqa: BLE001
            _kill(host, "invidious")
            continue
        streams = (data.get("formatStreams") or []) + (data.get("adaptiveFormats") or [])
        for stream in streams:
            link = stream.get("url") or ""
            # googlevideo بيرجع 403 لو الـIP مختلف، فلازم لينك من نفس المرآة (local=true)
            if link.startswith("http") and "googlevideo" not in link:
                return {"link": link, "source": f"invidious:{urllib.parse.urlsplit(host).hostname}",
                        "kind": "video"}
        _kill(host, "invidious:no-local")
    return None


# --------------------------------------------------------------------------- piped
def _piped_hosts() -> list[str]:
    cached = _LIST_CACHE.get("piped")
    if cached and time.time() - cached[0] < 6 * 3600:
        return cached[1]
    try:
        data = _request(PIPED_LIST, timeout=INSTANCE_TIMEOUT)
        hosts = [item.get("api_url", "").rstrip("/") for item in data if item.get("api_url")]
    except Exception:  # noqa: BLE001
        hosts = []
    _LIST_CACHE["piped"] = (time.time(), hosts)
    return hosts


def _piped(url: str) -> dict | None:
    video_id = _video_id(url)
    if not video_id:
        return None
    for host in _piped_hosts()[:6]:
        if not _alive(host):
            continue
        try:
            data = _request(f"{host}/streams/{video_id}")
        except Exception:  # noqa: BLE001
            _kill(host, "piped")
            continue
        for key in ("videoStreams", "audioStreams"):
            for stream in data.get(key) or []:
                link = stream.get("url") or ""
                if link.startswith("http") and "googlevideo" not in link:
                    return {"link": link, "source": f"piped:{urllib.parse.urlsplit(host).hostname}",
                            "kind": "video" if key == "videoStreams" else "audio"}
        _kill(host, "piped:no-stream")
    return None


# --------------------------------------------------------------------------- الواجهة
def fetch(url: str, platform_key: str = "") -> dict | None:
    """أول مرآة بترجّع لينك مباشر. None لو كل المرايا فشلت (أو المنصة مش مدعومة)."""
    if platform_key not in ("youtube", "instagram"):
        return None
    for provider in (_cobalt, _invidious, _piped):
        try:
            found = provider(url)
        except Exception:  # noqa: BLE001 - أي خطأ غير متوقع = المرآة دي مش نافعة
            continue
        if found:
            return found
    return None
