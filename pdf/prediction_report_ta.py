"""Tamil prediction summary & cover PDF renderer (mobile 95x200mm & desktop A4)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from io import BytesIO
import os
from typing import Any

from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

from pdf.tamil_layout_support import TamilCanvas, lines_for, measure, paint, register

MOBILE_W, MOBILE_H = 95 * mm, 200 * mm
LOGO = os.path.join(os.path.dirname(__file__), "logo.png")

rgb = lambda r, g, b: Color(r / 255, g / 255, b / 255)
BG = rgb(244, 246, 249)
SURFACE = rgb(255, 255, 255)
SHADOW = rgb(229, 233, 239)
TEXT = rgb(30, 41, 59)
MUTED = rgb(100, 116, 139)
ACCENT = rgb(7, 42, 125)
INFO_BG = rgb(239, 246, 255)
INFO_BORDER = rgb(191, 219, 254)
BORDER = rgb(213, 221, 231)
WHATSAPP = rgb(22, 163, 74)
STRONG_COLOR = rgb(22, 163, 74)
MOD_COLOR = rgb(212, 160, 23)
STRONG_BG = rgb(240, 253, 244)
MOD_BG = rgb(254, 252, 232)

REPORT_COPY_TA = {
    "marriage": (
        "திருமண காலம்",
        "Prospect of Marriage",
        "திருமண வரன் அமையும் காலம்",
    ),
    "child-birth": (
        "குழந்தை பிறப்புக் காலம்",
        "Child Birth Prediction",
        "நேரக் குறிகாட்டிகள் மற்றும் குடும்ப வழிகாட்டுதல்",
    ),
    "property-guidance": (
        "சொத்து வாங்கும் காலம்",
        "Property Guidance",
        "சொத்து சார்ந்த முக்கிய காலங்கள்",
    ),
}

PLANETS_TA = {
    "Sun": "சூரியன்", "Su": "சூரியன்",
    "Moon": "சந்திரன்", "Mo": "சந்திரன்",
    "Mars": "செவ்வாய்", "Ma": "செவ்வாய்",
    "Mercury": "புதன்", "Me": "புதன்",
    "Jupiter": "குரு", "Ju": "குரு",
    "Venus": "சுக்கிரன்", "Ve": "சுக்கிரன்",
    "Saturn": "சனி", "Sa": "சனி",
    "Rahu": "ராகு", "Ra": "ராகு",
    "Ketu": "கேது", "Ke": "கேது",
}

KIND_TA = {
    "Transit": "கோசாரம்",
    "DBA (Dasa)": "திசை",
    "DBA (Bhukthi)": "புத்தி",
    "DBA (Antara)": "அந்தரம்",
}

KIND_COLORS = {
    "Transit": rgb(21, 128, 61),        # forest green
    "DBA (Dasa)": rgb(7, 42, 125),      # deep corporate blue
    "DBA (Bhukthi)": rgb(30, 64, 175),  # royal blue
    "DBA (Antara)": rgb(15, 118, 110),  # teal
}

LEVEL_COLORS = {
    "Dasa": rgb(7, 42, 125),
    "Bhukthi": rgb(30, 64, 175),
    "Antara": rgb(15, 118, 110),
}

HORIZON_TA = {
    "Past": "கடந்த காலம்",
    "Active Window": "நடப்பு காலம்",
    "Future": "எதிர்காலம்",
}

MONTHS_TA = {
    1: "ஜன", 2: "பிப்", 3: "மார்", 4: "ஏப்", 5: "மே", 6: "ஜூன்",
    7: "ஜூலை", 8: "ஆக", 9: "செப்", 10: "அக்", 11: "நவ", 12: "டிச",
}


def _fmt_date_ta(raw: str) -> str:
    try:
        d = date.fromisoformat(str(raw)[:10])
        return f"{d.day:02d}-{d.month:02d}-{d.year}"
    except Exception:
        return str(raw)


def _group_summary_items(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any] | None, list[dict[str, Any]]]]]:
    """Group summary rows: 1st Transits, 2nd Dasa with its supporting Bhukthi/Antara rows nested inside."""
    transits = sorted([r for r in rows if r.get("kind") == "Transit"], key=lambda r: (r.get("start", ""), r.get("end", "")))
    dasas = sorted([r for r in rows if r.get("kind") == "DBA (Dasa)"], key=lambda r: (r.get("start", ""), r.get("end", "")))
    subs = sorted(
        [r for r in rows if r.get("kind") not in {"Transit", "DBA (Dasa)"}],
        key=lambda r: (r.get("start", ""), r.get("end", "")),
    )
    used_subs: set[int] = set()
    dasa_groups: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]] = []
    for dasa in dasas:
        d_start, d_end = str(dasa.get("start", "")), str(dasa.get("end", ""))
        children = []
        for idx, sub in enumerate(subs):
            if idx in used_subs:
                continue
            s_start, s_end = str(sub.get("start", "")), str(sub.get("end", ""))
            if s_start < d_end and s_end > d_start:
                children.append(sub)
                used_subs.add(idx)
        dasa_groups.append((dasa, children))
    orphans = [sub for idx, sub in enumerate(subs) if idx not in used_subs]
    if orphans:
        dasa_groups.append((None, orphans))
    return transits, dasa_groups


def _draw_card(c: TamilCanvas, H: float, x: float, y_top: float, w: float, h: float, r: float = 3.5 * mm, fill=SURFACE, border=None, shadow: bool = True):
    if shadow:
        c.setFillColor(SHADOW)
        c.roundRect(x, H - y_top - h - 0.6 * mm, w, h, r, stroke=0, fill=1)
    c.setFillColor(fill)
    if border:
        c.setStrokeColor(border)
        c.setLineWidth(0.7)
        c.roundRect(x, H - y_top - h, w, h, r, stroke=1, fill=1)
    else:
        c.roundRect(x, H - y_top - h, w, h, r, stroke=0, fill=1)


def render_tamil_prediction_cover(client: dict[str, Any], kind: str, version: str = "mobile") -> bytes:
    """Render a clean Tamil cover page for Marriage, Child Birth, or Property Guidance reports."""
    register()
    is_mobile = version == "mobile"
    W, H = (MOBILE_W, MOBILE_H) if is_mobile else A4
    M = 4.5 * mm if is_mobile else 16 * mm
    cw = W - 2 * M
    x = M + (4 * mm if is_mobile else 8 * mm)
    inner = cw - (8 * mm if is_mobile else 16 * mm)

    buf = BytesIO()
    c = TamilCanvas(buf, pagesize=(W, H))
    c.setFillColor(BG)
    c.rect(0, 0, W, H, stroke=0, fill=1)

    # Logo & Brand
    if os.path.exists(LOGO):
        logo_sz = 11 * mm if is_mobile else 16 * mm
        top_logo = 21 * mm if is_mobile else 30 * mm
        c.drawImage(LOGO, W / 2 - logo_sz / 2, H - top_logo, logo_sz, logo_sz, mask="auto")
    paint(c, "TIME SCIENCE", W / 2, H - (27 * mm if is_mobile else 38 * mm), 15 if is_mobile else 18, True, ACCENT, "center")

    kicker, title, subtitle = REPORT_COPY_TA.get(kind, REPORT_COPY_TA["marriage"])

    # Card 1: Report title
    k_pt = 8.5 if is_mobile else 10
    t_pt = 15.5 if is_mobile else 21
    s_pt = 9.5 if is_mobile else 11.5
    pad = 5 * mm if is_mobile else 8 * mm
    t_lines = lines_for(title, t_pt, inner, bold=True)
    s_lines = lines_for(subtitle, s_pt, inner, bold=False)
    h1 = pad + k_pt + 4 * mm + 4 * mm + len(t_lines) * (t_pt * 1.4) + 2.5 * mm + len(s_lines) * (s_pt * 1.45) + pad
    y1 = 33 * mm if is_mobile else 48 * mm
    _draw_card(c, H, M, y1, cw, h1)

    yy = y1 + pad + k_pt
    paint(c, kicker, x, H - yy, k_pt, True, MUTED)
    yy += 3.5 * mm
    c.setStrokeColor(ACCENT)
    c.setLineWidth(1.4)
    c.line(x, H - yy, x + 9 * mm, H - yy)
    yy += 4.5 * mm + t_pt
    for line in t_lines:
        paint(c, line, x, H - yy, t_pt, True, ACCENT)
        yy += t_pt * 1.4
    yy += 1.5 * mm
    for line in s_lines:
        paint(c, line, x, H - yy, s_pt, False, MUTED)
        yy += s_pt * 1.45

    from pdf.cover_format import format_cover_dob, format_cover_tob
    # Card 2: Client metadata
    rows = [
        ("பிறந்த தேதி", format_cover_dob(client.get("date_of_birth"))),
        ("பிறந்த நேரம்", format_cover_tob(client.get("time_of_birth"))),
        ("பிறந்த இடம்", client.get("place")),
        ("நேர மண்டலம்", client.get("timezone")),
    ]
    rows = [(k, str(v)) for k, v in rows if v not in (None, "")]
    n_pt = 17 if is_mobile else 22
    name_lines = lines_for(client.get("name", ""), n_pt, inner, bold=True)
    lbl_w = 29 * mm if is_mobile else 42 * mm
    val_pt = 8.5 if is_mobile else 10
    row_lines = [lines_for(v, val_pt, inner - lbl_w, bold=False) for _, v in rows]
    h2 = pad + 8 + 3 * mm + len(name_lines) * (n_pt * 1.4) + 3 * mm + sum(len(ls) * (val_pt * 1.45) + 1.5 * mm for ls in row_lines) + pad
    y2 = y1 + h1 + (5 * mm if is_mobile else 8 * mm)
    _draw_card(c, H, M, y2, cw, h2)

    yy = y2 + pad + 8
    paint(c, "தயாரிக்கப்பட்டது", x, H - yy, 7.5 if is_mobile else 9, True, MUTED)
    yy += 3 * mm + n_pt
    for line in name_lines:
        paint(c, line, x, H - yy, n_pt, True, ACCENT)
        yy += n_pt * 1.4
    if rows:
        yy += 1 * mm
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.5)
        c.line(x, H - yy, x + inner, H - yy)
        yy += 3.5 * mm
        for (k, _), ls in zip(rows, row_lines):
            paint(c, k, x, H - yy - val_pt * 0.85, 7 if is_mobile else 8.5, False, MUTED)
            for li in ls:
                paint(c, li, x + lbl_w, H - yy - val_pt * 0.85, val_pt, False, TEXT)
                yy += val_pt * 1.45
            yy += 1.5 * mm

    # Card 3: Author footer
    fh = 47 * mm if is_mobile else 52 * mm
    fy = H - (13 * mm if is_mobile else 22 * mm) - fh
    _draw_card(c, H, M, fy, cw, fh)
    paint(c, "அறிக்கையைத் தயாரித்தவர்", x, H - (fy + 6 * mm), 8.5 if is_mobile else 9.5, False, MUTED)
    paint(c, "திரு லஷ்மண்", x, H - (fy + 12.5 * mm), 12.5 if is_mobile else 14, True, ACCENT)
    paint(c, "Time Science ஆராய்ச்சியாளர் மற்றும் ஜோதிடர்", x, H - (fy + 18 * mm), 8 if is_mobile else 9.5, False, MUTED)
    for label, ay, url, primary in [
        ("Chat on WhatsApp", 23, "https://wa.me/919176600055", True),
        ("Visit Website", 34.5, "https://timescience.org", False),
    ]:
        top = fy + ay * mm
        btn_h = 10 * mm
        c.setFillColor(WHATSAPP if primary else SURFACE)
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.8)
        c.roundRect(x, H - top - btn_h, inner, btn_h, 2 * mm, stroke=0 if primary else 1, fill=1)
        paint(c, label, W / 2, H - (top + 6.4 * mm), 10 if is_mobile else 11, True, SURFACE if primary else TEXT, "center")
        c.linkURL(url, (x, H - top - btn_h, x + inner, H - top), relative=0)

    gen = client.get("generated_on") or datetime.now().strftime("%d-%m-%Y")
    paint(c, f"உருவாக்கிய தேதி: {gen}", W / 2, 6 * mm if is_mobile else 12 * mm, 8.5 if is_mobile else 9.5, False, MUTED, "center")
    c.save()
    return buf.getvalue()


def _draw_calendar_icon(c: TamilCanvas, x: float, y_bottom: float, size: float, color: Color):
    """Minimal vector calendar icon aligned next to date ranges."""
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(0.75)
    c.roundRect(x, y_bottom, size, size * 0.88, size * 0.14, stroke=1, fill=0)
    # Header bar line
    c.line(x, y_bottom + size * 0.6, x + size, y_bottom + size * 0.6)
    # Top rings
    c.line(x + size * 0.28, y_bottom + size * 0.78, x + size * 0.28, y_bottom + size)
    c.line(x + size * 0.72, y_bottom + size * 0.78, x + size * 0.72, y_bottom + size)
    c.restoreState()


def _draw_pill_badge(c: TamilCanvas, text: str, right_x: float, y_center: float, pt: float, bg: Color, fg: Color, border: Color | None = None):
    tw = measure(text, pt, True)
    pad_x = 3.0 * mm
    h = pt + 3.0 * mm
    w = tw + 2 * pad_x
    x = right_x - w
    c.setFillColor(bg)
    if border:
        c.setStrokeColor(border)
        c.setLineWidth(0.6)
        c.roundRect(x, y_center - h / 2, w, h, h / 2, stroke=1, fill=1)
    else:
        c.roundRect(x, y_center - h / 2, w, h, h / 2, stroke=0, fill=1)
    paint(c, text, x + w / 2, y_center - pt * 0.34, pt, True, fg, "center")
    return w


def render_tamil_prediction_summary_pdf(
    items: list[dict[str, Any]],
    dba: dict[str, Any],
    kind: str,
    version: str = "mobile",
    generated_on: str | None = None,
) -> bytes:
    """Render modern mobile card UI Strong (>70%) & Moderate (>50%) alignment window summary pages."""
    register()
    is_mobile = version == "mobile"
    W, H = (MOBILE_W, MOBILE_H) if is_mobile else A4
    M = 5 * mm if is_mobile else 16 * mm
    cw = W - 2 * M
    _, title, _ = REPORT_COPY_TA.get(kind, REPORT_COPY_TA["marriage"])
    period_start = _fmt_date_ta(dba["from_date"])
    period_end = _fmt_date_ta((date.fromisoformat(dba["end_date_exclusive"]) - timedelta(days=1)).isoformat())
    research_label = f"ஆய்வுக் காலம்: {period_start} – {period_end}"
    gen_label = f"உருவாக்கிய தேதி: {generated_on or datetime.now().strftime('%d-%m-%Y')}"

    canvas_bg = rgb(248, 250, 252)      # #F8FAFC
    navy_title = rgb(30, 58, 138)       # #1E3A8A
    pill_border = rgb(203, 213, 225)    # #CBD5E1
    card_border = rgb(226, 232, 240)    # #E2E8F0
    date_slate = rgb(71, 85, 105)       # #475569
    sub_date_slate = rgb(51, 65, 85)    # #334155
    dark_title = rgb(15, 23, 42)        # #0F172A
    status_green_bg = rgb(220, 252, 231)  # #DCFCE7
    status_green_fg = rgb(21, 128, 61)    # #15803D
    status_amber_bg = rgb(254, 249, 195)  # #FEF9C3
    status_amber_fg = rgb(161, 98, 7)     # #A16207
    sub_card_green_bg = rgb(240, 253, 244)  # #F0FDF4
    sub_card_green_bar = rgb(22, 163, 74)   # #16A34A
    sub_card_amber_bg = rgb(254, 252, 232)  # #FEFCE8
    sub_card_amber_bar = rgb(212, 160, 23)  # #D4A017
    status_past_bg = rgb(241, 245, 249)     # #F1F5F9
    status_past_fg = rgb(100, 116, 139)     # #64748B
    bottom = H - (12 * mm if is_mobile else 18 * mm)

    buf = BytesIO()
    c = TamilCanvas(buf, pagesize=(W, H))

    def status_palette(horizon_raw: str, is_strong: bool):
        if horizon_raw == "Past":
            return status_past_bg, status_past_fg
        if is_strong:
            return status_green_bg, status_green_fg
        return status_amber_bg, status_amber_fg

    def new_page_header(section_label: str, accent_color: Color) -> float:
        c.setFillColor(canvas_bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        # Safe-area top padding so timestamp is never clipped
        y = 7.5 * mm if is_mobile else 14 * mm
        gen_pt = 6.8 if is_mobile else 8.2
        paint(c, gen_label, W / 2, H - y - gen_pt, gen_pt, False, MUTED, "center")
        y += gen_pt + 4.5 * mm

        t_pt = 14.5 if is_mobile else 18.5
        for line in lines_for(title, t_pt, cw, bold=True):
            paint(c, line, W / 2, H - y - t_pt * 0.85, t_pt, True, navy_title, "center")
            y += t_pt * 1.4
        y += 2.5 * mm

        # Compact centered review-period pill badge
        rp_pt = 7.4 if is_mobile else 8.8
        while rp_pt > 6.2 and measure(research_label, rp_pt, False) > cw - 8 * mm:
            rp_pt -= 0.2
        pill_w = measure(research_label, rp_pt, False) + 7 * mm
        pill_h = 6.6 * mm if is_mobile else 7.8 * mm
        px = (W - pill_w) / 2
        c.setFillColor(SURFACE)
        c.setStrokeColor(pill_border)
        c.setLineWidth(0.7)
        c.roundRect(px, H - y - pill_h, pill_w, pill_h, pill_h / 2, stroke=1, fill=1)
        paint(c, research_label, W / 2, H - (y + pill_h / 2 + rp_pt * 0.34), rp_pt, False, date_slate, "center")
        y += pill_h + 6 * mm

        # Section possibility heading (single line auto-fit)
        h_pt = 9.8 if is_mobile else 11.5
        while h_pt > 7.5 and measure(section_label, h_pt, True) > cw:
            h_pt -= 0.25
        paint(c, section_label, M, H - y - h_pt * 0.85, h_pt, True, accent_color)
        y += h_pt * 1.45 + 3 * mm
        return y

    def draw_transit_card(row: dict[str, Any], y: float, accent_color: Color, section_label: str, is_strong: bool) -> float:
        card_h = 19.5 * mm if is_mobile else 21 * mm
        if y + card_h > bottom:
            c.showPage()
            y = new_page_header(section_label, accent_color)
        _draw_card(c, H, M, y, cw, card_h, r=3.2 * mm, fill=SURFACE, border=card_border, shadow=False)

        pad_x = 4.2 * mm if is_mobile else 5.5 * mm
        lx = M + pad_x
        rx = M + cw - pad_x

        # Top row: bold kind - planet on left, status pill badge on right
        top_y = y + 6.6 * mm
        planet_ta = PLANETS_TA.get(str(row.get("planet", "")), str(row.get("planet", "")))
        kind_raw = str(row.get("kind", "Transit"))
        kind_ta = KIND_TA.get(kind_raw, kind_raw)
        title_pt = 10.2 if is_mobile else 11.2
        kind_prefix = f"{kind_ta} - "
        paint(c, kind_prefix, lx, H - top_y - 1, title_pt, True, KIND_COLORS.get(kind_raw, accent_color))
        paint(c, planet_ta, lx + measure(kind_prefix, title_pt, True), H - top_y - 1, title_pt, True, dark_title)

        horizon_raw = str(row.get("time_horizon", "Future"))
        horizon_ta = HORIZON_TA.get(horizon_raw, horizon_raw)
        if horizon_ta:
            s_bg, s_fg = status_palette(horizon_raw, is_strong)
            _draw_pill_badge(c, horizon_ta, rx, H - (top_y - 1.5), 6.6 if is_mobile else 7.6, s_bg, s_fg)

        # Bottom row: calendar icon + numeric date range
        date_y = y + 14.0 * mm
        icon_sz = 2.8 * mm if is_mobile else 3.2 * mm
        _draw_calendar_icon(c, lx, H - date_y - 0.5, icon_sz, date_slate)
        date_text = f"{_fmt_date_ta(row.get('start', ''))} → {_fmt_date_ta(row.get('end', ''))}"
        paint(c, date_text, lx + icon_sz + 2.0 * mm, H - date_y, 8.6 if is_mobile else 9.6, False, date_slate)

        return y + card_h + (3.2 * mm if is_mobile else 3.8 * mm)

    def draw_dasa_card(dasa: dict[str, Any] | None, children: list[dict[str, Any]], y: float, accent_color: Color, section_label: str, is_strong: bool) -> float:
        pad = 3.8 * mm if is_mobile else 5 * mm
        header_h = (12.5 * mm if is_mobile else 11 * mm) if dasa is not None else 0.0
        sub_h = 17.5 * mm if is_mobile else 19 * mm
        sub_gap = 2.8 * mm
        total_h = pad + header_h + (len(children) * sub_h) + (max(0, len(children) - 1) * sub_gap) + (2.5 * mm if dasa is not None and children else 0) + pad
        if y + total_h > bottom and total_h <= (bottom - 20 * mm):
            c.showPage()
            y = new_page_header(section_label, accent_color)
        _draw_card(c, H, M, y, cw, total_h, r=3.2 * mm, fill=SURFACE, border=card_border, shadow=False)

        inner_x = M + pad
        inner_r = M + cw - pad
        inner_w = cw - 2 * pad
        cy = y + pad

        if dasa is not None:
            planet_ta = PLANETS_TA.get(str(dasa.get("planet", "")), str(dasa.get("planet", "")))
            title_pt = 10.2 if is_mobile else 11.4
            kind_prefix = "திசை - "
            paint(c, kind_prefix, inner_x, H - (cy + 5.2 * mm), title_pt, True, KIND_COLORS["DBA (Dasa)"])
            paint(c, planet_ta, inner_x + measure(kind_prefix, title_pt, True), H - (cy + 5.2 * mm), title_pt, True, dark_title)
            d_range = f"{_fmt_date_ta(dasa.get('start', ''))} → {_fmt_date_ta(dasa.get('end', ''))}"
            if is_mobile:
                icon_sz = 2.6 * mm
                _draw_calendar_icon(c, inner_x, H - (cy + 10.6 * mm), icon_sz, date_slate)
                paint(c, d_range, inner_x + icon_sz + 1.8 * mm, H - (cy + 10.3 * mm), 8.0, False, date_slate)
            else:
                paint(c, d_range, inner_r, H - (cy + 5.2 * mm), 9.0, False, date_slate, "right")
            cy += header_h + (2.5 * mm if children else 0)

        sub_bg = sub_card_green_bg if is_strong else sub_card_amber_bg
        sub_bar = sub_card_green_bar if is_strong else sub_card_amber_bar
        for idx, child in enumerate(children):
            sx = inner_x + (1.5 * mm if dasa is not None else 0)
            sw = inner_w - (1.5 * mm if dasa is not None else 0)
            _draw_card(c, H, sx, cy, sw, sub_h, r=2.2 * mm, fill=sub_bg, border=None, shadow=False)
            c.setFillColor(sub_bar)
            c.roundRect(sx, H - cy - sub_h, 1.2 * mm, sub_h, 0.6 * mm, stroke=0, fill=1)

            slx = sx + 3.6 * mm
            srx = sx + sw - 3.0 * mm
            c_raw = str(child.get("kind", "DBA (Bhukthi)"))
            c_kind_ta = KIND_TA.get(c_raw, c_raw)
            c_planet_ta = PLANETS_TA.get(str(child.get("planet", "")), str(child.get("planet", "")))
            c_pt = 9.4 if is_mobile else 10.4
            c_prefix = f"{c_kind_ta} - "
            paint(c, c_prefix, slx, H - (cy + 6.4 * mm), c_pt, True, KIND_COLORS.get(c_raw, accent_color))
            paint(c, c_planet_ta, slx + measure(c_prefix, c_pt, True), H - (cy + 6.4 * mm), c_pt, True, dark_title)

            horizon_raw = str(child.get("time_horizon", "Future"))
            horizon_ta = HORIZON_TA.get(horizon_raw, horizon_raw)
            if horizon_ta:
                s_bg, s_fg = status_palette(horizon_raw, is_strong)
                _draw_pill_badge(c, horizon_ta, srx, H - (cy + 5.2 * mm), 6.4 if is_mobile else 7.4, s_bg, s_fg)

            icon_sz = 2.6 * mm if is_mobile else 3.0 * mm
            _draw_calendar_icon(c, slx, H - (cy + 13.0 * mm), icon_sz, sub_date_slate)
            c_range = f"{_fmt_date_ta(child.get('start', ''))} → {_fmt_date_ta(child.get('end', ''))}"
            paint(c, c_range, slx + icon_sz + 1.8 * mm, H - (cy + 12.6 * mm), 8.2 if is_mobile else 9.2, False, sub_date_slate)

            cy += sub_h + (sub_gap if idx < len(children) - 1 else 0)

        return y + total_h + (3.6 * mm if is_mobile else 4.5 * mm)

    def draw_rows(rows: list[dict[str, Any]], section_label: str, accent_color: Color, is_strong: bool) -> float:
        y = new_page_header(section_label, accent_color)
        if not rows:
            paint(c, "பொருந்தும் காலங்கள் இல்லை.", M, H - y - 10, 9.5 if is_mobile else 10.5, False, MUTED)
            return y + 12 * mm
        transits, dasa_groups = _group_summary_items(rows)
        sub_pt = 9.4 if is_mobile else 10.6

        if transits:
            paint(c, "கோசாரம் (Transits)", M, H - y - sub_pt * 0.85, sub_pt, True, navy_title)
            y += sub_pt * 1.45 + 2.8 * mm
            for row in transits:
                y = draw_transit_card(row, y, accent_color, section_label, is_strong)
            y += 3.5 * mm

        if dasa_groups:
            if y + 24 * mm > bottom:
                c.showPage()
                y = new_page_header(section_label, accent_color)
            paint(c, "திசை - புத்தி - அந்தரம்", M, H - y - sub_pt * 0.85, sub_pt, True, navy_title)
            y += sub_pt * 1.45 + 2.8 * mm
            for dasa, children in dasa_groups:
                y = draw_dasa_card(dasa, children, y, accent_color, section_label, is_strong)
        return y

    green_items = [r for r in items if r.get("tick_color") == "#16A34A"]
    orange_items = [r for r in items if r.get("tick_color") != "#16A34A"]

    draw_rows(green_items, "வலுவான வாய்ப்பு காலங்கள் (>70%)", STRONG_COLOR, True)
    c.showPage()
    end_y = draw_rows(orange_items, "மிதமான வாய்ப்பு காலங்கள் (>50%)", MOD_COLOR, False)

    # Disclaimer card placed cleanly below the last card (or on a new page if full)
    disclaimer_text = (
        "பொறுப்புத் துறப்பு: இந்த அறிக்கை ஜோதிடக் கணக்கீடுகளின் அடிப்படையில் வழிகாட்டுதலுக்காக மட்டுமே "
        "வழங்கப்படுகிறது. இதன் துல்லியம் வழங்கப்பட்ட பிறந்த தேதி, நேரம், இடம் மற்றும் நேர மண்டலத்தின் "
        "துல்லியத்தைப் பொறுத்தது. இது உறுதியான கணிப்பு அல்லது தொழில்முறை, மருத்துவ, சட்ட ஆலோசனை அல்ல."
    )
    d_pt = 6.9 if is_mobile else 8.0
    d_lines = lines_for(disclaimer_text, d_pt, cw - 7 * mm, bold=False)
    d_h = len(d_lines) * (d_pt * 1.48) + 6 * mm
    card_y = end_y + 4 * mm
    if card_y + d_h > bottom:
        c.showPage()
        c.setFillColor(canvas_bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        card_y = 14 * mm
    _draw_card(c, H, M, card_y, cw, d_h, r=2.2 * mm, fill=INFO_BG, border=INFO_BORDER, shadow=False)
    dy = card_y + 3.2 * mm + d_pt * 0.85
    for line in d_lines:
        paint(c, line, M + 3.5 * mm, H - dy, d_pt, False, date_slate)
        dy += d_pt * 1.48
    c.save()
    return buf.getvalue()


def render_tamil_prediction_faq_pdf(
    faqs: list[dict[str, str]],
    kind: str,
    version: str = "mobile",
) -> bytes:
    """Render 'How to Read Your Summary (FAQ)' page immediately after Tamil summary pages."""
    register()
    is_mobile = version == "mobile"
    W, H = (MOBILE_W, MOBILE_H) if is_mobile else A4
    M = 6.5 * mm if is_mobile else 16 * mm
    cw = W - 2 * M
    bottom = H - (10 * mm if is_mobile else 16 * mm)

    canvas_bg = rgb(248, 250, 252)
    title_navy = rgb(15, 23, 42)
    body_slate = rgb(51, 65, 85)
    card_border = rgb(226, 232, 240)
    strong_pill_bg = rgb(220, 252, 231)
    strong_pill_fg = rgb(21, 128, 61)
    mod_pill_bg = rgb(254, 243, 199)
    mod_pill_fg = rgb(161, 98, 7)

    buf = BytesIO()
    c = TamilCanvas(buf, pagesize=(W, H))

    title_pt = 11.2 if is_mobile else 15.0
    sub_pt = 7.4 if is_mobile else 9.0
    q_pt = 8.1 if is_mobile else 10.0
    a_pt = 7.3 if is_mobile else 9.1
    legend_pt = 6.8 if is_mobile else 8.4

    def start_page(continued: bool = False) -> float:
        c.setFillColor(canvas_bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        y = 10 * mm if is_mobile else 16 * mm
        heading = "சுருக்கப் பக்கத்தைப் புரிந்துகொள்ள" if not continued else "சுருக்கப் பக்கத்தைப் புரிந்துகொள்ள (தொடர்ச்சி)"
        paint(c, heading, M, H - y - title_pt * 0.85, title_pt, True, ACCENT)
        y += title_pt * 1.45
        if not continued:
            sub = "அடிக்கடி கேட்கப்படும் கேள்விகள் (FAQ)"
            paint(c, sub, M, H - y - sub_pt * 0.85, sub_pt, False, MUTED)
            y += sub_pt * 1.65

            # Compact color legend bar matching the Summary pages
            leg_h = 11.5 * mm if is_mobile else 10.5 * mm
            _draw_card(c, H, M, y, cw, leg_h, r=2.2 * mm, fill=SURFACE, border=card_border, shadow=False)
            if is_mobile:
                # Stack two legend pills neatly on narrow mobile width
                c.setFillColor(STRONG_COLOR)
                c.circle(M + 4.2 * mm, H - (y + 3.4 * mm), 1.3 * mm, stroke=0, fill=1)
                paint(c, "பச்சை: வலுவான வாய்ப்பு (>70%)", M + 7.2 * mm, H - (y + 4.4 * mm), legend_pt, True, strong_pill_fg)
                c.setFillColor(MOD_COLOR)
                c.circle(M + 4.2 * mm, H - (y + 8.0 * mm), 1.3 * mm, stroke=0, fill=1)
                paint(c, "மஞ்சள்/ஆரஞ்சு: மிதமான வாய்ப்பு (>50%)", M + 7.2 * mm, H - (y + 9.0 * mm), legend_pt, True, mod_pill_fg)
            else:
                cy = y + leg_h * 0.5
                c.setFillColor(STRONG_COLOR)
                c.circle(M + 5 * mm, H - cy, 1.5 * mm, stroke=0, fill=1)
                paint(c, "பச்சை: வலுவான வாய்ப்பு (>70%)", M + 8.5 * mm, H - cy - legend_pt * 0.32, legend_pt, True, strong_pill_fg)
                x2 = M + cw * 0.49
                c.setFillColor(MOD_COLOR)
                c.circle(x2, H - cy, 1.5 * mm, stroke=0, fill=1)
                paint(c, "மஞ்சள்/ஆரஞ்சு: மிதமான வாய்ப்பு (>50%)", x2 + 3.5 * mm, H - cy - legend_pt * 0.32, legend_pt, True, mod_pill_fg)
            y += leg_h + (4 * mm if is_mobile else 5 * mm)
        else:
            y += 2.5 * mm
        return y

    y = start_page(continued=False)
    pad_x = 3.5 * mm if is_mobile else 5 * mm
    pad_y = 3.0 * mm if is_mobile else 4.0 * mm
    gap = 2.6 * mm if is_mobile else 3.4 * mm
    inner_w = cw - 2 * pad_x

    for idx, item in enumerate(faqs, start=1):
        q_text = f"{idx}. {item['question']}"
        a_text = item["answer"]
        q_lines = lines_for(q_text, q_pt, inner_w, bold=True)
        a_lines = lines_for(a_text, a_pt, inner_w, bold=False)
        q_lh = q_pt * 1.42
        a_lh = a_pt * 1.48
        card_h = pad_y * 2 + len(q_lines) * q_lh + 1.6 * mm + len(a_lines) * a_lh
        if y + card_h > bottom:
            c.showPage()
            y = start_page(continued=True)
        _draw_card(c, H, M, y, cw, card_h, r=2.6 * mm, fill=SURFACE, border=card_border, shadow=False)
        cy = y + pad_y + q_pt * 0.85
        for line in q_lines:
            paint(c, line, M + pad_x, H - cy, q_pt, True, title_navy)
            cy += q_lh
        cy += 1.2 * mm
        for line in a_lines:
            paint(c, line, M + pad_x, H - cy, a_pt, False, body_slate)
            cy += a_lh
        y += card_h + gap

    c.save()
    return buf.getvalue()


ANALYSIS_TITLE_TA = {
    "marriage": "Prospect of Marriage - பகுப்பாய்வு",
    "child-birth": "Child Birth Prediction - பகுப்பாய்வு",
    "property-guidance": "Property Guidance - பகுப்பாய்வு",
}

CATEGORY_TA = {
    "location": "இருப்பு",
    "cuspal_interlink": "பாவத்தொடர்பு",
}

LEVEL_TA = {
    "Dasa": "திசை",
    "Bhukthi": "புத்தி",
    "Antara": "அந்தரம்",
}


def render_tamil_prediction_analysis_pdf(
    sections: list[dict[str, Any]],
    dba: dict[str, Any],
    kind: str,
    version: str = "mobile",
) -> bytes:
    """Render Tamil astrologer-reference analysis pages from calculate_prediction_core()['sections']."""
    register()
    is_mobile = version == "mobile"
    W, H = (MOBILE_W, MOBILE_H) if is_mobile else A4
    M = 6 * mm if is_mobile else 16 * mm
    cw = W - 2 * M
    title = ANALYSIS_TITLE_TA.get(kind, "பகுப்பாய்வு")
    period_start = _fmt_date_ta(dba["from_date"])
    period_end = _fmt_date_ta((date.fromisoformat(dba["end_date_exclusive"]) - timedelta(days=1)).isoformat())
    bottom = H - (12 * mm if is_mobile else 16 * mm)

    buf = BytesIO()
    c = TamilCanvas(buf, pagesize=(W, H))

    def start_page(show_title: bool = False) -> float:
        c.setFillColor(SURFACE)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        yy = 11 * mm if is_mobile else 16 * mm
        if show_title:
            t_pt = 13 if is_mobile else 16
            for line in lines_for(title, t_pt, cw, bold=True):
                paint(c, line, W / 2, H - yy - t_pt * 0.85, t_pt, True, ACCENT, "center")
                yy += t_pt * 1.45
            yy += 2.5 * mm
            ref_pt = 7.8 if is_mobile else 9
            for line in lines_for("ஜோதிடர் குறிப்புக்காக. வாடிக்கையாளர்கள் இப்பகுதியைத் தவிர்க்கலாம்.", ref_pt, cw, bold=False):
                paint(c, line, M, H - yy - ref_pt * 0.85, ref_pt, False, MUTED)
                yy += ref_pt * 1.4
            yy += 2 * mm
            box_h = 8.5 * mm if is_mobile else 9.5 * mm
            _draw_card(c, H, M, yy, cw, box_h, r=1.5 * mm, fill=INFO_BG, border=INFO_BORDER, shadow=False)
            paint(c, f"கணிப்புக் காலம்: {period_start} முதல் {period_end} வரை", W / 2, H - (yy + box_h / 2 + 2.6), 7.8 if is_mobile else 9, True, ACCENT, "center")
            yy += box_h + 6 * mm
        return yy

    y = start_page(show_title=True)

    def ensure_space(need: float):
        nonlocal y
        if y + need > bottom:
            c.showPage()
            y = start_page(show_title=False)

    def draw_table_rows(rows: list[dict[str, Any]], heading: str):
        nonlocal y
        ensure_space(16 * mm)
        paint(c, heading, M, H - y - 8, 8.2 if is_mobile else 9.2, True, TEXT)
        y += 5.5 * mm
        if not rows:
            paint(c, "காலங்கள் இல்லை.", M + 2 * mm, H - y - 7.5, 7.6 if is_mobile else 8.5, False, MUTED)
            y += 6 * mm
            return
        row_h = 7.0 * mm if is_mobile else 7.6 * mm
        col1 = M + 2.5 * mm
        col2 = M + cw * 0.30
        col3 = M + cw * 0.65
        h_pt = 7.6 if is_mobile else 8.4
        b_pt = 7.6 if is_mobile else 8.4
        divider_col = rgb(226, 232, 240)

        def draw_thead():
            nonlocal y
            c.setFillColor(INFO_BG)
            c.rect(M, H - y - row_h, cw, row_h, stroke=0, fill=1)
            paint(c, "கிரகம்", col1, H - (y + row_h * 0.68), h_pt, True, ACCENT)
            paint(c, "முதல்", col2, H - (y + row_h * 0.68), h_pt, True, ACCENT)
            paint(c, "வரை", col3, H - (y + row_h * 0.68), h_pt, True, ACCENT)
            y += row_h

        draw_thead()
        for idx, row in enumerate(rows):
            if y + row_h > bottom:
                c.showPage()
                y = start_page(show_title=False)
                draw_thead()
            c.setFillColor(SURFACE if idx % 2 == 0 else rgb(248, 250, 252))
            c.rect(M, H - y - row_h, cw, row_h, stroke=0, fill=1)
            planet_raw = str(row.get("planet_name") or row.get("planet") or "")
            planet_ta = PLANETS_TA.get(planet_raw, planet_raw)
            paint(c, planet_ta, col1, H - (y + row_h * 0.68), b_pt, True, TEXT)
            paint(c, _fmt_date_ta(row.get("start", "")), col2, H - (y + row_h * 0.68), b_pt, False, TEXT)
            paint(c, _fmt_date_ta(row.get("end", "")), col3, H - (y + row_h * 0.68), b_pt, False, TEXT)
            c.setStrokeColor(divider_col)
            c.setLineWidth(0.4)
            c.line(M, H - y - row_h, M + cw, H - y - row_h)
            y += row_h
        y += 3.5 * mm

    def draw_dba_nodes(nodes: list[dict[str, Any]], depth: int = 0):
        nonlocal y
        line_h = 6.2 * mm if is_mobile else 6.8 * mm
        pt = 7.8 if is_mobile else 8.8
        for node in nodes:
            if depth == 0:
                y += 1.5 * mm
            ensure_space(line_h + 1.5 * mm)
            indent = M + (depth * 4.5 * mm)
            planet_raw = str(node.get("planet", ""))
            planet_ta = PLANETS_TA.get(planet_raw, planet_raw)
            level_raw = str(node.get("level", ""))
            level_ta = LEVEL_TA.get(level_raw, level_raw)
            level_prefix = f"{level_ta} - "
            level_color = LEVEL_COLORS.get(level_raw, ACCENT)
            rest = planet_ta
            if node.get("show_dates") and node.get("start") and node.get("end"):
                rest += f"  :  {_fmt_date_ta(node['start'])} – {_fmt_date_ta(node['end'])}"
            if depth > 0:
                c.setStrokeColor(rgb(203, 213, 225))
                c.setLineWidth(0.6)
                c.line(indent - 2.2 * mm, H - y, indent - 2.2 * mm, H - y - line_h)
            text_y = H - (y + line_h * 0.7)
            paint(c, level_prefix, indent, text_y, pt, True, level_color)
            paint(c, rest, indent + measure(level_prefix, pt, True), text_y, pt, depth == 0, TEXT)
            y += line_h
            children = node.get("children") or node.get("bhuktis") or node.get("antaras") or []
            if children:
                draw_dba_nodes(children, depth + 1)

    for sec in sections:
        bhava = sec.get("bhava")
        is_primary = sec.get("title") == "Primary Significator"
        sec_title_ta = f"பாவம் {bhava} — {'முதன்மை குறிப்பான்' if is_primary else 'துணை குறிப்பான்'}"
        ensure_space(20 * mm)
        s_pt = 11.2 if is_mobile else 12.8
        c.setFillColor(ACCENT)
        c.roundRect(M, H - y - 5.2 * mm, 1.6 * mm, 5.2 * mm, 0.8 * mm, stroke=0, fill=1)
        paint(c, sec_title_ta, M + 3.5 * mm, H - y - s_pt * 0.85, s_pt, True, ACCENT)
        y += s_pt * 1.45 + 1 * mm
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.7)
        c.line(M, H - y, M + cw, H - y)
        y += 4 * mm

        for cat in sec.get("categories") or []:
            cat_ta = CATEGORY_TA.get(cat.get("category", ""), cat.get("label", ""))
            planets = [PLANETS_TA.get(p, p) for p in (cat.get("planets") or [])]
            ensure_space(16 * mm)
            pill_h = 7 * mm if is_mobile else 8 * mm
            pill_bg = STRONG_BG if is_primary else MOD_BG
            pill_fg = STRONG_COLOR if is_primary else MOD_COLOR
            _draw_card(c, H, M, y, cw, pill_h, r=1.5 * mm, fill=pill_bg, border=BORDER, shadow=False)
            paint(c, f"{cat_ta}: {', '.join(planets) if planets else 'இல்லை'}", M + 3 * mm, H - (y + pill_h * 0.68), 8.6 if is_mobile else 9.6, True, pill_fg)
            y += pill_h + 4 * mm

            transit = cat.get("transit") or {}
            paint(c, "கோசாரம்", M, H - y - 8, 8.8 if is_mobile else 9.8, True, ACCENT)
            y += 5.5 * mm
            draw_table_rows(transit.get("slow_moving") or [], "மெதுவாக நகரும் கிரகங்கள்")
            draw_table_rows(transit.get("other") or [], "பிற கிரகங்கள்")

            dba_tree = cat.get("dba") or []
            if dba_tree:
                ensure_space(14 * mm)
                paint(c, "திசை - புத்தி - அந்தரம்", M, H - y - 8, 8.8 if is_mobile else 9.8, True, ACCENT)
                y += 5.5 * mm
                draw_dba_nodes(dba_tree, 0)
                y += 3 * mm
            y += 2 * mm
        y += 5 * mm

    c.save()
    return buf.getvalue()
