"""Every path the code writes in the store must have a backup policy verdict.

A path the policy does not know stops the whole backup (backup.collect refuses it), so a new folder or a new root file
added anywhere in the bot silently breaks every backup until someone decides about it. This test finds the paths by
reading the code and fails while any of them is still "unknown".

It is a static scan: it sees a path written as a literal or an f-string/%-template. A path built in a variable and passed
on is reported as "dynamic" for a human to check, and does not fail the test on its own.
"""
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp(prefix="t_pathpolicy-"))
import backup  # noqa: E402

CALL = re.compile(r"\bstore\.(?:put|create|delete|get|get_checked|get_text|_get|_lp)\(")
LIST = re.compile(r"\bstore\.listdir\(")
DYNAMIC = re.compile(r"\bstore\.(?:put|create|delete)\(\s*[A-Za-z_][A-Za-z0-9_]*\s*,")
SKIP = ("testdata", "t_", "test_", "v_", "demo", "__pycache__", ".git")


def first_arg(line, i):
    """The first argument of a call, when it is a string literal. An f-string's braces may hold quotes, so a plain
    regex on the quoted text would stop inside them."""
    while i < len(line) and line[i] in " \t":
        i += 1
    if i < len(line) and line[i] == "f":
        i += 1
    if i >= len(line) or line[i] not in "\"'":
        return None
    q = line[i]
    i += 1
    depth = 0
    buf = []
    while i < len(line):
        ch = line[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == q and depth == 0:
            return "".join(buf)
        buf.append(ch)
        i += 1
    return None


def norm(raw):
    """One representative path for a template: the fields become X, the %-formats become X."""
    p = re.sub(r"\{[^}]*\}", "X", raw)
    p = re.sub(r"%[-0-9.]*[sdr]", "X", p)
    return p.strip("/")


def sources():
    for d, dirs, fs in os.walk(ROOT):
        dirs[:] = [x for x in dirs if not x.startswith(SKIP)]
        for f in sorted(fs):
            if f.endswith(".py") and not f.startswith(SKIP):
                yield os.path.join(d, f)


def main():
    paths, folders, dynamic = {}, {}, []
    for fp in sources():
        rel = os.path.relpath(fp, ROOT)
        for n, line in enumerate(open(fp, encoding="utf-8"), 1):
            for m in CALL.finditer(line):
                p = norm(first_arg(line, m.end()) or "")
                if p:
                    paths.setdefault(p, []).append("%s:%d" % (rel, n))
            for m in LIST.finditer(line):
                p = norm(first_arg(line, m.end()) or "")
                if p:
                    folders.setdefault(p, []).append("%s:%d" % (rel, n))
            for m in DYNAMIC.finditer(line):
                dynamic.append("%s:%d" % (rel, n))

    verdicts = [(p, backup.policy(p), paths[p]) for p in sorted(paths)]
    for p in sorted(folders):
        probe = p.rstrip("/") + "/X.json"
        verdicts.append((p + "/ (folder)", backup.policy(probe), folders[p]))
    verdicts.sort(key=lambda x: ({"unknown": 0, "out": 1, "in": 2}[x[1]], x[0]))

    unknown = [v for v in verdicts if v[1] == "unknown"]
    print("store paths found in the code: %d (%d unknown, %d excluded, %d included)"
          % (len(verdicts), len(unknown), sum(1 for v in verdicts if v[1] == "out"),
             sum(1 for v in verdicts if v[1] == "in")))
    for p, v, where in verdicts:
        print("  %-9s %-36s %s" % (v, p, where[0] + ("" if len(where) == 1 else " (+%d)" % (len(where) - 1))))
    if dynamic:
        print()
        print("dynamic call sites (a variable path, checked by a human, not by this test): %d" % len(dynamic))
        for d in dynamic[:20]:
            print("  " + d)
    print()
    if unknown:
        print("FAIL %d path(s) have no backup policy verdict:" % len(unknown))
        for p, _v, where in unknown:
            print("  %-36s %s" % (p, ", ".join(where[:4])))
        print("Decide each one in backup.policy (POLICY_FOLDERS / POLICY_SINGLES / EXCLUDED_PREFIXES) before shipping.")
        return 1
    print("PASS every path the code writes has a verdict in backup.policy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
