"""
Builds everything needed for a release:

1. duckargs_<version>_documentation.pdf, from README.rst
2. A wheel, in the 'dist' directory (also checks that PyPI can render the README)

README.rst is never modified. The things that rst2pdf can't handle are changed in a
temporary copy, so README.rst can be written for GitHub and PyPI.

Requires the packages in dev_requirements.txt. The first run also needs an internet
connection, to download a font (cached in the 'build' directory).
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

from duckargs import __version__


ROOT = os.path.dirname(os.path.abspath(__file__))
README_RST = os.path.join(ROOT, "README.rst")
PDF_FILE = os.path.join(ROOT, f"duckargs_{__version__}_documentation.pdf")
DIST_DIR = os.path.join(ROOT, "dist")

# The fonts that rst2pdf uses by default have no emojis, so this one is used for the duck
FONT_URL = ("https://raw.githubusercontent.com/google/fonts/b979dba422e445492b0eb9951ac52ee0b4d648c3"
            "/ofl/notoemoji/NotoEmoji%5Bwght%5D.ttf")
FONT_SHA256 = "de6c18832938afc99caf132b39d6a30a19bac7f2e812e28db2535b4608d27551"
FONT_DIR = os.path.join(ROOT, "build", "fonts")
FONT_FILE = os.path.join(FONT_DIR, "NotoEmoji.ttf")

STYLESHEET = """
embeddedFonts:
  - [NotoEmoji.ttf, NotoEmoji.ttf, NotoEmoji.ttf, NotoEmoji.ttf]
styles:
  emoji:
    fontName: NotoEmoji
"""

# A line containing only badges, e.g. "|tests_badge| |cov_badge|"
BADGE_LINE_RGX = re.compile(r"^(\|\w+_badge\|[ \t]*)+$", re.MULTILINE)

DUCK_RST = ".. |duck| unicode:: 0x1F986"
DUCK_PDF_RST = ".. role:: emoji\n\n.. |duck| replace:: :emoji:`\U0001F986`"


def run(*args):
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def file_is_valid_font(path):
    if not os.path.isfile(path):
        return False

    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest() == FONT_SHA256


def fetch_font():
    if file_is_valid_font(FONT_FILE):
        return

    print("Downloading emoji font...")
    os.makedirs(FONT_DIR, exist_ok=True)
    with urllib.request.urlopen(FONT_URL, timeout=60) as resp, open(FONT_FILE, "wb") as fh:
        shutil.copyfileobj(resp, fh)

    if not file_is_valid_font(FONT_FILE):
        sys.exit("ERROR: downloaded font has an unexpected checksum")


def pdf_readme_text(text):
    """
    Return the README text with the changes needed for rst2pdf
    """
    if DUCK_RST not in text:
        sys.exit(f"ERROR: '{DUCK_RST}' not found in README.rst, please update prepare_release.py")

    text, num_badge_lines = BADGE_LINE_RGX.subn("", text)
    if num_badge_lines == 0:
        print("WARNING: no badges found in README.rst, they will be missing on GitHub and PyPI")

    return text.replace(DUCK_RST, DUCK_PDF_RST)


def build_pdf():
    fetch_font()

    with open(README_RST, encoding="utf-8") as fh:
        text = pdf_readme_text(fh.read())

    with tempfile.TemporaryDirectory() as tmp:
        rst = os.path.join(tmp, "README.rst")
        style = os.path.join(tmp, "emoji.yaml")
        pdf = os.path.join(tmp, "README.pdf")

        with open(rst, "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(style, "w", encoding="utf-8") as fh:
            fh.write(STYLESHEET)

        run("rst2pdf.createpdf", rst, "-s", style, f"--font-path={FONT_DIR}", "-o", pdf)

        # rst2pdf doesn't always report failure via its exit code
        if not os.path.isfile(pdf):
            sys.exit("ERROR: rst2pdf did not create a PDF")

        shutil.copyfile(pdf, PDF_FILE)


def build_wheel():
    # Build in a temporary directory first, to know exactly which file was built
    with tempfile.TemporaryDirectory() as tmp:
        run("build", "--wheel", "--outdir", tmp)
        [name] = os.listdir(tmp)
        wheel = os.path.join(tmp, name)
        run("twine", "check", "--strict", wheel)

        os.makedirs(DIST_DIR, exist_ok=True)
        return shutil.copy(wheel, DIST_DIR)


def main():
    try:
        build_pdf()
        wheel = build_wheel()
    except subprocess.CalledProcessError as e:
        sys.exit(f"ERROR: command failed: {' '.join(e.cmd)}")

    print(f"\nCreated {PDF_FILE}\nCreated {wheel}")


if __name__ == "__main__":
    main()
