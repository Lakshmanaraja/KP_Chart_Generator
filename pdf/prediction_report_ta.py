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
        "திருமணக் காலம் & வாழ்க்கைத்துணை",
        "Prospect of Marriage",
        "முக்கிய காலங்கள் மற்றும் வாழ்க்கைத்துணை குறித்த வழிகாட்டுதல்",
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

    # Card 2: Client metadata
    rows = [
        ("பிறந்த தேதி", client.get("date_of_birth")),
        ("பிறந்த நேரம்", client.get("time_of_birth")),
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


def render_tamil_prediction_summary_pdf(
    items: list[dict[str, Any]],
    dba: dict[str, Any],
    kind: str,
    version: str = "mobile",
) -> bytes:
    """Render clean Tamil Strong (>70%) & Moderate (>50%) alignment window summary pages."""
    register()
    is_mobile = version == "mobile"
    W, H = (MOBILE_W, MOBILE_H) if is_mobile else A4
    M = 6 * mm if is_mobile else 16 * mm
    cw = W - 2 * M
    _, title, _ = REPORT_COPY_TA.get(kind, REPORT_COPY_TA["marriage"])
    period_start = _fmt_date_ta(dba["from_date"])
    period_end = _fmt_date_ta((date.fromisoformat(dba["end_date_exclusive"]) - timedelta(days=1)).isoformat())
    research_label = f"ஆய்வுக் காலம்: {period_start} முதல் {period_end} வரை"

    buf = BytesIO()
    c = TamilCanvas(buf, pagesize=(W, H))

    def new_page_header(section_label: str, accent_color: Color) -> float:
        c.setFillColor(SURFACE)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        y = 11 * mm if is_mobile else 16 * mm
        t_pt = 14 if is_mobile else 18
        for line in lines_for(title, t_pt, cw, bold=True):
            paint(c, line, W / 2, H - y - t_pt * 0.85, t_pt, True, ACCENT, "center")
            y += t_pt * 1.45
        y += 3.5 * mm
        box_h = 9.5 * mm if is_mobile else 10.5 * mm
        _draw_card(c, H, M, y, cw, box_h, r=1.5 * mm, fill=INFO_BG, border=INFO_BORDER, shadow=False)
        rp_pt = 8.2 if is_mobile else 9.5
        while rp_pt > 6.8 and measure(research_label, rp_pt, True) > cw - 6 * mm:
            rp_pt -= 0.25
        paint(c, research_label, W / 2, H - (y + box_h / 2 + rp_pt * 0.35), rp_pt, True, ACCENT, "center")
        y += box_h + 6 * mm
        h_pt = 9.8 if is_mobile else 11.5
        while h_pt > 7.5 and measure(section_label, h_pt, True) > cw:
            h_pt -= 0.25
        paint(c, section_label, M, H - y - h_pt * 0.85, h_pt, True, accent_color)
        y += h_pt * 1.4 + 4 * mm
        return y

    def draw_single_row(row: dict[str, Any], y: float, accent_color: Color, section_label: str, indent: float = 0.0, is_child: bool = False) -> float:
        bottom = H - (12 * mm if is_mobile else 18 * mm)
        divider_color = rgb(226, 232, 240)
        past_color = rgb(71, 85, 105)
        dark_color = rgb(15, 23, 42)
        detail_dark = rgb(30, 41, 59)
        arrow_color = rgb(51, 65, 85)

        is_dasa = row.get("kind") == "DBA (Dasa)"
        date_size = (11.2 if is_mobile else 12.6) if not is_dasa else (10.6 if is_mobile else 12.0)
        detail_size = (9.4 if is_mobile else 10.2) if not is_dasa else (9.0 if is_mobile else 9.8)
        row_h = date_size + detail_size + (25 if is_mobile else 28)
        if y + row_h > bottom:
            c.showPage()
            y = new_page_header(section_label, accent_color)

        rx = M + indent
        date_baseline = H - (y + date_size + 3)
        c.setStrokeColor(accent_color)
        c.setLineWidth(1.9)
        ty = date_baseline + date_size * 0.25
        c.line(rx, ty + 2.2, rx + 2.5, ty)
        c.line(rx + 2.5, ty, rx + 7.2, ty + 5.4)

        horizon_raw = str(row.get("time_horizon", "Future"))
        date_col = past_color if horizon_raw == "Past" else dark_color
        start_label = _fmt_date_ta(row.get("start", ""))
        end_label = _fmt_date_ta(row.get("end", ""))
        date_x = rx + 12.5
        paint(c, start_label, date_x, date_baseline, date_size, True, date_col)
        start_w = measure(start_label, date_size, True)
        arrow_start = date_x + start_w + 5
        arrow_y = date_baseline + date_size * 0.35
        c.setStrokeColor(arrow_color)
        c.setLineWidth(0.9)
        c.line(arrow_start, arrow_y, arrow_start + 8, arrow_y)
        c.line(arrow_start + 5.5, arrow_y + 2.5, arrow_start + 8, arrow_y)
        c.line(arrow_start + 5.5, arrow_y - 2.5, arrow_start + 8, arrow_y)
        paint(c, end_label, arrow_start + 12, date_baseline, date_size, True, date_col)

        detail_y = H - (y + row_h - 8.5)
        planet_raw = str(row.get("planet", ""))
        planet_ta = PLANETS_TA.get(planet_raw, planet_raw)
        kind_raw = str(row.get("kind", ""))
        kind_ta = KIND_TA.get(kind_raw, kind_raw)
        kind_prefix = f"{kind_ta} - "
        kind_color = KIND_COLORS.get(kind_raw, detail_dark)
        paint(c, kind_prefix, rx, detail_y, detail_size, True, kind_color)
        paint(c, planet_ta, rx + measure(kind_prefix, detail_size, True), detail_y, detail_size, True, dark_color)

        if not is_dasa:
            horizon_ta = HORIZON_TA.get(horizon_raw, horizon_raw)
            if horizon_ta:
                paint(c, horizon_ta, M + cw, detail_y, 7.6 if is_mobile else 8.4, False, MUTED, "right")

        div_y = H - (y + row_h)
        c.setStrokeColor(divider_color)
        c.setLineWidth(0.5)
        c.line(rx, div_y, M + cw, div_y)
        return y + row_h + (2.6 * mm if is_child else 3.6 * mm)

    def draw_rows(rows: list[dict[str, Any]], section_label: str, accent_color: Color):
        y = new_page_header(section_label, accent_color)
        if not rows:
            paint(c, "பொருந்தும் காலங்கள் இல்லை.", M, H - y - 10, 9.5 if is_mobile else 10.5, False, MUTED)
            return
        bottom = H - (12 * mm if is_mobile else 18 * mm)
        transits, dasa_groups = _group_summary_items(rows)
        sub_pt = 9.8 if is_mobile else 11.0

        if transits:
            paint(c, "கோசாரம் (Transits)", M, H - y - sub_pt * 0.85, sub_pt, True, ACCENT)
            y += sub_pt * 1.45 + 3 * mm
            for row in transits:
                y = draw_single_row(row, y, accent_color, section_label)
            y += 5 * mm

        if dasa_groups:
            if y + 18 * mm > bottom:
                c.showPage()
                y = new_page_header(section_label, accent_color)
            paint(c, "திசை - புத்தி - அந்தரம்", M, H - y - sub_pt * 0.85, sub_pt, True, ACCENT)
            y += sub_pt * 1.45 + 3 * mm
            for dasa, children in dasa_groups:
                if dasa is not None:
                    y = draw_single_row(dasa, y, accent_color, section_label)
                for child in children:
                    y = draw_single_row(child, y, accent_color, section_label, indent=5 * mm if dasa is not None else 0.0, is_child=dasa is not None)
                y += 3.5 * mm

    green_items = [r for r in items if r.get("tick_color") == "#16A34A"]
    orange_items = [r for r in items if r.get("tick_color") != "#16A34A"]

    draw_rows(green_items, "வலுவான வாய்ப்பு காலங்கள் (>70%)", STRONG_COLOR)
    c.showPage()
    draw_rows(orange_items, "மிதமான வாய்ப்பு காலங்கள் (>50%)", MOD_COLOR)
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
