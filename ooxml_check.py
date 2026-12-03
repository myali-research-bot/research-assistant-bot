# -*- coding: utf-8 -*-
"""Word-strictness validator for .docx (ECMA-376 transitional sequence order). Offline, stdlib + lxml.
check_docx(path) -> list of violation strings (empty = clean). Checks every XML part under word/:
child ORDER and DUPLICATES of w:pPr, w:rPr, w:tblPr, w:tblBorders, w:tcPr, w:sectPr, w:pgBorders, w:tabs entries,
w:tbl/w:tr/w:tc structure (tblPr, tblGrid, tc ends with a paragraph, tcPr first), w:p/w:r (pPr / rPr first),
body sectPr last, w:settings and w:compat position of known elements, enumerations for jc / tab val / border val,
numeric ranges for sizes and tab positions, and well-formedness of every part."""
import sys, zipfile, re
from lxml import etree
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
def q(n): return "{%s}%s" % (W, n)
ORDER = {
 "pPr": "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange".split(),
 "rPr": "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath rPrChange".split(),
 "tblPr": "tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize tblW jc tblCellSpacing tblInd tblBorders shd tblLayout tblCellMar tblLook tblCaption tblDescription tblPrChange".split(),
 "tblBorders": "top left start bottom right end insideH insideV".split(),
 "tcBorders": "top left start bottom right end insideH insideV tl2br tr2bl".split(),
 "tcPr": "cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection tcFitText vAlign hideMark headers cellIns cellDel cellMerge tcPrChange".split(),
 "sectPr": "headerReference footerReference footnotePr endnotePr type pgSz pgMar paperSrc pgBorders lnNumType pgNumType cols formProt vAlign noEndnote titlePg textDirection bidi rtlGutter docGrid printerSettings sectPrChange".split(),
 "pgBorders": "top left bottom right".split(),
 "pBdr": "top left bottom right between bar".split(),
 "tbl": "bookmarkStart bookmarkEnd tblPr tblGrid tr".split(),
 "tr": "tblPrEx trPr tc".split(),
 "settings": "writeProtection view zoom removePersonalInformation removeDateAndTime doNotDisplayPageBoundaries displayBackgroundShape printPostScriptOverText printFractionalCharacterWidth printFormsData embedTrueTypeFonts embedSystemFonts saveSubsetFonts saveFormsData mirrorMargins alignBordersAndEdges bordersDoNotSurroundHeader bordersDoNotSurroundFooter gutterAtTop hideSpellingErrors hideGrammaticalErrors activeWritingStyle proofState formsDesign attachedTemplate linkStyles stylePaneFormatFilter stylePaneSortMethod documentType mailMerge revisionView trackRevisions doNotTrackMoves doNotTrackFormatting documentProtection autoFormatOverride styleLockTheme styleLockQFSet defaultTabStop autoHyphenation consecutiveHyphenLimit hyphenationZone doNotHyphenateCaps showEnvelope summaryLength clickAndTypeStyle defaultTableStyle evenAndOddHeaders bookFoldRevPrinting bookFoldPrinting bookFoldPrintingSheets drawingGridHorizontalSpacing drawingGridVerticalSpacing displayHorizontalDrawingGridEvery displayVerticalDrawingGridEvery doNotUseMarginsForDrawingGridOrigin drawingGridHorizontalOrigin drawingGridVerticalOrigin doNotShadeFormData noPunctuationKerning characterSpacingControl printTwoOnOne strictFirstAndLastChars noLineBreaksAfter noLineBreaksBefore savePreviewPicture doNotValidateAgainstSchema saveInvalidXml ignoreMixedContent alwaysShowPlaceholderText doNotDemarcateInvalidXml saveXmlDataOnly useXSLTWhenSaving saveThroughXslt showXMLTags alwaysMergeEmptyNamespace updateFields hdrShapeDefaults footnotePr endnotePr compat docVars rsids mathPr attachedSchema themeFontLang clrSchemeMapping doNotIncludeSubdocsInStats doNotAutoCompressPictures forceUpgrade captions readModeInkLockDown smartTagType schemaLibrary shapeDefaults doNotEmbedSmartTags decimalSymbol listSeparator".split(),
}
# w:compat children (transitional): only the legacy flags are positional; compatSetting comes last
COMPAT = "useSingleBorderforContiguousCells wpJustification noTabHangInd noLeading spaceForUL noColumnBalance balanceSingleByteDoubleByteWidth noExtraLineSpacing doNotLeaveBackslashAlone ulTrailSpace doNotExpandShiftReturn spacingInWholePoints lineWrapLikeWord6 printBodyTextBeforeHeader printColBlack wpSpaceWidth showBreaksInFrames subFontBySize suppressBottomSpacing suppressTopSpacing suppressSpacingAtTopOfPage suppressTopSpacingWP suppressSpBfAfterPgBrk swapBordersFacingPages convMailMergeEsc truncateFontHeightsLikeWP6 mwSmallCaps usePrinterMetrics doNotSuppressParagraphBorders wrapTrailSpaces footnoteLayoutLikeWW8 shapeLayoutLikeWW8 alignTablesRowByRow forgetLastTabAlignment adjustLineHeightInTable autoSpaceLikeWord95 noSpaceRaiseLower doNotUseHTMLParagraphAutoSpacing layoutRawTableWidth layoutTableRowsApart useWord97LineBreakRules doNotBreakWrappedTables doNotSnapToGridInCell selectFldWithFirstOrLastChar applyBreakingRules doNotWrapTextWithPunct doNotUseEastAsianBreakRules useWord2002TableStyleRules growAutofit useFELayout useNormalStyleForList doNotUseIndentAsNumberingTabStop useAltKinsokuLineBreakRules allowSpaceOfSameStyleInTable doNotSuppressIndentation doNotAutofitConstrainedTables autofitToFirstFixedWidthCell underlineTabInNumList displayHangulFixedWidth splitPgBreakAndParaMark doNotVertAlignCellWithSp doNotBreakConstrainedForcedTable ignoreVerticalAlignmentInTextboxes useAnsiKerningPairs cachedColBalance compatSetting".split()
ENUM_JC = {"left", "center", "right", "both", "start", "end", "distribute", "mediumKashida", "highKashida", "lowKashida", "thaiDistribute", "numTab", "justify"}
ENUM_TAB = {"clear", "start", "center", "end", "decimal", "bar", "num", "left", "right"}
ENUM_BORDER = {"nil", "none", "single", "thick", "double", "dotted", "dashed", "dotDash", "dotDotDash", "triple", "thinThickSmallGap", "thickThinSmallGap", "thinThickThinSmallGap", "thinThickMediumGap", "thickThinMediumGap", "thinThickThinMediumGap", "thinThickLargeGap", "thickThinLargeGap", "thinThickThinLargeGap", "wave", "doubleWave", "dashSmallGap", "dashDotStroked", "threeDEmboss", "threeDEngrave", "outset", "inset"}
# elements that may legally repeat inside these parents
REPEAT = {"sectPr": {"headerReference", "footerReference"}, "tbl": {"tr", "bookmarkStart", "bookmarkEnd"}, "tr": {"tc"}, "tabs": {"tab"}, "settings": set(), "tblGrid": {"gridCol"}}

def _local(e): return etree.QName(e).localname if isinstance(e.tag, str) else None

def check_children(el, name, order, out, where, repeat=()):
    seen = set(); last = -1; last_name = None
    for c in el:
        ln = _local(c)
        if ln is None or etree.QName(c).namespace != W: continue          # comments, mc:/w14: extensions
        if ln not in order: out.append("%s: unexpected <w:%s> inside <w:%s>" % (where, ln, name)); continue
        i = order.index(ln)
        if ln in seen and ln not in repeat: out.append("%s: duplicate <w:%s> inside <w:%s>" % (where, ln, name))
        if i < last: out.append("%s: <w:%s> is out of order in <w:%s> (must come before <w:%s>)" % (where, ln, name, last_name))
        if i >= last: last = i; last_name = ln
        seen.add(ln)

def check_xml(root, part):
    out = []
    for el in root.iter():
        ln = _local(el)
        if ln is None or etree.QName(el).namespace != W: continue
        where = part
        if ln in ORDER and ln not in ("tbl", "tr"):
            check_children(el, ln, ORDER[ln], out, where, REPEAT.get(ln, ()))
        if ln == "tbl": check_children(el, "tbl", ORDER["tbl"], out, where, REPEAT["tbl"])
        if ln == "tr": check_children(el, "tr", ORDER["tr"], out, where, REPEAT["tr"])
        if ln == "tabs":
            poss = []
            for t in el:
                if _local(t) != "tab": out.append("%s: <w:tabs> contains <w:%s>" % (where, _local(t))); continue
                v = t.get(q("val")); p = t.get(q("pos"))
                if v not in ENUM_TAB: out.append("%s: tab val=%r invalid" % (where, v))
                try:
                    pi = int(p); poss.append(pi)
                    if not -31680 <= pi <= 31680: out.append("%s: tab pos %s out of range" % (where, p))
                except Exception: out.append("%s: tab pos=%r not an integer" % (where, p))
            if len(poss) != len(set(poss)): out.append("%s: duplicate tab stop positions %s" % (where, sorted(poss)))
        if ln == "jc" and el.getparent() is not None and _local(el.getparent()) in ("pPr", "tblPr", "trPr"):
            if el.get(q("val")) not in ENUM_JC: out.append("%s: jc val=%r invalid" % (where, el.get(q("val"))))
        if ln in ("top", "left", "bottom", "right", "insideH", "insideV", "start", "end") and el.getparent() is not None and _local(el.getparent()) in ("pgBorders", "tblBorders", "pBdr", "tcBorders"):
            v = el.get(q("val"))
            if v not in ENUM_BORDER: out.append("%s: border <w:%s> val=%r invalid" % (where, ln, v))
            if v not in (None, "nil", "none"):
                for a in ("sz",):
                    x = el.get(q(a))
                    if x is not None and not (2 <= int(x) <= 96): out.append("%s: border sz=%s outside 2..96" % (where, x))
        if ln in ("sz", "szCs") and el.getparent() is not None and _local(el.getparent()) == "rPr":
            try:
                v = int(el.get(q("val")))
                if not 1 <= v <= 3276: out.append("%s: font size %s half-points out of range" % (where, v))
            except Exception: out.append("%s: w:%s val not an integer" % (where, ln))
        if ln == "pgBorders" and el.get(q("offsetFrom")) not in (None, "page", "text"): out.append("%s: pgBorders offsetFrom invalid" % where)
        if ln == "p":
            kids = [c for c in el if _local(c) is not None]
            for i, c in enumerate(kids):
                if _local(c) == "pPr" and i != 0: out.append("%s: <w:pPr> is not the first child of <w:p>" % where)
        if ln == "r":
            kids = [c for c in el if _local(c) is not None]
            for i, c in enumerate(kids):
                if _local(c) == "rPr" and i != 0: out.append("%s: <w:rPr> is not the first child of <w:r>" % where)
        if ln == "tc":
            kids = [_local(c) for c in el if _local(c) is not None]
            if "tcPr" in kids and kids.index("tcPr") != 0: out.append("%s: <w:tcPr> is not the first child of <w:tc>" % where)
            if not kids or kids[-1] not in ("p", "tbl") or "p" not in kids: out.append("%s: <w:tc> must contain a paragraph and end with <w:p> (or <w:tbl> followed by <w:p>)" % where)
            if kids and kids[-1] == "tbl": out.append("%s: <w:tc> ends with <w:tbl> (a paragraph must follow)" % where)
        if ln == "tbl":
            kids = [_local(c) for c in el if _local(c) is not None]
            if "tblPr" not in kids: out.append("%s: <w:tbl> without <w:tblPr>" % where)
            if "tblGrid" not in kids: out.append("%s: <w:tbl> without <w:tblGrid>" % where)
            if "tr" not in kids: out.append("%s: <w:tbl> without rows" % where)
        if ln == "body":
            kids = [_local(c) for c in el if _local(c) is not None]
            if "sectPr" in kids and kids[-1] != "sectPr": out.append("%s: body <w:sectPr> is not last" % where)
            if kids and kids[-1] == "tbl": out.append("%s: body ends with a table (Word needs a paragraph after it)" % where)
            if kids.count("sectPr") > 1: out.append("%s: more than one body sectPr" % where)
        if ln == "compat":
            check_children(el, "compat", COMPAT, out, where, {"compatSetting"})
    # rPr / pPr direct duplicates already covered; heading style attribute sanity
    return out

def check_docx(path):
    out = []
    try: z = zipfile.ZipFile(path)
    except Exception as e: return ["not a zip: %s" % e]
    if z.testzip() is not None: out.append("zip CRC error")
    names = z.namelist()
    if "[Content_Types].xml" not in names: out.append("missing [Content_Types].xml")
    if "word/document.xml" not in names: out.append("missing word/document.xml")
    for n in names:
        if not n.endswith((".xml", ".rels")): continue
        try: root = etree.fromstring(z.read(n))
        except Exception as e: out.append("%s: not well-formed XML (%s)" % (n, e)); continue
        if n.startswith("word/") and n.endswith(".xml"): out += check_xml(root, n)
    return out

if __name__ == "__main__":
    bad = 0
    for p in sys.argv[1:]:
        v = check_docx(p); bad += bool(v)
        print(("OK   " if not v else "BAD  ") + p)
        for x in sorted(set(v)): print("     - " + x + (" (x%d)" % v.count(x) if v.count(x) > 1 else ""))
    sys.exit(1 if bad else 0)
