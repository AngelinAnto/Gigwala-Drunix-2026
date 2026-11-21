"""Paragraphs that can render the rupee sign on any machine.

reportlab's built-in Helvetica has about 250 glyphs and no rupee sign, so ₹ is
drawn as a black box. We keep Helvetica for the document and drop to a font that
does have ₹ for that one character only.

No external dependency, no bundled binary: it looks for a system font, and if it
finds none it writes "Rs " instead of a broken box. That is the one failure mode
worth handling, because a missing currency symbol makes a money document look
broken.
"""

from __future__ import annotations

import sys
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph

RUPEE = "\u20b9"
_FONT_NAME = "GigWalaRupee"

#: Fonts that carry ₹, in the order we try them. Covers Linux, macOS and Windows.
_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/Nirmala.ttf",
)

_registered: bool | None = None


def _register() -> bool:
    global _registered
    if _registered is not None:
        return _registered
    if _FONT_NAME in pdfmetrics.getRegisteredFontNames():
        _registered = True
        return True
    for path in _CANDIDATES:
        try:
            if Path(path).exists():
                pdfmetrics.registerFont(TTFont(_FONT_NAME, path))
                _registered = True
                return True
        except Exception:  # a broken font file must not stop the report
            continue
    _registered = False
    return False


def para(text: str, style) -> Paragraph:
    """A Paragraph that survives ₹, on a machine with or without a suitable font.

    The rupee arrives either as a literal character or as the XML entity
    `&#8377;`, depending on how the caller built the string. Both are normalised
    to the literal first — missing that was how the sign ended up drawn in
    Helvetica and extracted as a stray character.
    """
    text = text.replace("&#8377;", RUPEE).replace("&#x20B9;", RUPEE)
    if RUPEE in text:
        if _register():
            text = text.replace(RUPEE, f'<font name="{_FONT_NAME}">{RUPEE}</font>')
        else:
            # last resort: never draw a black box in a money document
            print("warning: no font with the rupee sign found; writing 'Rs' instead",
                  file=sys.stderr)
            text = text.replace(RUPEE, "Rs ")
    return Paragraph(text, style)
