"""عميل صغير لـ Telegram Bot API على urllib بس، من غير مكتبات زيادة.

بيشتغل مع api.telegram.org أو مع سيرفر Bot API محلي (TG_API_URL).
الرفع بيتم بالبث من الملف مباشرة، من غير ما الملف يتنسخ في الرام أو على الهارد.
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import BinaryIO

DEFAULT_API_URL = "https://api.telegram.org"


class TelegramError(Exception):
    pass


class _MultipartBody:
    """جسم multipart بيتبني على أجزاء وبيتقرا بالبث وقت الرفع."""

    def __init__(self, params: dict, files: dict[str, Path]):
        boundary = "----bot" + os.urandom(8).hex()
        self._chunks: list[bytes | BinaryIO] = []
        self._handles: list[BinaryIO] = []
        size = 0

        for key, value in params.items():
            if value is None:
                continue
            chunk = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
            self._chunks.append(chunk)
            size += len(chunk)

        for field, path in files.items():
            path = Path(path)
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            head = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                f'filename="{path.name}"\r\nContent-Type: {ctype}\r\n\r\n'
            ).encode("utf-8")
            handle = path.open("rb")
            self._handles.append(handle)
            self._chunks.extend([head, handle, b"\r\n"])
            size += len(head) + path.stat().st_size + 2

        tail = f"--{boundary}--\r\n".encode("utf-8")
        self._chunks.append(tail)
        size += len(tail)

        self.content_type = f"multipart/form-data; boundary={boundary}"
        self._size = size
        self._position = 0
        self._buffer = b""

    def __len__(self) -> int:
        return self._size

    def read(self, amount: int = -1) -> bytes:
        if amount is None or amount < 0:
            amount = 256 * 1024
        while len(self._buffer) < amount and self._position < len(self._chunks):
            chunk = self._chunks[self._position]
            if isinstance(chunk, bytes):
                self._buffer += chunk
                self._position += 1
            else:
                data = chunk.read(amount - len(self._buffer))
                if data:
                    self._buffer += data
                else:
                    self._position += 1
        out, self._buffer = self._buffer[:amount], self._buffer[amount:]
        return out

    def close(self) -> None:
        for handle in self._handles:
            try:
                handle.close()
            except OSError:
                pass
        self._handles.clear()


class Bot:
    def __init__(self, token: str, api_url: str = DEFAULT_API_URL, timeout: int = 60):
        self.api_url = (api_url or DEFAULT_API_URL).rstrip("/")
        self.is_local = self.api_url != DEFAULT_API_URL
        self._base = f"{self.api_url}/bot{token}/"
        self._timeout = timeout

    @staticmethod
    def _upload_timeout(size_bytes: int) -> int:
        """وقت كافي لرفع ملف كبير على سيرفر محلي أو على تليجرام."""
        return min(3600, 300 + int(size_bytes / (256 * 1024)))

    def call(self, method: str, params: dict | None = None, files: dict | None = None,
             timeout: int | None = None, retries: int = 3):
        params = dict(params or {})
        last_error = ""
        for attempt in range(retries):
            body = None
            try:
                if files:
                    body = _MultipartBody(params, files)
                    headers = {"Content-Type": body.content_type, "Content-Length": str(len(body))}
                    data: object = body
                else:
                    data = urllib.parse.urlencode(
                        {k: v for k, v in params.items() if v is not None}
                    ).encode("utf-8")
                    headers = {"Content-Type": "application/x-www-form-urlencoded"}

                request = urllib.request.Request(self._base + method, data=data, headers=headers)
                with urllib.request.urlopen(request, timeout=timeout or self._timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if not payload.get("ok"):
                    raise TelegramError(payload.get("description") or "خطأ من تليجرام")
                return payload.get("result")
            except urllib.error.HTTPError as error:
                text = error.read().decode("utf-8", "replace")
                try:
                    payload = json.loads(text)
                except ValueError:
                    payload = {}
                description = payload.get("description") or f"HTTP {error.code}"
                last_error = description
                if error.code == 429:
                    wait = int(payload.get("parameters", {}).get("retry_after", 3))
                    time.sleep(min(wait + 1, 60))
                    continue
                if error.code >= 500:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise TelegramError(description)
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = str(error)
                if attempt == retries - 1:
                    break
                time.sleep(2 * (attempt + 1))
            finally:
                if body is not None:
                    body.close()
        raise TelegramError(last_error or "مش قادر أوصل لتليجرام")

    # ---------- الأوامر ----------
    def get_me(self):
        return self.call("getMe")

    def get_updates(self, offset: int = 0, timeout: int = 50):
        return self.call(
            "getUpdates",
            {"offset": offset, "timeout": timeout,
             "allowed_updates": json.dumps(["message", "edited_message", "callback_query"])},
            timeout=timeout + 15,
            retries=1,
        )

    def send_message(self, chat_id: int, text: str, reply_to: int | None = None,
                     reply_markup: str | None = None):
        return self.call(
            "sendMessage",
            {"chat_id": chat_id, "text": text, "reply_to_message_id": reply_to,
             "disable_web_page_preview": "true", "reply_markup": reply_markup},
        )

    def set_my_commands(self, commands: list[dict]):
        """قايمة الأوامر اللي بتظهر في زرار ☰ في تليجرام. بتستبدل القديمة كلها."""
        return self.call("setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False)})

    def get_my_commands(self):
        return self.call("getMyCommands")

    def answer_callback_query(self, callback_query_id: str, text: str = "",
                              show_alert: bool = False):
        return self.call(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": text or None,
             "show_alert": "true" if show_alert else None},
            retries=1,
        )

    def edit_message_text(self, chat_id: int, message_id: int, text: str):
        return self.call(
            "editMessageText",
            {"chat_id": chat_id, "message_id": message_id, "text": text[:4096],
             "disable_web_page_preview": "true"},
        )

    def delete_message(self, chat_id: int, message_id: int):
        return self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def send_chat_action(self, chat_id: int, action: str = "upload_video"):
        try:
            self.call("sendChatAction", {"chat_id": chat_id, "action": action}, retries=1)
        except TelegramError:
            pass

    def send_photo(self, chat_id: int, path: Path, caption: str = "",
                   reply_markup: str | None = None):
        path = Path(path)
        return self.call("sendPhoto",
                         {"chat_id": chat_id, "caption": (caption or "")[:1000] or None,
                          "reply_markup": reply_markup},
                         files={"photo": path}, timeout=self._upload_timeout(path.stat().st_size))

    def send_media_group(self, chat_id: int, paths: list[Path], caption: str = ""):
        """ألبوم صور: تليجرام بياخد من ٢ لـ١٠ صور في رسالة واحدة."""
        paths = [Path(p) for p in paths]
        media = []
        files: dict[str, Path] = {}
        for index, path in enumerate(paths):
            name = f"photo{index}"
            item = {"type": "photo", "media": f"attach://{name}"}
            if index == 0 and caption:
                item["caption"] = caption[:1000]
            media.append(item)
            files[name] = path
        total = sum(p.stat().st_size for p in paths)
        return self.call("sendMediaGroup",
                         {"chat_id": chat_id, "media": json.dumps(media)},
                         files=files, timeout=self._upload_timeout(total))

    def send_video(self, chat_id: int, path: Path, caption: str = "", width=None, height=None,
                   duration=None, thumb: Path | None = None, reply_markup: str | None = None):
        path = Path(path)
        params = {"chat_id": chat_id, "caption": (caption or "")[:1000] or None,
                  "supports_streaming": "true", "reply_markup": reply_markup,
                  "width": width, "height": height, "duration": duration}
        files: dict[str, Path] = {"video": path}
        if thumb and Path(thumb).is_file():
            files["thumbnail"] = Path(thumb)
            params["thumbnail"] = "attach://thumbnail"
        return self.call("sendVideo", params, files=files,
                         timeout=self._upload_timeout(path.stat().st_size))

    def send_audio(self, chat_id: int, path: Path, caption: str = "", duration=None,
                   title: str = "", reply_markup: str | None = None):
        path = Path(path)
        return self.call(
            "sendAudio",
            {"chat_id": chat_id, "caption": (caption or "")[:1000] or None, "duration": duration,
             "reply_markup": reply_markup,
             "title": title[:64] if title else None},
            files={"audio": path}, timeout=self._upload_timeout(path.stat().st_size),
        )

    def send_document(self, chat_id: int, path: Path, caption: str = "",
                      reply_markup: str | None = None):
        path = Path(path)
        return self.call("sendDocument",
                         {"chat_id": chat_id, "caption": (caption or "")[:1000] or None,
                          "reply_markup": reply_markup},
                         files={"document": path},
                         timeout=self._upload_timeout(path.stat().st_size))
