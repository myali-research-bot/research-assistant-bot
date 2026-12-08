#!/usr/bin/env python3
"""تشخيص يوتيوب من رنر GitHub: أي عميل yt-dlp أو مرآة مجانية بيجيب ملف حقيقي؟

بيطبع سطر لكل محاولة: الطريقة | النتيجة | الحجم | الزمن.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

VIDEO_ID = os.environ.get("YT_ID", "jNQXAC9IVRw")      # "Me at the zoo" — ١٩ ثانية
URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
WORK = tempfile.mkdtemp()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MAX_BYTES = 30 * 1024 * 1024


def log(line: str) -> None:
    print(line, flush=True)


def try_ytdlp(label: str, args: list[str], timeout: int = 180) -> None:
    """محاولة تنزيل بـyt-dlp، والنجاح = ملف على القرص بحجم معقول."""
    out = os.path.join(WORK, label.replace(" ", "_").replace(",", "+") + ".%(ext)s")
    command = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--no-progress",
               "-o", out, "--max-filesize", str(MAX_BYTES)] + args + [URL]
    started = time.time()
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    elapsed = round(time.time() - started, 1)
    files = [os.path.join(WORK, name) for name in os.listdir(WORK)
             if name.startswith(os.path.basename(out).split(".%(ext)s")[0])]
    sizes = [os.path.getsize(path) for path in files if os.path.getsize(path) > 50_000]
    if result.returncode == 0 and sizes:
        log(f"RESULT | yt-dlp:{label} | OK | {max(sizes) / 1048576:.2f}MB | {elapsed}s")
        return
    reason = (result.stderr or result.stdout or "").strip().splitlines()
    reason = reason[-1][:180] if reason else f"exit {result.returncode}"
    log(f"RESULT | yt-dlp:{label} | FAIL | - | {elapsed}s | {reason}")


def http_json(url: str, payload: dict | None = None, timeout: int = 25):
    data = None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(4 * 1024 * 1024).decode("utf-8", "replace"))
    except urllib.error.HTTPError as error:
        body = error.read(2000).decode("utf-8", "replace").replace("\n", " ")
        raise RuntimeError(f"HTTP {error.code}: {body[:300]}") from error


def download(link: str, label: str, headers: dict | None = None, timeout: int = 120) -> None:
    """تنزيل لينك مباشر، والنجاح = بايتات حقيقية على القرص."""
    started = time.time()
    target = os.path.join(WORK, label + ".bin")
    request = urllib.request.Request(link, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, open(target, "wb") as handle:
            total = 0
            while chunk := response.read(256 * 1024):
                handle.write(chunk)
                total += len(chunk)
                if total > MAX_BYTES:
                    break
    except Exception as error:  # noqa: BLE001
        log(f"RESULT | {label} | FAIL | - | {round(time.time() - started, 1)}s | {str(error)[:150]}")
        return
    elapsed = round(time.time() - started, 1)
    if total > 50_000:
        log(f"RESULT | {label} | OK | {total / 1048576:.2f}MB | {elapsed}s")
    else:
        log(f"RESULT | {label} | FAIL | {total}B | {elapsed}s | ملف صغير/صفحة مش ميديا")


# --------------------------------------------------------------------------- ١) عملاء yt-dlp
CLIENTS = [
    ("android", ["--extractor-args", "youtube:player_client=android"]),
    ("ios", ["--extractor-args", "youtube:player_client=ios"]),
    ("tv", ["--extractor-args", "youtube:player_client=tv"]),
    ("tv_embedded", ["--extractor-args", "youtube:player_client=tv_embedded"]),
    ("web_embedded", ["--extractor-args", "youtube:player_client=web_embedded"]),
    ("mweb", ["--extractor-args", "youtube:player_client=mweb"]),
    ("default+android_vr+web_embedded",
     ["--extractor-args", "youtube:player_client=default,android_vr,web_embedded"]),
    ("skip-webpage",
     ["--extractor-args", "youtube:player_client=tv,web_embedded;player_skip=webpage,configs"]),
]

log(f"# yt-probe على رنر GitHub — فيديو {VIDEO_ID}")
log(f"# deno: {shutil.which('deno') or 'غير مثبّت'} | node: {shutil.which('node') or 'غير مثبّت'}")
for label, args in CLIENTS:
    try:
        try_ytdlp(label, args + ["-f", "bv*[height<=360]+ba/b[height<=360]/b"])
    except subprocess.TimeoutExpired:
        log(f"RESULT | yt-dlp:{label} | FAIL | - | >180s | timeout")

# --------------------------------------------------------------------------- ٢) cobalt
COBALT = ["https://api.rue-cobalt.xenon.zone", "https://cobaltapi.cjs.nz",
          "https://api.cobalt.tools", "https://cobalt-api.kwiatekmiki.com",
          "https://cobalt-api.ayo.tf", "https://co.eepy.today",
          "https://api.dl.ixhby.dev", "https://cobalt-backend.canine.tools"]
for host in COBALT:
    started = time.time()
    try:
        data = http_json(host + "/", {"url": URL, "videoQuality": "360"})
        tunnel = data.get("url") or (data.get("picket") and "")
        status = data.get("status")
        if tunnel:
            download(tunnel, f"cobalt:{urllib.parse.urlsplit(host).hostname}")
        else:
            log(f"RESULT | cobalt:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
                f"| {round(time.time() - started, 1)}s | status={status} {str(data)[:120]}")
    except Exception as error:  # noqa: BLE001
        log(f"RESULT | cobalt:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
            f"| {round(time.time() - started, 1)}s | {str(error)[:150]}")

# --------------------------------------------------------------------------- ٣) invidious
INVIDIOUS = ["https://invidious.nerdvpn.de", "https://yt.chocolatemoo53.com",
             "https://invidious.tiekoetter.com", "https://inv.nadeko.net"]
for host in INVIDIOUS:
    started = time.time()
    try:
        data = http_json(f"{host}/api/v1/videos/{VIDEO_ID}?local=true")
        streams = (data.get("formatStreams") or []) + (data.get("adaptiveFormats") or [])
        chosen = None
        for stream in streams:
            link = stream.get("url") or ""
            if link and "googlevideo" not in link:
                chosen = link
                break
        if chosen:
            download(chosen, f"invidious:{urllib.parse.urlsplit(host).hostname}")
        else:
            log(f"RESULT | invidious:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
                f"| {round(time.time() - started, 1)}s | مفيش لينك محلي (local=true)")
    except Exception as error:  # noqa: BLE001
        log(f"RESULT | invidious:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
            f"| {round(time.time() - started, 1)}s | {str(error)[:150]}")

# --------------------------------------------------------------------------- ٤) piped
try:
    instances = http_json("https://piped-instances.kavin.rocks/")
    hosts = [item.get("api_url") for item in instances if item.get("api_url")][:6]
except Exception as error:  # noqa: BLE001
    hosts = []
    log(f"RESULT | piped:list | FAIL | - | 0s | {str(error)[:150]}")
for host in hosts:
    started = time.time()
    try:
        data = http_json(host.rstrip("/") + f"/streams/{VIDEO_ID}")
        streams = data.get("videoStreams") or []
        chosen = streams[0].get("url") if streams else None
        if chosen:
            download(chosen, f"piped:{urllib.parse.urlsplit(host).hostname}")
        else:
            log(f"RESULT | piped:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
                f"| {round(time.time() - started, 1)}s | مفيش streams")
    except Exception as error:  # noqa: BLE001
        log(f"RESULT | piped:{urllib.parse.urlsplit(host).hostname} | FAIL | - "
            f"| {round(time.time() - started, 1)}s | {str(error)[:150]}")

log("# خلص")
