"""Render a before/after comparison of Arabic text in a PDF, for a short demo video.

"Before" runs the real rendering pipeline with Arabic shaping switched off: letters
come out disconnected and in reverse order, which is what naive PDF tools produce.
"After" runs the same pipeline unchanged (reshaping + bidi + Amiri font).
Everything else (template, positions, font, alignment) is identical.

All names, the property and the agreement are fictional.

Usage (from the repo root):
    poetry run python scripts/demo_before_after.py [output_dir]

Default output_dir is tmp/arabic-demo (gitignored). It writes:
    template.pdf          the blank bilingual template
    before.pdf/.png       values rendered without shaping
    after.pdf/.png        values rendered by the real pipeline
    before_zoom.png       close-up of one Arabic field, before
    after_zoom.png        close-up of the same field, after
    compare_vertical.png  1080x1920 frame: before above after, for shorts
"""

import sys
from pathlib import Path
from unittest.mock import patch

import fitz  # pymupdf

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app.utils.pdf import generate_spa_pdf  # noqa: E402
from app.utils.pdf_helpers import (  # noqa: E402
    ALIGN_MAP,
    insert_text,
    reshape_arabic,
    resolve_font,
)

PAGE_W, PAGE_H = fitz.paper_size("a4")
MARGIN = 50
COL_GAP = 15
COL_W = (PAGE_W - 2 * MARGIN - COL_GAP) / 2
EN_X = MARGIN
AR_X = MARGIN + COL_W + COL_GAP
FIRST_ROW_Y = 150
ROW_H = 90
LABEL_SIZE = 10
VALUE_SIZE = 14
VALUE_BOX_H = 40  # Amiri needs ~2.4x font size or insert_textbox drops the text
PAGE_RENDER_ZOOM = 3
FIELD_ZOOM = 6

# (English label, Arabic label, English value, Arabic value) — all fictional.
FIELDS = [
    ("Seller", "البائع", "Omar Haddad", "عمر حداد"),
    ("Buyer", "المشتري", "Layla Nasser", "ليلى ناصر"),
    ("Property", "العقار", "Apartment 402, Al Yasmin Tower", "الشقة ٤٠٢، برج الياسمين"),
    ("Sale price", "سعر البيع", "AED 2,450,000", "مليونان وأربعمائة وخمسون ألف درهم"),
    ("Signing date", "تاريخ التوقيع", "12 December 2026", "١٢ ديسمبر ٢٠٢٦"),
]
CLAUSE_AR = "يقر الطرفان بأن جميع البيانات الواردة في هذا العقد صحيحة وملزمة."
ZOOM_FIELD_INDEX = 3  # the sale price in words: long, connected script


def row_y(index: int) -> float:
    return FIRST_ROW_Y + index * ROW_H


def value_rect(index: int, x: float) -> fitz.Rect:
    y = row_y(index) + 26
    return fitz.Rect(x, y, x + COL_W, y + VALUE_BOX_H)


def clause_y() -> float:
    return row_y(len(FIELDS)) + 10


def draw_static(page: fitz.Page, text: str, rect: fitz.Rect, size: float,
                lang: str, bold: bool = False, color: str = "#1f2937",
                align: str | None = None):
    """Draw template text (labels, headings) correctly in either language."""
    family = "Amiri" if lang == "ar" else "Arial"
    _f, _s, _b, _c, fontname, fontfile = resolve_font(
        {"font_family": family, "bold": bold}
    )
    content = reshape_arabic(text) if lang == "ar" else text
    align = align or ("right" if lang == "ar" else "left")
    warnings: list[str] = []
    insert_text(page, rect, content, size, fontname, fontfile, color,
                ALIGN_MAP[align], warnings, strict=True)
    if warnings:
        raise ValueError(f"Template text did not fit: {warnings}")


def build_template(path: Path):
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    full = (MARGIN, PAGE_W - MARGIN)

    draw_static(page, "Sales & Purchase Agreement", fitz.Rect(full[0], 45, full[1], 80),
                20, "en", bold=True, align="center")
    draw_static(page, "عقد بيع وشراء", fitz.Rect(full[0], 78, full[1], 130),
                20, "ar", bold=True, align="center")
    page.draw_line((MARGIN, 132), (PAGE_W - MARGIN, 132), color=(0.8, 0.8, 0.8))

    for i, (label_en, label_ar, _v_en, _v_ar) in enumerate(FIELDS):
        y = row_y(i)
        draw_static(page, label_en, fitz.Rect(EN_X, y, EN_X + COL_W, y + 16),
                    LABEL_SIZE, "en", color="#6b7280")
        draw_static(page, label_ar, fitz.Rect(AR_X, y - 8, AR_X + COL_W, y + 26),
                    LABEL_SIZE + 2, "ar", color="#6b7280")
        for x in (EN_X, AR_X):
            r = value_rect(i, x)
            page.draw_line(r.bl, r.br, color=(0.75, 0.75, 0.75), width=0.6)

    draw_static(page, "Fictional demo document. Names, property and terms are invented.",
                fitz.Rect(MARGIN, PAGE_H - 50, PAGE_W - MARGIN, PAGE_H - 35),
                8, "en", color="#9ca3af", align="center")
    doc.save(path)
    doc.close()


def build_request() -> dict:
    texts = []
    for i, (_l_en, _l_ar, value_en, value_ar) in enumerate(FIELDS):
        for x, content, lang, family in (
            (EN_X, value_en, "en", "Arial"),
            (AR_X, value_ar, "ar", "Amiri"),
        ):
            r = value_rect(i, x)
            texts.append({
                "content": content,
                "language": lang,
                "position": {"page": 1, "x": r.x0, "y": r.y0,
                             "width": r.width, "height": r.height},
                "style": {"font_family": family, "font_size": VALUE_SIZE,
                          "color": "#111827", "align": {"y": "bottom"}},
            })
    texts.append({
        "content": CLAUSE_AR,
        "language": "ar",
        "position": {"page": 1, "x": MARGIN, "y": clause_y(),
                     "width": PAGE_W - 2 * MARGIN, "height": 40},
        "style": {"font_family": "Amiri", "font_size": 13, "color": "#111827"},
    })
    return {"texts": texts, "options": {"strict_validation": True}}


def render_png(pdf_path: Path, png_path: Path, zoom: float, clip: fitz.Rect | None = None):
    with fitz.open(pdf_path) as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        pix.save(png_path)
        return pix


def build_vertical_compare(before: fitz.Pixmap, after: fitz.Pixmap, path: Path):
    """1080x1920 frame with the zoomed field before (top) and after (bottom)."""
    w, h = 1080, 1920
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    page.draw_rect(page.rect, color=None, fill=(0.07, 0.09, 0.13))

    img_w = w - 120
    img_h = img_w * before.height / before.width
    for top, pix, caption, color in (
        (300, before, "Before: letters split, word order reversed", "#f87171"),
        (1100, after, "After: shaped, right to left", "#4ade80"),
    ):
        draw_static(page, caption, fitz.Rect(60, top - 90, w - 60, top - 30),
                    40, "en", bold=True, color=color, align="center")
        page.insert_image(fitz.Rect(60, top, 60 + img_w, top + img_h), pixmap=pix)

    page.get_pixmap(alpha=False).save(path)
    doc.close()


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO_ROOT / "tmp" / "arabic-demo"
    out.mkdir(parents=True, exist_ok=True)

    template = out / "template.pdf"
    build_template(template)
    request = build_request()

    after_pdf, before_pdf = out / "after.pdf", out / "before.pdf"
    warnings = generate_spa_pdf(template, after_pdf, request)
    # Same pipeline, shaping step disabled: what naive PDF tools produce.
    with patch("app.utils.pdf.reshape_arabic", lambda text: text.strip()):
        warnings += generate_spa_pdf(template, before_pdf, request)

    zoom_clip = value_rect(ZOOM_FIELD_INDEX, AR_X) + (-5, -8, 5, 8)
    pix = {}
    for name, pdf in (("before", before_pdf), ("after", after_pdf)):
        render_png(pdf, out / f"{name}.png", PAGE_RENDER_ZOOM)
        pix[name] = render_png(pdf, out / f"{name}_zoom.png", FIELD_ZOOM, zoom_clip)
    build_vertical_compare(pix["before"], pix["after"], out / "compare_vertical.png")

    for w in warnings:
        print(f"warning: {w}")
    print(f"Done: {out}")


if __name__ == "__main__":
    main()
