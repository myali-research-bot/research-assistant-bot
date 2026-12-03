# -*- coding: utf-8 -*-
"""ooxml_fix: put the children of w:pPr / w:rPr / w:tblPr / w:sectPr ... of a .docx into the schema sequence Word expects
(Word can refuse or repair a file whose property elements are out of order). Uses the order tables of ooxml_check.
fix_docx(path) -> number of elements reordered (0 = already clean). In place, atomic, never raises (returns -1 and leaves the file alone)."""
import os, zipfile, shutil, tempfile
from lxml import etree
import ooxml_check as C

_FIX = ("pPr", "rPr", "tblPr", "tblBorders", "tcBorders", "tcPr", "sectPr", "pgBorders", "pBdr")

def _fix_root(root):
    n = 0
    for el in root.iter():
        if not isinstance(el.tag, str) or etree.QName(el).namespace != C.W: continue
        ln = etree.QName(el).localname
        if ln not in _FIX: continue
        order = C.ORDER[ln]; rep = C.REPEAT.get(ln, ())
        kids = list(el)
        def rank(k):
            if not isinstance(k.tag, str) or etree.QName(k).namespace != C.W: return len(order) + 1
            kl = etree.QName(k).localname
            return order.index(kl) if kl in order else len(order)
        keep, seen = [], set()
        for k in kids:
            kl = etree.QName(k).localname if isinstance(k.tag, str) and etree.QName(k).namespace == C.W else None
            if kl and kl in seen and kl not in rep: continue
            if kl: seen.add(kl)
            keep.append(k)
        ranked = sorted(keep, key=rank)    # stable
        if ranked != kids:
            for k in kids: el.remove(k)
            for k in ranked: el.append(k)
            n += 1
    return n

def fix_docx(path):
    try:
        zin = zipfile.ZipFile(path)
        total = 0; new = {}
        for info in zin.infolist():
            if info.filename.startswith("word/") and info.filename.endswith(".xml"):
                data = zin.read(info.filename)
                root = etree.fromstring(data)
                k = _fix_root(root)
                if k:
                    total += k
                    new[info.filename] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        if not total:
            zin.close(); return 0
        fd, tmp = tempfile.mkstemp(suffix=".docx", dir=os.path.dirname(os.path.abspath(path)))
        os.close(fd)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
            for info in zin.infolist():
                zo.writestr(info, new.get(info.filename, zin.read(info.filename)))
        zin.close()
        shutil.move(tmp, path)
        return total
    except Exception:
        return -1
