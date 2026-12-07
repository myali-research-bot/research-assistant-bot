# -*- coding: utf-8 -*-
"""Run the corpus through the engine in slices, then report.

Live checking is slow on purpose (per-host rate limits), so the runner appends one JSON row per
entry to a file and a separate call prints the metrics. Nothing is inferred: every row is a real
result from the real sources, and a slice that did not finish leaves its entries out and says so.

  python3 -m academic.run_metrics reset    # clear recorded rows, so a printed result is one clean run
  python3 -m academic.run_metrics 0 15     # check entries 0..14
  python3 -m academic.run_metrics report   # print the four numbers over everything recorded, with the time
"""
import datetime
import json
import os
import sys

from . import engine, metrics

CORPUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus.json")
ROWS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus_rows.jsonl")


def load_corpus():
    with open(CORPUS, encoding="utf-8") as f:
        return json.load(f)


def check_slice(a, b):
    corpus = load_corpus()
    done = set()
    if os.path.exists(ROWS):
        with open(ROWS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    done.add(json.loads(line)["id"])
    out = open(ROWS, "a", encoding="utf-8")
    try:
        for item in corpus[a:b]:
            if item["id"] in done:
                continue
            res = engine.check([item["line"]])
            q = res["records"][0] if res["records"] else None
            row = {"id": item["id"], "kind": item["kind"], "note": item.get("note", ""),
                   "status": q.status if q is not None else "unparsed",
                   "flags": list(getattr(q, "flags", []) or []),
                   "reasons": list(getattr(q, "reasons", []) or []),
                   "doi": getattr(q, "doi", "")}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            print("%-10s %-10s %-12s %s" % (row["id"], row["kind"], row["status"], ",".join(row["flags"]) or "-"), flush=True)
    finally:
        out.close()


def reset():
    if os.path.exists(ROWS):
        os.remove(ROWS)
    print("recorded rows cleared:", ROWS)


def report():
    rows = []
    if os.path.exists(ROWS):
        with open(ROWS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    m = metrics.evaluate([(r["kind"], r["status"], bool(r["flags"])) for r in rows])
    corpus = load_corpus()
    by_kind = {}
    for r in rows:
        by_kind.setdefault(r["kind"], {}).setdefault(r["status"], 0)
        by_kind[r["kind"]][r["status"]] += 1
    print("corpus:", CORPUS)
    print("corpus size:", len(corpus), "| entries recorded:", len(rows))
    print("printed at:", datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    print("per kind:", json.dumps(by_kind, ensure_ascii=False, sort_keys=True))
    print()
    print(metrics.format_ar(m))
    print()
    for r in rows:
        if r["kind"] != "real" and r["status"] in ("verified", "single_source") and not r["flags"]:
            print("  LEAK", r["id"], r["kind"], r["status"], r["flags"], r["reasons"][:2])
        if r["kind"] != "real" and r["status"] in ("verified", "single_source") and r["flags"]:
            print("  FLAGGED", r["id"], r["kind"], r["status"], r["flags"])
        if r["kind"] == "real" and r["status"] in ("rejected", "retracted", "unverified"):
            print("  MISS", r["id"], r["status"], r["reasons"][:2])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "reset":
        reset()
    elif len(sys.argv) > 1 and sys.argv[1] == "report":
        report()
    else:
        check_slice(int(sys.argv[1]), int(sys.argv[2]))
