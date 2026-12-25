"""Create the test documents in tests/data. Run once; the results are committed.

Needs Google Chrome for the tagged digital PDFs, because it writes proper
structure tags and extractable Bengali.
"""

from __future__ import annotations

import html
import io
import os
import random
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import img2pdf
import pikepdf
from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QBuffer
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QTextDocument

DATA = Path(__file__).resolve().parent.parent / "data"
FONTS = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA.parent.parent / "resources" / "fonts"
DPI = 300


def to_html(text: str) -> str:
    parts = []
    for line in text.strip().splitlines():
        level = len(line) - len(line.lstrip("#"))
        body = html.escape(line.lstrip("# "))
        parts.append(f"<h{level}>{body}</h{level}>" if level else f"<p>{body}</p>")
    return "".join(parts)


def truth(name: str) -> str:
    return (DATA / f"truth_{name}.txt").read_text(encoding="utf-8")


def render(text: str, dpi: int = DPI) -> Image.Image:
    width, height = round(8.27 * dpi), round(11.69 * dpi)
    page = QImage(width, height, QImage.Format.Format_Grayscale8)
    page.fill(0xFFFFFFFF)
    page.setDotsPerMeterX(round(dpi / 0.0254))
    page.setDotsPerMeterY(round(dpi / 0.0254))
    document = QTextDocument()
    document.setDefaultFont(QFont(["Noto Sans Bengali", "Liberation Sans"], 12))
    document.setDefaultStyleSheet("h1{font-size:21pt} h2{font-size:16pt} p{margin-bottom:9pt}")
    document.documentLayout().setPaintDevice(page)
    document.setHtml(to_html(text))
    margin = round(0.9 * dpi)
    document.setTextWidth(width - 2 * margin)
    painter = QPainter(page)
    painter.translate(margin, margin)
    document.drawContents(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    page.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("L")


def scanned(image: Image.Image, tilt: float = 0.0, noise: int = 14, blur: float = 0.7) -> Image.Image:
    random.seed(7)
    image = image.filter(ImageFilter.GaussianBlur(blur))
    if tilt:
        image = image.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=255)
    grain = Image.effect_noise(image.size, noise)
    return Image.blend(image, grain, 0.12)


def shadowed(image: Image.Image) -> Image.Image:
    shade = Image.linear_gradient("L").rotate(90).resize(image.size)
    return ImageChops.multiply(image, shade.point(lambda v: 105 + int(v * 150 / 255)))


def jpeg(image: Image.Image, quality: int = 72, dpi: int = DPI) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, dpi=(dpi, dpi))
    return buffer.getvalue()


def chrome_pdf(body: str, target: Path) -> None:
    page = DATA / "_page.html"
    page.write_text(
        "<html lang='bn'><meta charset='utf-8'><title>গণতন্ত্র ও নাগরিক দায়িত্ব</title><style>"
        "body{font-family:'Noto Sans Bengali','Liberation Sans';font-size:12pt}"
        "h1{font-size:21pt}h2{font-size:16pt}.next{break-before:page}</style>" + body + "</html>",
        encoding="utf-8",
    )
    subprocess.run(
        [os.environ["CHROME"], "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={target}", str(page)],
        check=True, capture_output=True,
    )  # fmt: skip
    page.unlink()


def make_legacy(source: Path, target: Path) -> None:
    """Give a Bengali PDF the character codes an old Bijoy font would store."""
    codes = "evsjv‡`k©¨ª†w½¯Í³ÿ¤úx~„ˆŠšœ¶žËÌÎÏÐÒÓÔÕÖ×Ø" * 8
    with pikepdf.open(source) as pdf:
        for item in pdf.objects:
            if not isinstance(item, pikepdf.Dictionary) or item.get("/Type") != pikepdf.Name.Font:
                continue
            if item.get("/Subtype") != pikepdf.Name.Type0:
                continue
            item.BaseFont = pikepdf.Name("/AAAAAA+SutonnyMJ")
            for child in item.DescendantFonts:
                child.BaseFont = pikepdf.Name("/AAAAAA+SutonnyMJ")
                child.FontDescriptor.FontName = pikepdf.Name("/AAAAAA+SutonnyMJ")
            lines = [f"<{gid:04X}> <{ord(codes[gid % len(codes)]):04X}>" for gid in range(1, 1000)]
            blocks = "".join(
                f"{len(lines[i:i + 100])} beginbfchar\n" + "\n".join(lines[i : i + 100]) + "\nendbfchar\n"
                for i in range(0, len(lines), 100)
            )
            item.ToUnicode = pdf.make_stream(
                b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def\n"
                b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n" + blocks.encode()
                + b"endcmap CMapName currentdict /CMap defineresource pop end end"
            )  # fmt: skip
        for page in pdf.pages:  # drop the ActualText that Chrome adds
            content = page.Contents.read_bytes()
            import re

            page.Contents = pdf.make_stream(re.sub(rb"/Span\s*<</ActualText\s*<[0-9A-Fa-f]*>\s*>>\s*BDC", b"/Span BMC", content))
        if "/StructTreeRoot" in pdf.Root:
            del pdf.Root.StructTreeRoot
        if "/MarkInfo" in pdf.Root:
            del pdf.Root.MarkInfo
        pdf.save(target)


def add_hidden_text(source: Path, target: Path) -> None:
    """Add the nonsense an English-only OCR would leave under a Bengali scan."""
    random.seed(3)
    with pikepdf.open(source) as pdf:
        page = pdf.pages[0]
        page.Resources.Font = pikepdf.Dictionary(
            F1=pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)
        )
        lines = []
        for row in range(24):
            words = ["".join(random.choice("~'!<>^*lIC1fGT|\\\\Sr") for _ in range(random.randint(4, 9))) for _ in range(8)]
            text = " ".join(words).replace("(", "").replace(")", "")
            lines.append(f"BT 3 Tr /F1 11 Tf 1 0 0 1 60 {760 - row * 28} Tm ({text}) Tj ET")
        page.contents_add(pdf.make_stream("\n".join(lines).encode("latin-1")))
        pdf.save(target)


def main() -> None:
    app = QGuiApplication([])  # noqa: F841
    for face in ("Regular", "Bold"):
        QFontDatabase.addApplicationFont(str(FONTS / f"NotoSansBengali-{face}.ttf"))
    first, second, english = render(truth("page1")), render(truth("page2")), render(truth("english"))

    scan1, scan2 = scanned(first, 0.4), scanned(second, -0.3)
    (DATA / "scan_bengali.pdf").write_bytes(img2pdf.convert([jpeg(scan1), jpeg(scan2)]))
    (DATA / "photo_shadow.jpg").write_bytes(jpeg(shadowed(scanned(first, 2.0)), 78))
    (DATA / "tilted.png").write_bytes(b"")
    scanned(second, 4.0, noise=4).quantize(24).save(DATA / "tilted.png", dpi=(DPI, DPI), optimize=False)
    english.quantize(16).save(DATA / "english.png", dpi=(DPI, DPI))
    second.point(lambda v: 255 * (v > 140)).convert("1").save(
        DATA / "two_pages.tiff", save_all=True, append_images=[english.point(lambda v: 255 * (v > 140)).convert("1")],
        compression="group4", dpi=(DPI, DPI),
    )  # fmt: skip
    low = second.resize((second.width * 130 // DPI, second.height * 130 // DPI), Image.Resampling.LANCZOS)
    low.quantize(16).save(DATA / "low_resolution.bmp", dpi=(130, 130))
    sideways = scanned(first).rotate(90, expand=True)
    (DATA / "sideways.pdf").write_bytes(img2pdf.convert(jpeg(sideways)))

    chrome_pdf(to_html(truth("page1")) + "<div class='next'></div>" + to_html(truth("page2")), DATA / "digital_tagged.pdf")
    with pikepdf.open(DATA / "digital_tagged.pdf") as pdf, pikepdf.open(DATA / "scan_bengali.pdf") as scans:
        pdf.pages.insert(1, scans.pages[1])
        with pdf.open_outline() as outline:
            outline.root.append(pikepdf.OutlineItem("শেষ পৃষ্ঠা", 2))
        pdf.save(DATA / "mixed_tagged.pdf")
    make_legacy(DATA / "digital_tagged.pdf", DATA / "legacy_font.pdf")
    add_hidden_text(DATA / "scan_bengali.pdf", DATA / "old_bad_layer.pdf")
    with pikepdf.open(DATA / "scan_bengali.pdf") as pdf:
        del pdf.pages[1]
        page = pdf.pages[0]
        page.Resources.Font = pikepdf.Dictionary(
            F1=pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)
        )
        page.contents_add(pdf.make_stream(b"BT /F1 9 Tf 1 0 0 1 230 20 Tm (Scanned by TestScanner 1) Tj ET"))
        pdf.save(DATA / "scan_with_stamp.pdf")
    with pikepdf.open(DATA / "digital_tagged.pdf") as pdf:
        pdf.save(DATA / "protected.pdf", encryption=pikepdf.Encryption(owner="owner", user="user"))
    (DATA / "damaged.pdf").write_bytes(b"%PDF-1.7\nthis is not really a PDF\n%%EOF")


if __name__ == "__main__":
    main()
