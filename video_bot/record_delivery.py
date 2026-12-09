#!/usr/bin/env python3
"""بيسجّل آخر تسليم في الستور: دليل يتقرا والبوت شغال، من غير أي وقفة.

المشكلة اللي بيحلها: لوج الرن مش مقروء وهو شغال (404)، فإثبات إن ملف اتسلّم
كان مستحيل من غير ما نوقف البوت. هنا بنكتب سطر واحد لكل تسليم في
state/video-bot-last-delivery.json ونقراه في أي وقت.

عمره ما بيفشّل تسليم: أي مشكلة بتتسجل كتحذير وخلاص.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request

PATH = "state/video-bot-last-delivery.json"


def record(payload: dict) -> bool:
    """بيكتب آخر تسليم في الستور. بيرجع True لو اتحفظ فعلًا."""
    store_token = (os.environ.get("STORE_TOKEN") or "").strip()
    repo = (os.environ.get("STORE_REPO") or "myali-research-bot/research-bot-store").strip()
    if not store_token:
        return False
    body_json = dict(payload)
    body_json["ts"] = int(time.time())
    body_json["head"] = (os.environ.get("GITHUB_SHA") or "")[:12]
    url = "https://api.github.com/repos/%s/contents/%s" % (repo, PATH)

    def call(method: str, data: dict | None = None) -> dict:
        request = urllib.request.Request(
            url, method=method,
            data=json.dumps(data).encode() if data else None,
            headers={"Authorization": "Bearer " + store_token,
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)

    try:
        sha = call("GET").get("sha")
    except Exception:  # noqa: BLE001 - أول تسليم: الملف مش موجود
        sha = None
    body = {"message": "video-bot delivery",
            "content": base64.b64encode(
                json.dumps(body_json, ensure_ascii=False).encode()).decode()}
    if sha:
        body["sha"] = sha
    try:
        call("PUT", body)
        return True
    except Exception:  # noqa: BLE001 - الدليل مايوقفش التسليم
        return False
