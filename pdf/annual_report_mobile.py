"""Mobile-size annual prediction report body; the shared branded cover is added by the API."""
from collections.abc import Callable
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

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
DBA_ENTRY = ParagraphStyle("Annual mobile DBA entry", fontName="Helvetica", fontSize=5.5, leading=6.7, textColor=INK)
MONTH = ParagraphStyle("Annual mobile month", fontName="Helvetica-Bold", fontSize=10, leading=12, textColor=BLUE, spaceAfter=5)
DATE_FROM = ParagraphStyle("Annual mobile from date", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=BLUE)
DATE_UNTIL = ParagraphStyle("Annual mobile until date", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=colors.HexColor("#0F172A"))
THEME = ParagraphStyle("Annual mobile calendar theme", fontName="Helvetica-Bold", fontSize=8.2, leading=10, textColor=INK)
STATUS_STYLES = {
    "favorable": (colors.HexColor("#1D4ED8"), colors.HexColor("#EFF6FF"), colors.HexColor("#BFDBFE"), "Favorable"),
    "unfavorable": (colors.HexColor("#475569"), colors.HexColor("#F1F5F9"), colors.HexColor("#CBD5E1"), "Not favorable"),
    "mixed": (colors.HexColor("#5B21B6"), colors.HexColor("#F5F3FF"), colors.HexColor("#DDD6FE"), "Mixed"),
}


class TimingPills(Flowable):
    """Fit-content timing pills that wrap naturally without half-width gaps."""

    def __init__(self, timings: list[dict[str, str]], width: float):
        super().__init__()
        self.timings = timings
        self.width = width
        self.font_size = 5.5
        self.line_height = 6.5
        self.gap_x = 3
        self.gap_y = 1
        self.padding_x = 3
        self.padding_y = 0.5
        self.rows: list[list[tuple[float, float, float, str, object, object, object]]] = []

    def wrap(self, avail_width, avail_height):
        self.width = min(self.width, avail_width)
        self.rows = []
        row = []
        x = 0.0
        for item in self.timings:
            text = item["text"]
            kind = item["type"]
            width = stringWidth(text, "Helvetica-Bold", self.font_size) + self.padding_x * 2
            if row and x + width > self.width:
                self.rows.append(row)
                row = []
                x = 0.0
            if kind == "all":
                text_color, fill, border = colors.HexColor("#475569"), colors.HexColor("#F1F5F9"), colors.HexColor("#CBD5E1")
            elif kind == "until":
                text_color, fill, border = INK, colors.HexColor("#F8FAFC"), colors.HexColor("#CBD5E1")
            else:
                text_color, fill, border = BLUE, PALE_BLUE, colors.HexColor("#BFDBFE")
            row.append((x, width, self.line_height, text, text_color, fill, border))
            x += width + self.gap_x
        if row:
            self.rows.append(row)
        self.height = max(self.line_height, len(self.rows) * self.line_height + max(0, len(self.rows) - 1) * self.gap_y)
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        for row_index, row in enumerate(self.rows):
            y = self.height - (row_index + 1) * self.line_height - row_index * self.gap_y
            for x, width, height, text, text_color, fill, border in row:
                canvas.setFillColor(fill)
                canvas.setStrokeColor(border)
                canvas.setLineWidth(0.35)
                canvas.roundRect(x, y, width, height, 3, stroke=1, fill=1)
                canvas.setFillColor(text_color)
                canvas.setFont("Helvetica-Bold", self.font_size)
                canvas.drawString(x + self.padding_x, y + self.padding_y + 1, text)


def _calendar_topic_rows(month: dict[str, object], width: float) -> list[Table]:
    rows = []
    for topic in month.get("topics", []):
        label = " ".join(str(topic.get("label", "")).split())
        status = str(topic.get("status", ""))
        if not label or status not in STATUS_STYLES:
            continue
        color, tint, border, status_label = STATUS_STYLES[status]
        topic_style = ParagraphStyle(f"Annual topic {status}", parent=THEME, textColor=INK)
        status_style = ParagraphStyle(f"Annual status {status}", fontName="Helvetica-Bold", fontSize=5.5, leading=6.5, textColor=color, alignment=1)
        status_badge = Table([[Paragraph(escape(status_label), status_style)]], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), tint),
            ("BOX", (0, 0), (-1, -1), 0.4, border),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        status_width = stringWidth(status_label, "Helvetica-Bold", 5.5) + 8
        label_width = min(stringWidth(label, "Helvetica-Bold", 8.2) + 3, max(12, width - status_width - 4))
        header = Table([[Paragraph(escape(label), topic_style), status_badge]], colWidths=[label_width, status_width], hAlign="LEFT", style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
        mixed = status == "mixed"
        block_rows = []
        for caption, key in (
            ("Transit", "transit"),
            ("DBA Location", "dbaLocation"),
            ("DBA Cuspal Link", "dbaCuspalLink"),
        ):
            if key == "transit":
                entries = []
                source_timings = topic.get("transit", topic.get("dates", []))
            else:
                entries = topic.get("dbaLocationEntries" if key == "dbaLocation" else "dbaCuspalLinkEntries", [])
                source_timings = []
            timings = []
            for timing in source_timings:
                date_label = str(timing.get("dateLabel", "")).strip()
                polarity = str(timing.get("polarity", ""))
                kind = str(timing.get("type", ""))
                display = date_label
                if mixed:
                    display += " · " + ("Fav" if polarity == "favorable" else "Unfav")
                timings.append({"text": display, "type": kind})
            if key == "transit" and not timings or key != "transit" and not entries:
                continue
            caption_style = ParagraphStyle("Annual source caption", fontName="Helvetica-Bold", fontSize=5.5, leading=7, textColor=colors.HexColor("#64748B"))
            if key == "transit":
                detail_content = TimingPills(timings, max(1, width - 60))
            else:
                detail_rows = []
                for entry in entries:
                    chain_parts = []
                    for field, label_text in (("dasa", "Dasa"), ("bhukthi", "Bhukthi"), ("antara", "Antara"), ("sukshama", "Sukshama")):
                        lord = entry.get(field)
                        if lord:
                            chain_parts.append(f"{label_text} {escape(str(lord))}")
                    chain = " · ".join(chain_parts)
                    if key == "dbaCuspalLink":
                        linked = entry.get("cuspalLink") or []
                        linked_text = ", ".join(str(value) for value in linked)
                        if linked_text:
                            chain += f" · Link Bhava {escape(linked_text)}"
                    polarity = str(entry.get("polarity", ""))
                    date_label = escape(str(entry.get("dateLabel", "")))
                    date_color = "#1D4ED8" if entry.get("type") == "from" else "#0F172A"
                    polarity_text = " · Fav" if polarity == "favorable" else " · Unfav"
                    if mixed:
                        date_label += polarity_text
                    detail_rows.append([Paragraph(
                        f"{chain}<br/><font color=\"{date_color}\"><b>{date_label}</b></font>", DBA_ENTRY,
                    )])
                detail_content = Table(detail_rows, colWidths=[width - 60], style=TableStyle([
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]))
            source = Table([[
                Paragraph(escape(caption), caption_style),
                detail_content,
            ]], colWidths=[60, width - 60], style=TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            block_rows.append(source)
        if not block_rows:
            continue
        rows.append(Table([[header], *[[block] for block in block_rows]], colWidths=[width], style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, -1), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])))
    return rows


def _calendar_legend() -> Table:
    swatches = []
    for status in ("favorable", "unfavorable", "mixed"):
        color, tint, border, label = STATUS_STYLES[status]
        style = ParagraphStyle(f"Annual legend {status}", fontName="Helvetica-Bold", fontSize=6.5, leading=8, textColor=color, alignment=1)
        swatches.append(Table([[Paragraph(escape(label), style)]], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), tint),
            ("BOX", (0, 0), (-1, -1), 0.4, border),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ])))
    status_row = Table([swatches], colWidths=[WIDTH / 3] * 3, style=TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    dates = Paragraph('<font color="#1D4ED8"><b>From</b></font> = starts · <font color="#0F172A"><b>Until</b></font> = ends · Mixed dates show Fav / Unfav', SMALL)
    return Table([[status_row], [dates]], colWidths=[WIDTH], style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))


def _month_card(month: dict[str, object]) -> Table:
    month_name = str(month.get("month", ""))
    card_width = WIDTH
    inner_width = card_width - 18
    content = [Paragraph(escape(month_name), MONTH)]
    topic_rows = _calendar_topic_rows(month, inner_width)
    content.extend(topic_rows or [Paragraph("No labeled periods this month", SMALL)])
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


def _calendar_table(year: int, calendar_by_month: list[dict[str, object]]) -> LongTable:
    del year  # Month length is intentionally omitted in the mobile card layout.
    rows = [[_month_card(month)] for month in calendar_by_month]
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
    calendar_by_month: list[dict[str, object]],
) -> bytes:
    title = f"Annual Prediction Report - {year}"
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=PAGE_SIZE, title=title,
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=33, bottomMargin=27,
    )
    story = []
    for index, month in enumerate(calendar_by_month):
        if index:
            story.append(PageBreak())
        month_name = str(month.get("month", ""))
        story.append(Paragraph(f"{escape(month_name)} {year}", TITLE))
        if index == 0:
            story.extend([
                Paragraph(f"{escape(name)} · Annual Prediction Calendar · Local dates", SUBTITLE),
                _calendar_legend(),
            ])
        topic_rows = _calendar_topic_rows(month, WIDTH - 18)
        story.extend(topic_rows or [Paragraph("No calendar entries this month.", SMALL)])
    story.extend([
        PageBreak(),
        Paragraph("Planetary Transits by Bhava", TITLE),
        Paragraph("Transit dates are shown in the saved chart’s local time.", SUBTITLE),
    ])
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
