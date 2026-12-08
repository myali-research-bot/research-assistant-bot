# -*- coding: utf-8 -*-
"""مفيش كوكيز ولا ملفات دخول في أي نص بيوصل للعميل."""
import ast, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["TELEGRAM_TOKEN"] = "123:abc"
os.environ["OWNER_ID"] = "100000001"
os.environ["NO_SELF_UPDATE"] = "1"

BANNED = ("كوكيز", "cookies", "cookies.txt", "تسجيل دخول", "Netscape")
SKIP_DIRS = {"testdata", ".git", "__pycache__", "node_modules", "tests"}

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond: sys.exit(1)

def shipped_files():
    out = []
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            if not f.endswith(".py"): continue
            if f.startswith("t_") or f.startswith("test_"): continue
            out.append(os.path.join(root, f))
    return sorted(out)

def docstring_ids(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids

bad = []
files = shipped_files()
chk("لقيت ملفات الكود", len(files) > 30, len(files))
for path in files:
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except SyntaxError as e:
        chk("الملف بيتقرا: " + os.path.relpath(path, HERE), False, e); continue
    skip = docstring_ids(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)): continue
        if id(node) in skip: continue
        for w in BANNED:
            if w.lower() in node.value.lower():
                bad.append((os.path.relpath(path, HERE), node.lineno, w, node.value[:90])); break
chk("مفيش أي نص بيوصل للعميل فيه كوكيز أو ملف دخول", bad == [], bad[:6])
chk("ملف cookies.py اتشال", not os.path.exists(os.path.join(HERE, "cookies.py")))
src_bot = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
chk("مفيش دالة كوكيز في البوت", "def cookies_open" not in src_bot and "cookies_step" not in src_bot)
chk("مفيش كولباك ck:", 'k == "ck"' not in src_bot)
chk("مفيش await بتاع كوكيز", '"other:cookies"' not in src_bot)
import bot
_rows = [x for row in (bot.KB_ROWS + bot.OWNER_KB) for x in row]
chk("الكيبورد مفيهوش زرار كوكيز", not [x for x in _rows if "كوكيز" in x], _rows)

print(); print("checks: %d, failed: 0" % n)
sys.stdout.flush(); os._exit(0)
