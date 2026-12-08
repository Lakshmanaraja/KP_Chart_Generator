"""Mobile-size annual prediction report body; the shared branded cover is added by the API."""
from collections.abc import Callable
from calendar import monthrange
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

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
SMALL_BOLD = ParagraphStyle("Annual mobile small bold", fontName="Helvetica-Bold", fontSize=7.2, leading=8.8, textColor=INK)
MONTH = ParagraphStyle("Annual mobile month", fontName="Helvetica-Bold", fontSize=7.4, leading=9, textColor=BLUE)


def _join_labels(value: object) -> str:
    if isinstance(value, list):
        labels = [str(label).strip() for label in value if str(label).strip()]
        return "  ·  ".join(escape(label) for label in labels)
    return escape(str(value or ""))


def _calendar_table(year: int, months: list[dict[str, object]]) -> Table:
    rows = []
    for month_number, item in enumerate(months, start=1):
        month_name = str(item.get("month", ""))
        day_count = monthrange(year, month_number)[1]
        all_month_labels = item.get("allMonthLabels")
        if not isinstance(all_month_labels, list):
            all_month_labels = [item.get("allMonth")] if item.get("allMonth") else []
        details = []
        if all_month_labels:
            details.append(Paragraph(
                f'<font color="#1D4ED8"><b>ALL MONTH</b></font>  {_join_labels(all_month_labels)}',
                SMALL,
            ))
        for window in item.get("partialWindows") or []:
            labels = window.get("labels")
            if not isinstance(labels, list):
                labels = [window.get("label", "")]
            details.append(Paragraph(
                f'<font color="#1D4ED8"><b>{escape(str(window.get("dateLabel", "")))}</b></font>'
                f'  {_join_labels(labels)}',
                SMALL,
            ))
        if not details:
            details.append(Paragraph("No favorable windows", SMALL))
        rows.append([
            Paragraph(f'{escape(month_name)}<br/><font size="6" color="#64748B">{day_count} DAYS</font>', MONTH),
            details,
        ])
    month_col_width = 60
    return LongTable(rows, colWidths=(month_col_width, WIDTH - month_col_width), repeatRows=0, hAlign="LEFT", style=TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), PALE_BLUE),
        ("TEXTCOLOR", (0, 0), (0, -1), BLUE),
        ("LINEBELOW", (0, 0), (-1, -1), 0.45, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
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
) -> bytes:
    title = f"Annual Prediction Report - {year}"
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=PAGE_SIZE, title=title,
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=33, bottomMargin=27,
    )
    story = [
        Paragraph("Favorable Periods Calendar", TITLE),
        Paragraph(f"{escape(name)} · {year} · Local dates", SUBTITLE),
        _calendar_table(year, monthly_calendar),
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
