# -*- coding: utf-8 -*-
"""The confirmed price table, offline: every band and every tail, student and merchant, at real page counts.
Run: python3 t_prices_final.py"""
import os, sys
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store, commerce as C
C._cfg["v"] = None

bad = []
def chk(name, got, want):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  << got %r want %r" % (got, want)))
    if not ok: bad.append(name)

RES = {1: 30, 5: 30, 10: 30, 11: 50, 20: 50, 21: 80, 30: 80, 31: 100, 50: 100, 51: 105, 100: 350, 200: 850, 201: 855}
TRA = {1: 20, 5: 20, 10: 20, 11: 40, 20: 40, 21: 70, 30: 70, 40: 70, 41: 100, 50: 100, 70: 100, 71: 150, 100: 150, 200: 150, 201: 155}
REW = {1: 20, 5: 20, 10: 20, 11: 20, 15: 20, 16: 40, 20: 40, 21: 40, 30: 40, 31: 40, 35: 40, 36: 45, 50: 115, 100: 365, 200: 865, 201: 870}
SUM = dict(REW)
for svc, table in (("research", RES), ("translate", TRA), ("rewrite", REW), ("summarize", SUM)):
    for pages, egp in table.items():
        chk(f"{svc} {pages} pages = {egp} EGP (student)", C.student_price(svc, pages), egp)
        chk(f"{svc} {pages} pages = {egp} points (merchant, 60%)", C.points_for(svc, pages, True), int(round(egp * 0.6)))
# untouched services keep their old flat prices
chk("pptx stays 50", C.student_price("pptx", 1), 50)
chk("cv stays 60", C.student_price("cv", 1), 60)
chk("format stays 25", C.student_price("format", 1), 25)
chk("cite stays 25", C.student_price("cite", 1), 25)
chk("quiz stays 15", C.student_price("quiz", 1), 15)
chk("convert stays 15", C.student_price("convert", 1), 15)
chk("similarity stays 20", C.student_price("similarity", 1), 20)
chk("grammar stays 20", C.student_price("grammar", 1), 20)
chk("transcribe stays 20", C.student_price("transcribe", 1), 20)
chk("cv_en stays 60", C.student_price("cv_en", 1), 60)
chk("tsum keeps its own table (5 pages = 20)", C.student_price("tsum", 5), 20)
chk("tsum has no tail (15 pages = 40, 16 is not sellable)", (C.student_price("tsum", 15), C.student_price("tsum", 16)), (40, None))
chk("an untabled service is still not sellable", C.student_price("nope", 1), None)
chk("merchant factor is still 0.60", C.cfg()["merchant_factor"], 0.60)
chk("1 point is still 1 EGP", C.cfg()["point_egp"], 1)
pk = C.cfg()["packs"]
chk("three packs, old 1500 gone", sorted(pk), ["A", "B", "VIP"])
chk("pack A = 1000 EGP / 1000 points / 30 days", (pk["A"]["egp"], pk["A"]["points"], pk["A"]["days"]), (1000, 1000, 30))
chk("pack B = 1200 EGP / 1000 points / no expiry", (pk["B"]["egp"], pk["B"]["points"], pk["B"]["days"]), (1200, 1000, 0))
chk("pack VIP = 2200 EGP / 2500 points / no expiry", (pk["VIP"]["egp"], pk["VIP"]["points"], pk["VIP"]["days"]), (2200, 2500, 0))
chk("1500 is not a pack price any more", 1500 not in [p["egp"] for p in pk.values()], True)
chk("refund fee unchanged", C.cfg()["refund_fee_egp"], 50)
print("")
print("total checks %d, failed %d" % (len(bad) + sum(1 for _ in [1]), len(bad)))
if bad:
    print("FAILED: " + ", ".join(bad)); sys.exit(1)
print("ALL PASS")
