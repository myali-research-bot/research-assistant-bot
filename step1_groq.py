"""Step 1 real call: ONE tagged text call, expected to be answered by Groq (ZDR). Run it as its own process (see the env prefix);
it starts no bot, imports no bot module, writes only the log file named by ROUTER_LOG, and exits 0 only if Groq answered."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm, router
need = {"ROUTER_FILES": "1", "GROQ_ZDR_CONFIRMED": "1"}
bad = [k for k, v in need.items() if os.environ.get(k) != v] + [k for k in ("CF_API_TOKEN", "CF_ACCOUNT_ID") if os.environ.get(k)] + ([] if os.environ.get("GROQ_API_KEY") else ["GROQ_API_KEY missing"])
if bad: print("REFUSING, environment not as step 1 requires:", bad); sys.exit(2)
llm.on_wait[0] = lambda m: print("wait-note:", m)
out = llm.ask("Translate into Arabic. Reply with the translation only.\n<text>\nThe library opens at nine and closes at five.\n</text>", fc="translate:file", budget=60)
print("ANSWER:", out.strip()[:200]); print("PROVIDER:", llm.last_provider[0]); print("TAGS:", json.dumps(router.tag_summary()))
rows = [e for e in router.RING]
print("LOG:", json.dumps(rows, ensure_ascii=False))
ok = bool(rows) and rows[-1]["provider"] == "groq" and rows[-1]["ok"] and not any(r["provider"] in ("gemini", "LEGACY") for r in rows)
print("STEP1", "GREEN" if ok else "NOT GREEN"); sys.exit(0 if ok else 1)
