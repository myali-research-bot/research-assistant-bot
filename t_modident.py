"""Module identity: in production the bot runs as `python bot.py`, so its module is __main__.
Every `import bot` (multijob does it in 6 places) must get THAT module, never a second copy with
its own empty state. Run: python3 t_modident.py"""
import os, sys, types, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
os.environ.setdefault("TG_BASE", "http://127.0.0.1:9")
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

# the harness below neutralises the last line so main() does not start polling; make sure the real file still has it
chk("bot.py still ends with the __main__ guard", src.rstrip().endswith('if __name__ == "__main__": main()'))

# run the module body exactly as the interpreter does for `python bot.py`
body = src.replace('if __name__ == "__main__": main()', 'pass  # harness only: polling not started')
mod = types.ModuleType("__main__"); mod.__file__ = os.path.join(HERE, "bot.py")
sys.modules["__main__"] = mod
exec(compile(body, "bot.py", "exec"), mod.__dict__)

# what multijob.py does, in all 6 places
B = __import__("bot")
chk("import bot returns the module that is running as __main__", B is mod, B)
chk("no second copy left in sys.modules", sys.modules.get("bot") is mod, sys.modules.get("bot"))
chk("state dict is shared, not copied", B.state is mod.state, (id(B.state), id(mod.state)))
chk("queue is shared", B.QUEUE is mod.QUEUE)
mod.state[424242] = {"await": "cm:pin:7"}
chk("a second import sees the state the running module wrote", B.state.get(424242) == {"await": "cm:pin:7"})
chk("functions are the same objects", B.menu is mod.menu and B.handle is mod.handle)

# the fix must not break the ordinary import path used by every test file
import subprocess
out = subprocess.run([sys.executable, "-c",
    "import sys,os;os.environ['TELEGRAM_TOKEN']='1:x';os.environ['OWNER_ID']='1';"
    "os.environ['NO_SELF_UPDATE']='1';import bot;"
    "print('same' if sys.modules['bot'] is bot else 'diff', bot.__name__)"],
    cwd=HERE, capture_output=True, text=True, timeout=60)
chk("plain `import bot` still works and stays itself", out.stdout.strip() == "same bot", (out.stdout, out.stderr[-300:]))
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
