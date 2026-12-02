"""Private durable store for running jobs (a PRIVATE GitHub repo, via the contents API). Disabled when env is missing."""
import os, json, base64, threading, time, requests
TOKEN = os.environ.get("STORE_TOKEN", "").strip(); REPO = os.environ.get("STORE_REPO", "").strip()
API = f"https://api.github.com/repos/{REPO}/contents/"
H = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
ON = bool(TOKEN and REPO)
_lock = threading.Lock(); _sha = {}
def _get(path):
    r = requests.get(API + path, headers=H, timeout=30)
    if r.status_code == 404: return None, None
    r.raise_for_status(); j = r.json(); return base64.b64decode(j["content"]).decode(), j["sha"]
def get(path, default=None):
    """JSON read helper: _get returns raw text; get parses it. default when missing or unparseable."""
    if not ON: return default
    try:
        t, _s = _get(path)
        return json.loads(t) if t else default
    except Exception: return default
def put(path, data):
    if not ON: return False
    with _lock:
        body = {"message": "state", "content": base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()}
        for _ in range(3):
            try:
                if path not in _sha:
                    _, s = _get(path); _sha[path] = s
                if _sha.get(path): body["sha"] = _sha[path]
                r = requests.put(API + path, headers=H, json=body, timeout=40)
                if r.status_code in (200, 201): _sha[path] = r.json()["content"]["sha"]; return True
                if r.status_code in (409, 422): _sha.pop(path, None); body.pop("sha", None); continue
                return False
            except Exception: time.sleep(2)
    return False
def delete(path):
    if not ON: return
    with _lock:
        try:
            _, s = _get(path)
            if s: requests.delete(API + path, headers=H, json={"message": "done", "sha": s}, timeout=30)
            _sha.pop(path, None)
        except Exception: pass
def listdir(prefix):
    if not ON: return []
    try:
        r = requests.get(API + prefix, headers=H, timeout=30)
        if r.status_code != 200: return []
        out = []
        for f in r.json():
            if f["name"].endswith(".json"):
                t, s = _get(prefix + "/" + f["name"]); _sha[prefix + "/" + f["name"]] = s
                try: out.append(json.loads(t))
                except Exception: pass
        return out
    except Exception: return []
def list_jobs():
    return listdir("jobs")
class Cache(dict):
    """dict that persists itself (debounced, in a thread) every time a part is stored."""
    def __init__(self, jid, record, init=None):
        super().__init__(init or {}); self.jid = jid; self.record = record; self._t = None
    def _flush(self):
        time.sleep(3); self._t = None
        self.record["cache"] = dict(self); self.record["saved_at"] = time.time(); put(f"jobs/{self.jid}.json", self.record)
    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        if ON and not self._t: self._t = threading.Thread(target=self._flush, daemon=True); self._t.start()
    def flush_now(self):
        self.record["cache"] = dict(self); self.record["saved_at"] = time.time(); put(f"jobs/{self.jid}.json", self.record)
