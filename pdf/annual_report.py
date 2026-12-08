"""Render the annual transit table and topic periods as a paginated PDF."""

from collections.abc import Callable
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from services.annual_report_service import (
    ANNUAL_TOPICS as TOPICS,
    MONTH_NAMES,
    Interval,
    favorable_only_periods,
)

INK = colors.HexColor("#1C2940")
ACCENT = colors.HexColor("#276B68")
PALE = colors.HexColor("#EDF5F4")
RULE = colors.HexColor("#D7E2E5")
MARGIN = 48
TABLE_WIDTH = A4[0] - 2 * MARGIN - 12

TITLE = ParagraphStyle("Annual cover", fontName="Helvetica-Bold", fontSize=36, leading=43, textColor=INK)
HEADING = ParagraphStyle(
    "Annual heading", fontName="Helvetica-Bold", fontSize=22, leading=27,
    textColor=INK, spaceAfter=9,
)
SUBHEADING = ParagraphStyle(
    "Annual subheading", fontName="Helvetica-Bold", fontSize=13, leading=18,
    textColor=ACCENT, spaceBefore=12, spaceAfter=5,
)
BODY = ParagraphStyle("Annual body", fontSize=11, leading=16, textColor=INK, spaceAfter=10)
CALENDAR_HEADING = ParagraphStyle("Calendar heading", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=colors.HexColor("#1D4ED8"), spaceAfter=4)
CALENDAR_ENTRY = ParagraphStyle("Calendar entry", fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor("#0F172A"), spaceAfter=3)
CALENDAR_NOTE = ParagraphStyle("Calendar note", fontName="Helvetica", fontSize=9, leading=13, textColor=colors.HexColor("#111827"), spaceAfter=9)

FAVORABLE_BHAVAS = frozenset(
    bhava
    for _, _, _, indicators in TOPICS
    for _, favorable, _ in indicators
    for bhava in favorable
)
def _month_card(month: int, item: dict[str, object], width: float) -> Table:
    month_name = str(item["month"])
    content = [Paragraph(f'<a name="month-{month}"/>{escape(month_name)}', CALENDAR_HEADING)]
    all_month = item.get("allMonth")
    if all_month:
        content.append(Paragraph(f"All month · {escape(str(all_month))}", CALENDAR_ENTRY))
    partial_windows = item.get("partialWindows") or []
    content.extend(
        Paragraph(f"{escape(str(window['dateLabel']))} · {escape(str(window['label']))}", CALENDAR_ENTRY)
        for window in partial_windows
    )
    if not all_month and not partial_windows:
        content.append(Paragraph("No favorable windows", CALENDAR_ENTRY))
    return Table([[content]], colWidths=[width], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))


def _month_grid(months: list[dict[str, object]]) -> Table:
    width = TABLE_WIDTH / 3
    rows = []
    for offset in range(0, len(months), 3):
        row = [
            _month_card(offset + index + 1, item, width - 8)
            for index, item in enumerate(months[offset:offset + 3])
        ]
        rows.append(row)
    return Table(rows, colWidths=[width] * 3, hAlign="LEFT", style=TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))


def _date_table(label: str, rows: list[tuple[str, str, str]]) -> LongTable:
    return LongTable(
        [(label, "From (local time)", "Until (exclusive)"), *rows],
        colWidths=(TABLE_WIDTH * 0.22, TABLE_WIDTH * 0.39, TABLE_WIDTH * 0.39),
        repeatRows=1,
        hAlign="LEFT",
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, 1), (-1, -1), INK),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]),
    )


def render_annual_report(
    year: int,
    name: str,
    bhavas: dict[int, list[Interval]],
    transit_rows: list[tuple[int, str, float, float]],
    dba_bhavas: dict[int, list[Interval]],
    dba_rows: list[tuple[int, str, str, str, float, float]],
    dba_cuspal_bhavas: dict[int, list[Interval]],
    local_time: Callable[[float], datetime],
    monthly_calendar: list[dict[str, object]],
) -> bytes:
    title = f"Annual Report {year}"
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, title=title,
        leftMargin=MARGIN, rightMargin=MARGIN, topMargin=56, bottomMargin=48,
    )

    def format_time(value: float) -> str:
        return local_time(value).strftime("%d %b %Y  %H:%M:%S")

    offset = local_time(next(start for periods in bhavas.values() for start, _ in periods)).strftime("%z")
    story = [
        Spacer(1, 200), Paragraph(title, TITLE), Spacer(1, 18),
        Paragraph(escape(name), BODY), PageBreak(),
        Paragraph("Planetary transits by bhava", HEADING),
        Paragraph(
            f"Each row shows one planet's continuous transit range. Jupiter, Saturn, Rahu and Ketu are "
            f"listed independently. Other planet ranges are included only when they do not overlap one "
            f"of those planets in the same bhava. Only bhavas favorable for at least one report topic are listed. "
            f"Times use the saved chart offset (UTC{offset[:3]}:{offset[3:]}).",
            BODY,
        ),
        _transit_table([
            (str(house), planet, format_time(start), format_time(end))
            for house, planet, start, end in transit_rows
            if house in FAVORABLE_BHAVAS
        ]),
        PageBreak(),
        Paragraph("Bhukthi, Antara and Sukshama periods by bhava", HEADING),
        Paragraph(
            "Bhukthi, Antara and Sukshama lords are assigned to their natal house locations. "
            "Dasa periods provide the running hierarchy; a Dasa lord alone does not add a house period. "
            "Intervals shorter than 15 days are omitted.",
            BODY,
        ),
    ]
    dba_table_rows = [
        (str(house), dasa, f"{level} — {planet}", format_time(start), format_time(end))
        for house, dasa, level, planet, start, end in sorted(dba_rows, key=lambda row: (row[4], row[0], row[2], row[3]))
        if house in FAVORABLE_BHAVAS
    ]
    if dba_table_rows:
        story.append(_dba_date_table(dba_table_rows))
    else:
        story.append(Paragraph("No Bhukthi, Antara or Sukshama intervals of at least 15 days matched a natal house in this year.", BODY))
    story.append(PageBreak())
    story.extend([
        Paragraph("DBA cuspal interlinks by bhava", HEADING),
        Paragraph(
            "Bhukthi, Antara and Sukshama lords are linked to the bhavas in their natal cuspal interlink values "
            "(sub-lord, sub-sub-lord and sub-sub-sub-lord houses). Their own occupied bhava is excluded. "
            "Intervals shorter than 15 days are omitted.",
            BODY,
        ),
    ])
    dba_cuspal_table_rows = [
        (str(house), format_time(start), format_time(end))
        for house, periods in sorted(dba_cuspal_bhavas.items())
        for start, end in periods
        if house in FAVORABLE_BHAVAS
    ]
    if dba_cuspal_table_rows:
        story.append(_date_table("Bhava", dba_cuspal_table_rows))
    else:
        story.append(Paragraph("No qualifying Bhukthi, Antara or Sukshama periods matched a natal cuspal interlink in this year.", BODY))

    active_months = [
        (month, MONTH_NAMES[month - 1][:3])
        for month, item in enumerate(monthly_calendar, start=1)
        if item.get("allMonth") or item.get("partialWindows")
    ]
    active_month_text = " · ".join(
        f'<link href="#month-{month}"><font color="#1D4ED8"><u>{abbreviation}</u></font></link>'
        for month, abbreviation in active_months
    ) or "None"
    story.extend([
        PageBreak(),
        Paragraph("Favorable periods calendar", HEADING),
        Paragraph(f"Active months only: {active_month_text}", CALENDAR_NOTE),
        Paragraph(
            "Each card lists favorable windows by month. Date markers show when a window starts or ends "
            "within the month; end dates reflect the final active local day.",
            CALENDAR_NOTE,
        ),
        _month_grid(monthly_calendar),
        PageBreak(),
    ])
    for heading, table_label, description, indicators in TOPICS:
        opener = [Paragraph(heading, HEADING), Paragraph(description, BODY)]
        for subheading, favorable, challenging in indicators:
            if not opener and subheading:
                opener.append(Paragraph(heading, HEADING))
            label = f"{subheading} outlook" if subheading else table_label
            transit_rows_for_topic = [
                (str(house), planet, format_time(start), format_time(end))
                for house, planet, start, end in transit_rows
                if house in favorable
            ]
            empty = Paragraph("No favorable transit periods match these bhavas in the selected year.", BODY)
            first_content = _transit_table(transit_rows_for_topic[:1]) if transit_rows_for_topic else empty
            topic_heading = Paragraph(label, SUBHEADING)
            opener_height = sum(
                item.wrap(TABLE_WIDTH, A4[1])[1] + item.getSpaceBefore() + item.getSpaceAfter()
                for item in [*opener, topic_heading, first_content]
            )
            story.extend([
                CondPageBreak(opener_height), *opener, topic_heading,
                _transit_table(transit_rows_for_topic) if transit_rows_for_topic else empty,
            ])
            dba_rows_for_topic = [
                (status, format_time(start), format_time(end))
                for status, start, end in favorable_only_periods(dba_bhavas, favorable)
            ]
            story.extend([
                Paragraph("DBA outlook", SUBHEADING),
                _date_table("DBA", dba_rows_for_topic) if dba_rows_for_topic else Paragraph(
                    "No Bhukthi, Antara or Sukshama periods match these bhava rules in the selected year.", BODY,
                ),
            ])
            dba_cuspal_rows_for_topic = [
                (status, format_time(start), format_time(end))
                for status, start, end in favorable_only_periods(dba_cuspal_bhavas, favorable)
            ]
            story.extend([
                Paragraph("DBA cuspal interlink outlook", SUBHEADING),
                _date_table("Cuspal interlink", dba_cuspal_rows_for_topic)
                if dba_cuspal_rows_for_topic else Paragraph(
                    "No Bhukthi, Antara or Sukshama cuspal interlink periods match these bhava rules in the selected year.", BODY,
                ),
            ])
            opener = []
        story.append(Spacer(1, 20))

    def draw_page(canvas, doc):
        width, height = doc.pagesize
        if doc.page > 1:
            canvas.setStrokeColor(RULE)
            canvas.line(MARGIN, height - 41, width - MARGIN, height - 41)
            canvas.setFillColor(ACCENT)
            canvas.setFont("Helvetica-Bold", 9)
            canvas.drawString(MARGIN, height - 34, title)
            canvas.drawRightString(width - MARGIN, 26, str(doc.page))
        else:
            canvas.setFillColor(ACCENT)
            canvas.rect(MARGIN + 6, height - 235, 48, 4, fill=1, stroke=0)

    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return buffer.getvalue()


def _dba_date_table(
    rows: list[tuple[str, str, str, str, str]], link_label: str = "Location-linked DBA period",
) -> LongTable:
    return LongTable(
        [("Bhava", "Dasa", link_label, "From (local time)", "Until (exclusive)"), *rows],
        colWidths=(TABLE_WIDTH * 0.09, TABLE_WIDTH * 0.13, TABLE_WIDTH * 0.23, TABLE_WIDTH * 0.275, TABLE_WIDTH * 0.275),
        repeatRows=1,
        hAlign="LEFT",
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, 1), (-1, -1), INK),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]),
    )


def _transit_table(rows: list[tuple[str, str, str, str]]) -> LongTable:
    return LongTable(
        [("Bhava", "Planet", "From (local time)", "Until (exclusive)"), *rows],
        colWidths=(TABLE_WIDTH * 0.12, TABLE_WIDTH * 0.22, TABLE_WIDTH * 0.33, TABLE_WIDTH * 0.33),
        repeatRows=1,
        hAlign="LEFT",
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, 1), (-1, -1), INK),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]),
    )
