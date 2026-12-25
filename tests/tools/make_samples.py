"""Create the small documents that ship with the program for its self-test."""

from __future__ import annotations

import sys
from pathlib import Path

import img2pdf
import pikepdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_documents import DATA, FONTS, jpeg, render, scanned, shadowed
from PySide6.QtGui import QFontDatabase, QGuiApplication

SAMPLES = DATA.parent.parent / "app" / "resources" / "samples"

HEALTH = "বাংলাদেশের সংবিধান ১৯৭২ সালে গৃহীত হয়।\nBangla OCR Studio reads English too.\n"
SCAN = """# স্থানীয় সরকার
ইউনিয়ন পরিষদ, উপজেলা পরিষদ ও জেলা পরিষদ মিলে স্থানীয় সরকারের কাঠামো গঠিত। গ্রামীণ রাস্তা, বিশুদ্ধ পানি এবং জন্মনিবন্ধন এর গুরুত্বপূর্ণ কাজ।
The council met on 12 March 2024 and approved the annual budget.
"""
PHOTO = """# নাগরিক অধিকার
আইনের দৃষ্টিতে সকল নাগরিক সমান। মত প্রকাশের স্বাধীনতা, শিক্ষা ও স্বাস্থ্যসেবা প্রত্যেকের প্রাপ্য। ধর্ম, বর্ণ বা লিঙ্গের কারণে কারও প্রতি বৈষম্য করা যাবে না।
"""


def main() -> None:
    app = QGuiApplication([])  # noqa: F841
    for face in ("Regular", "Bold"):
        QFontDatabase.addApplicationFont(str(FONTS / f"NotoSansBengali-{face}.ttf"))
    SAMPLES.mkdir(parents=True, exist_ok=True)

    page = render(HEALTH)
    box = page.point(lambda v: 255 - v).getbbox()
    crop = page.crop((box[0] - 60, box[1] - 60, box[2] + 60, box[3] + 60))
    crop.quantize(8).save(SAMPLES / "health.png", dpi=(300, 300), optimize=True)
    (SAMPLES / "health.txt").write_text("বাংলাদেশের সংবিধান ১৯৭২ সালে গৃহীত Bangla OCR Studio reads English", encoding="utf-8")

    def top(image, share=0.42):
        return image.crop((0, 0, image.width, int(image.height * share)))

    (SAMPLES / "scan.pdf").write_bytes(img2pdf.convert(jpeg(top(scanned(render(SCAN), 0.5)), 62)))
    (SAMPLES / "scan.txt").write_text(SCAN, encoding="utf-8")
    (SAMPLES / "photo.jpg").write_bytes(jpeg(top(shadowed(scanned(render(PHOTO), 1.8))), 70))
    (SAMPLES / "photo.txt").write_text(PHOTO, encoding="utf-8")

    second = (DATA / "truth_page2.txt").read_text(encoding="utf-8").replace("## ", "# ")
    with pikepdf.open(DATA / "digital_tagged.pdf") as pdf, pikepdf.open(SAMPLES / "scan.pdf") as scan:
        del pdf.pages[0]
        pdf.pages.append(scan.pages[0])
        pdf.save(SAMPLES / "mixed.pdf")
    (SAMPLES / "mixed.txt").write_text(second + SCAN, encoding="utf-8")


if __name__ == "__main__":
    main()
