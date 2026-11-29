"""
download_fonts.py - download the dashboard fonts (DM Sans and Manrope) ONCE,
so the pages load them from our own server instead of Google Fonts.

Why: faster, works offline, and visitors' browsers do not contact Google
(their IP address is not shared with a third party - good for privacy).
Both fonts use the SIL Open Font License, which allows hosting them ourselves.

Run from the IIMchatbot folder (the virtual environment is not needed):
    py -3.12 tools\\download_fonts.py
"""

import re
import urllib.request
from pathlib import Path

FONTS_FOLDER = Path(__file__).resolve().parents[1] / "frontend" / "css" / "fonts"
FONTS_CSS = FONTS_FOLDER.parent / "fonts.css"
GOOGLE_CSS = ("https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;450;500;550;600;650;700"
              "&family=Manrope:wght@400;500;600;650;700;750;800&display=swap")
# Google sends the modern .woff2 format only to modern browsers, so we say we are one.
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}


def download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=BROWSER), timeout=30) as response:
        return response.read()


def main() -> None:
    FONTS_FOLDER.mkdir(parents=True, exist_ok=True)
    css = download(GOOGLE_CSS).decode()
    urls = sorted(set(re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", css)))
    print(f"Downloading {len(urls)} font files...")
    for number, url in enumerate(urls):
        name = f"font-{number}.woff2"
        (FONTS_FOLDER / name).write_bytes(download(url))
        css = css.replace(url, f"fonts/{name}")
    FONTS_CSS.write_text("/* fonts.css - made by tools/download_fonts.py (DM Sans + Manrope, SIL Open Font License). */\n"
                         + css, encoding="utf-8")
    print(f"Done. Saved the fonts in {FONTS_FOLDER} and updated {FONTS_CSS.name}.")


if __name__ == "__main__":
    main()
