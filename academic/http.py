"""The only network entry point for the academic engine: one session, per-host limits, retries on 429/5xx only,
Retry-After honoured, a TTL cache, and a circuit breaker. Nothing else in academic/ may call requests directly."""
import json, os, threading, time, urllib.parse

from . import caps

try:
    import requests
except Exception:                     # the engine must import on a machine without requests (tests inject a fake)
    requests = None

MAX_TRIES = 3
BREAK_AFTER = 5
BREAK_SECONDS = 600
TTL_SECONDS = 3600        # a cached answer is good for an hour: verification results must not go stale silently
CACHE_MAX = 2000          # the bot runs for days; the cache may not grow without limit


def _now():
    return time.time()


class _Bucket:
    def __init__(self, rps):
        self.min_gap = 1.0 / max(0.1, float(rps))
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.time()
            at = max(now, self.next_at)
            self.next_at = at + self.min_gap
        if at > now:
            time.sleep(at - now)


class Net:
    """A small polite client. Every failure is recorded instead of raised, because a source that is down is
    'unavailable', never evidence against a reference (brief, section 4.3)."""

    def __init__(self, contact="", timeout=None, sleep=None, session=None):
        self.contact = (contact or os.environ.get(caps.CONTACT_ENV, "") or "").strip()
        self.timeout = timeout
        self.sleep = sleep or time.sleep
        self.session = session
        self._buckets = {}
        self._cache = {}
        self._lock = threading.Lock()
        self.checked = []              # hosts actually contacted
        self.errors = []               # [(host, reason)]
        self._fails = {}
        self._broken = {}

    # ---- plumbing
    def _host(self, url):
        try:
            return urllib.parse.urlsplit(url).hostname or ""
        except Exception:
            return ""

    def _bucket(self, host):
        with self._lock:
            b = self._buckets.get(host)
            if b is None:
                b = self._buckets[host] = _Bucket(caps.for_host(host)["rps"])
            return b

    def _breaker_open(self, host):
        until = self._broken.get(host)
        return bool(until and time.time() < until)

    def _note_fail(self, host, reason):
        with self._lock:
            self.errors.append((host, str(reason)[:120]))
            n = self._fails.get(host, 0) + 1
            self._fails[host] = n
            if n >= BREAK_AFTER:
                self._broken[host] = time.time() + BREAK_SECONDS
                self._fails[host] = 0

    def _note_ok(self, host):
        with self._lock:
            self._fails[host] = 0

    def headers(self):
        h = {"User-Agent": "research-assistant-bot academic engine (verification)"}
        if self.contact:
            h["User-Agent"] += " mailto:" + self.contact      # the polite pool, only when the owner supplied an address
        return h

    # ---- the one public call
    def get(self, url, params=None, want="json", timeout=None):
        """Return parsed JSON (or text), or None with the failure recorded. Never raises."""
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        key = (url, want)
        now = _now()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and (now - hit[0]) < TTL_SECONDS:
                return hit[1]
            if hit is not None:
                self._cache.pop(key, None)
        host = self._host(url)
        if self._breaker_open(host):
            self._note_fail(host, "circuit open, skipped")
            return None
        with self._lock:
            if host not in self.checked:
                self.checked.append(host)
        if requests is None:
            self._note_fail(host, "no http client available")
            return None
        cfg = caps.for_host(host)
        to = timeout or self.timeout or cfg["timeout"]
        for attempt in range(MAX_TRIES):
            self._bucket(host).wait()
            try:
                r = (self.session or requests).get(url, headers=self.headers(), timeout=to)
            except Exception as ex:
                self._note_fail(host, type(ex).__name__ + ": " + str(ex)[:80])
                self.sleep(0.5 * (attempt + 1))
                continue
            if r.status_code == 404 or r.status_code == 410:
                self._note_ok(host)
                out = {"__status__": r.status_code}
                self._store(key, out)
                return out
            if r.status_code in (429, 500, 502, 503, 504):
                wait = r.headers.get("Retry-After") or ""
                try:
                    wait = float(wait)
                except Exception:
                    wait = 0.5 * (attempt + 1)
                self._note_fail(host, "http %s" % r.status_code)
                if attempt < MAX_TRIES - 1:
                    self.sleep(min(30.0, wait))
                continue
            if r.status_code >= 400:
                self._note_fail(host, "http %s" % r.status_code)
                return None
            self._note_ok(host)
            try:
                out = r.json() if want == "json" else r.text
            except Exception as ex:
                self._note_fail(host, "unreadable body: " + type(ex).__name__)
                return None
            self._store(key, out)
            return out
        return None

    def _store(self, key, value):
        with self._lock:
            if len(self._cache) >= CACHE_MAX:
                # drop the oldest quarter rather than the whole cache: keeps the hot entries, bounds the memory
                old = sorted(self._cache.items(), key=lambda kv: kv[1][0])[:max(1, CACHE_MAX // 4)]
                for k, _v in old:
                    self._cache.pop(k, None)
            self._cache[key] = (_now(), value)

    def get_json(self, url, params=None, timeout=None):
        return self.get(url, params=params, want="json", timeout=timeout)

    def summary(self):
        return {"hosts": list(self.checked), "errors": list(self.errors)}


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared():
    """One client for the whole process, so the per-host limits actually apply across references and jobs.

    Each reference used to build its own client, which meant a burst of requests with no shared pacing.
    """
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = Net()
        return _SHARED
