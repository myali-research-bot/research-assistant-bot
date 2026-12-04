"""Read the router log: python3 router_report.py /path/to/router.jsonl  -> JSON per (tag, provider): calls, ok, failed, legacy, avg latency, tokens."""
import sys, json, collections
d = collections.defaultdict(lambda: {"calls": 0, "ok": 0, "failed": 0, "legacy": 0, "lat": 0.0, "tokens_in": 0, "tokens_out": 0, "errors": collections.Counter()})
for line in open(sys.argv[1], encoding="utf-8"):
    try: e = json.loads(line)
    except Exception: continue
    k = "%s | %s" % (e["tag"], e["provider"]); x = d[k]
    if e["provider"] == "LEGACY": x["legacy"] += 1; continue
    x["calls"] += 1; x["ok"] += 1 if e["ok"] else 0; x["failed"] += 0 if e["ok"] else 1; x["lat"] += e["latency_s"]
    x["tokens_in"] += e.get("tokens_in") or 0; x["tokens_out"] += e.get("tokens_out") or 0
    if e.get("err"): x["errors"][str(e["err"])] += 1
print(json.dumps({k: dict(v, avg_latency_s=round(v.pop("lat") / v["calls"], 2) if v["calls"] else None, errors=dict(v["errors"])) for k, v in sorted(d.items())}, ensure_ascii=False, indent=1))
