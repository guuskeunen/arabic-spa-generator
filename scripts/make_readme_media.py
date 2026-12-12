"""Build the README visuals in docs/assets/ from the fictional example agreement.

    hero.png          banner: name, tagline, a filled page
    fill.gif          the agreement filling in row by row, as the API does it
    before-after.png  the same fields from a typical PDF library and from this service

Uses the layout and data of scripts/demo_before_after.py and the real rendering
pipeline. Needs ffmpeg on the PATH for the GIF.

Usage (from the repo root):
    poetry run python scripts/make_readme_media.py
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import fitz  # pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_before_after as demo  # noqa: E402
from demo_before_after import Static, draw_static  # noqa: E402

from app.utils.pdf import generate_spa_pdf  # noqa: E402

ASSETS = demo.REPO_ROOT / "docs" / "assets"

# Brand palette: deep emerald, sand gold, warm cream.
BG = (0.043, 0.239, 0.212)        # #0b3d36
BG_DARK = (0.027, 0.169, 0.149)   # #072b26
GOLD = "#d4a853"
GOLD_RGB = (0.831, 0.659, 0.325)
CREAM = "#f5efe3"
SOFT = "#9fc2b9"
BAD = "#f87171"
GOOD = "#6ee7b7"


def rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def text(page, s, rect, size, lang="en", bold=False, color=CREAM, align=None):
    """Draw text with its top at rect.y0; the box grows to the height the font needs."""
    r = fitz.Rect(rect)
    r.y1 = max(r.y1, r.y0 + size * (demo.AR_BOX if lang == "ar" else 1.5))
    draw_static(page, Static(1, s, r, size, lang, bold=bold, color=color, align=align))


def mono(page, s, point, size, color=GOLD):
    page.insert_text(point, s, fontname="cobo", fontsize=size, color=rgb(color))


def chip(page, label, x, y, size=15):
    w = fitz.get_text_length(label, fontname="helv", fontsize=size) + 28
    r = fitz.Rect(x, y, x + w, y + size * 2.1)
    page.draw_rect(r, color=GOLD_RGB, width=1.2, radius=0.5)
    text(page, label, r + (14, size * 0.45, -10, 0), size, color=GOLD)
    return r.x1 + 12


def canvas(w, h):
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    page.draw_rect(page.rect, color=None, fill=BG)
    return doc, page


def save_png(doc, path, zoom=1.0):
    doc[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(path)
    doc.close()


def page_pixmap(pdf: Path, page_no: int, zoom: float, clip=None) -> fitz.Pixmap:
    with fitz.open(pdf) as doc:
        return doc[page_no - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip,
                                           alpha=False)


def shadowed_image(page, rect: fitz.Rect, pix: fitz.Pixmap, offset=10):
    page.draw_rect(rect + (offset, offset, offset, offset), color=None, fill=BG_DARK)
    page.insert_image(rect, pixmap=pix)


def build_pdfs(work: Path, lay):
    template = work / "template.pdf"
    demo.build_template(lay, template)
    request = demo.build_request(lay)
    after, before = work / "after.pdf", work / "before.pdf"
    generate_spa_pdf(template, after, request)
    with patch("app.utils.pdf.reshape_arabic", lambda t: t.strip()):
        generate_spa_pdf(template, before, request)
    return template, request, after, before


def make_hero(after: Path, path: Path):
    w, h = 1600, 640
    doc, page = canvas(w, h)
    page.draw_rect(fitz.Rect(0, 0, 10, h), color=None, fill=GOLD_RGB)
    text(page, "Arabic SPA Generator", (90, 120, 1000, 200), 64, bold=True)
    text(page, "عقود البيع والشراء بعربية صحيحة", (90, 196, 930, 296), 40, "ar",
         color=GOLD, align="left")
    text(page, "Bilingual Sales & Purchase Agreements, generated from your CRM,",
         (90, 318, 1000, 352), 26, color=SOFT)
    text(page, "with Arabic that is actually readable.", (90, 354, 1000, 388), 26,
         color=SOFT)
    x = 90
    for label in ("Salesforce-ready", "Right-to-left Arabic", "AWS Lambda", "No AI in the loop"):
        x = chip(page, label, x, 440)
    # A filled page, cut off by the bottom edge.
    pix = page_pixmap(after, 1, 2.0, fitz.Rect(30, 20, demo.PAGE_W - 30, 640))
    img_w = 520
    shadowed_image(page, fitz.Rect(1010, 70, 1010 + img_w, 70 + img_w * pix.height / pix.width),
                   pix)
    save_png(doc, path)


def make_fill_gif(template: Path, request: dict, lay, path: Path, work: Path):
    crop = fitz.Rect(40, 100, demo.PAGE_W - 40, 770)
    zoom = 1.3
    page_w, page_h = crop.width * zoom, crop.height * zoom
    w, h = page_w + 80, page_h + 120

    texts = request["texts"]
    order = sorted((i for i, f in enumerate(lay.fields) if f.page == 1 and f.rect in crop),
                   key=lambda i: lay.fields[i].rect.y1)
    rows: list[list[int]] = []
    for i in order:
        if rows and abs(lay.fields[rows[-1][0]].rect.y1 - lay.fields[i].rect.y1) < 2:
            rows[-1].append(i)
        else:
            rows.append([i])
    page2_fields = [i for i, f in enumerate(lay.fields) if f.page == 2]

    frames: list[tuple[Path, float]] = []

    def frame(filled: list[int], highlight: list[int], hold: float):
        pdf = work / f"f{len(frames)}.pdf"
        req = dict(request, texts=[texts[i] for i in filled])
        if filled:
            generate_spa_pdf(template, pdf, req)
        else:
            shutil.copy(template, pdf)
        doc, page = canvas(w, h)
        mono(page, "POST /generate-spa", (40, 52), 20)
        done = len([i for i in filled if i in order])
        status = f"{done}/{len(order)} fields" if done < len(order) else "done: PDF ready"
        text(page, status, (w - 360, 34, w - 40, 64), 18,
             color=GOOD if done == len(order) else SOFT, align="right")
        top = 80
        page.insert_image(fitz.Rect(40, top, 40 + page_w, top + page_h),
                          pixmap=page_pixmap(pdf, 1, zoom * 2, crop))
        for i in highlight:
            r = lay.fields[i].rect
            hr = fitz.Rect(40 + (r.x0 - crop.x0) * zoom - 4, top + (r.y0 - crop.y0) * zoom,
                           40 + (r.x1 - crop.x0) * zoom + 4, top + (r.y1 - crop.y0) * zoom + 3)
            page.draw_rect(hr, color=GOLD_RGB, fill=GOLD_RGB, width=1.5, fill_opacity=0.16)
        png = work / f"f{len(frames):03d}.png"
        save_png(doc, png)
        frames.append((png, hold))

    frame([], [], 1.0)
    filled: list[int] = []
    for row in rows:
        filled += row
        frame(filled, row, 0.42)
    frame(filled + page2_fields, [], 3.0)

    concat = work / "frames.txt"
    concat.write_text("".join(f"file '{p}'\nduration {d}\n" for p, d in frames)
                      + f"file '{frames[-1][0]}'\n")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
         "-vf", "fps=12,scale=760:-1:flags=lanczos,split[a][b];"
                "[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none",
         "-loop", "0", str(path)],
        check=True)


def make_before_after(lay, before: Path, after: Path, path: Path):
    keys = ["البائع", "الوحدة", "السعر كتابةً"]
    fields = [next(f for f in lay.fields if f.key == k) for k in keys]
    w, h = 1600, 520
    doc, page = canvas(w, h)
    col_w = 700
    for x, pdf, title, sub, color in (
        (70, before, "A typical PDF library", "letters split, words reversed", BAD),
        (830, after, "Arabic SPA Generator", "shaped, joined, right to left", GOOD),
    ):
        text(page, title, (x, 48, x + col_w, 86), 30, bold=True, color=color)
        text(page, sub, (x, 90, x + col_w, 118), 20, color=SOFT)
        y = 150
        for f in fields:
            clip = f.rect + (-6, 4, 6, 6)
            pix = page_pixmap(pdf, f.page, 4, clip)
            card = fitz.Rect(x, y, x + col_w, y + col_w * pix.height / pix.width)
            page.draw_rect(card + (-2, -2, 2, 2), color=rgb(color), width=2)
            page.insert_image(card, pixmap=pix)
            y = card.y1 + 26
    save_png(doc, path)


def main():
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is required for the GIF")
    ASSETS.mkdir(parents=True, exist_ok=True)
    lay = demo.build_layout()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        template, request, after, before = build_pdfs(work, lay)
        make_hero(after, ASSETS / "hero.png")
        make_before_after(lay, before, after, ASSETS / "before-after.png")
        make_fill_gif(template, request, lay, ASSETS / "fill.gif", work)
    for name in ("hero.png", "before-after.png", "fill.gif"):
        print(f"{ASSETS / name}  {(ASSETS / name).stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
