"""Mobile-size annual prediction report body; the shared branded cover is added by the API."""
from collections.abc import Callable
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from services.annual_report_service import ANNUAL_TOPICS, Interval, favorable_only_periods

PAGE_SIZE = (270, 567)
MARGIN_X = 13
WIDTH = PAGE_SIZE[0] - 2 * MARGIN_X
INK = colors.HexColor("#0F172A")
MUTED = colors.HexColor("#64748B")
BLUE = colors.HexColor("#1D4ED8")
PALE_BLUE = colors.HexColor("#EFF6FF")
RULE = colors.HexColor("#CBD5E1")

TITLE = ParagraphStyle("Annual mobile title", fontName="Helvetica-Bold", fontSize=14, leading=17, textColor=INK, spaceAfter=3)
SUBTITLE = ParagraphStyle("Annual mobile subtitle", fontName="Helvetica", fontSize=7.5, leading=9, textColor=MUTED, spaceAfter=7)
SECTION = ParagraphStyle("Annual mobile section", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=BLUE, spaceBefore=6, spaceAfter=4)
SMALL = ParagraphStyle("Annual mobile small", fontName="Helvetica", fontSize=7.2, leading=8.8, textColor=INK)
MONTH = ParagraphStyle("Annual mobile month", fontName="Helvetica-Bold", fontSize=10, leading=12, textColor=BLUE, spaceAfter=5)
DATE_FROM = ParagraphStyle("Annual mobile from date", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=BLUE)
DATE_UNTIL = ParagraphStyle("Annual mobile until date", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=colors.HexColor("#475569"))
THEME = ParagraphStyle("Annual mobile calendar theme", fontName="Helvetica-Bold", fontSize=8.2, leading=10, textColor=INK)


def _calendar_theme_rows(item: dict[str, object], width: float) -> list[Table]:
    themes: dict[str, dict[str, object]] = {}

    def add_theme(label: object, timing: str, kind: str) -> None:
        text = " ".join(str(label).split())
        if not text:
            return
        key = text.casefold()
        entry = themes.setdefault(key, {"label": text, "dates": [], "seen": set()})
        seen = entry["seen"]
        date_key = (timing, kind)
        if date_key not in seen:
            entry["dates"].append((timing, kind))
            seen.add(date_key)

    all_month_labels = item.get("allMonthLabels")
    if not isinstance(all_month_labels, list):
        all_month_labels = [item.get("allMonth")] if item.get("allMonth") else []
    for label in all_month_labels:
        add_theme(label, "All month", "all")

    for window in item.get("partialWindows") or []:
        labels = window.get("labels")
        if not isinstance(labels, list):
            labels = [window.get("label", "")]
        timing = str(window.get("dateLabel", "")).strip()
        kind = str(window.get("type", ""))
        for label in labels:
            add_theme(label, timing, kind)

    rows = []
    for entry in themes.values():
        date_cells = []
        for timing, kind in entry["dates"]:
            style = DATE_UNTIL if kind == "until" else DATE_FROM
            badge = Table([[Paragraph(escape(timing), style)]], style=TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF") if kind != "until" else colors.HexColor("#F1F5F9")),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]))
            date_cells.append(badge)
        date_rows = []
        for offset in range(0, len(date_cells), 2):
            pair = date_cells[offset:offset + 2]
            if len(pair) == 1:
                pair.append("")
            date_rows.append(pair)
        date_grid = Table(date_rows or [[""]], colWidths=[(width - 86) / 2] * 2, hAlign="RIGHT", style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        rows.append(Table([[Paragraph(escape(str(entry["label"])), THEME), date_grid]], colWidths=[86, width - 86], hAlign="LEFT", style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ])))
    return rows


def _month_card(favorable: dict[str, object], not_favorable: dict[str, object]) -> Table:
    month_name = str(favorable.get("month", ""))
    card_width = WIDTH
    inner_width = card_width - 18
    content = [Paragraph(escape(month_name), MONTH)]
    content.append(Paragraph("Favorable period", SECTION))
    favorable_rows = _calendar_theme_rows(favorable, inner_width)
    content.extend(favorable_rows or [Paragraph("No favorable windows", SMALL)])
    content.append(Paragraph("Not favorable period", SECTION))
    not_favorable_rows = _calendar_theme_rows(not_favorable, inner_width)
    content.extend(not_favorable_rows or [Paragraph("No not-favorable windows", SMALL)])
    return Table([[content]], colWidths=[card_width], hAlign="LEFT", style=TableStyle([
        ("NOSPLIT", (0, 0), (-1, -1)),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.6, RULE),
        ("LINEBEFORE", (0, 0), (0, -1), 2, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))


def _calendar_table(
    year: int, favorable_months: list[dict[str, object]], not_favorable_months: list[dict[str, object]],
) -> LongTable:
    del year  # Month length is intentionally omitted in the mobile card layout.
    rows = [[_month_card(favorable, not_favorable)] for favorable, not_favorable in zip(favorable_months, not_favorable_months)]
    return LongTable(rows, colWidths=[WIDTH], repeatRows=0, hAlign="LEFT", style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))


def _period_cards(rows: list[str]) -> Table:
    if not rows:
        rows = ["No matching periods in the selected year."]
    cells = [[Paragraph(row, SMALL)] for row in rows]
    return LongTable(cells, colWidths=[WIDTH], hAlign="LEFT", style=TableStyle([
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, PALE_BLUE]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.35, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))


def _stamp(local_time: Callable[[float], object], value: float) -> str:
    return local_time(value).strftime("%d %b %Y<br/>%H:%M")


def render_annual_report_mobile(
    year: int,
    name: str,
    bhavas: dict[int, list[Interval]],
    transit_rows: list[tuple[int, str, float, float]],
    dba_bhavas: dict[int, list[Interval]],
    dba_rows: list[tuple[int, str, str, str, float, float]],
    dba_cuspal_bhavas: dict[int, list[Interval]],
    local_time: Callable[[float], object],
    monthly_calendar: list[dict[str, object]],
    not_favorable_calendar: list[dict[str, object]],
) -> bytes:
    title = f"Annual Prediction Report - {year}"
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=PAGE_SIZE, title=title,
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=33, bottomMargin=27,
    )
    story = [
        Paragraph(str(year), TITLE),
        Paragraph(f"{escape(name)} · {year} · Local dates", SUBTITLE),
        Paragraph("Each month lists favorable periods first, followed by not-favorable periods. Not-favorable periods use the previous bhava; bhava 1 wraps to bhava 12.", SUBTITLE),
        _calendar_table(year, monthly_calendar, not_favorable_calendar),
        PageBreak(),
        Paragraph("Planetary Transits by Bhava", TITLE),
        Paragraph("Transit dates are shown in the saved chart’s local time.", SUBTITLE),
    ]
    transit_details = [
        f"<b>Bhava {house} · {escape(planet)}</b><br/>{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
        for house, planet, start, end in transit_rows
        if house in {bhava for _, _, _, indicators in ANNUAL_TOPICS for _, favorable, _ in indicators for bhava in favorable}
    ]
    story.append(_period_cards(transit_details))
    story.extend([
        PageBreak(),
        Paragraph("DBA Location Periods", TITLE),
        Paragraph("Bhukthi, Antara and Sukshama lords linked to their natal bhava locations.", SUBTITLE),
    ])
    dba_details = [
        f"<b>Bhava {house} · {escape(dasa)} / {escape(level)} — {escape(planet)}</b><br/>"
        f"{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
        for house, dasa, level, planet, start, end in sorted(dba_rows, key=lambda row: (row[4], row[0], row[2], row[3]))
        if house in {bhava for _, _, _, indicators in ANNUAL_TOPICS for _, favorable, _ in indicators for bhava in favorable}
    ]
    story.append(_period_cards(dba_details))
    story.extend([
        PageBreak(),
        Paragraph("DBA Cuspal Interlinks", TITLE),
        Paragraph("Bhukthi, Antara and Sukshama lords linked through natal cuspal interlinks.", SUBTITLE),
    ])
    cuspal_details = [
        f"<b>Bhava {house}</b><br/>{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
        for house, periods in sorted(dba_cuspal_bhavas.items())
        for start, end in periods
        if house in {bhava for _, _, _, indicators in ANNUAL_TOPICS for _, favorable, _ in indicators for bhava in favorable}
    ]
    story.append(_period_cards(cuspal_details))

    for heading, table_label, description, indicators in ANNUAL_TOPICS:
        story.extend([PageBreak(), Paragraph(escape(heading), TITLE), Paragraph(escape(description), SUBTITLE)])
        for subheading, favorable, _ in indicators:
            label = f"{subheading} outlook" if subheading else table_label
            if label:
                story.append(Paragraph(escape(label), SECTION))
            topic_transits = [
                f"<b>Bhava {house} · {escape(planet)}</b><br/>{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
                for house, planet, start, end in transit_rows if house in favorable
            ]
            story.append(_period_cards(topic_transits))
            location_periods = favorable_only_periods(dba_bhavas, favorable)
            story.append(Paragraph("DBA Outlook", SECTION))
            story.append(_period_cards([
                f"<b>{escape(status)}</b><br/>{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
                for status, start, end in location_periods
            ]))
            cuspal_periods = favorable_only_periods(dba_cuspal_bhavas, favorable)
            story.append(Paragraph("DBA Cuspal Interlink Outlook", SECTION))
            story.append(_period_cards([
                f"<b>{escape(status)}</b><br/>{_stamp(local_time, start)}  →  {_stamp(local_time, end)}"
                for status, start, end in cuspal_periods
            ]))

    def draw_page(canvas, doc):
        width, height = doc.pagesize
        canvas.setStrokeColor(RULE)
        canvas.line(MARGIN_X, height - 24, width - MARGIN_X, height - 24)
        canvas.setFillColor(BLUE)
        canvas.setFont("Helvetica-Bold", 7)
        canvas.drawString(MARGIN_X, height - 17, title)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(width - MARGIN_X, 13, str(doc.page + 1))

    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return buffer.getvalue()
