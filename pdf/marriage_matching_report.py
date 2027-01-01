"""Marriage Matching Report PDF renderer (mobile 95 x 200 mm & desktop A4).

Layout:
  * Cover page: Time Science logo, title "Marriage Matching Report", Person A card,
    Person B card, generated date, and short disclaimer. NO "Report Prepared by" block.
  * Overview page: 3 KPI tiles (Strong Matches, Neutral Matches, Mismatches),
    per-topic compatibility breakdown, and concise Reading Guide.
  * Detail pages: Strong Matches (green), Neutral Matches (amber), Mismatches (red/rose),
    grouped by topic with clean card pagination and color-coded accent stripes.
"""
from __future__ import annotations
import io
import os
from datetime import datetime
from typing import Dict, List, Tuple
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

LOGO = os.path.join(os.path.dirname(__file__), "logo.png")
rgb = lambda r, g, b: Color(r / 255, g / 255, b / 255)

BG = rgb(244, 246, 249)
SURFACE = rgb(255, 255, 255)
SHADOW = rgb(226, 232, 240)
TEXT = rgb(15, 23, 42)
BODY = rgb(51, 65, 85)
MUTED = rgb(100, 116, 139)
LIGHT_MUTED = rgb(148, 163, 184)
BRAND = rgb(7, 42, 125)
BORDER = rgb(213, 221, 231)

STRONG_COLOR = rgb(22, 163, 74)
STRONG_BG = rgb(220, 252, 231)
STRONG_TEXT = rgb(21, 128, 61)

NEUTRAL_COLOR = rgb(217, 119, 6)
NEUTRAL_BG = rgb(254, 243, 199)
NEUTRAL_TEXT = rgb(146, 64, 14)

MISMATCH_COLOR = rgb(220, 38, 38)
MISMATCH_BG = rgb(254, 226, 226)
MISMATCH_TEXT = rgb(153, 27, 27)

def _category_meta(include_lowest: bool = False) -> List[Tuple[str, str, Color, Color, Color, str]]:
    if include_lowest:
        return [
            ("strong", "Strong Matches", STRONG_COLOR, STRONG_BG, STRONG_TEXT,
             "Traits that are strongly aligned (both Primary, both Secondary, both Low, both Lowest, Primary + Low, Primary + Lowest, or Low + Lowest)."),
            ("neutral", "Neutral Matches", NEUTRAL_COLOR, NEUTRAL_BG, NEUTRAL_TEXT,
             "Traits that are Primary + Secondary, Secondary + Low, or Secondary + Lowest between partners."),
            ("mismatch", "Mismatches", MISMATCH_COLOR, MISMATCH_BG, MISMATCH_TEXT,
             "Primary traits in one partner that are absent in the other's Primary, Secondary, Low, and Lowest profiles."),
        ]
    return CATEGORY_META


CATEGORY_META: List[Tuple[str, str, Color, Color, Color, str]] = [
    ("strong", "Strong Matches", STRONG_COLOR, STRONG_BG, STRONG_TEXT,
     "Traits that are strongly aligned (both Primary, both Secondary, both Low, or Primary + Low)."),
    ("neutral", "Neutral Matches", NEUTRAL_COLOR, NEUTRAL_BG, NEUTRAL_TEXT,
     "Traits that are Primary + Secondary or Secondary + Low between partners."),
    ("mismatch", "Mismatches", MISMATCH_COLOR, MISMATCH_BG, MISMATCH_TEXT,
     "Primary traits in one partner that are absent in the other's Primary, Secondary, and Low profiles."),
]

DISCLAIM_TEXT = (
    "This report compares character traits derived from recorded birth charts to support "
    "understanding and open conversation between partners. It does not predict the future "
    "or replace personal judgment."
)


def _fmt_date(iso: str) -> str:
    s = str(iso or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    return s


def _wrap(text: str, pt: float, width: float, bold: bool = False) -> List[str]:
    font = "Helvetica-Bold" if bold else "Helvetica"
    out: List[str] = []
    for para in str(text or "").split("\n"):
        lines = simpleSplit(para, font, pt, max(width, 20))
        out.extend(lines or [""])
    return out or [""]


def _fit_font(text: str, max_pt: float, max_w: float, bold: bool = True, min_pt: float = 7.0) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    font = "Helvetica-Bold" if bold else "Helvetica"
    pt = max_pt
    while pt > min_pt and stringWidth(text, font, pt) > max_w:
        pt -= 0.5
    return pt


def _lh(pt: float) -> float:
    return pt * 1.42


class _CanvasDoc:
    def __init__(self, buf, width: float, height: float, margin: float, couple_label: str):
        self.c = canvas.Canvas(buf, pagesize=(width, height))
        self.w = width
        self.h = height
        self.m = margin
        self.cw = width - 2 * margin
        self.y = 0.0
        self.started = False
        self.section = ""
        self.couple_label = couple_label

    def new_page(self, header: bool = True, bg: Color = BG):
        if self.started:
            self.c.showPage()
        self.started = True
        self.c.setFillColor(bg)
        self.c.rect(0, 0, self.w, self.h, stroke=0, fill=1)
        self.y = self.m + (9 * mm if header else 0)
        if header:
            self.text(self.section, self.m, 6.2 * mm, 7.2, True, MUTED)
            page_txt = f"Page {self.c.getPageNumber()}"
            self.text(page_txt, self.w - self.m, 6.2 * mm, 7.2, False, MUTED, "right")
            self.c.setStrokeColor(BORDER)
            self.c.setLineWidth(0.5)
            self.c.line(self.m, self.h - 8.2 * mm, self.w - self.m, self.h - 8.2 * mm)

    def text(self, s: str, x: float, y_top: float, pt: float, bold: bool = False, color: Color = TEXT, align: str = "left"):
        c = self.c
        c.setFont("Helvetica-Bold" if bold else "Helvetica", pt)
        c.setFillColor(color)
        yy = self.h - y_top
        if align == "center":
            c.drawCentredString(x, yy, str(s))
        elif align == "right":
            c.drawRightString(x, yy, str(s))
        else:
            c.drawString(x, yy, str(s))

    def card(self, x: float, y_top: float, w: float, h: float, r: float = 3.2 * mm, fill: Color = SURFACE, shadow: bool = True, stroke: Color | None = None):
        c = self.c
        if shadow:
            c.setFillColor(SHADOW)
            c.roundRect(x, self.h - y_top - h - 0.55 * mm, w, h, r, stroke=0, fill=1)
        c.setFillColor(fill)
        if stroke:
            c.setStrokeColor(stroke)
            c.setLineWidth(0.6)
            c.roundRect(x, self.h - y_top - h, w, h, r, stroke=1, fill=1)
        else:
            c.roundRect(x, self.h - y_top - h, w, h, r, stroke=0, fill=1)

    def pill(self, label: str, x_right: float, y_top: float, pt: float, bg: Color, fg: Color) -> float:
        from reportlab.pdfbase.pdfmetrics import stringWidth
        tw = stringWidth(label, "Helvetica-Bold", pt)
        pw = tw + 4.4 * mm
        ph = pt + 3.2
        px = x_right - pw
        self.c.setFillColor(bg)
        self.c.roundRect(px, self.h - y_top - ph, pw, ph, ph / 2, stroke=0, fill=1)
        self.text(label, px + pw / 2, y_top + pt + 0.5, pt, True, fg, "center")
        return pw

    def ensure_space(self, needed: float, header: bool = True):
        if self.y + needed > self.h - self.m - 2 * mm:
            self.new_page(header=header)


def _person_card_height(person: dict, w: float, mobile: bool) -> Tuple[float, List[str], List[Tuple[str, List[str]]]]:
    pad = 4.2 * mm if mobile else 6 * mm
    inner = w - 2 * pad
    name_pt = 13.5 if mobile else 15.5
    val_pt = 8.2 if mobile else 9.5
    lbl_w = 24 * mm if mobile else 30 * mm
    name_lines = _wrap(person.get("name", ""), name_pt, inner, bold=True)
    from pdf.cover_format import format_cover_dob, format_cover_tob
    raw_rows = [
        ("Date of Birth", format_cover_dob(person.get("date_of_birth", ""))),
        ("Time of Birth", format_cover_tob(person.get("time_of_birth", ""))),
        ("Place of Birth", person.get("place", "")),
        ("Timezone", person.get("timezone", "")),
    ]
    rows = [(k, _wrap(str(v), val_pt, inner - lbl_w)) for k, v in raw_rows if v]
    h = pad + 7 + 2 * mm + _lh(name_pt) * len(name_lines)
    if rows:
        h += 2.5 * mm + sum(_lh(val_pt) * len(ls) + 1.0 * mm for _, ls in rows)
    h += pad - 1.5 * mm
    return h, name_lines, rows


def _draw_person_card(d: _CanvasDoc, label: str, person: dict, x: float, y_top: float, w: float, mobile: bool) -> float:
    pad = 4.2 * mm if mobile else 6 * mm
    inner = w - 2 * pad
    name_pt = 13.5 if mobile else 15.5
    val_pt = 8.2 if mobile else 9.5
    lbl_w = 24 * mm if mobile else 30 * mm
    h, name_lines, rows = _person_card_height(person, w, mobile)
    d.card(x, y_top, w, h, r=3.5 * mm, stroke=BORDER)
    cy = y_top + pad + 6.5
    d.c.setFont("Helvetica-Bold", 6.8 if mobile else 7.5)
    d.c.setFillColor(LIGHT_MUTED)
    d.c.drawString(x + pad, d.h - cy, label.upper())
    cy += 2.0 * mm
    for nl in name_lines:
        cy += name_pt
        d.text(nl, x + pad, cy, name_pt, True, BRAND)
        cy += _lh(name_pt) - name_pt
    if rows:
        cy += 1.2 * mm
        d.c.setStrokeColor(rgb(226, 232, 240))
        d.c.setLineWidth(0.5)
        d.c.line(x + pad, d.h - cy, x + pad + inner, d.h - cy)
        cy += 1.8 * mm
        for k, vlines in rows:
            cy += val_pt
            d.text(k.upper(), x + pad, cy, 6.2 if mobile else 7.2, False, LIGHT_MUTED)
            for idx, vl in enumerate(vlines):
                if idx:
                    cy += _lh(val_pt)
                d.text(vl, x + pad + lbl_w, cy, val_pt, False, BODY)
            cy += _lh(val_pt) - val_pt + 1.0 * mm
    return h


def _draw_cover(d: _CanvasDoc, data: dict, mobile: bool):
    """Cover page with logo, title, BOTH people's details, date, and disclaimer. No 'Report Prepared by' block."""
    d.new_page(header=False)
    logo_sz = 11 * mm if mobile else 18 * mm
    logo_y = 8 * mm if mobile else 18 * mm
    if os.path.exists(LOGO):
        d.c.drawImage(LOGO, d.w / 2 - logo_sz / 2, d.h - logo_y - logo_sz, logo_sz, logo_sz, mask="auto")
    brand_y = logo_y + logo_sz + (5.5 * mm if mobile else 8 * mm)
    d.text("TIME SCIENCE", d.w / 2, brand_y, 13 if mobile else 17, True, BRAND, "center")

    # Title card
    pad = 4.5 * mm if mobile else 6.5 * mm
    inner = d.cw - 2 * pad
    kicker = "COMPATIBILITY ANALYSIS"
    title = "Marriage Matching Report"
    subtitle = "Shared strengths, complementary traits, and key differences based on character assessment."
    t_pt = _fit_font(title, 17 if mobile else 23, inner, True, 11)
    s_pt = 8.8 if mobile else 10.5
    sub_lines = _wrap(subtitle, s_pt, inner)
    h1 = pad + 7.5 + 2.5 * mm + t_pt + 2.8 * mm + _lh(s_pt) * len(sub_lines) + pad - 1.5 * mm
    y1 = brand_y + (5 * mm if mobile else 10 * mm)
    d.card(d.m, y1, d.cw, h1, r=3.8 * mm)
    tx = d.m + pad
    ty = y1 + pad + 7.0
    d.c.setFont("Helvetica-Bold", 7.0 if mobile else 8.0)
    d.c.setFillColor(MUTED)
    d.c.drawString(tx, d.h - ty, kicker)
    ty += 2.2 * mm
    d.c.setStrokeColor(BRAND)
    d.c.setLineWidth(1.4)
    d.c.line(tx, d.h - ty, tx + 10 * mm, d.h - ty)
    ty += 2.8 * mm + t_pt
    d.text(title, tx, ty, t_pt, True, BRAND)
    ty += 2.2 * mm
    for sl in sub_lines:
        ty += s_pt
        d.text(sl, tx, ty, s_pt, False, MUTED)
        ty += _lh(s_pt) - s_pt

    # Both people details (stacked on mobile, side-by-side on desktop)
    gap = 4 * mm if mobile else 5 * mm
    y_people = y1 + h1 + (4.5 * mm if mobile else 9 * mm)
    pa = data["person_a"]
    pb = data["person_b"]
    if mobile:
        ha = _draw_person_card(d, "Partner 1", pa, d.m, y_people, d.cw, mobile=True)
        hb = _draw_person_card(d, "Partner 2", pb, d.m, y_people + ha + gap, d.cw, mobile=True)
        y_after = y_people + ha + gap + hb
    else:
        col_w = (d.cw - gap) / 2
        ha = _draw_person_card(d, "Partner 1", pa, d.m, y_people, col_w, mobile=False)
        hb = _draw_person_card(d, "Partner 2", pb, d.m + col_w + gap, y_people, col_w, mobile=False)
        y_after = y_people + max(ha, hb)

    # Disclaimer note near bottom + Generated date (NO "Report Prepared by" block)
    disc_pt = 7.2 if mobile else 8.6
    disc_lines = _wrap(DISCLAIM_TEXT, disc_pt, d.cw - 6 * mm)
    disc_h = _lh(disc_pt) * len(disc_lines) + 5 * mm
    gen_y = d.h - (6.5 * mm if mobile else 12 * mm)
    disc_y = max(y_after + 6 * mm, gen_y - 6 * mm - disc_h)
    if disc_y + disc_h < gen_y - 2 * mm:
        d.card(d.m, disc_y, d.cw, disc_h, r=2.5 * mm, fill=rgb(236, 241, 247), shadow=False)
        dy = disc_y + 3 * mm
        for dl in disc_lines:
            dy += disc_pt
            d.text(dl, d.w / 2, dy, disc_pt, False, MUTED, "center")
            dy += _lh(disc_pt) - disc_pt
    gen = datetime.now().strftime("%d-%m-%Y")
    d.text(f"Generated on {gen}", d.w / 2, gen_y, 8.0 if mobile else 9.0, False, MUTED, "center")


def _draw_overview(d: _CanvasDoc, data: dict, mobile: bool):
    d.section = "Compatibility Overview"
    d.new_page(header=True)
    summary = data["summary"]

    title_pt = 14 if mobile else 18
    d.text("Compatibility Overview", d.m, d.y + title_pt * 0.7, title_pt, True, BRAND)
    d.y += title_pt + 2.5 * mm
    sub = f"{data['person_a']['name']}  &  {data['person_b']['name']}"
    for sl in _wrap(sub, 8.5 if mobile else 10.5, d.cw, bold=True):
        d.y += 8.5 if mobile else 10.5
        d.text(sl, d.m, d.y, 8.5 if mobile else 10.5, True, BODY)
        d.y += 1.5 * mm
    d.y += 3 * mm

    # 3 KPI tiles
    gap = 2.6 * mm if mobile else 4.5 * mm
    tw = (d.cw - 2 * gap) / 3
    th = 19 * mm if mobile else 25 * mm
    kpis = [
        ("Strong", summary["strong"], STRONG_BG, STRONG_TEXT, STRONG_COLOR),
        ("Neutral", summary["neutral"], NEUTRAL_BG, NEUTRAL_TEXT, NEUTRAL_COLOR),
        ("Mismatch", summary["mismatch"], MISMATCH_BG, MISMATCH_TEXT, MISMATCH_COLOR),
    ]
    for i, (lbl, count, bg, fg, accent) in enumerate(kpis):
        kx = d.m + i * (tw + gap)
        d.card(kx, d.y, tw, th, r=3 * mm, fill=bg, shadow=False, stroke=accent)
        num_pt = 19 if mobile else 25
        d.text(str(count), kx + tw / 2, d.y + (9.5 * mm if mobile else 12.5 * mm), num_pt, True, fg, "center")
        d.text(lbl, kx + tw / 2, d.y + (15 * mm if mobile else 19.5 * mm), 7.6 if mobile else 9.5, True, fg, "center")
    d.y += th + 5.5 * mm

    # Reading guide
    guide_pt = 7.6 if mobile else 8.8
    d.text("How to Read This Report", d.m, d.y + 4, 9.5 if mobile else 11.5, True, TEXT)
    d.y += 5.5 * mm
    inc_low = bool(data.get("include_lowest"))
    cat_meta = _category_meta(inc_low)
    for _, label, accent, _, _, desc in cat_meta:
        dlines = _wrap(desc, guide_pt, d.cw - 11 * mm)
        gh = 3 * mm + 8.5 + _lh(guide_pt) * len(dlines) + 2.5 * mm
        d.ensure_space(gh)
        d.card(d.m, d.y, d.cw, gh, r=2.5 * mm, shadow=False, stroke=BORDER)
        d.c.setFillColor(accent)
        d.c.roundRect(d.m, d.h - d.y - gh, 1.5 * mm, gh, 0.75 * mm, stroke=0, fill=1)
        gy = d.y + 2.8 * mm + 7.2
        d.text(label, d.m + 4.5 * mm, gy, 8.2 if mobile else 9.5, True, TEXT)
        gy += 1.4 * mm
        for dl in dlines:
            gy += guide_pt
            d.text(dl, d.m + 4.5 * mm, gy, guide_pt, False, BODY)
            gy += _lh(guide_pt) - guide_pt
        d.y += gh + 2.2 * mm

    # Per-topic breakdown table
    by_topic = summary.get("by_topic") or []
    if by_topic:
        d.y += 3.5 * mm
        d.ensure_space(18 * mm)
        d.text("Summary by Topic", d.m, d.y + 4, 9.5 if mobile else 11.5, True, TEXT)
        d.y += 6 * mm
        row_h = 6.8 * mm if mobile else 8 * mm
        num_w = 13.5 * mm if mobile else 22 * mm
        topic_w = d.cw - 3 * num_w
        # Header
        d.c.setFillColor(rgb(232, 238, 248))
        d.c.rect(d.m, d.h - d.y - row_h, d.cw, row_h, stroke=0, fill=1)
        hy = d.y + row_h * 0.68
        hp = 7.0 if mobile else 8.6
        d.text("Topic", d.m + 2.5 * mm, hy, hp, True, BRAND)
        d.text("Strong", d.m + topic_w + num_w * 0.5, hy, hp, True, STRONG_TEXT, "center")
        d.text("Neutral", d.m + topic_w + num_w * 1.5, hy, hp, True, NEUTRAL_TEXT, "center")
        d.text("Mismatch", d.m + topic_w + num_w * 2.5, hy, hp, True, MISMATCH_TEXT, "center")
        d.y += row_h
        for idx, row in enumerate(by_topic):
            d.ensure_space(row_h + 1 * mm)
            if idx % 2 == 1:
                d.c.setFillColor(SURFACE)
            else:
                d.c.setFillColor(rgb(248, 250, 252))
            d.c.rect(d.m, d.h - d.y - row_h, d.cw, row_h, stroke=0, fill=1)
            ry = d.y + row_h * 0.68
            rp = 7.2 if mobile else 8.8
            tlabel = str(row["title"])
            max_chars = 24 if mobile else 56
            if len(tlabel) > max_chars:
                tlabel = tlabel[: max_chars - 1] + "..."
            d.text(tlabel, d.m + 2.5 * mm, ry, rp, False, TEXT)
            d.text(str(row["strong"]), d.m + topic_w + num_w * 0.5, ry, rp, True, STRONG_TEXT if row["strong"] else LIGHT_MUTED, "center")
            d.text(str(row["neutral"]), d.m + topic_w + num_w * 1.5, ry, rp, True, NEUTRAL_TEXT if row["neutral"] else LIGHT_MUTED, "center")
            d.text(str(row["mismatch"]), d.m + topic_w + num_w * 2.5, ry, rp, True, MISMATCH_TEXT if row["mismatch"] else LIGHT_MUTED, "center")
            d.y += row_h


def _card_measure(item: dict, inner_w: float, mobile: bool) -> Tuple[float, List[str], List[str], float]:
    pad = 3.6 * mm if mobile else 4.8 * mm
    title_pt = 9.4 if mobile else 10.8
    body_pt = 8.4 if mobile else 9.6
    pill_pt = 6.2 if mobile else 7.2
    from reportlab.pdfbase.pdfmetrics import stringWidth
    detail = str(item.get("detail") or "")
    pill_w = (stringWidth(detail, "Helvetica-Bold", pill_pt) + 4.4 * mm) if detail else 0
    # On mobile, put the pill on its own line below title if it would crowd the title
    title_w = inner_w if mobile else max(inner_w - pill_w - 3 * mm, inner_w * 0.5)
    t_lines = _wrap(str(item.get("summary_title") or "Trait"), title_pt, title_w, bold=True)
    b_lines = _wrap(str(item.get("text") or ""), body_pt, inner_w)
    h = pad + _lh(title_pt) * len(t_lines)
    if mobile and detail:
        h += 1.2 * mm + pill_pt + 3.2
    h += 1.8 * mm + _lh(body_pt) * len(b_lines) + pad - 1.2 * mm
    return h, t_lines, b_lines, pill_pt


def _draw_category_section(d: _CanvasDoc, key: str, heading: str, accent: Color, pill_bg: Color, pill_fg: Color, desc: str, groups: List[dict], mobile: bool):
    d.section = heading
    d.new_page(header=True)
    title_pt = 14 if mobile else 18
    d.text(heading, d.m, d.y + title_pt * 0.7, title_pt, True, accent)
    d.y += title_pt + 1.8 * mm
    for dl in _wrap(desc, 8.0 if mobile else 9.5, d.cw):
        d.y += 8.0 if mobile else 9.5
        d.text(dl, d.m, d.y, 8.0 if mobile else 9.5, False, MUTED)
        d.y += _lh(8.0 if mobile else 9.5) - (8.0 if mobile else 9.5)
    d.y += 2.5 * mm
    d.c.setStrokeColor(accent)
    d.c.setLineWidth(1.2)
    d.c.line(d.m, d.h - d.y, d.m + 18 * mm, d.h - d.y)
    d.y += 4.5 * mm

    if not groups:
        d.card(d.m, d.y, d.cw, 14 * mm, r=3 * mm, shadow=False, stroke=BORDER)
        d.text(f"No {heading.lower()} found for this pair.", d.m + 4 * mm, d.y + 8.5 * mm, 8.6 if mobile else 10, False, MUTED)
        return

    pad = 3.6 * mm if mobile else 4.8 * mm
    stripe = 1.6 * mm
    inner_w = d.cw - stripe - 2 * pad
    title_pt = 9.4 if mobile else 10.8
    body_pt = 8.4 if mobile else 9.6
    topic_pt = 10.2 if mobile else 12.0

    for grp in groups:
        items = grp.get("items") or []
        if not items:
            continue
        first_h, _, _, _ = _card_measure(items[0], inner_w, mobile)
        # Keep topic heading together with its first card.
        d.ensure_space(topic_pt + 4 * mm + first_h)
        d.text(grp["title"], d.m, d.y + topic_pt * 0.72, topic_pt, True, BRAND)
        d.y += topic_pt + 1.8 * mm
        d.c.setStrokeColor(BORDER)
        d.c.setLineWidth(0.5)
        d.c.line(d.m, d.h - d.y, d.w - d.m, d.h - d.y)
        d.y += 3 * mm

        for item in items:
            ch, t_lines, b_lines, pill_pt = _card_measure(item, inner_w, mobile)
            d.ensure_space(ch + 1.5 * mm)
            d.card(d.m, d.y, d.cw, ch, r=2.8 * mm, shadow=True)
            d.c.setFillColor(accent)
            d.c.roundRect(d.m, d.h - d.y - ch, stripe, ch, 0.8 * mm, stroke=0, fill=1)
            tx = d.m + stripe + pad
            cy = d.y + pad
            detail = str(item.get("detail") or "")
            if not mobile and detail:
                d.pill(detail, d.m + d.cw - pad, cy - 0.8, pill_pt, pill_bg, pill_fg)
            for tl in t_lines:
                cy += title_pt
                d.text(tl, tx, cy, title_pt, True, TEXT)
                cy += _lh(title_pt) - title_pt
            if mobile and detail:
                cy += 0.9 * mm
                from reportlab.pdfbase.pdfmetrics import stringWidth
                pw = stringWidth(detail, "Helvetica-Bold", pill_pt) + 4.4 * mm
                d.pill(detail, tx + pw, cy, pill_pt, pill_bg, pill_fg)
                cy += pill_pt + 3.2
            cy += 1.6 * mm
            for bl in b_lines:
                cy += body_pt
                d.text(bl, tx, cy, body_pt, False, BODY)
                cy += _lh(body_pt) - body_pt
            d.y += ch + 2.6 * mm
        d.y += 3 * mm


def render_marriage_matching_pdf(data: dict, version: str = "mobile") -> bytes:
    """Render Marriage Matching Report PDF as bytes (mobile 95 x 200 mm or desktop A4)."""
    mobile = version != "desktop"
    if mobile:
        w, h, m = 95 * mm, 200 * mm, 4.5 * mm
    else:
        w, h = A4
        m = 16 * mm
    couple_label = f"{data['person_a']['name']} & {data['person_b']['name']}"
    buf = io.BytesIO()
    doc = _CanvasDoc(buf, w, h, m, couple_label)
    _draw_cover(doc, data, mobile)
    _draw_overview(doc, data, mobile)
    for key, heading, accent, pill_bg, pill_fg, desc in _category_meta(bool(data.get("include_lowest"))):
        _draw_category_section(doc, key, heading, accent, pill_bg, pill_fg, desc, data.get(key) or [], mobile)
    doc.c.save()
    return buf.getvalue()
