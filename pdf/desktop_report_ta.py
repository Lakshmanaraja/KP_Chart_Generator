"""A4 desktop Character Assessment Report PDF, mirroring the web app's desktop layout.

Drop into app/pdf/desktop_report.py. Same inputs as mobile_report.render_pdf:
    sections: [{"title": str, "traits": [{"text", "code", "kind"}]}]   (kind: primary|secondary|low|lowest)
    client:   {"name", "date_of_birth", "time_of_birth", "place", "timezone", "generated_on"?}
"""
from __future__ import annotations
from pdf.tamil_layout_support import TamilCanvas, register
import io
import os
from datetime import datetime
from typing import List
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from pdf.insight_text_ta import insight_height, draw_insight
from pdf.topic_headers_ta import section_starter_layout, draw_section_starter
from pdf.trait_pagination_ta import card_pages, draw_page_header

W, H = A4
LOGO = os.path.join(os.path.dirname(__file__), "logo.png")
rgb = lambda r, g, b: Color(r / 255, g / 255, b / 255)
BODY, GREY, BRAND = rgb(30, 41, 59), rgb(100, 116, 139), rgb(7, 42, 125)
NOTE, BORDER, CODE, WHITE = rgb(230, 240, 250), rgb(226, 232, 240), rgb(148, 163, 184), rgb(255, 255, 255)
KIND = {"primary": rgb(111, 186, 119), "secondary": rgb(122, 162, 219),
        "low": rgb(240, 201, 76), "lowest": rgb(224, 122, 110)}
ORDER = ["primary", "secondary", "low", "lowest"]
LEGEND = [
    ("primary", 'முதன்மைப் பண்பு', 'பதிவான பிறந்த நேரம் 5 நிமிடத் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு.'),
    ("secondary", 'இரண்டாம் நிலைப் பண்பு', 'தற்காலிகமாக வெளிப்படக்கூடிய பண்பு.'),
    ("low", 'குறைந்த வாய்ப்பு', 'பிறந்த நேரம் 3 நிமிடத் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு.'),
    ("lowest", 'மிகக் குறைந்த வாய்ப்பு', 'பிறந்த நேரம் ஒரு வினாடித் துல்லியத்தில் இருந்தால் வெளிப்படக்கூடிய பண்பு. இந்த நிலையில் முடிவுகள் பிறந்த நேரத்தை மிகவும் சார்ந்துள்ளதால் பிழை வாய்ப்பு அதிகம்.'),
]
TOP, BOTTOM = 20 * mm, H - 18 * mm
WIDTH = W - 32 * mm
X = (W - WIDTH) / 2
BODY_PT, HEAD_PT = 14, 17
LH = lambda pt: pt * 1.5                     # line height in points
PAD, GAP, CODE_COL = 3.5 * mm, 5 * mm, 12 * mm
INDENT = PAD + 3 * mm
TEXT_W = WIDTH - INDENT - CODE_COL - PAD


def wrap(s, pt, width, bold=False):
    return simpleSplit(s or "", "TamilBold" if bold else "Tamil", pt, width * 0.90) or [""]


def report_title(text_source: str = "report") -> str:
    """Cover/PDF title: child reports get the parent-guide title."""
    if text_source == "marriage":
        return "PROSPECT OF MARRIAGE REPORT"
    if text_source == "child-birth":
        return "CHILD BIRTH PREDICTION REPORT"
    if text_source == "property-guidance":
        return "PROPERTY GUIDANCE REPORT"
    return ('உங்கள் குழந்தையைப் புரிந்துகொள்ளுங்கள் – பெற்றோருக்கான வழிகாட்டி'
            if text_source == "child" else "Character Assessment Report")


class _Doc:
    def __init__(self, buf, client=None):
        self.c = TamilCanvas(buf, pagesize=A4)
        self.y = TOP          # distance from top, in points
        self.started = False
        self.client = client or {}
        self.section = 'வாசிப்பு வழிகாட்டி'

    def page(self):
        if self.started:
            self.c.showPage()
        self.started = True
        self.y = TOP
        if self.c.getPageNumber() > 1:
            draw_page_header(self, self.section, self.client.get("name", ""), X, WIDTH, H,
                             10 * mm, 9, GREY, BORDER)

    def text(self, s, x, y_top, pt, bold=False, color=BODY, align="left"):
        c = self.c
        c.setFont("TamilBold" if bold else "Tamil", pt)
        c.setFillColor(color)
        yy = H - y_top
        (c.drawCentredString if align == "center" else c.drawRightString if align == "right" else c.drawString)(x, yy, s)


def _cover(d: _Doc, client: dict, text_source: str = "report"):
    d.page()
    c = d.c
    if os.path.exists(LOGO):
        c.drawImage(LOGO, W / 2 - 11 * mm, H - 52 * mm, 22 * mm, 22 * mm, mask="auto")
    d.text("TIME SCIENCE", W / 2, 62 * mm, 20, True, BRAND, "center")
    ty = 95 * mm
    if text_source in {"marriage", "child-birth", "property-guidance"}:
        kicker = {
            "marriage": "MARRIAGE TIMING & PARTNER ALIGNMENT",
            "child-birth": "CHILD BIRTH TIMING",
            "property-guidance": "PROPERTY TIMING & OWNERSHIP",
        }[text_source]
        d.text(kicker, W / 2, 84 * mm, 10, True, GREY, "center")
    for l in wrap(report_title(text_source), 26, WIDTH, True):
        d.text(l, W / 2, ty, 26, True, BRAND, "center"); ty += LH(26)
    subtitle = {
        "marriage": "Key periods and partner insights",
        "child-birth": "Timing indicators and family guidance",
        "property-guidance": "Key periods for property matters",
    }.get(text_source, 'ஆளுமை மற்றும் நடத்தை பற்றிய முழுமையான விளக்கம்')
    prediction_cover = text_source in {"marriage", "child-birth", "property-guidance"}
    subtitle_lines = wrap(subtitle, 12, WIDTH - (12 * mm if prediction_cover else 0))
    for index, line in enumerate(subtitle_lines):
        d.text(line, W / 2, ty + 3 * mm + index * LH(12), 12, False, GREY, "center")
    y = max(130 * mm, ty + 16 * mm + max(0, len(subtitle_lines) - 1) * LH(12))
    for l in wrap(client.get("name", ""), 22, WIDTH, True):
        d.text(l, W / 2, y, 22, True, BODY, "center"); y += LH(22)
    rows = [('பிறந்த தேதி', client.get("date_of_birth")), ('பிறந்த நேரம்', client.get("time_of_birth")),
            ('பிறந்த இடம்', client.get("place")), ('நேர மண்டலம்', client.get("timezone"))]
    rows = [(k, str(v)) for k, v in rows if v not in (None, "")]
    if rows:
        y += 4 * mm
        c.setStrokeColor(BORDER); c.setLineWidth(0.6)
        c.line(X + 20 * mm, H - y, X + WIDTH - 20 * mm, H - y)
        y += 9 * mm
        kx, vx = X + 25 * mm, X + 65 * mm
        for k, v in rows:
            d.text(k.upper(), kx, y, 8.5, False, CODE)
            for l in wrap(v, 11, X + WIDTH - 20 * mm - vx):
                d.text(l, vx, y, 11, False, BODY); y += LH(11)
            y += 1.5 * mm
    # Author footer
    fy = H - 60 * mm
    c.setStrokeColor(BORDER); c.setLineWidth(0.6); c.line(X, H - fy, X + WIDTH, H - fy)
    d.text('அறிக்கையைத் தயாரித்தவர்', W / 2, fy + 9 * mm, 10, False, GREY, "center")
    d.text('திரு லட்சுமண்', W / 2, fy + 16 * mm, 14, True, BRAND, "center")
    d.text('டைம் சயின்ஸ் ஆராய்ச்சியாளர் மற்றும் ஜோதிடர்', W / 2, fy + 22 * mm, 10, False, GREY, "center")
    links = "WhatsApp: +91 91766 00055   |   timescience.org"
    d.text(links, W / 2, fy + 30 * mm, 10, False, BRAND, "center")
    lw = c.stringWidth(links, "Tamil", 10)
    half = c.stringWidth("WhatsApp: +91 91766 00055", "Tamil", 10)
    lx, ly = W / 2 - lw / 2, H - fy - 30 * mm
    c.linkURL("https://wa.me/919176600055", (lx, ly - 2, lx + half, ly + 10), relative=0)
    c.linkURL("https://timescience.org", (lx + lw - c.stringWidth("timescience.org", "Tamil", 10), ly - 2, lx + lw, ly + 10), relative=0)
    gen = client.get("generated_on") or datetime.now().strftime("%d-%m-%Y")
    d.text(f"உருவாக்கிய தேதி {gen}", W / 2, H - 12 * mm, 9, False, GREY, "center")


def _legend(d: _Doc, text_source: str = "report"):
    d.page()
    c, y = d.c, TOP
    d.text(report_title(text_source), X, y + 6 * mm, 22, True, BRAND); y += 18 * mm
    c.setStrokeColor(BORDER); c.setLineWidth(0.85); c.line(X, H - y, X + WIDTH, H - y); y += 12 * mm
    d.text('தொடர்வதற்கு முன் இதைப் படிக்கவும்', X, y, 15, True); y += 6 * mm
    intro = wrap("இந்த அறிக்கை 12 ஆண்டுகால ஆராய்ச்சியின் அடிப்படையில் தயாரிக்கப்பட்டது. ஒவ்வொரு விவரமும் முக்கியமாக இருக்கலாம் என்பதால் கவனமாகப் படிக்கவும்.", 11, WIDTH - 16 * mm)
    nh = len(intro) * LH(11) + 8 * mm
    c.setFillColor(NOTE); c.roundRect(X, H - y - nh, WIDTH, nh, 2.5 * mm, stroke=0, fill=1)
    c.setStrokeColor(GREY); c.setLineWidth(0.85); c.circle(X + 6 * mm, H - y - nh / 2, 2 * mm, stroke=1, fill=0)
    d.text("i", X + 6 * mm, y + nh / 2 + 1.1 * mm, 9, True, GREY, "center")
    for i, l in enumerate(intro):
        d.text(l, X + 12 * mm, y + 6.5 * mm + i * LH(11), 11)
    y += nh + 12 * mm
    for kind, label, desc in LEGEND:
        c.setFillColor(KIND[kind])
        c.roundRect(X + 1 * mm, H - y - 2 * mm, 1.8 * mm, 6 * mm, 0.9 * mm, stroke=0, fill=1)
        d.text(label, X + 8 * mm, y, 12.5, True); y += 6.5 * mm
        dl = wrap(desc, 11, WIDTH - 8 * mm)
        for i, l in enumerate(dl):
            d.text(l, X + 8 * mm, y + i * LH(11), 11, False, GREY)
        y += len(dl) * LH(11) + 9 * mm


def _h(t):
    return insight_height(t, BODY_PT, TEXT_W, BODY)


def _card(d: _Doc, t: dict, pt=BODY_PT, total=None) -> float:
    """One trait per card: white surface, soft shadow, kind-coloured left accent."""
    c, top = d.c, d.y
    total = total or 2 * PAD + insight_height(t, pt, TEXT_W, BODY)
    c.setFillColor(rgb(229, 233, 239))
    c.roundRect(X, H - top - total - 0.6 * mm, WIDTH, total, 2.6 * mm, stroke=0, fill=1)
    c.setFillColor(WHITE); c.setStrokeColor(BORDER); c.setLineWidth(0.7)
    c.roundRect(X, H - top - total, WIDTH, total, 2.6 * mm, stroke=1, fill=1)
    c.setFillColor(KIND[t["kind"]])
    c.roundRect(X + 1 * mm, H - top - total + 1.3 * mm, 1.8 * mm, max(2.6 * mm, total - 2.6 * mm), 0.9 * mm, stroke=0, fill=1)
    iy = top + PAD
    draw_insight(c, t, X + INDENT, iy, H, TEXT_W, pt, BODY)
    code = t.get("code", "")
    pill_w = c.stringWidth(code, "TamilBold", 8.5) + 3 * mm
    px = X + WIDTH - PAD - pill_w
    c.setFillColor(NOTE)
    c.roundRect(px, H - iy - 4.6 * mm, pill_w, 4.2 * mm, 2.1 * mm, stroke=0, fill=1)
    d.text(code, px + pill_w / 2, iy + 3.1 * mm, 8.5, True, GREY, "center")
    return total


def _topics(d: _Doc, sections: List[dict]):
    sections = [s for s in sections if s.get("traits")]
    if not sections:
        return
    for sec in sections:
        traits = sorted(sec["traits"], key=lambda t: ORDER.index(t.get("kind", "primary")))
        d.section = sec["title"]
        starter_height = section_starter_layout(sec["title"], WIDTH, 17, 6 * mm)[3]
        pages = card_pages(traits, BOTTOM - TOP,
                lambda t, size: 2 * PAD + insight_height(t, size, TEXT_W, BODY),
                base_pt=BODY_PT, min_pt=10, gap=GAP,
                first_available=BOTTOM - TOP - starter_height)
        for page_index, (batch, pt, heights) in enumerate(pages):
            d.page()
            if page_index == 0:
                draw_section_starter(d, sec["title"], X, WIDTH, H, 17, 6 * mm, BRAND, BORDER)
            for t, height in zip(batch, heights):
                d.y += _card(d, t, pt, height) + GAP


def render_desktop_pdf(sections: List[dict], client: dict, text_source: str = "report") -> bytes:
    register()
    buf = io.BytesIO()
    d = _Doc(buf, client)
    _cover(d, client, text_source)
    _legend(d, text_source)
    _topics(d, sections)
    d.c.setTitle(f"{report_title(text_source)} - {client.get('name', '')}")
    d.c.setAuthor("Time Science")
    d.c.save()
    return buf.getvalue()

def render_desktop_from_chart(chart, mappings, client, topics=None, extra_tags=None,
                              *, include_sn=False, include_sk=False, text_source="report"):
    """Match enabled columns before ranking; SN and SK are independent opt-ins."""
    from app.engine.ranker import build_report
    sections = build_report(chart, mappings, topics, extra_tags,
                            include_sn=include_sn, include_sk=include_sk,
                            text_source=text_source)
    return render_desktop_pdf(sections, client, text_source)

def render_saved_tamil(sections, client):
    from pdf.tamil_layout_support import TRANSLATIONS
    localized = []
    for section in sections:
        if not section.get("title_ta"):
            raise ValueError("Tamil section title is missing in Report Content")
        traits = []
        for trait in section["traits"]:
            if not trait.get("text_ta"):
                raise ValueError("Tamil report text is missing in Report Content")
            item = dict(trait)
            item["text"] = trait["text_ta"]
            for field in ("summary_title", "guidance"):
                if trait.get(field) and not trait.get(field + "_ta"):
                    raise ValueError("Tamil " + field + " is missing in Report Content")
                item[field] = trait.get(field + "_ta") or ""
            traits.append(item)
        localized.append(dict(section, title=section["title_ta"], traits=traits))
    return render_desktop_pdf(localized, client, "child")
