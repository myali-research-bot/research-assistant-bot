"""Verified per-university thesis formats, entered by hand from official documents only.

A field goes in `verified` only when an official university document states it, and then `source` names that
document. A field nobody has verified stays at the builder's default and is listed in `unverified`, so a document
built for that university looks exactly as it did before and nothing false is claimed about it.

Nothing here is guessed. If a document contradicts itself, the value is not entered: the contradiction goes in
`notes` and the field stays unverified until it is settled.
"""

BUILTIN = {
    # Zagazig: no formatting specification is published on the official domains checked (postgraduate bylaws,
    # the postgraduate administration's forms, the arts/commerce/science postgraduate pages, the nursing guide).
    # What is verified is the administrative path, not the layout, so every layout field stays at the default.
    "جامعة الزقازيق": {
        "name": "جامعة الزقازيق",
        "source": [
            "http://www.fadmin.zu.edu.eg/UpFiles/Articles/84506_85_154_AR_20190914131044_660.docx",
            "http://www.fadmin.zu.edu.eg/UpFiles/Articles/349123_85_154_AR_20220920105016_105.pdf",
        ],
        "verified": ["registration_requirements"],
        "unverified": ["margin_cm", "size", "spacing", "cover_lines", "section_order"],
        "notes": ("لا يوجد مستند رسمي منشور يحدد الهوامش أو الخط أو التباعد. المسجل رسميًا هو الطريق الإداري: "
                  "خطة بحث تُعرض في سيمينار القسم، ومرشد أكاديمي من لجنة الإشراف، وثلاث شهادات عند التسجيل "
                  "(فحص الاقتباس، النشر الدولي، الكتابة العلمية). باقي التنسيق مستني مستند كليته أو ترتيب الأقسام منه."),
        "registration_requirements": [
            "خطة بحث تُعرض في سيمينار على أعضاء هيئة التدريس بالقسم",
            "تحديد مرشد أكاديمي من بين لجنة الإشراف",
            "شهادة فحص الاقتباس وشهادة النشر الدولي وشهادة الكتابة العلمية",
        ],
    },

    # Ain Shams, Faculty of Science, "تنسيق الرسائل العلمية". The document gives the font sizes and the cover
    # sizes plainly, and gives two different margin statements in the same document, so no margin is entered.
    "جامعة عين شمس": {
        "name": "جامعة عين شمس",
        "size": 13,          # Times New Roman 13 for the body, stated plainly
        "source": "https://science.asu.edu.eg/storage/uploads/mediacenter/2023/g4M8tmnDEJ2ZfM6B.pdf",
        "verified": ["size", "heading_sizes", "cover_size_cm"],
        "unverified": ["margin_cm", "spacing", "cover_lines", "section_order"],
        "notes": ("المستند يذكر الهوامش مرتين بشكل مختلف: ٣ سم يمين و٢ سم يسار في موضع، و٣ سم يمين ويسار مع ٢.٥ أعلى "
                  "وأسفل في موضع آخر، فلم أُدخل أي قيمة هوامش. مقاس الورق المذكور ١٧.٦ × ٢٥ سم وليس A4."),
        "heading_sizes": {"chapter": 18, "table": 12, "figure": 12, "title": 16, "main": 15, "secondary": 14, "sub": 13},
        "cover_size_cm": [17.5, 28],
        "section_order": [],
    },
}
