"""The one-page PDF report.

Plain language first, evidence second. A worker reads the top; a credit officer
reads the strip at the bottom. One document, because two documents that could
disagree is worse than one that cannot.

Generated entirely by the package: reportlab only, no HTML, no external design
tool, one A4 page.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import inch  # noqa: E402
from reportlab.platypus import (Flowable, Image, KeepTogether, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

from .text import para as glyphs_para

# ---------------------------------------------------------------- palette
INK = colors.HexColor("#131B2E")
BODY = colors.HexColor("#333C4D")
MUTED = colors.HexColor("#6B7486")
NAVY = colors.HexColor("#16233D")
NAVY_SOFT = colors.HexColor("#22335A")
TEAL = colors.HexColor("#0E7C7B")
TEAL_T = colors.HexColor("#E4F2F1")
AMBER = colors.HexColor("#B5690E")
AMBER_T = colors.HexColor("#FCF1DE")
CORAL = colors.HexColor("#B6452C")
CORAL_T = colors.HexColor("#FBE9E4")
VIOLET = colors.HexColor("#4B3B7A")
VIOLET_T = colors.HexColor("#EFEBF7")
SAGE = colors.HexColor("#2F6B4F")
SAGE_T = colors.HexColor("#E7F1EA")
RULE = colors.HexColor("#D9DEE7")
SOFT = colors.HexColor("#F5F7FB")
WHITE = colors.white


@dataclass
class PdfReport:
    worker_label: str
    period_text: str
    total_earned_inr: float
    verified_share: float
    months_of_history: float
    transactions: int
    days_worked: int
    window_days: int
    weekly_series: list[tuple[str, float]]
    platform_split: list[tuple[str, float]]
    checked: list[str]
    found: list[str]
    next_steps: list[str]
    capacity_band: str
    evidence_grade: str
    routing: str
    gai: float | None
    assessment_id: str
    feature_digest: str
    policy_version: str
    chart_path: str | None = None


BAND_WORDS = {
    "C1_STRONG": "C1 · Strong",
    "C2_ADEQUATE": "C2 · Adequate",
    "C3_TIGHT": "C3 · Tight",
    "C4_STRETCHED": "C4 · Stretched",
    "C5_NOT_SERVICEABLE": "C5 · Not serviceable",
}
ROUTING_WORDS = {
    "PROCEED_TO_LENDER_UNDERWRITING": "Sent to the lender",
    "MANUAL_REVIEW_RECOMMENDED": "Needs a person to look",
    "MANUAL_REVIEW_REQUIRED_DATA_QUALITY": "Needs a person to look",
    "INSUFFICIENT_EVIDENCE_MANUAL_REVIEW": "Not enough evidence yet",
}

#: C = what the cash flow can carry. E = how much the records prove.
CAPACITY_SCALE = [
    ("C1", "Strong", colors.HexColor("#2F6B4F")),
    ("C2", "Adequate", colors.HexColor("#4C7F3A")),
    ("C3", "Tight", colors.HexColor("#B5690E")),
    ("C4", "Stretched", colors.HexColor("#C0562B")),
    ("C5", "Not serviceable", colors.HexColor("#A63A2A")),
]
EVIDENCE_SCALE = [
    ("E1", "Strong", colors.HexColor("#0E7C7B")),
    ("E2", "Adequate", colors.HexColor("#2C7FA8")),
    ("E3", "Weak", colors.HexColor("#6B5CA5")),
    ("E4", "Insufficient", colors.HexColor("#8A6A9E")),
]


class BrandMark(Flowable):
    """Three ascending bars in a rounded tile: earnings, measured."""

    def __init__(self, size: float = 30):
        Flowable.__init__(self)
        self.size = size

    def wrap(self, availWidth, availHeight):
        return self.size, self.size

    def draw(self):
        c = self.canv
        s = self.size
        c.saveState()
        c.setFillColor(WHITE)
        c.roundRect(0, 0, s, s, s * 0.26, stroke=0, fill=1)
        bar_w = s * 0.15
        gap = s * 0.08
        left = s * 0.20
        for i, height in enumerate((0.30, 0.52, 0.76)):
            c.setFillColor(TEAL if i < 2 else AMBER)
            c.roundRect(left + i * (bar_w + gap), s * 0.22, bar_w, s * height,
                        bar_w * 0.4, stroke=0, fill=1)
        c.restoreState()


def _styles() -> dict:
    return {
        "brand": ParagraphStyle("br", fontName="Helvetica-Bold", fontSize=13.5, leading=15,
                                textColor=WHITE),
        "brand_sub": ParagraphStyle("brs", fontName="Helvetica", fontSize=7.2, leading=9,
                                    textColor=colors.HexColor("#8FA3C8")),
        "title": ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=18.5, leading=22,
                                textColor=WHITE, alignment=TA_LEFT),
        "sub": ParagraphStyle("s", fontName="Helvetica", fontSize=8.8, leading=12,
                              textColor=colors.HexColor("#B9C7DE")),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10, leading=13,
                             textColor=INK, spaceBefore=0, spaceAfter=4, keepWithNext=1),
        "body": ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=13.4,
                               textColor=BODY, spaceAfter=3),
        "small": ParagraphStyle("sm", fontName="Helvetica", fontSize=7.2, leading=10,
                                textColor=MUTED),
        "num": ParagraphStyle("n", fontName="Helvetica-Bold", fontSize=19, leading=21,
                              textColor=INK),
        "lbl": ParagraphStyle("l", fontName="Helvetica-Bold", fontSize=7.2, leading=9.4,
                              textColor=MUTED),
        "step": ParagraphStyle("st", fontName="Helvetica", fontSize=8.6, leading=12.4,
                               textColor=BODY, spaceAfter=2.5),
        "ev": ParagraphStyle("ev", fontName="Helvetica", fontSize=7.2, leading=9.6,
                             textColor=BODY),
        "evb": ParagraphStyle("evb", fontName="Helvetica-Bold", fontSize=7, leading=9.4,
                              textColor=MUTED),
        "chip": ParagraphStyle("ch", fontName="Helvetica-Bold", fontSize=7.2, leading=9,
                               textColor=WHITE, alignment=1),
        "chip_lbl": ParagraphStyle("chl", fontName="Helvetica", fontSize=6.4, leading=8,
                                   textColor=MUTED, alignment=1),
        "chip_lbl_on": ParagraphStyle("chlo", fontName="Helvetica-Bold", fontSize=6.4,
                                      leading=8, textColor=INK, alignment=1),
    }


def _money(v: float) -> str:
    return f"{v:,.0f}"


def _scale_row(items, active_code: str, st: dict, cw: float) -> Table:
    """A colour-coded C or E scale, with the worker's own reading marked."""
    gap = 4
    n = len(items)
    w = (cw - (n - 1) * gap) / n
    widths, chips, labels = [], [], []
    for i, (code, word, colour) in enumerate(items):
        on = code == active_code
        chips.append(glyphs_para(f"<b>{code}</b>", st["chip"]))
        labels.append(glyphs_para(word, st["chip_lbl_on"] if on else st["chip_lbl"]))
        widths.append(w)
        if i < n - 1:
            chips.append("")
            labels.append("")
            widths.append(gap)

    t = Table([chips, labels], colWidths=widths)
    style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for i, (code, _, colour) in enumerate(items):
        col = 2 * i
        on = code == active_code
        style += [
            ("BACKGROUND", (col, 0), (col, 0), colour),
            ("BOX", (col, 0), (col, -1), 1.1 if on else 0.4, INK if on else RULE),
            ("TOPPADDING", (col, 0), (col, 0), 4),
            ("BOTTOMPADDING", (col, 0), (col, 0), 4),
            ("TOPPADDING", (col, 1), (col, 1), 3),
            ("BOTTOMPADDING", (col, 1), (col, 1), 2),
            ("LEFTPADDING", (col, 0), (col, -1), 2),
            ("RIGHTPADDING", (col, 0), (col, -1), 2),
        ]
    t.setStyle(TableStyle(style))
    return t


def render_pdf(r: PdfReport, path: str | Path) -> Path:
    path = Path(path)
    st = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=A4,
                            leftMargin=0.58 * inch, rightMargin=0.58 * inch,
                            topMargin=0.42 * inch, bottomMargin=0.42 * inch,
                            title=f"GigWala earnings report - {r.worker_label}",
                            author="GigWala")
    CW = doc.width
    story = []

    # ---------------------------------------------------------- header
    brand = Table([[BrandMark(30), "",
                    Table([[glyphs_para("GigWala", st["brand"])],
                           [glyphs_para("EARNINGS EVIDENCE · NOT A DECISION", st["brand_sub"])]],
                          colWidths=[CW * 0.42])]],
                  colWidths=[30, 9, CW * 0.42])
    brand.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    head = Table([[brand, glyphs_para(f"{r.worker_label}<br/>{r.period_text}", st["sub"])]],
                 colWidths=[CW * 0.55, CW * 0.45])
    head.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, 0), 12),
        ("RIGHTPADDING", (1, 0), (1, 0), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story += [head]

    # three-colour accent rule under the header
    stripe = Table([["", "", ""]], colWidths=[CW / 3, CW / 3, CW / 3], rowHeights=[3.5])
    stripe.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), TEAL),
        ("BACKGROUND", (1, 0), (1, 0), AMBER),
        ("BACKGROUND", (2, 0), (2, 0), CORAL),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story += [stripe, Spacer(1, 9)]

    story += [glyphs_para("Your earnings, checked", st["title"].clone("tt", textColor=INK,
                                                                     fontSize=15, leading=18)),
              Spacer(1, 6)]

    # ---------------------------------------------------------- figures
    verified_pct = round(r.verified_share * 100)
    cards = [
        (f"&#8377;{_money(r.total_earned_inr)}", "YOU EARNED", "in the last three months", TEAL, TEAL_T),
        (f"{verified_pct}%", "CONFIRMED BY THE APPS", "the rest we could not confirm", AMBER, AMBER_T),
        (f"{r.months_of_history:.1f}", "MONTHS CHECKED", f"{r.days_worked} of {r.window_days} days had work", VIOLET, VIOLET_T),
    ]
    gap = 7
    w = (CW - 2 * gap) / 3
    row = [[], [], []]
    for i, (num, label, desc, accent, tint) in enumerate(cards):
        row[0].append(glyphs_para(num, st["num"]))
        row[1].append(glyphs_para(label, st["lbl"]))
        row[2].append(glyphs_para(desc, st["small"]))
        if i < 2:
            for line in row:
                line.append("")
    stats = Table(row, colWidths=[w, gap, w, gap, w])
    style = [("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, (_, _, _, accent, tint) in enumerate(cards):
        col = 2 * i
        style += [("BACKGROUND", (col, 0), (col, -1), tint),
                  ("LINEABOVE", (col, 0), (col, 0), 2.4, accent),
                  ("BOX", (col, 0), (col, -1), 0.4, RULE),
                  ("LEFTPADDING", (col, 0), (col, -1), 9),
                  ("RIGHTPADDING", (col, 0), (col, -1), 9),
                  ("TOPPADDING", (col, 0), (col, 0), 8),
                  ("BOTTOMPADDING", (col, 2), (col, 2), 8)]
    stats.setStyle(TableStyle(style))
    story += [stats, Spacer(1, 9)]

    # ---------------------------------------------------------- chart
    if r.chart_path and Path(r.chart_path).exists():
        # Width and height must go in the constructor: Image.wrap() reloads the
        # file and resets drawWidth to the pixel size, which is how a 1480pt-wide
        # image ended up on a 595pt page.
        img = Image(r.chart_path, width=CW, height=CW * 0.245)
        img.hAlign = "CENTER"
        story += [img, Spacer(1, 8)]

    # ---------------------------------------------------------- panels
    def panel(title: str, lines: list[str], tint, accent, numbered=False,
              width: float | None = None) -> Table:
        width = width or (CW / 2 - 8)
        inner = [glyphs_para(f"<b>{title}</b>", st["h2"])]
        for i, line in enumerate(lines, 1):
            marker = f"{i}." if numbered else "&#183;"
            inner.append(glyphs_para(f"<b>{marker}</b>&nbsp; {line}", st["step"]))
        cell = Table([[f] for f in inner], colWidths=[width - 19])
        cell.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        wrap = Table([[cell]], colWidths=[width])
        wrap.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), tint),
            ("LINEBEFORE", (0, 0), (0, -1), 3, accent),
            ("LEFTPADDING", (0, 0), (-1, -1), 11),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 9),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ]))
        return wrap

    two = Table([[panel("What we checked", r.checked, TEAL_T, TEAL), "",
                  panel("What we found", r.found, AMBER_T, AMBER)]],
                colWidths=[CW / 2 - 4, 8, CW / 2 - 4])
    two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 0),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story += [KeepTogether([two]), Spacer(1, 9)]

    # ---------------------------------------------------------- legend
    legend_head = Table([[glyphs_para("How to read your report", st["h2"]),
                          glyphs_para(
                              "C = what your earnings can carry &nbsp;·&nbsp; "
                              "E = how much of it we could prove", st["small"])]],
                        colWidths=[CW * 0.34, CW * 0.66])
    legend_head.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    legend = Table([[legend_head], [_scale_row(CAPACITY_SCALE, r.capacity_band[:2], st, CW)],
                    [Spacer(1, 4)],
                    [_scale_row(EVIDENCE_SCALE, r.evidence_grade, st, CW)]],
                   colWidths=[CW])
    legend.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story += [KeepTogether([legend]), Spacer(1, 9)]

    # ---------------------------------------------------------- next steps
    story += [panel("What happens next", r.next_steps, SAGE_T, SAGE,
                    numbered=True, width=CW), Spacer(1, 9)]

    # ---------------------------------------------------------- evidence strip
    ev_rows = [
        [glyphs_para("FOR THE LENDER", st["evb"]),
         glyphs_para("CAPACITY", st["evb"]),
         glyphs_para("EVIDENCE", st["evb"]),
         glyphs_para("ROUTING", st["evb"])],
        [glyphs_para("Evidence, not a decision", st["ev"]),
         glyphs_para(BAND_WORDS.get(r.capacity_band, r.capacity_band), st["ev"]),
         glyphs_para(r.evidence_grade, st["ev"]),
         glyphs_para(ROUTING_WORDS.get(r.routing, r.routing), st["ev"])],
    ]
    ev = Table(ev_rows, colWidths=[0.24 * CW, 0.24 * CW, 0.22 * CW, 0.30 * CW])
    ev.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDF1F7")),
        ("BOX", (0, 0), (-1, -1), 0.5, RULE),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [ev, Spacer(1, 6)]

    story += [glyphs_para(
        "<b>GigWala does not lend, and does not approve or reject anyone.</b> We prepare the "
        "earnings evidence. The bank or NBFC reviews it and makes every lending decision. "
        f"Assessment {r.assessment_id} · evidence digest {r.feature_digest[:16]}… · "
        f"{r.policy_version}", st["small"])]

    doc.build(story)
    return path
