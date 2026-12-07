#!/usr/bin/env python3
"""تجربة لينك من غير تليجرام.

    python check.py <اللينك> [--mode auto|audio] [--max-mb 50] [--keep]

بيطبع تقرير JSON: المنصة، الحجم، الأجزاء، والوقت.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace

from media import MediaError, TooLarge, download
from platforms import detect
from settings import load_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="تجربة تنزيل لينك")
    parser.add_argument("url")
    parser.add_argument("--mode", choices=["auto", "audio"], default="auto")
    parser.add_argument("--max-mb", type=float, default=None, help="حد الحجم بالميجا")
    parser.add_argument("--keep", action="store_true", help="سيب الملفات")
    args = parser.parse_args()

    settings = load_settings(require_token=False)
    if args.max_mb:
        settings = replace(settings, max_bytes=int(args.max_mb * 1024 * 1024))

    platform = detect(args.url)
    report: dict = {"url": args.url, "platform": platform.key, "platform_name": platform.name_ar,
                    "mode": args.mode}
    started = time.time()
    try:
        items = download(args.url, settings, mode=args.mode)
    except TooLarge as error:
        report.update(status="too_large", size_mb=round(error.size / 1048576, 1),
                      limit_mb=round(error.limit / 1048576, 1), message=error.user_message)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    except MediaError as error:
        report.update(status="error", message=error.user_message, detail=error.detail[:500])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    report.update(
        status="ok",
        elapsed_s=round(time.time() - started, 1),
        count=len(items),
        items=[
            {
                "kind": item.kind,
                "size_mb": round(item.size / 1048576, 2),
                "width": item.width,
                "height": item.height,
                "duration": item.duration,
                "title": item.title[:120],
                "note": item.note,
                "file": str(item.path),
            }
            for item in items
        ],
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if not args.keep:
        for item in items:
            item.path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
