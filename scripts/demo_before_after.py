"""Build a fictional bilingual Sales & Purchase Agreement and fill it, with and without
Arabic shaping. Used for the example PDFs in examples/pdfs/ and for demo visuals.

"Before" runs the real rendering pipeline with Arabic shaping switched off: letters
come out disconnected and in reverse order, which is what naive PDF tools produce.
"After" runs the same pipeline unchanged (reshaping + bidi + Amiri font).
Everything else (template, positions, font, alignment) is identical.

All names, ID numbers, the property and the agreement are fictional.

Usage (from the repo root):
    poetry run python scripts/demo_before_after.py [output_dir]

Default output_dir is tmp/arabic-demo (gitignored). It writes:
    template.pdf          the blank two-page bilingual template
    request.json          the /generate-spa request that fills it
    after.pdf             filled by the real pipeline
    before.pdf            filled with Arabic shaping switched off
    after-p1.png, after-p2.png, before-p1.png, before-p2.png   page renders
    after_zoom.png, before_zoom.png   close-up of the price in words
    compare_vertical.png  1080x1920 frame: before above after, for shorts
"""

import json
import sys
from dataclasses import dataclass, field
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
CONTENT_W = PAGE_W - 2 * MARGIN
COL_GAP = 15
COL_W = (CONTENT_W - COL_GAP) / 2
EN_X = MARGIN
AR_X = MARGIN + COL_W + COL_GAP
VALUE_SIZE = 12
# Amiri needs a box of about 2.4x the font size, or insert_textbox drops the text.
AR_BOX = 2.6
INK = "#111827"
MUTED = "#6b7280"
RULE = (0.78, 0.78, 0.78)
PAGE_RENDER_ZOOM = 2.5
FIELD_ZOOM = 6

# ── Fictional deal data ─────────────────────────────────────────────────────
AGREEMENT_NO = "SPA-2026-0412"
PARTIES = [
    ("Seller", "البائع", "Omar Haddad", "عمر حداد"),
    ("Seller passport no.", "رقم جواز سفر البائع", "P4821937", "P4821937"),
    ("Buyer", "المشتري", "Layla Nasser", "ليلى ناصر"),
    ("Buyer passport no.", "رقم جواز سفر المشتري", "P7730125", "P7730125"),
]
PROPERTY = [
    ("Project", "المشروع", "Al Yasmin Tower", "برج الياسمين"),
    ("Unit", "الوحدة", "Apartment 402, 4th floor", "الشقة ٤٠٢، الطابق الرابع"),
    ("Area", "المساحة", "1,280 sq ft (118.9 m²)", "١٬٢٨٠ قدماً مربعاً"),
]
PRICE = [
    ("Sale price", "سعر البيع", "AED 2,450,000", "٢٬٤٥٠٬٠٠٠ درهم"),
    ("Price in words", "السعر كتابةً", "Two million four hundred fifty thousand dirhams",
     "مليونان وأربعمائة وخمسون ألف درهم"),
]
ZOOM_FIELD = "السعر كتابةً"  # the Arabic price in words: long, connected script
PAYMENT_HEADERS = [("Instalment", "الدفعة"), ("Due date", "تاريخ الاستحقاق"),
                   ("Amount (AED)", "المبلغ (درهم)"), ("Share", "النسبة")]
PAYMENT_COLS = [175, 120, 120, 80.28]
PAYMENTS = [
    ("Deposit", "12 Dec 2026", "245,000", "10%"),
    ("Second instalment", "12 Mar 2027", "490,000", "20%"),
    ("Third instalment", "12 Sep 2027", "490,000", "20%"),
    ("On handover", "30 Jun 2028", "1,225,000", "50%"),
    ("Total", "", "2,450,000", "100%"),
]
TERMS = [
    ("The Buyer pays the Price according to the payment plan above.",
     "يدفع المشتري الثمن وفقاً لخطة الدفع المذكورة أعلاه."),
    ("The Seller hands over the Property free of all claims and charges.",
     "يسلم البائع العقار خالياً من جميع المطالبات والرسوم."),
    ("Ownership transfers on registration with the land department.",
     "تنتقل الملكية عند التسجيل لدى دائرة الأراضي."),
]
SIGNING_DATE = ("12 December 2026", "١٢ ديسمبر ٢٠٢٦")


# ── Layout: one definition read by both the template and the request ──────
@dataclass
class Static:
    page: int
    text: str
    rect: fitz.Rect
    size: float
    lang: str
    bold: bool = False
    color: str = MUTED
    align: str | None = None


@dataclass
class Field:
    page: int
    content: str
    rect: fitz.Rect
    lang: str
    size: float = VALUE_SIZE
    align_x: str | None = None
    key: str = ""


@dataclass
class Layout:
    statics: list[Static] = field(default_factory=list)
    fields: list[Field] = field(default_factory=list)
    rules: list[tuple[int, fitz.Point, fitz.Point]] = field(default_factory=list)

    def text(self, page, text, x0, y, x1, size, lang, **kw):
        h = size * (AR_BOX if lang == "ar" else 1.5)
        top = y - (h - size * 1.5) / 2 if lang == "ar" else y
        self.statics.append(Static(page, text, fitz.Rect(x0, top, x1, top + h), size, lang, **kw))

    def value(self, page, content, x0, y, x1, lang, size=VALUE_SIZE, align_x=None, key=""):
        h = size * (AR_BOX if lang == "ar" else 1.6)
        self.fields.append(Field(page, content, fitz.Rect(x0, y - h, x1, y), lang, size,
                                 align_x, key))

    def rule(self, page, x0, y, x1):
        self.rules.append((page, fitz.Point(x0, y), fitz.Point(x1, y)))

    def heading(self, page, y, en, ar) -> float:
        self.text(page, en, EN_X, y, EN_X + COL_W, 11, "en", bold=True, color=INK)
        self.text(page, ar, AR_X, y, AR_X + COL_W, 13, "ar", bold=True, color=INK)
        self.rule(page, MARGIN, y + 22, PAGE_W - MARGIN)
        return y + 34

    def bilingual_rows(self, page, y, rows) -> float:
        for label_en, label_ar, value_en, value_ar in rows:
            size = VALUE_SIZE if len(value_en) < 38 else 10
            self.text(page, label_en, EN_X, y, EN_X + COL_W, 8.5, "en")
            self.text(page, label_ar, AR_X, y - 1, AR_X + COL_W, 10, "ar")
            base = y + 40
            self.value(page, value_en, EN_X, base, EN_X + COL_W, "en", size=size, key=label_en)
            self.value(page, value_ar, AR_X, base, AR_X + COL_W, "ar", key=label_ar)
            self.rule(page, EN_X, base, EN_X + COL_W)
            self.rule(page, AR_X, base, AR_X + COL_W)
            y += 54
        return y


def build_layout() -> Layout:
    lay = Layout()

    # Page 1: title, parties, property, price
    lay.text(1, "Sales & Purchase Agreement", MARGIN, 42, PAGE_W - MARGIN, 20, "en",
             bold=True, color=INK, align="center")
    lay.text(1, "عقد بيع وشراء", MARGIN, 78, PAGE_W - MARGIN, 18, "ar", bold=True,
             color=INK, align="center")
    lay.text(1, "Agreement no.", MARGIN, 120, MARGIN + 80, 8.5, "en")
    lay.value(1, AGREEMENT_NO, MARGIN + 62, 133, MARGIN + 200, "en", size=9, key="no")
    lay.rule(1, MARGIN, 140, PAGE_W - MARGIN)
    y = 158
    for heading, rows in ((("1. Parties", "أولاً: الأطراف"), PARTIES),
                          (("2. The property", "ثانياً: العقار"), PROPERTY),
                          (("3. Price", "ثالثاً: الثمن"), PRICE)):
        y = lay.bilingual_rows(1, lay.heading(1, y, *heading), rows) + 6

    # Page 2: payment plan, terms, signatures
    y = lay.heading(2, 50, "4. Payment plan", "رابعاً: خطة الدفع")
    xs = [MARGIN]
    for w in PAYMENT_COLS:
        xs.append(xs[-1] + w)
    for (en, ar), x0, x1 in zip(PAYMENT_HEADERS, xs, xs[1:]):
        lay.text(2, en, x0 + 4, y, x1 - 4, 8.5, "en", align="left")
        lay.text(2, ar, x0 + 4, y + 12, x1 - 4, 10, "ar", align="left")
    y += 42
    lay.rule(2, MARGIN, y, PAGE_W - MARGIN)
    for row in PAYMENTS:
        base = y + 24
        for i, (cell, x0, x1) in enumerate(zip(row, xs, xs[1:])):
            if cell:
                lay.value(2, cell, x0 + 4, base, x1 - 4, "en", size=11,
                          align_x="right" if i >= 2 else "left")
        y = base + 6
        lay.rule(2, MARGIN, y, PAGE_W - MARGIN)

    y = lay.heading(2, y + 28, "5. Terms", "خامساً: الشروط")
    for i, (en, ar) in enumerate(TERMS, 1):
        lay.text(2, f"{i}. {en}", MARGIN, y, PAGE_W - MARGIN, 9.5, "en", color=INK)
        lay.text(2, ar, MARGIN, y + 16, PAGE_W - MARGIN, 11, "ar", color=INK)
        y += 50

    y = lay.heading(2, y + 16, "6. Signatures", "سادساً: التوقيعات")
    for (label_en, label_ar, name_en, name_ar), x0 in ((PARTIES[0], EN_X), (PARTIES[2], AR_X)):
        x1 = x0 + COL_W
        lay.text(2, label_en, x0, y, x1, 9, "en")
        lay.text(2, label_ar, x0, y - 1, x1, 10, "ar")
        lay.value(2, name_en, x0, y + 34, x1, "en", key=f"sign {label_en}")
        lay.value(2, name_ar, x0, y + 70, x1, "ar", key=f"sign {label_ar}")
        lay.rule(2, x0, y + 128, x1)
        lay.text(2, "Signature", x0, y + 132, x1, 8.5, "en")
        lay.text(2, "التوقيع", x0, y + 131, x1, 10, "ar")
    y += 170
    lay.text(2, "Signed on", EN_X, y, EN_X + COL_W, 8.5, "en")
    lay.text(2, "تاريخ التوقيع", AR_X, y - 1, AR_X + COL_W, 10, "ar")
    lay.value(2, SIGNING_DATE[0], EN_X, y + 40, EN_X + COL_W, "en")
    lay.value(2, SIGNING_DATE[1], AR_X, y + 40, AR_X + COL_W, "ar")
    lay.rule(2, EN_X, y + 40, EN_X + COL_W)
    lay.rule(2, AR_X, y + 40, AR_X + COL_W)

    for page in (1, 2):
        lay.text(page, "Fictional example. All names, numbers, the property and the terms "
                 f"are invented.   Page {page} of 2", MARGIN, PAGE_H - 40, PAGE_W - MARGIN,
                 7.5, "en", color="#9ca3af", align="center")
    return lay


def draw_static(page: fitz.Page, s: Static):
    """Draw template text (labels, headings) correctly in either language."""
    family = "Amiri" if s.lang == "ar" else "Arial"
    _f, _s, _b, _c, fontname, fontfile = resolve_font({"font_family": family, "bold": s.bold})
    content = reshape_arabic(s.text) if s.lang == "ar" else s.text
    align = s.align or ("right" if s.lang == "ar" else "left")
    warnings: list[str] = []
    insert_text(page, s.rect, content, s.size, fontname, fontfile, s.color,
                ALIGN_MAP[align], warnings, strict=True)
    if warnings:
        raise ValueError(f"Template text did not fit: {warnings}")


def build_template(lay: Layout, path: Path):
    doc = fitz.open()
    for _ in range(2):
        doc.new_page(width=PAGE_W, height=PAGE_H)
    for page_no, p0, p1 in lay.rules:
        doc[page_no - 1].draw_line(p0, p1, color=RULE, width=0.6)
    for s in lay.statics:
        draw_static(doc[s.page - 1], s)
    # No font subsetting here: the pipeline reuses the template's fonts by name, and a
    # subset would lack the glyphs of the values. Outputs are subset after filling.
    doc.save(path, garbage=4, deflate=True)
    doc.close()


def build_request(lay: Layout) -> dict:
    texts = []
    for f in lay.fields:
        style = {"font_family": "Amiri" if f.lang == "ar" else "Arial",
                 "font_size": f.size, "color": INK, "align": {"y": "bottom"}}
        if f.align_x:
            style["align"]["x"] = f.align_x
        texts.append({
            "content": f.content,
            "language": f.lang,
            "position": {"page": f.page, "x": round(f.rect.x0, 1), "y": round(f.rect.y0, 1),
                         "width": round(f.rect.width, 1), "height": round(f.rect.height, 1)},
            "style": style,
        })
    return {
        "customer_id": "00D000000000000EAA",
        "template_id": "<template_id of sample-spa-template.pdf>",
        "texts": texts,
        "options": {"strict_validation": True,
                    "callback_url": "https://example.com/spa-callback",
                    "opportunity_id": "006000000000000AAA"},
    }


def shrink(path: Path):
    """Subset the embedded fonts: the full Amiri font is ~400 KB per file."""
    tmp = path.with_suffix(".tmp.pdf")
    with fitz.open(path) as doc:
        doc.subset_fonts()
        doc.save(tmp, garbage=4, deflate=True)
    tmp.replace(path)


def render_png(pdf_path: Path, png_path: Path, zoom: float, page: int = 1,
               clip: fitz.Rect | None = None):
    with fitz.open(pdf_path) as doc:
        pix = doc[page - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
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
        draw_static(page, Static(1, caption, fitz.Rect(60, top - 90, w - 60, top - 30), 40,
                                 "en", bold=True, color=color, align="center"))
        page.insert_image(fitz.Rect(60, top, 60 + img_w, top + img_h), pixmap=pix)
    page.get_pixmap(alpha=False).save(path)
    doc.close()


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO_ROOT / "tmp" / "arabic-demo"
    out.mkdir(parents=True, exist_ok=True)

    lay = build_layout()
    template = out / "template.pdf"
    build_template(lay, template)
    request = build_request(lay)
    (out / "request.json").write_text(json.dumps(request, ensure_ascii=False, indent=2) + "\n")

    after_pdf, before_pdf = out / "after.pdf", out / "before.pdf"
    warnings = generate_spa_pdf(template, after_pdf, request)
    # Same pipeline, shaping step disabled: what naive PDF tools produce.
    with patch("app.utils.pdf.reshape_arabic", lambda text: text.strip()):
        warnings += generate_spa_pdf(template, before_pdf, request)

    zoom = next(f for f in lay.fields if f.key == ZOOM_FIELD)
    zoom_clip = zoom.rect + (-5, 6, 5, 6)
    pix = {}
    for name, pdf in (("before", before_pdf), ("after", after_pdf)):
        shrink(pdf)
        for page in (1, 2):
            render_png(pdf, out / f"{name}-p{page}.png", PAGE_RENDER_ZOOM, page)
        pix[name] = render_png(pdf, out / f"{name}_zoom.png", FIELD_ZOOM, zoom.page, zoom_clip)
    build_vertical_compare(pix["before"], pix["after"], out / "compare_vertical.png")

    for w in warnings:
        print(f"warning: {w}")
    print(f"Done: {out}")


if __name__ == "__main__":
    main()
