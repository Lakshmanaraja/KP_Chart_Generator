"""Shared Moon Movement chart, Bhava Values pages, and PDF assembly."""
from __future__ import annotations

import base64
import io
import os
from datetime import datetime
from functools import lru_cache
from typing import Any

import requests
from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from models.schemas import BirthInput, MoonMovementReportRequest
from pdf.mobile_report import render_mobile_cover
from services.chart_service import compute_kp_json
from services.dasa_service import (
    major_vdasha,
    sub_vdasha,
    sub_sub_vdasha,
    sub_sub_sub_vdasha,
)

VIM_ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
ABBREVIATIONS = {
    "Ketu": "Ke", "Venus": "Ve", "Sun": "Su", "Moon": "Mo", "Mars": "Ma",
    "Rahu": "Ra", "Jupiter": "Ju", "Saturn": "Sa", "Mercury": "Me",
}
FULL_NAMES = {v.lower(): k for k, v in ABBREVIATIONS.items()}
BLUE = colors.HexColor("#2563EB")
PALE_BLUE = colors.HexColor("#EFF4FF")
GRID = colors.HexColor("#D7E0EF")
INK = colors.HexColor("#1E293B")
MUTED = colors.HexColor("#64748B")
MOBILE_PAGE_SIZE = (95 * mm, 200 * mm)
MOBILE_MARGIN = 4.5 * mm


def _planet_name(value: Any) -> str:
    text = str(value or "").strip()
    return FULL_NAMES.get(text.lower(), text.title())


def _abbr(value: Any) -> str:
    name = _planet_name(value)
    return ABBREVIATIONS.get(name, name[:2])


def _mobile_date_text(value: Any) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.strptime(str(value)[:10], "%Y-%m-%d")
        return parsed.strftime("%d %b %Y")
    except ValueError:
        return ""


def _cyclic_index(value: str | None, start: str | None) -> int:
    try:
        value_index = VIM_ORDER.index(_planet_name(value))
        start_index = VIM_ORDER.index(_planet_name(start))
        return (value_index - start_index) % len(VIM_ORDER)
    except ValueError:
        return 999


def _cache_headers(client_id: str, authorization: str | None) -> dict[str, str] | None:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "A valid user Bearer token is required when client_id is supplied")
    base = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    if not base.startswith("https://") or not anon_key:
        raise HTTPException(503, "Authorized Moon Movement cache access is not configured")
    headers = {"apikey": anon_key, "Authorization": f"Bearer {token.strip()}"}
    try:
        user = requests.get(f"{base}/auth/v1/user", headers=headers, timeout=10)
        if user.status_code in (401, 403):
            raise HTTPException(401, "Invalid or expired sign-in")
        user.raise_for_status()
        if not user.json().get("id"):
            raise HTTPException(401, "Invalid or expired sign-in")
        allowed = requests.post(
            f"{base}/rest/v1/rpc/can_access_assigned_client",
            headers=headers, json={"_client_id": client_id}, timeout=10,
        )
        allowed.raise_for_status()
        if allowed.json() is not True:
            raise HTTPException(403, "Client is unavailable or access is not permitted")
    except HTTPException:
        raise
    except requests.RequestException:
        raise HTTPException(503, "Could not verify access to the saved client") from None
    headers["Prefer"] = "return=minimal"
    return headers


def _cached_dates(client_id: str, headers: dict[str, str], chart: dict[str, Any]) -> dict[int, dict[str, Any]] | None:
    base = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    params = {
        "select": "bhava_number,da_planet,bh_planet,an_planet,sn_planet,da_start,da_end,bh_start,bh_end,an_start,an_end,sn_start,sn_end",
        "client_id": f"eq.{client_id}",
        "order": "bhava_number.asc",
    }
    try:
        response = requests.get(f"{base}/rest/v1/client_bhava_dates", headers=headers, params=params, timeout=10)
        if response.status_code in (401, 403):
            return None  # RLS can hide cache rows from assigned staff; recompute safely.
        response.raise_for_status()
        rows = response.json()
    except (requests.RequestException, ValueError):
        return None
    houses = sorted(chart.get("houses", []), key=lambda row: int(row.get("house_id", 0)))
    if len(rows) != 12 or len(houses) != 12:
        return None
    by_number = {int(row["bhava_number"]): row for row in rows}
    for house in houses:
        row = by_number.get(int(house["house_id"]))
        if not row or any(
            _abbr(row.get(cache_col)).lower() != _abbr(house.get(chart_col)).lower()
            for cache_col, chart_col in (
                ("da_planet", "nakshatra_lord"), ("bh_planet", "sub_lord"),
                ("an_planet", "sub_sub_lord"), ("sn_planet", "sub_sub_sub_lord"),
            )
        ):
            return None
    return by_number


def _save_dates(client_id: str, headers: dict[str, str], chart: dict[str, Any], date_map: dict[int, dict[str, Any]]) -> None:
    """Best-effort RLS-scoped cache write; a denied write never blocks the report."""
    base = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    try:
        user = requests.get(f"{base}/auth/v1/user", headers=headers, timeout=10).json()
        uid = user.get("id")
        if not uid:
            return
        rows = []
        for house in chart.get("houses", []):
            number = int(house["house_id"])
            dates = date_map.get(number, {})
            rows.append({
                "client_id": client_id, "user_id": uid, "bhava_number": number,
                "da_planet": house.get("nakshatra_lord") or "-",
                "bh_planet": house.get("sub_lord") or "-",
                "an_planet": house.get("sub_sub_lord") or "-",
                "sn_planet": house.get("sub_sub_sub_lord") or "-",
                **{key: dates.get(key) or None for key in (
                    "da_start", "da_end", "bh_start", "bh_end", "an_start", "an_end", "sn_start", "sn_end",
                )},
            })
        write_headers = {**headers, "Prefer": "resolution=merge-duplicates,return=minimal"}
        requests.post(
            f"{base}/rest/v1/client_bhava_dates?on_conflict=client_id,bhava_number",
            headers=write_headers, json=rows, timeout=15,
        )
    except Exception:
        return


def _compute_date_map(request: MoonMovementReportRequest, chart: dict[str, Any]) -> dict[int, dict[str, Any]]:
    dob = datetime.strptime(request.date_of_birth, "%Y-%m-%d").date()
    parts = request.time_of_birth.split(":")
    birth = BirthInput(
        year=dob.year, month=dob.month, day=dob.day,
        hour=int(parts[0]), minutes=int(parts[1]), seconds=int(parts[2]) if len(parts) > 2 else 0,
        latitude=request.latitude, longitude=request.longitude, timezone=request.timezone,
    )
    major = major_vdasha(birth).get("major_dasha", [])
    major_by_planet = {_planet_name(item.get("planet")): item for item in major}
    bhukti_cache: dict[str, list[dict[str, Any]]] = {}
    antara_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}
    sukshma_cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    output: dict[int, dict[str, Any]] = {}
    for house in chart.get("houses", []):
        bhava = int(house["house_id"])
        da = _planet_name(house.get("nakshatra_lord"))
        bh = _planet_name(house.get("sub_lord"))
        an = _planet_name(house.get("sub_sub_lord"))
        sn = _planet_name(house.get("sub_sub_sub_lord"))
        da_period = major_by_planet.get(da)
        dates: dict[str, Any] = {key: None for key in (
            "da_start", "da_end", "bh_start", "bh_end", "an_start", "an_end", "sn_start", "sn_end",
        )}
        if not da_period:
            output[bhava] = dates
            continue
        dates["da_start"], dates["da_end"] = da_period.get("start"), da_period.get("end")
        if da not in bhukti_cache:
            bhukti_cache[da] = sub_vdasha(birth, da).get("bhukti", [])
        bh_period = next((p for p in bhukti_cache[da] if _planet_name(p.get("planet")) == bh), None)
        if not bh_period:
            output[bhava] = dates
            continue
        dates["bh_start"], dates["bh_end"] = bh_period.get("start"), bh_period.get("end")
        if (da, bh) not in antara_cache:
            antara_cache[(da, bh)] = sub_sub_vdasha(birth, da, bh).get("antara", [])
        an_period = next((p for p in antara_cache[(da, bh)] if _planet_name(p.get("planet")) == an), None)
        if not an_period:
            output[bhava] = dates
            continue
        dates["an_start"], dates["an_end"] = an_period.get("start"), an_period.get("end")
        if (da, bh, an) not in sukshma_cache:
            sukshma_cache[(da, bh, an)] = sub_sub_sub_vdasha(birth, da, bh, an).get("pratyantara", [])
        sn_period = next((p for p in sukshma_cache[(da, bh, an)] if _planet_name(p.get("planet")) == sn), None)
        if sn_period:
            dates["sn_start"], dates["sn_end"] = sn_period.get("start"), sn_period.get("end")
        output[bhava] = dates
    return output


@lru_cache(maxsize=1)
def _bhava_values() -> tuple[tuple[int, str], ...]:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise HTTPException(503, "Moon Movement Bhava Values database is not configured")
    try:
        import psycopg

        with psycopg.connect(database_url, connect_timeout=10) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    'SELECT "Bhava_No", "Bhava_Value" FROM "Bhava_Values" ORDER BY "Bhava_No" ASC'
                )
                rows = cursor.fetchall()
        result = tuple((int(bhava), str(value)) for bhava, value in rows if bhava and value)
        if not result:
            raise ValueError("empty Bhava Values reference")
        return result
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Moon Movement reference data is temporarily unavailable") from None


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("MoonTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=11.5,
                                leading=14, textColor=colors.HexColor("#0F35AB"), alignment=TA_CENTER,
                                spaceAfter=4*mm, keepWithNext=True),
        "heading": ParagraphStyle("MoonHeading", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=9.5,
                                   leading=11.5, textColor=colors.HexColor("#0F35AB"), spaceAfter=2*mm),
        "body": ParagraphStyle("MoonBody", parent=base["BodyText"], fontName="Helvetica", fontSize=7.5,
                               leading=9.5, textColor=INK),
        "muted": ParagraphStyle("MoonMuted", parent=base["BodyText"], fontName="Helvetica", fontSize=6.8,
                                leading=8.2, textColor=MUTED),
        "chart": ParagraphStyle("MoonChart", parent=base["BodyText"], fontName="Helvetica", fontSize=7.2,
                                leading=10, textColor=INK, splitLongWords=False),
        "mobile_item": ParagraphStyle("MoonItem", parent=base["BodyText"], fontName="Helvetica-Bold",
                                       fontSize=7.6, leading=9.2, textColor=BLUE, splitLongWords=False),
        "mobile_dates": ParagraphStyle("MoonDates", parent=base["BodyText"], fontName="Helvetica-Bold",
                                        fontSize=7.2, leading=8.8, textColor=INK, splitLongWords=False),
        "value": ParagraphStyle("MoonValue", parent=base["BodyText"], fontName="Helvetica", fontSize=6.8,
                                leading=8, textColor=INK),
    }


def _ordered_chart_rows(chart: dict[str, Any], date_map: dict[int, dict[str, Any]], request: MoonMovementReportRequest):
    houses = sorted(chart.get("houses", []), key=lambda house: int(house["house_id"]))
    moon = next((item for item in chart.get("planets", []) if item.get("planet_name") == "Moon"), None)
    moon_start = _planet_name(moon.get("nakshatra_lord")) if moon else "Ketu"

    def key(house):
        da, bh, an, sn = (house.get("nakshatra_lord"), house.get("sub_lord"), house.get("sub_sub_lord"), house.get("sub_sub_sub_lord"))
        return (_cyclic_index(da, moon_start), _cyclic_index(bh, da),
                _cyclic_index(an, bh), _cyclic_index(sn, an))

    houses.sort(key=key)
    rows = []
    for house in houses:
        dates = date_map.get(int(house["house_id"]), {})
        rows.append([
            str(house["house_id"]), _abbr(house.get("sign_lord")), _abbr(house.get("nakshatra_lord")),
            _abbr(house.get("sub_lord")), _abbr(house.get("sub_sub_lord")),
            _abbr(house.get("sub_sub_sub_lord")), f"{float(house.get('full_degree') or 0):.2f}",
            dates.get("sn_start") or "", dates.get("sn_end") or "",
        ])
    if moon:
        override = request.moon_override or {}
        moon_row = dict(moon)
        if request.moon_override_enabled:
            moon_row["nakshatra_lord"] = override.get("nl") or moon.get("nakshatra_lord")
            moon_row["sub_lord"] = override.get("psu") or moon.get("sub_lord")
            moon_row["sub_sub_lord"] = override.get("ssl") or moon.get("sub_sub_lord")
            moon_row["sub_sub_sub_lord"] = override.get("skl") or moon.get("sub_sub_sub_lord")
        moon_key = key(moon_row)
        insert_at = next((i for i, house in enumerate(houses) if moon_key < key(house)), len(rows))
        rows.insert(insert_at, [
            "Mo", _abbr(moon_row.get("sign_lord")), _abbr(moon_row.get("nakshatra_lord")),
            _abbr(moon_row.get("sub_lord")), _abbr(moon_row.get("sub_sub_lord")),
            _abbr(moon_row.get("sub_sub_sub_lord")), f"{float(moon_row.get('full_degree') or 0):.2f}",
            request.date_of_birth, "",
        ])
    return rows


def create_moon_movement_pdf(request: MoonMovementReportRequest, authorization: str | None = None) -> bytes:
    chart = compute_kp_json(
        request.date_of_birth, request.time_of_birth, request.latitude, request.longitude,
        request.timezone, request.ayanamsa,
    )
    if len(chart.get("houses", [])) != 12:
        raise HTTPException(422, "Invalid birth details: expected 12 natal bhavas")
    headers = _cache_headers(str(request.client_id), authorization) if request.client_id else None
    date_map = _cached_dates(str(request.client_id), headers, chart) if headers else None
    if date_map is None:
        date_map = _compute_date_map(request, chart)
        if headers and request.client_id:
            _save_dates(str(request.client_id), headers, chart, date_map)

    client = {
        "name": request.name,
        "date_of_birth": request.date_of_birth,
        "time_of_birth": request.time_of_birth,
        "place": request.place or "",
        "timezone": f"UTC{request.timezone:+g}",
        "generated_on": datetime.now().strftime("%d-%m-%Y"),
    }
    cover_pdf = render_mobile_cover(client, "moon-movement")
    body_buf = io.BytesIO()
    styles = _styles()
    doc = SimpleDocTemplate(body_buf, pagesize=MOBILE_PAGE_SIZE,
                            rightMargin=MOBILE_MARGIN, leftMargin=MOBILE_MARGIN,
                            topMargin=6*mm, bottomMargin=8*mm, title=f"Moon Movement - {request.name}",
                            author="Time Science")
    story: list[Any] = []
    chart_rows = _ordered_chart_rows(chart, date_map, request)
    story.append(Paragraph("Moon Movement Bhava Chart", styles["title"]))
    story.append(Paragraph(
        f"{request.name} · Generated {datetime.now().strftime('%d/%m/%Y')}", styles["muted"],
    ))
    story.append(Spacer(1, 4*mm))
    chart_table_data = [["Item", "From – To"]]
    for row in chart_rows:
        label = "Moon" if row[0] == "Mo" else f"Bhava {row[0]}"
        start_date, end_date = _mobile_date_text(row[7]), _mobile_date_text(row[8])
        date_range = f"{start_date or '—'} → {end_date or '—'}"
        technical = (
            f'<font color="#64748B" size="6">SL {row[1]} · DA {row[2]} · BH {row[3]}<br/>'
            f'AN {row[4]} · SN {row[5]} · {row[6]}°</font>'
        )
        chart_table_data.append([
            Paragraph(f"<b>{label}</b><br/>{technical}", styles["mobile_item"]),
            Paragraph(date_range, styles["mobile_dates"]),
        ])
    chart_table = LongTable(
        chart_table_data,
        colWidths=[48*mm, 38*mm],
        repeatRows=1, hAlign="CENTER", splitByRow=1,
    )
    chart_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7.2),
        ("FONTNAME", (1, 1), (1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (1, 1), (1, -1), colors.HexColor("#1E293B")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE_BLUE]),
        ("LINEBELOW", (0, 0), (-1, -1), .3, GRID),
        ("LINEAFTER", (0, 0), (0, -1), .5, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, 0), 5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
        ("TOPPADDING", (0, 1), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 7),
    ]))
    story += [chart_table, PageBreak(), Paragraph("Moon Movement Bhava Chart - Legend Explanation", styles["title"])]
    legend = [
        ("Highly Favorable", "80% - 90% probability of occurrence", colors.HexColor("#22C55E"), "+"),
        ("Moderately Favorable (Supportive)", "60% - 70% probability of occurrence", colors.HexColor("#3B82F6"), "+"),
        ("Neutral", "30% - 40% probability of occurrence", colors.HexColor("#9CA3AF"), "-"),
        ("Unfavorable", "10% - 20% probability of occurrence", colors.HexColor("#EF4444"), "x"),
    ]
    legend_rows = [[Paragraph(
        f'<font color="{color.hexval()}"><b>{mark} {label}</b></font><br/>{desc}',
        styles["chart"],
    )] for label, desc, color, mark in legend]
    legend_table = Table(legend_rows, colWidths=[86*mm], hAlign="CENTER")
    legend_table.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, -2), .4, GRID),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story += [legend_table, Spacer(1, 5*mm), Paragraph(
        "Note: These probabilities are indicative and may change based on the combined influence of Dasa lords and Bhava significators.",
        styles["muted"],
    ), PageBreak()]

    value_rows = _bhava_values()
    values_by_bhava: dict[int, list[str]] = {}
    for bhava, value in value_rows:
        values_by_bhava.setdefault(bhava, []).append(value)
    start_year: dict[int, int] = {}
    for bhava, dates in date_map.items():
        try:
            start_year[bhava] = datetime.strptime(str(dates.get("sn_start"))[:10], "%Y-%m-%d").year
        except (TypeError, ValueError):
            continue

    def active_in_year(year: int, bhava: int) -> bool:
        start = start_year.get(bhava)
        if start is None:
            return False
        next_start = start_year.get((bhava % 12) + 1)
        if next_start is None:
            return year >= start
        if next_start == start:
            return False
        return start <= year < next_start if next_start > start else year >= start or year < next_start

    def category(year: int, value_bhava: int) -> str:
        not_good = support = neutral = False
        for active in range(1, 13):
            if not active_in_year(year, active):
                continue
            diff = (value_bhava - active) % 12
            if diff == 0:
                return "good"
            if diff == 1:
                not_good = True
            elif diff == 2:
                support = True
            elif diff == 11:
                neutral = True
        return "notgood" if not_good else "support" if support else "neutral" if neutral else "neutral"

    fills = {"good": colors.HexColor("#22C55E"), "notgood": colors.HexColor("#EF4444"),
             "support": colors.HexColor("#3B82F6"), "neutral": colors.HexColor("#9CA3AF")}
    birth_year = datetime.strptime(request.date_of_birth, "%Y-%m-%d").year
    year_ranges = [(start, start + 4) for start in range(1, 80, 5)]
    all_values = [(bhava, value) for bhava in range(1, 13) for value in values_by_bhava.get(bhava, [])]
    for age_start, age_end in year_ranges:
        decade_years = [birth_year + age_start - 1 + offset for offset in range(5)]
        story.append(Spacer(1, 5*mm))
        for half in range(1):
            years = decade_years[half * 5:(half + 1) * 5]
            year_start, year_end = years[0], years[-1]
            ranked_values = []
            for original_index, (bhava, value) in enumerate(all_values):
                statuses = [category(year, bhava) for year in years]
                good_count = statuses.count("good")
                support_count = statuses.count("support")
                has_favorable = good_count > 0 or support_count > 0
                ranked_values.append((
                    0 if has_favorable else 1,
                    -good_count if has_favorable else 0,
                    -support_count if has_favorable else 0,
                    original_index, bhava, value, statuses,
                ))
            ranked_values.sort(key=lambda item: item[:4])
            data = [
                [f"Bhava Values - Age {age_start} to {age_end} · {year_start}–{year_end}", *([""] * 5)],
                ["Bhava Value", *map(str, years)],
            ]
            status_marks = {"good": "+", "support": "+", "neutral": "−", "notgood": "x"}
            for _, _, _, _, _bhava, value, statuses in ranked_values:
                indicators = [status_marks[status] for status in statuses]
                data.append([Paragraph(value, styles["body"]), *indicators])
            widths = [38*mm] + [9.6*mm] * 5
            value_table = LongTable(data, colWidths=widths, repeatRows=2, hAlign="CENTER", splitByRow=1)
            ts = [
                ("SPAN", (0, 0), (-1, 0)),
                ("BACKGROUND", (0, 0), (-1, 1), PALE_BLUE),
                ("TEXTCOLOR", (0, 0), (-1, 1), BLUE),
                ("FONTNAME", (0, 0), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 9),
                ("FONTSIZE", (0, 1), (-1, 1), 6.4),
                ("FONTNAME", (0, 2), (0, -1), "Helvetica"),
                ("FONTSIZE", (0, 2), (0, -1), 6.8),
                ("FONTNAME", (1, 2), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (1, 2), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, 1), .35, GRID),
                ("LINEBELOW", (0, 2), (-1, -1), .3, GRID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5.5),
            ]
            for row_index, (_, _, _, _, bhava, _value, statuses) in enumerate(ranked_values, start=2):
                if row_index % 2 == 0:
                    ts.append(("BACKGROUND", (0, row_index), (-1, row_index), colors.HexColor("#FAFAFF")))
                for col_index, status in enumerate(statuses, start=1):
                    ts.append((
                        "TEXTCOLOR", (col_index, row_index), (col_index, row_index),
                        fills[status],
                    ))
            value_table.setStyle(TableStyle(ts))
            story.append(value_table)
            if half == 0:
                story.append(Spacer(1, 3*mm))
        story.append(Spacer(1, 2*mm))
    legend_data = [[
        Paragraph('<font color="#22C55E"><b>+ Highly Favorable</b></font><br/>80%–90%', styles["muted"]),
        Paragraph('<font color="#3B82F6"><b>+ Moderately Favorable</b></font><br/>60%–70%', styles["muted"]),
        Paragraph('<font color="#9CA3AF"><b>− Neutral</b></font><br/>30%–40%', styles["muted"]),
        Paragraph('<font color="#EF4444"><b>x Unfavorable</b></font><br/>10%–20%', styles["muted"]),
    ]]
    legend_table = Table(legend_data, colWidths=[21.5*mm] * 4, hAlign="CENTER")
    legend_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 1),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(legend_table)

    doc.build(story)
    cover_reader, body_reader = PdfReader(io.BytesIO(cover_pdf)), PdfReader(io.BytesIO(body_buf.getvalue()))
    writer = PdfWriter()
    for page in cover_reader.pages:
        writer.add_page(page)
    for page in body_reader.pages:
        writer.add_page(page)
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


def insert_moon_movement_pages(main_pdf_base64: str, moon_pdf_base64: str, insert_after_page: int) -> bytes:
    try:
        main = PdfReader(io.BytesIO(base64.b64decode(main_pdf_base64, validate=True)))
        moon = PdfReader(io.BytesIO(base64.b64decode(moon_pdf_base64, validate=True)))
        if not main.pages or len(moon.pages) < 2 or insert_after_page < 1 or insert_after_page > len(main.pages):
            raise ValueError("Invalid PDF page insertion point")
        writer = PdfWriter()
        for page in main.pages[:insert_after_page]:
            writer.add_page(page)
        for page in moon.pages[1:]:
            writer.add_page(page)
        for page in main.pages[insert_after_page:]:
            writer.add_page(page)
        output = io.BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception as exc:
        raise HTTPException(400, f"Could not insert Moon Movement pages: {exc}") from None
