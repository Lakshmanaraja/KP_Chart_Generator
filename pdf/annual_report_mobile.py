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
SUBTITLE = ParagraphStyle("Annual mobile subtitle", fontName="Helvetica", fontSize=9, leading=12, textColor=MUTED, spaceAfter=8)
SECTION = ParagraphStyle("Annual mobile section", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=BLUE, spaceBefore=6, spaceAfter=4)
SMALL = ParagraphStyle("Annual mobile small", fontName="Helvetica", fontSize=7.2, leading=8.8, textColor=INK)
DBA_ENTRY = ParagraphStyle("Annual mobile DBA entry", fontName="Helvetica", fontSize=11.25, leading=16.9, textColor=INK)
TRANSIT_ENTRY = ParagraphStyle("Annual mobile transit entry", fontName="Helvetica", fontSize=11.25, leading=16.9, textColor=INK)
MONTH = ParagraphStyle("Annual mobile month", fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=INK, spaceAfter=12)
THEME = ParagraphStyle("Annual mobile calendar theme", fontName="Helvetica-Bold", fontSize=14.5, leading=17.5, textColor=INK)
CALENDAR_META = ParagraphStyle("Annual mobile calendar meta", fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
STATUS_STYLES = {
    "favorable": (colors.HexColor("#1D4ED8"), colors.HexColor("#EFF6FF"), colors.HexColor("#BFDBFE"), "Favorable"),
    "unfavorable": (colors.HexColor("#475569"), colors.HexColor("#F1F5F9"), colors.HexColor("#CBD5E1"), "Not favorable"),
    "mixed": (colors.HexColor("#5B21B6"), colors.HexColor("#F5F3FF"), colors.HexColor("#DDD6FE"), "Mixed"),
}


def _header_canvas(draw_page):
    from reportlab.pdfgen.canvas import Canvas
    from types import SimpleNamespace
    class HeaderCanvas(Canvas):
        def showPage(self):
            draw_page(self, SimpleNamespace(pagesize=self._pagesize, page=self._pageNumber))
            super().showPage()
    return HeaderCanvas


class CalendarMonthHeader(Flowable):
    """Set the month used by running headers, including continuation pages."""
    def __init__(self, month, year):
        super().__init__()
        self.month, self.year = month, year
        self.width = self.height = 0

    def draw(self):
        self.canv._annual_calendar_month = self.month


def _calendar_topic_rows(month: dict[str, object], width: float) -> list[Table]:
    rows = []
    for topic in month.get("topics", []):
        label = " ".join(str(topic.get("label", "")).split())
        status = str(topic.get("status", ""))
        if not label or status not in STATUS_STYLES:
            continue
        bhava = topic.get("bhava")
        if isinstance(bhava, int) and 1 <= bhava <= 12:
            label = f"{label} - {bhava}"
        color, tint, border, status_label = STATUS_STYLES[status]
        topic_style = ParagraphStyle(f"Annual topic {status}", parent=THEME, textColor=INK)
        status_style = ParagraphStyle(
            f"Annual status {status}", fontName="Helvetica-Bold", fontSize=10,
            leading=12, textColor=color, alignment=1,
        )
        status_badge = Table([[Paragraph(escape(status_label), status_style)]], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), tint),
            ("BOX", (0, 0), (-1, -1), 0.4, border),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        status_width = stringWidth(status_label, "Helvetica-Bold", 10) + 14
        label_width = min(stringWidth(label, "Helvetica-Bold", 14.5) + 4, max(18, width - status_width - 6))
        header = Table([[Paragraph(escape(label), topic_style), status_badge]], colWidths=[label_width, status_width], hAlign="LEFT", style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        table_rows = [[header]]
        keep_group_headers = [("NOSPLIT", (0, 0), (0, 2))]
        card_ranges = []
        planet_group_styles = []
        card_start = None
        active_card = None
        for caption, key in (
            ("Transit", "transit"),
            ("DBA Location", "dbaLocation"),
            ("DBA Cuspal Link", "dbaCuspalLink"),
        ):
            if key == "transit":
                entries = topic.get("transit", topic.get("dates", []))
            elif key in {"dbaLocationTransitEntries", "dbaCuspalTransitSnapshots"}:
                entries = topic.get(key, [])
            else:
                detail_key = "dbaLocationEntries" if key == "dbaLocation" else "dbaCuspalLinkEntries"
                entries = topic.get(detail_key) or topic.get(key, [])
            if not entries:
                continue
            card_name = "Transit" if key == "transit" else "DBA Location" if key in {"dbaLocation", "dbaLocationTransitEntries"} else "DBA Cuspal Links"
            if card_name != active_card:
                if card_start is not None:
                    card_ranges.append((card_start, len(table_rows) - 1))
                    table_rows.append([""])
                active_card = card_name
                card_start = len(table_rows)
            caption = caption.replace("DBA Location (Transit)", "Transit location").replace("DBA Cuspal Link (Transit)", "Transit cuspal links").replace("DBA Location", "DBA Location · Natal").replace("DBA Cuspal Link", "DBA Cuspal Links · Natal")
            caption_style = ParagraphStyle(
                f"Annual source caption {caption}", fontName="Helvetica-Bold", fontSize=11.25,
                leading=14, textColor=BLUE, spaceBefore=11,
            )
            group_header_row = len(table_rows)
            table_rows.append([Paragraph(escape(caption), caption_style)])
            transit_key = "dbaLocationTransitEntries" if key == "dbaLocation" else "dbaCuspalTransitSnapshots"
            remaining = list(topic.get(transit_key, [])) if key != "transit" else []
            identity_fields = ("planet", "dasa", "bhukthi", "antara", "sukshama", "periodLevel")
            def identity(item):
                return tuple(item.get(field) for field in identity_fields)
            groups = {}
            if key == "transit":
                for entry in entries:
                    kind = str(entry.get("type", ""))
                    marker = {"favorable": "Fav", "unfavorable": "Unfav", "mixed": "Mixed", "neutral": "Neutral"}.get(str(entry.get("polarity", "")), str(entry.get("polarity", "")))
                    date_label = escape(str(entry.get("dateLabel", ""))).replace(" ", "&#160;")
                    date_color = "#1D4ED8" if kind == "from" else "#0F172A" if kind == "until" else "#475569"
                    planets = ", ".join(escape(str(planet)) for planet in entry.get("planets", [])) or "—"
                    table_rows.append([Paragraph(
                        f'<font name="Helvetica-Bold" color="{date_color}">{date_label}</font>'
                        f'<font color="#475569"> · {marker}<br/><b>Planets:</b> {planets}</font>',
                        TRANSIT_ENTRY,
                    )])
            else:
                for natal in entries:
                    group = groups.setdefault(identity(natal), {"natal": [], "transit": []})
                    group["natal"].append(natal)
                    matches = [item for item in remaining if identity(item) == identity(natal)]
                    group["transit"].extend(matches)
                    for item in matches:
                        remaining.remove(item)
                for item in remaining:
                    groups.setdefault(identity(item), {"natal": [], "transit": []})["transit"].append(item)
                for group in groups.values():
                    group_start = len(table_rows)
                    group_entries = group["natal"] + group["transit"]
                    chain_parts = []
                    for field, field_label in (("dasa", "Dasa"), ("bhukthi", "Bhukthi"), ("antara", "Antara"), ("sukshama", "Sukshama")):
                        lord = next((item.get(field) for item in group_entries if item.get(field)), None)
                        if lord:
                            chain_parts.append((field_label, escape(str(lord))))
                    if chain_parts:
                        rendered_parts = []
                        for index, (field_label, planet_name) in enumerate(chain_parts):
                            if index:
                                rendered_parts.append('<font color="#64748B"> · </font>')
                            rendered_parts.append(f'<font color="#64748B">{field_label} </font>')
                            if index == len(chain_parts) - 1:
                                rendered_parts.append(f'<font name="Helvetica-Bold" color="#1D4ED8">{planet_name}</font>')
                            else:
                                rendered_parts.append(f'<font color="#64748B">{planet_name}</font>')
                        chain_line = "".join(rendered_parts)
                        table_rows.append([Paragraph(chain_line, DBA_ENTRY)])
                        header_row = len(table_rows) - 1
                        planet_group_styles.append(("LINEBELOW", (0, header_row), (-1, header_row), 0.6, RULE))
                    for entry, is_transit in (
                        [(entry, False) for entry in group["natal"]]
                        + [(entry, True) for entry in group["transit"]]
                    ):
                        kind = str(entry.get("type", ""))
                        polarity = str(entry.get("polarity", ""))
                        date_text = str(entry.get("dateLabel", ""))
                        if key == "dbaCuspalLink" and is_transit:
                            date_text = date_text.replace("Month start · ", "").replace("Month end · ", "")
                        date_label = escape(date_text).replace(" ", "&#160;")
                        date_color = "#1D4ED8" if kind == "from" else "#0F172A" if kind == "until" else "#475569"
                        marker = {"favorable": "Fav", "unfavorable": "Unfav", "mixed": "Mixed", "neutral": "Neutral"}.get(polarity, polarity)
                        value_parts = []
                        if key == "dbaLocation":
                            if is_transit and entry.get("transitBhava") is not None:
                                value_parts.append(f"Transit Bhava {entry['transitBhava']}")
                            elif not is_transit and entry.get("natalBhava") is not None:
                                value_parts.append(f"Bhava {entry['natalBhava']}")
                        chain_key = ("transitLocationChain" if is_transit else "natalLocationChain") if key == "dbaLocation" else "cuspalChain" if is_transit else "natalCuspalChain"
                        cuspal_chain = str(entry.get(chain_key) or "")
                        row_label = "Transit" if is_transit else "Natal"
                        detail_lines = [
                            f'<font color="#475569"><b>{row_label} · </b></font>'
                            f'<font name="Helvetica-Bold" color="{date_color}">{date_label}</font>'
                            f'<font color="#475569"> · {marker}</font>'
                        ]
                        if value_parts:
                            detail_lines.append(f'<font color="#475569">{" · ".join(value_parts)}</font>')
                        if cuspal_chain and cuspal_chain != "None":
                            chain_size = DBA_ENTRY.fontSize - 2
                            chain_width = stringWidth(cuspal_chain, "Helvetica", chain_size)
                            available_width = max(1, width - 16)
                            if chain_width > available_width:
                                chain_size *= available_width / chain_width
                            anchor, separator, linked_values = cuspal_chain.partition("-")
                            chain_text = (
                                f'<font name="Helvetica-Bold" color="#1D4ED8">{escape(anchor)}</font>'
                                f'{escape(separator + linked_values)}'
                            )
                            detail_lines.append(
                                f'<font name="Helvetica" size="{chain_size:.2f}" color="#0F172A">{chain_text}</font>'
                            )
                        table_rows.append([Paragraph("<br/>".join(detail_lines), DBA_ENTRY)])
                    if group_entries:
                        planet_group_styles.append(("BOX", (0, group_start), (-1, len(table_rows) - 1), 0.55, RULE))
                        keep_group_headers.append(("NOSPLIT", (0, group_start), (0, len(table_rows) - 1)))
                        gap = len(table_rows)
                        table_rows.append([""])
                        planet_group_styles.extend([
                            ("BACKGROUND", (0, gap), (-1, gap), colors.white),
                            ("LINEBELOW", (0, gap), (-1, gap), 0, colors.white),
                            ("TOPPADDING", (0, gap), (-1, gap), 4),
                            ("BOTTOMPADDING", (0, gap), (-1, gap), 4),
                        ])
            keep_group_headers.append(("NOSPLIT", (0, group_header_row), (0, group_header_row + 1)))
        if card_start is not None:
            card_ranges.append((card_start, len(table_rows) - 1))
        card_styles = []
        for first, last in card_ranges:
            card_styles.extend([
                ("BOX", (0, first), (-1, last), 0.6, RULE),
                ("BACKGROUND", (0, first), (-1, first), PALE_BLUE),
                ("LINEBEFORE", (0, first), (0, last), 1.5, BLUE),
                ("TOPPADDING", (0, first), (-1, first), 8),
                ("BOTTOMPADDING", (0, last), (-1, last), 8),
            ])
        if len(table_rows) == 1:
            continue
        rows.append(Table(table_rows, colWidths=[width], style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#E2E8F0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            *keep_group_headers,
            *card_styles,
            *planet_group_styles,
        ])))
        rows[-1].spaceAfter = 18
    return rows

def _calendar_legend() -> Table:
    swatches = []
    for status in ("favorable", "unfavorable", "mixed"):
        color, tint, border, label = STATUS_STYLES[status]
        style = ParagraphStyle(f"Annual legend {status}", fontName="Helvetica-Bold", fontSize=8.5, leading=10, textColor=color, alignment=1)
        swatches.append(Table([[Paragraph(escape(label), style)]], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), tint),
            ("BOX", (0, 0), (-1, -1), 0.4, border),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ])))
    status_row = Table([swatches], colWidths=[WIDTH / 3] * 3, style=TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    dates = Paragraph('<font color="#1D4ED8"><b>From</b></font> = starts · <font color="#0F172A"><b>Until</b></font> = ends · Mixed dates show Fav / Unfav', CALENDAR_META)
    return Table([[status_row], [dates]], colWidths=[WIDTH], style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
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
        story.append(CalendarMonthHeader(month_name, year))
        story.append(Paragraph(f"{escape(month_name)} {year}", MONTH))
        if index == 0:
            story.extend([
                Paragraph(f"{escape(name)} · Annual Prediction Calendar · Local dates", SUBTITLE),
                _calendar_legend(),
            ])
        topic_rows = _calendar_topic_rows(month, WIDTH)
        if not topic_rows:
            story.append(Paragraph("No calendar entries this month.", SMALL))
        for topic_index, topic_row in enumerate(topic_rows):
            if topic_index:
                story.append(PageBreak())
            story.append(topic_row)
    story.extend([
        PageBreak(),
        CalendarMonthHeader(None, year),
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
        month = getattr(canvas, "_annual_calendar_month", None)
        page_title = f"Annual Prediction Report - {month} - {year}" if month else title
        canvas.drawString(MARGIN_X, height - 17, page_title)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(width - MARGIN_X, 13, str(doc.page + 1))

    document.build(story, onFirstPage=lambda c, d: None, onLaterPages=lambda c, d: None,
                   canvasmaker=_header_canvas(draw_page))
    return buffer.getvalue()
