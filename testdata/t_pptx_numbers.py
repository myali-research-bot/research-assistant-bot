"""Regression test: extracted slide bullets must retain source numbers."""
import os
import tempfile
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import modC_pptx_quiz as mc

EXAMPLES = (
    ("The study covered 45 students in 3 schools over 12 weeks.", ("45", "3", "12")),
    ("شملت الدراسة ٤٥ طالبًا في ٣ مدارس خلال ١٢ أسبوعًا.", ("٤٥", "٣", "١٢")),
)


def slide_text(text):
    original = mc._gen_bullets
    mc._gen_bullets = lambda heading, body, k, ar, clock: (None, [])
    try:
        with tempfile.TemporaryDirectory() as workdir:
            # Repeat only to clear the generator's existing minimum-length threshold.
            source = text + "\n" + text
            mc.make_pptx({"title": "Number retention", "sections": [("Text", source)]},
                         workdir, render_pdf=False)
            from pptx import Presentation
            prs = Presentation(os.path.join(workdir, "presentation.pptx"))
            return "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if shape.has_text_frame)
    finally:
        mc._gen_bullets = original


for text, numbers in EXAMPLES:
    rendered = slide_text(text)
    missing = [number for number in numbers if number not in rendered]
    assert not missing, "slide lost number(s) %r from %r; text=%r" % (missing, text, rendered)
print("t_pptx_numbers: both English and Arabic slide numbers preserved")
