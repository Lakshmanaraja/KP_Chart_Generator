"""Render the annual transit table and topic periods as a paginated PDF."""

from collections.abc import Callable
from calendar import monthrange
from datetime import datetime
from io import BytesIO
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, Flowable, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from services.annual_report_service import (
    ANNUAL_TOPICS as TOPICS,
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
CALENDAR_HEADING = ParagraphStyle("Calendar heading", fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=colors.HexColor("#1D4ED8"), spaceAfter=5)
CALENDAR_ENTRY = ParagraphStyle("Calendar entry", fontName="Helvetica", fontSize=8.5, leading=11, textColor=colors.HexColor("#0F172A"), spaceAfter=2)
CALENDAR_BADGE = ParagraphStyle("Calendar badge", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.HexColor("#1D4ED8"), alignment=1)
CALENDAR_CARD_NOTE = ParagraphStyle("Calendar card note", fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor("#475569"))
CALENDAR_PAGE_NOTE = ParagraphStyle("Calendar page note", fontName="Helvetica", fontSize=9, leading=13, textColor=colors.HexColor("#475569"), spaceAfter=12)
CALENDAR_RANGE = ParagraphStyle("Calendar range", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=colors.HexColor("#1D4ED8"), spaceAfter=5)
CALENDAR_BLUE = colors.HexColor("#1D4ED8")
CALENDAR_LIGHT_BLUE = colors.HexColor("#EFF6FF")
CALENDAR_PALE_BLUE = colors.HexColor("#F8FAFF")
CALENDAR_SLATE = colors.HexColor("#CBD5E1")

FAVORABLE_BHAVAS = frozenset(
    bhava
    for _, _, _, indicators in TOPICS
    for _, favorable, _ in indicators
    for bhava in favorable
)
class MonthSpanBar(Flowable):
    """A compact day-scaled bar showing when a favorable window is active."""

    def __init__(self, width: float, days: int, start_day: int, end_day: int):
        super().__init__()
        self.width = width
        self.height = 17
        self.days = days
        self.start_day = max(1, min(days, start_day))
        self.end_day = max(self.start_day, min(days, end_day))

    def draw(self):
        canvas = self.canv
        left, right = 5, self.width - 5
        y = 9
        unit = (right - left) / self.days
        canvas.setLineCap(1)
        canvas.setStrokeColor(CALENDAR_SLATE)
        canvas.setLineWidth(2)
        canvas.line(left, y, right, y)
        active_start = left + (self.start_day - 0.5) * unit
        active_end = left + (self.end_day - 0.5) * unit
        canvas.setStrokeColor(CALENDAR_BLUE)
        canvas.setLineWidth(4)
        canvas.line(active_start, y, active_end, y)
        canvas.setFillColor(CALENDAR_BLUE)
        canvas.circle(active_start, y, 2.6, stroke=0, fill=1)
        canvas.circle(active_end, y, 2.6, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.setFont("Helvetica", 6.5)
        canvas.drawString(left, 0, "1")
        canvas.drawRightString(right, 0, str(self.days))


def _theme_chips(labels: list[str], width: float) -> Table:
    if not labels:
        return Table([[Paragraph("No favorable windows", CALENDAR_CARD_NOTE)]], colWidths=[width])
    gap = 5
    chip_width = (width - gap) / 2
    rows = []
    for offset in range(0, len(labels), 2):
        row = []
        for label in labels[offset:offset + 2]:
            chip = Table([[Paragraph(escape(label), CALENDAR_ENTRY)]], colWidths=[chip_width])
            chip.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), CALENDAR_LIGHT_BLUE),
                ("BOX", (0, 0), (-1, -1), 0.45, colors.HexColor("#DBEAFE")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            row.append(chip)
        if len(row) == 1:
            row.append("")
        rows.append(row)
    return Table(rows, colWidths=[chip_width, chip_width], hAlign="LEFT", style=TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), gap),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))


def _partial_span(window: dict[str, object], month_number: int, year: int) -> tuple[int, int]:
    days = monthrange(year, month_number)[1]
    date_label = str(window.get("dateLabel", ""))
    range_match = re.search(r"(\d+)\s*[–-]\s*(\d+)", date_label)
    if range_match:
        return int(range_match.group(1)), int(range_match.group(2))
    day_match = re.search(r"\d+", date_label)
    if not day_match:
        return 1, days
    day = int(day_match.group())
    if str(window.get("type")) == "from":
        return day, days
    if str(window.get("type")) == "until":
        return 1, day
    return day, day


def _calendar_period_content(
    item: dict[str, object], width: float, month: int, year: int, period_kind: str,
) -> list[object]:
    inner_width = width - 24
    content: list[object] = [Paragraph(f"{period_kind.upper()} PERIOD", CALENDAR_BADGE)]
    all_month = item.get("allMonth")
    all_labels = item.get("allMonthLabels")
    if not isinstance(all_labels, list):
        all_labels = [str(all_month)] if all_month else []
    all_labels = [str(label) for label in all_labels]
    if all_labels:
        content.extend([
            Paragraph("ALL MONTH", CALENDAR_BADGE),
            _theme_chips(all_labels, inner_width),
        ])
    partial_windows = item.get("partialWindows") or []
    for window in partial_windows:
        labels = window.get("labels")
        if not isinstance(labels, list):
            labels = [str(window.get("label", ""))]
        labels = [str(label) for label in labels if str(label).strip()]
        badge = Table([[Paragraph(escape(str(window.get("dateLabel", ""))), CALENDAR_BADGE)]], colWidths=[inner_width])
        badge.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), CALENDAR_LIGHT_BLUE),
            ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#DBEAFE")),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        start_day, end_day = _partial_span(window, month, year)
        content.extend([
            Spacer(1, 3), badge,
            _theme_chips(labels, inner_width),
            MonthSpanBar(inner_width, monthrange(year, month)[1], start_day, end_day),
        ])
    if not all_labels and not partial_windows:
        content.append(Paragraph(f"No {period_kind.lower()} windows", CALENDAR_CARD_NOTE))
    return content


def _month_card(
    month: int, favorable: dict[str, object], not_favorable: dict[str, object], width: float, year: int,
) -> Table:
    month_name = str(favorable["month"])
    content = [
        Paragraph(f'<a name="month-{month}"/>{escape(month_name)}', CALENDAR_HEADING),
    ]
    content.extend(_calendar_period_content(favorable, width, month, year, "Favorable"))
    content.append(Spacer(1, 5))
    content.extend(_calendar_period_content(not_favorable, width, month, year, "Not favorable"))
    return Table([[content]], colWidths=[width], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#CBD5E1")),
        ("LINEBEFORE", (0, 0), (0, -1), 2.2, CALENDAR_BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 11),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))


def _month_grid(
    favorable_months: list[dict[str, object]], not_favorable_months: list[dict[str, object]],
    first_month: int, year: int,
) -> Table:
    width = TABLE_WIDTH / 2
    rows = []
    for offset in (0, 2):
        row = [
            _month_card(
                first_month + offset + index,
                favorable_months[offset + index], not_favorable_months[offset + index], width - 10, year,
            )
            for index in range(min(2, len(favorable_months[offset:offset + 2])))
        ]
        rows.append(row)
    return Table(rows, colWidths=[width] * 2, hAlign="LEFT", style=TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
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
    not_favorable_calendar: list[dict[str, object]],
    calendar_by_month: list[dict[str, object]] | None = None,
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

    for offset in (0, 4, 8):
        favorable_slice = monthly_calendar[offset:offset + 4]
        not_favorable_slice = not_favorable_calendar[offset:offset + 4]
        if len(favorable_slice) != 4 or len(not_favorable_slice) != 4:
            continue
        first_name, last_name = str(favorable_slice[0]["month"]), str(favorable_slice[-1]["month"])
        story.extend([
            PageBreak(),
            Paragraph(str(year), HEADING),
            Paragraph(f"{escape(first_name)}–{escape(last_name)}", CALENDAR_RANGE),
            Paragraph(
                "Each month lists favorable periods first, followed by not-favorable periods. "
                "Not-favorable periods use the previous bhava; bhava 1 wraps to bhava 12. "
                "Blue spans mark active days in the saved chart’s local dates.",
                CALENDAR_PAGE_NOTE,
            ),
        ])
        grid = _month_grid(favorable_slice, not_favorable_slice, offset + 1, year)
        if grid.wrap(TABLE_WIDTH, A4[1])[1] <= A4[1] - 230:
            story.append(grid)
        else:
            # Large month cards must flow as ordinary paragraphs and small chips.
            for index, (favorable, unfavorable) in enumerate(zip(favorable_slice, not_favorable_slice)):
                story.append(Paragraph(escape(str(favorable["month"])), CALENDAR_HEADING))
                for item, kind in ((favorable, "Favorable"), (unfavorable, "Not favorable")):
                    story.extend(_calendar_period_content(item, TABLE_WIDTH, offset + index + 1, year, kind))
                story.append(Spacer(1, 12))
    if calendar_by_month:
        from pdf.annual_report_mobile import _calendar_topic_rows, CalendarMonthHeader
        for month in calendar_by_month:
            story.extend([PageBreak(), CalendarMonthHeader(str(month["month"]), year), Paragraph(f"{escape(str(month['month']))} {year} · DBA transit details", HEADING)])
            for topic_index, topic_row in enumerate(_calendar_topic_rows(month, TABLE_WIDTH)):
                if topic_index:
                    story.extend([PageBreak(), CalendarMonthHeader(str(month["month"]), year), Paragraph(f"{escape(str(month['month']))} {year} · DBA transit details", HEADING)])
                story.append(topic_row)
    if calendar_by_month:
        story.append(CalendarMonthHeader(None, year))
    story.append(PageBreak())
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
            month = getattr(canvas, "_annual_calendar_month", None)
            canvas.drawString(MARGIN, height - 34, f"Annual Prediction Report - {month} - {year}" if month else title)
            canvas.drawRightString(width - MARGIN, 26, str(doc.page))
        else:
            canvas.setFillColor(ACCENT)
            canvas.rect(MARGIN + 6, height - 235, 48, 4, fill=1, stroke=0)

    from pdf.annual_report_mobile import _header_canvas
    document.build(story, onFirstPage=lambda c, d: None, onLaterPages=lambda c, d: None, canvasmaker=_header_canvas(draw_page))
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
