import os, base64, tempfile
def get():
    d = os.environ.get("LOGO_ZAG", "").strip()
    if not d: return None
    f = os.path.join(tempfile.gettempdir(), "logo_zag.png"); open(f, "wb").write(base64.b64decode(d)); return f
