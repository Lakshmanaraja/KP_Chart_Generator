"""Generic DBA/transit windows and marriage/child-birth prediction reports."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from io import BytesIO
import logging
import re
import base64
import time as time_module
from types import SimpleNamespace
from typing import Any

from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, KeepTogether, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from models.schemas import (
    PlanetLordSummaryRequest,
    PredictionPeriodsRequest,
    PredictionReportBatchRequest,
    PredictionReportRequest,
    ReportRequest,
)
from pdf.desktop_report import render_desktop_pdf
from pdf.mobile_report import H as MOBILE_H, W as MOBILE_W, render_mobile_pdf
from services.chart_service import compute_kp_json
from services.dasa_service import calculate_antaras, calculate_bhuktis, compute_major_dasha
from services.planet_lord_summary_service import PLANET_ABBREVIATIONS, _calculate as calculate_planet_summary
from services.report_service import NoTraitsFoundError, _pdf
from services.transit_service import get_star_transits_for_cusps
from utils.date_utils import find_sub_lord_recursive, get_moon_longitude, get_nak_charan_and_pos, to_julian_day


logger = logging.getLogger(__name__)

BHAVA_GROUPS = ((1, 5, 9), (2, 6, 10), (3, 7, 11), (4, 8, 12))


def bhava_group(bhava_number: int) -> tuple[int, ...]:
    for group in BHAVA_GROUPS:
        if bhava_number in group:
            return group
    raise ValueError("bhava_number must be from 1 to 12")


def add_calendar_years(value: date, years: int) -> date:
    """Add calendar years, clamping leap day to the last day of February."""
    target_year = value.year + years
    try:
        return value.replace(year=target_year)
    except ValueError:
        return value.replace(year=target_year, day=28)


def _window(request: PredictionPeriodsRequest | PredictionReportRequest) -> tuple[date, date]:
    client_tz = timezone(timedelta(hours=request.timezone))
    start = request.from_date or datetime.now(client_tz).date()
    to_date = getattr(request, "to_date", None)
    if to_date is not None:
        if to_date < start:
            raise HTTPException(422, "to_date must be on or after from_date")
        return start, to_date + timedelta(days=1)
    return start, add_calendar_years(start, request.duration_years)


def _time_parts(value: str) -> tuple[int, int, int]:
    parts = [int(part) for part in value.split(":")]
    if len(parts) == 2:
        parts.append(0)
    if len(parts) != 3:
        raise ValueError("time_of_birth must use HH:MM or HH:MM:SS")
    return parts[0], parts[1], parts[2]


def _birth_times(request: PredictionPeriodsRequest | PredictionReportRequest):
    year, month, day = (int(part) for part in request.date_of_birth.split("-"))
    hour, minute, second = _time_parts(request.time_of_birth)
    local_birth = datetime(year, month, day, hour, minute, second)
    utc_birth = local_birth - timedelta(hours=request.timezone)
    julian_day = to_julian_day(
        utc_birth.year, utc_birth.month, utc_birth.day,
        utc_birth.hour, utc_birth.minute, utc_birth.second,
    )
    moon_longitude = get_moon_longitude(julian_day, request.latitude, request.longitude)
    return local_birth, moon_longitude


def _overlaps(start: datetime, end: datetime, window_start: datetime, window_end: datetime) -> bool:
    return start < window_end and end > window_start


def _period_json(period: dict[str, Any]) -> dict[str, str]:
    return {
        "start": period["start"].isoformat(),
        "end": period["end"].isoformat(),
    }


def get_dba_periods(request: PredictionPeriodsRequest) -> dict[str, Any]:
    start_date, end_date = _window(request)
    try:
        birth_datetime, moon_longitude = _birth_times(request)
        major_periods = compute_major_dasha(birth_datetime, moon_longitude)
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(422, f"Invalid birth details: {exc}") from None

    start = datetime.combine(start_date, time.min)
    end = datetime.combine(end_date, time.min)
    bhukti_periods: list[dict[str, str]] = []
    antara_periods: list[dict[str, str]] = []
    for mahadasha in major_periods:
        bhuktis = calculate_bhuktis(mahadasha["planet"], mahadasha["start"], mahadasha["end"])
        for bhukti in bhuktis:
            if _overlaps(bhukti["start"], bhukti["end"], start, end):
                bhukti_periods.append({
                    "mahadasha": mahadasha["planet"],
                    "mahadasha_start": mahadasha["start"].isoformat(),
                    "mahadasha_end": mahadasha["end"].isoformat(),
                    "bhukthi": bhukti["planet"],
                    **_period_json(bhukti),
                })
            antaras = calculate_antaras(bhukti["planet"], bhukti["start"], bhukti["end"])
            for antara in antaras:
                if _overlaps(antara["start"], antara["end"], start, end):
                    antara_periods.append({
                        "mahadasha": mahadasha["planet"],
                        "mahadasha_start": mahadasha["start"].isoformat(),
                        "mahadasha_end": mahadasha["end"].isoformat(),
                        "bhukthi": bhukti["planet"],
                        "bhukthi_start": bhukti["start"].isoformat(),
                        "bhukthi_end": bhukti["end"].isoformat(),
                        "antara": antara["planet"],
                        **_period_json(antara),
                    })

    return {
        "from_date": start_date.isoformat(),
        "end_date_exclusive": end_date.isoformat(),
        "duration_years": request.duration_years,
        "bhava_number": request.bhava_number,
        "bhukti_periods": bhukti_periods,
        "antara_periods": antara_periods,
    }


def _transit_window(start_date: date, end_date: date, offset_hours: float) -> tuple[str, str]:
    local_zone = timezone(timedelta(hours=offset_hours))
    start_local = datetime.combine(start_date, time.min, tzinfo=local_zone)
    end_local = datetime.combine(end_date, time.min, tzinfo=local_zone)
    return (
        start_local.astimezone(timezone.utc).isoformat(),
        end_local.astimezone(timezone.utc).isoformat(),
    )


def _as_utc_datetime(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def get_transit_periods(request: PredictionPeriodsRequest, *, consolidate_house_periods: bool = False) -> dict[str, Any]:
    start_date, end_date = _window(request)
    try:
        chart = compute_kp_json(
            request.date_of_birth,
            ":".join(str(part).zfill(2) for part in _time_parts(request.time_of_birth)),
            request.latitude,
            request.longitude,
            request.timezone,
            request.ayanamsa,
        )
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(422, f"Invalid birth details: {exc}") from None

    cusps = [
        {"house_id": house["house_id"], "full_degree": house.get("full_degree")}
        for house in chart.get("houses", [])
        if house.get("house_id") is not None and house.get("full_degree") is not None
    ]
    if len(cusps) != 12:
        raise HTTPException(422, "Could not calculate all 12 natal cusps")

    interval_start, interval_end = _transit_window(start_date, end_date, request.timezone)
    requested_start = datetime.fromisoformat(interval_start).astimezone(timezone.utc)
    requested_end = datetime.fromisoformat(interval_end).astimezone(timezone.utc)
    # Query only the selected window. The transit query itself includes rows
    # that began before the window when their exit date overlaps its start.
    rows = get_star_transits_for_cusps(cusps, interval_start, interval_end)
    group = bhava_group(request.bhava_number)
    secondary = [bhava for bhava in group if bhava != request.bhava_number]
    candidates = []
    for row in rows:
        actual_bhava = row.get("bhava")
        if actual_bhava not in group:
            continue
        try:
            row_start = _as_utc_datetime(row["date"])
            row_end = _as_utc_datetime(row["exit_date"])
        except (KeyError, TypeError, ValueError):
            continue
        if row_start >= requested_end or row_end <= requested_start:
            continue
        candidates.append({
            **row,
            "actual_bhava": actual_bhava,
            "bhava_type": "primary" if actual_bhava == request.bhava_number else "secondary",
            "primary_bhava": request.bhava_number,
            "secondary_bhavas": secondary,
        })
    filtered = (
        _consolidate_bhava_transits(candidates, requested_start, requested_end)
        if consolidate_house_periods else candidates
    )
    return {
        "from_date": start_date.isoformat(),
        "end_date_exclusive": end_date.isoformat(),
        "duration_years": request.duration_years,
        "bhava_number": request.bhava_number,
        "bhava_group": list(group),
        "secondary_bhavas": secondary,
        "transit_periods": filtered,
    }



def _consolidate_bhava_transits(
    rows: list[dict[str, Any]], window_start: datetime, window_end: datetime
) -> list[dict[str, Any]]:
    """Join adjacent nakshatra rows into continuous planet-in-bhava periods."""
    grouped: dict[tuple[str, int], list[tuple[datetime, datetime, dict[str, Any]]]] = {}
    for row in rows:
        try:
            start = _as_utc_datetime(row["date"])
            end = _as_utc_datetime(row["exit_date"])
            house = int(row["actual_bhava"])
        except (KeyError, TypeError, ValueError):
            continue
        if end > start:
            grouped.setdefault((str(row.get("planet") or ""), house), []).append((start, end, row))

    merged: list[dict[str, Any]] = []
    for (planet, house), intervals in grouped.items():
        intervals.sort(key=lambda item: (item[0], item[1]))
        current_start = current_end = None
        current = None
        current_exit_degree = None
        stars: set[str] = set()

        def append_current():
            if current_start is None or current_end is None or current is None:
                return
            if current_start < window_end and current_end > window_start:
                merged.append({
                    **current,
                    "planet": planet,
                    "actual_bhava": house,
                    "date": current_start.isoformat(),
                    "exit_date": current_end.isoformat(),
                    "exit_degree": current_exit_degree,
                    "stars": sorted(stars),
                })

        for start, end, row in intervals:
            if current_start is None:
                current_start, current_end, current = start, end, row
                current_exit_degree = row.get("exit_degree")
                stars = {str(row.get("star"))} if row.get("star") else set()
            elif start <= current_end:
                if end > current_end:
                    current_end = end
                    current_exit_degree = row.get("exit_degree")
                if row.get("star"):
                    stars.add(str(row["star"]))
            else:
                append_current()
                current_start, current_end, current = start, end, row
                current_exit_degree = row.get("exit_degree")
                stars = {str(row.get("star"))} if row.get("star") else set()
        append_current()

    return sorted(merged, key=lambda row: (_as_utc_datetime(row["date"]), row["planet"], row["actual_bhava"]))

def _format_cover_dob(raw: Any) -> str:
    """Format birth date as 'dd / mmm / YYYY' with English short month (e.g. '15 / Jan / 1995')."""
    if isinstance(raw, date):
        return raw.strftime("%d / %b / %Y")
    text = str(raw or "").strip()
    if not text:
        return ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%d / %b / %Y")
        except ValueError:
            continue
    return text


def _format_cover_tob(raw: Any) -> str:
    """Format birth time (original or corrected) with explicit AM/PM across all languages."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if re.search(r"\b(am|pm)\b", text, re.IGNORECASE):
        return re.sub(r"\b(am|pm)\b", lambda m: m.group(1).upper(), text, flags=re.IGNORECASE)
    match = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text)
    if not match:
        return text
    hour, minute = int(match.group(1)), int(match.group(2))
    second = int(match.group(3)) if match.group(3) is not None else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return text
    suffix = "AM" if hour < 12 else "PM"
    hour12 = hour % 12 or 12
    if second:
        return f"{hour12:02d}:{minute:02d}:{second:02d} {suffix}"
    return f"{hour12:02d}:{minute:02d} {suffix}"


def _report_cover(request: PredictionReportRequest, kind: str = "report") -> bytes:
    is_prediction = kind in {"marriage", "child-birth", "property-guidance"}
    client = {
        "name": request.name,
        "date_of_birth": _format_cover_dob(request.date_of_birth) if is_prediction else request.date_of_birth,
        "time_of_birth": _format_cover_tob(request.time_of_birth) if is_prediction else request.time_of_birth,
        "place": request.place,
        "timezone": f"UTC{'+' if request.timezone >= 0 else ''}{request.timezone:g}",
    }
    if kind in {"marriage", "child-birth", "property-guidance"}:
        if request.version == "desktop":
            return render_desktop_pdf([], client, kind)
        return render_mobile_pdf([], client, kind)

    report_request = ReportRequest(
        name=request.name,
        date_of_birth=request.date_of_birth,
        time_of_birth=request.time_of_birth,
        latitude=request.latitude,
        longitude=request.longitude,
        timezone=request.timezone,
        place=request.place,
        ayanamsa=request.ayanamsa,
        version=request.version,
        text_source="report",
        report_type="character_assessment",
        gender=request.gender,
        extra_tags=request.extra_tags,
        topics=request.topics,
        include_sn=request.include_sn,
        include_sk=request.include_sk,
    )
    try:
        return _pdf(report_request)
    except NoTraitsFoundError:
        if request.version == "desktop":
            return render_desktop_pdf([], client, "report")
        return render_mobile_pdf([], client, "report")



def _prediction_significators(
    request: PredictionReportRequest | PredictionPeriodsRequest,
    bhavas: tuple[int, ...],
) -> dict[str, Any]:
    """Classify natal planets by house location and cuspal summary links."""
    try:
        chart = compute_kp_json(
            request.date_of_birth,
            ":".join(str(part).zfill(2) for part in _time_parts(request.time_of_birth)),
            request.latitude,
            request.longitude,
            request.timezone,
            request.ayanamsa,
        )
        options = PlanetLordSummaryRequest(
            date_of_birth=request.date_of_birth,
            time_of_birth=request.time_of_birth,
            latitude=request.latitude,
            longitude=request.longitude,
            timezone=request.timezone,
            ayanamsa=request.ayanamsa,
        )
        summary = calculate_planet_summary({"cusps": chart.get("houses", []), "planets": chart.get("planets", [])}, options)
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(422, f"Invalid birth details: {exc}") from None

    by_bhava: dict[int, dict[str, list[str]]] = {}
    planet_rows = {row["planet_name"]: row for row in summary["rows"]}
    combined_values: dict[str, str] = {}
    location_values: dict[str, str] = {}
    cuspal_link_values: dict[str, str] = {}
    cusp_rows = chart.get("houses", [])
    lord_columns = (
        ("nl_lord", "nl_bhavas"),
        ("su_lord", "su_bhavas"),
        ("ss_lord", "ss_bhavas"),
        ("sk_lord", "sk_bhavas"),
    )
    for planet, row in planet_rows.items():
        location_values[planet] = row.get("location_value", "")
        values = [location_values[planet]]
        for lord_field, bhava_field in lord_columns:
            lord = row.get(lord_field)
            if not lord:
                continue
            abbreviation = PLANET_ABBREVIATIONS.get(str(lord), str(lord))
            linked_planet_bhavas = row.get(bhava_field) or []
            bhava_text = ",".join(str(value) for value in linked_planet_bhavas) if linked_planet_bhavas else "-"
            values.append(f"{abbreviation}({bhava_text})")
        combined_values[planet] = "-".join(values)
        cuspal_link_values[planet] = row.get("cuspal_link_value", "")

    for bhava in bhavas:
        located: list[str] = []
        interlinked: list[str] = []
        for row in summary["rows"]:
            planet = str(row["planet_name"])
            if row.get("location") == bhava:
                located.append(planet)
                continue
            # Match the Planet Lord Summary columns directly. PL/location is
            # represented by Location above; Cuspal Links use NL, SU, SS, SK.
            linked_bhavas = {
                int(value)
                for field in ("nl", "su", "ss", "sk")
                for value in (row.get("cuspal_link_bhavas", {}).get(field) or [])
            }
            if bhava in linked_bhavas:
                interlinked.append(planet)
        by_bhava[bhava] = {"location": located, "cuspal_interlink": interlinked}
    planet_lord_values = {
        PLANET_ABBREVIATIONS.get(planet, planet): value
        for planet, value in combined_values.items()
    }
    return {
        "bhavas": by_bhava,
        "cusps": cusp_rows,
        "combined_values": combined_values,
        "location_values": location_values,
        "cuspal_link_values": cuspal_link_values,
        "planet_lord_values": planet_lord_values,
        "planet_location_values": {
            PLANET_ABBREVIATIONS.get(planet, planet): value
            for planet, value in location_values.items()
        },
        "planet_cuspal_link_values": {
            PLANET_ABBREVIATIONS.get(planet, planet): value
            for planet, value in cuspal_link_values.items()
        },
    }


def _transit_location_and_cuspal_values(
    planet: str, degree: Any, cusps: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    if degree is None or not planet:
        return None, None
    try:
        degree = float(degree)
        _, _, nakshatra_lord, _, position_in_nakshatra, nakshatra_size = get_nak_charan_and_pos(degree)
        sub_lords = find_sub_lord_recursive(position_in_nakshatra, nakshatra_size, nakshatra_lord, levels=3)
        transit_planet = {
            "name": planet,
            "deg": degree,
            "nakshatra_lord": nakshatra_lord,
            "sub_lord": sub_lords[0] if len(sub_lords) > 0 else None,
            "sub_sub_lord": sub_lords[1] if len(sub_lords) > 1 else None,
            "sub_sub_sub_lord": sub_lords[2] if len(sub_lords) > 2 else None,
        }
        summary = calculate_planet_summary(
            {"cusps": cusps, "planets": [transit_planet]},
            SimpleNamespace(
                moon_override_enabled=False, moon_override=None,
                location_include=True, include_original_moon=False,
            ),
        )
        rows = summary.get("rows", [])
    except (TypeError, ValueError, IndexError, KeyError, HTTPException):
        return None, None
    row = next((row for row in rows if row.get("planet_name") == planet), None)
    return (row.get("location_value"), row.get("cuspal_link_value")) if row else (None, None)


def _dba_planet_periods(
    dba: dict[str, Any],
    selected_planets: set[str],
    combined_values: dict[str, str] | None = None,
    location_values: dict[str, str] | None = None,
    cuspal_link_values: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return matching periods plus date-hidden ancestors needed to show their hierarchy."""
    records: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    parents: dict[tuple[str, str, str, str], tuple[str, str, str, str]] = {}

    def ensure(level: str, planet: Any, start: Any, end: Any) -> tuple[str, str, str, str] | None:
        if not planet or not start or not end:
            return None
        raw_start, raw_end = str(start), str(end)
        key = (level, str(planet), raw_start, raw_end)
        record = records.setdefault(key, {
            "level": level,
            "planet": PLANET_ABBREVIATIONS.get(str(planet), str(planet)),
            "start": raw_start[:10],
            "end": raw_end[:10],
            "show_dates": str(planet) in selected_planets,
            "combined_value": (
                cuspal_link_values.get(str(planet)) if cuspal_link_values and str(planet) in selected_planets
                else location_values.get(str(planet)) if location_values and str(planet) in selected_planets
                else combined_values.get(str(planet)) if combined_values and str(planet) in selected_planets
                else None
            ),
            "location_value": location_values.get(str(planet)) if location_values and str(planet) in selected_planets else None,
            "cuspal_link_value": cuspal_link_values.get(str(planet)) if cuspal_link_values and str(planet) in selected_planets else None,
        })
        record["show_dates"] = record["show_dates"] or str(planet) in selected_planets
        return key

    for row in dba.get("bhukti_periods", []):
        dasa = ensure("Dasa", row.get("mahadasha"), row.get("mahadasha_start"), row.get("mahadasha_end"))
        bhukthi = ensure("Bhukthi", row.get("bhukthi"), row.get("start"), row.get("end"))
        if dasa and bhukthi:
            parents[bhukthi] = dasa

    for row in dba.get("antara_periods", []):
        dasa = ensure("Dasa", row.get("mahadasha"), row.get("mahadasha_start"), row.get("mahadasha_end"))
        bhukthi = ensure("Bhukthi", row.get("bhukthi"), row.get("bhukthi_start"), row.get("bhukthi_end"))
        antara = ensure("Antara", row.get("antara"), row.get("start"), row.get("end"))
        if dasa and bhukthi:
            parents[bhukthi] = dasa
        if bhukthi and antara:
            parents[antara] = bhukthi

    included = {key for key, row in records.items() if row["show_dates"]}
    for key in tuple(included):
        child = key
        while child in parents:
            parent = parents[child]
            parent_start = date.fromisoformat(records[parent]["start"])
            parent_end = date.fromisoformat(records[parent]["end"])
            child_start = date.fromisoformat(records[child]["start"])
            child_end = date.fromisoformat(records[child]["end"])
            if parent_start <= child_start and parent_end >= child_end:
                included.add(parent)
                child = parent
            else:
                break

    level_order = {"Dasa": 0, "Bhukthi": 1, "Antara": 2}
    return sorted(
        (records[key] for key in included),
        key=lambda row: (row["start"], level_order[row["level"]], row["planet"], row["end"]),
    )


DBA_LEVEL_RANK = {"Dasa": 1, "Bhukthi": 2, "Antara": 3}


def _nest_dba_periods(entries: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Nest periods under their deepest date-enclosing higher-level period."""
    ordered = sorted(entries, key=lambda row: (
        date.fromisoformat(row["start"]), DBA_LEVEL_RANK[row["level"]],
        date.fromisoformat(row["end"]), row["planet"],
    ))
    roots: list[dict[str, Any]] = []
    prior: list[dict[str, Any]] = []
    for entry in ordered:
        node = {**entry, "children": [], "depth": 0}
        child_start, child_end = date.fromisoformat(entry["start"]), date.fromisoformat(entry["end"])
        parents = [candidate for candidate in prior
                   if DBA_LEVEL_RANK[candidate["level"]] < DBA_LEVEL_RANK[entry["level"]]
                   and date.fromisoformat(candidate["start"]) <= child_start
                   and date.fromisoformat(candidate["end"]) >= child_end]
        if parents:
            parent = max(parents, key=lambda candidate: (
                DBA_LEVEL_RANK[candidate["level"]],
                -(date.fromisoformat(candidate["end"]) - date.fromisoformat(candidate["start"])).days,
            ))
            node["depth"] = parent["depth"] + 1
            parent["children"].append(node)
        else:
            roots.append(node)
        prior.append(node)

    def sort_tree(nodes: list[dict[str, Any]]) -> None:
        nodes.sort(key=lambda row: (date.fromisoformat(row["start"]), DBA_LEVEL_RANK[row["level"]], date.fromisoformat(row["end"]), row["planet"]))
        for node in nodes:
            sort_tree(node["children"])

    sort_tree(roots)
    return roots


class DBAHierarchyRow(Flowable):
    """One compact DBA row with a date column and nested-level guide."""
    INDENT = 13

    def __init__(self, row: dict[str, Any], font_size: float, tick_color: str = "#16A34A"):
        super().__init__()
        self.row = row
        self.font_size = font_size
        self.tick_color = tick_color
        self.combined_value = row.get("combined_value")
        self.summary_font_size = max(4.8, font_size - 1.4)
        self.row_height = max(15, int(self.font_size + 6))
        if self.combined_value:
            self.row_height += self.summary_font_size + 2

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        self.height = self.row_height
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        depth = int(self.row["depth"])
        baseline = (
            self.summary_font_size + 3
            if self.combined_value else (self.height - self.font_size) / 2 + 1
        )
        long_period = self.row.get("show_tick")
        if long_period is None:
            long_period = self.row.get("show_dates", True) and _period_exceeds_six_months(
                self.row.get("start"), self.row.get("end")
            )
        tick_color = self.row.get("tick_color", self.tick_color)
        if depth:
            canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
            canvas.setLineWidth(1.1)
            canvas.line(depth * self.INDENT - 4, 1, depth * self.INDENT - 4, self.height - 1)

        emphasis_color = colors.HexColor("#0B0F19") if long_period else colors.HexColor("#1E293B")
        show_dates = self.row.get("show_dates", True)
        if not show_dates:
            emphasis_color = colors.HexColor("#64748B")
        label_font = "Helvetica-Bold" if long_period else "Helvetica"
        canvas.setFillColor(emphasis_color)
        canvas.setFont(label_font, self.font_size)
        label = f"{self.row['planet']} — {self.row['level']}"
        label_x = depth * self.INDENT + 2
        canvas.drawString(label_x, baseline, label)
        if self.combined_value:
            canvas.setFillColor(colors.HexColor("#64748B"))
            canvas.setFont("Helvetica", self.summary_font_size)
            canvas.drawString(label_x, 1, self.combined_value)
        if not show_dates:
            canvas.setFillColor(colors.HexColor("#64748B"))
            canvas.setFont("Helvetica", self.font_size)
            canvas.drawRightString(self.width - 2, baseline, "—")
            return

        if long_period:
            tick_x = label_x + canvas.stringWidth(label, label_font, self.font_size) + 3
            tick_y = baseline + self.font_size * 0.35
            canvas.setStrokeColor(colors.HexColor(tick_color))
            canvas.setLineWidth(1.5)
            canvas.line(tick_x, tick_y, tick_x + 2, tick_y - 2)
            canvas.line(tick_x + 2, tick_y - 2, tick_x + 6, tick_y + 3)

        # Courier keeps every digit aligned; draw a vector arrow so it is not
        # dependent on a platform font's arrow glyph.
        date_size = max(7.2, self.font_size - 0.8)
        start, end = self.row["start"], self.row["end"]
        right_edge = self.width - 2
        canvas.setFont("Courier-Bold" if long_period else "Courier", date_size)
        canvas.setFillColor(emphasis_color if long_period else colors.HexColor("#475569"))
        canvas.drawRightString(right_edge, baseline, end)
        end_width = canvas.stringWidth(end, "Courier", date_size)
        arrow_center = right_edge - end_width - 7
        canvas.drawRightString(arrow_center - 5, baseline, start)
        canvas.setStrokeColor(colors.HexColor("#64748B"))
        canvas.setLineWidth(0.8)
        arrow_y = baseline + date_size * 0.34
        canvas.line(arrow_center - 2.5, arrow_y, arrow_center + 2.5, arrow_y)
        canvas.line(arrow_center + 0.5, arrow_y + 2, arrow_center + 2.5, arrow_y)
        canvas.line(arrow_center + 0.5, arrow_y - 2, arrow_center + 2.5, arrow_y)


def _render_dba_tree(
    entries: list[dict[str, str]], font_size: float, small_style, tick_color: str = "#16A34A"
):
    if not entries:
        return [Paragraph("No matching periods.", small_style)]
    rows: list[DBAHierarchyRow] = []

    def flatten(nodes):
        for node in nodes:
            rows.append(DBAHierarchyRow(node, font_size, tick_color))
            flatten(node["children"])

    flatten(_nest_dba_periods(entries))
    return rows


def _prediction_item_key(planet: Any, kind: Any, start: Any, end: Any) -> tuple[str, str, str, str]:
    return (str(planet), str(kind), str(start)[:10], str(end)[:10])


def _prediction_override_map(overrides: list[dict[str, Any]] | None) -> dict[tuple[str, str, str, str], dict[str, Any]]:
    return {
        _prediction_item_key(row.get("planet"), row.get("kind"), row.get("start"), row.get("end")): row
        for row in (overrides or [])
    }

def _parse_event_date(value: Any) -> date | None:
    """Normalize date, datetime, or ISO text to a calendar date in UTC."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.date()


def _period_exceeds_six_months(start_value: Any, end_value: Any) -> bool:
    start_date = _parse_event_date(start_value)
    end_date = _parse_event_date(end_value)
    if start_date is None or end_date is None:
        return False
    month_index = start_date.year * 12 + start_date.month - 1 + 6
    threshold_year, month0 = divmod(month_index, 12)
    threshold_month = month0 + 1
    threshold_day = min(start_date.day, monthrange(threshold_year, threshold_month)[1])
    return end_date > date(threshold_year, threshold_month, threshold_day)


class TransitPlanetCell(Flowable):
    """Planet cell with a small green check for transit periods over six months."""

    def __init__(
        self, planet: str, start: Any, end: Any, font_size: float,
        tick_color: str = "#16A34A", show_tick: bool | None = None,
        location_value: str | None = None,
    ):
        super().__init__()
        self.planet = planet
        self.long_period = _period_exceeds_six_months(start, end) if show_tick is None else show_tick
        self.font_size = font_size
        self.tick_color = tick_color
        self.location_value = location_value
        self.height = font_size + (font_size - 1 if location_value else 2) + 3

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(colors.HexColor("#1E293B"))
        canvas.setFont("Helvetica", self.font_size)
        canvas.drawString(0, self.height - self.font_size - 1, self.planet)
        if self.location_value:
            canvas.setFillColor(colors.HexColor("#64748B"))
            canvas.setFont("Helvetica", max(4.8, self.font_size - 1.4))
            canvas.drawString(0, 0, self.location_value)
        if self.long_period:
            x = canvas.stringWidth(self.planet, "Helvetica", self.font_size) + 3
            y = self.height / 2 + 1
            canvas.setStrokeColor(colors.HexColor(self.tick_color))
            canvas.setLineWidth(1.5)
            canvas.line(x, y, x + 2, y - 2)
            canvas.line(x + 2, y - 2, x + 6, y + 3)


class MarriageSummaryRow(Flowable):
    """Date-first stacked summary row with a tick and a subtle divider."""

    def __init__(self, item: dict[str, str], is_mobile: bool):
        super().__init__()
        self.item = item
        self.is_mobile = is_mobile
        self.is_dasa = item.get("kind") == "DBA (Dasa)"
        # Dasa supplies the larger timing context. Keep Bhukthi and Transit
        # visually prominent because they provide the more actionable window.
        self.date_size = (12.0 if is_mobile else 13.0) if not self.is_dasa else (11.2 if is_mobile else 12.2)
        self.detail_size = (9.6 if is_mobile else 10.2) if not self.is_dasa else (9.2 if is_mobile else 9.8)
        self.height = self.date_size + self.detail_size + 24

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        date_baseline = self.height - self.date_size - 3
        tick_color = self.item["tick_color"]
        canvas.setStrokeColor(colors.HexColor(tick_color))
        canvas.setLineWidth(1.9)
        canvas.line(0, date_baseline + self.date_size * .25 + 2, 2.3, date_baseline + self.date_size * .25)
        canvas.line(2.3, date_baseline + self.date_size * .25, 6.8, date_baseline + self.date_size * .25 + 5)
        date_color = "#475569" if self.item.get("time_horizon") == "Past" else "#0F172A"
        canvas.setFillColor(colors.HexColor(date_color))
        date_font = "Helvetica-Bold"
        canvas.setFont(date_font, self.date_size)
        start_label = date.fromisoformat(self.item["start"]).strftime("%d-%m-%Y")
        end_label = date.fromisoformat(self.item["end"]).strftime("%d-%m-%Y")
        date_x = 12
        canvas.drawString(date_x, date_baseline, start_label)
        start_width = canvas.stringWidth(start_label, date_font, self.date_size)
        arrow_start = date_x + start_width + 5
        arrow_y = date_baseline + self.date_size * .35
        canvas.setStrokeColor(colors.HexColor("#334155"))
        canvas.setLineWidth(.9)
        canvas.line(arrow_start, arrow_y, arrow_start + 8, arrow_y)
        canvas.line(arrow_start + 5.5, arrow_y + 2.5, arrow_start + 8, arrow_y)
        canvas.line(arrow_start + 5.5, arrow_y - 2.5, arrow_start + 8, arrow_y)
        canvas.drawString(arrow_start + 12, date_baseline, end_label)

        detail_y = 6
        horizon = self.item.get("time_horizon", "Future")
        kind_raw = str(self.item["kind"])
        kind_clean = kind_raw.replace("DBA (", "").replace(")", "")
        kind_colors = {
            "Transit": "#15803D",
            "DBA (Dasa)": "#072A7D",
            "DBA (Bhukthi)": "#1E40AF",
            "DBA (Antara)": "#0F766E",
        }
        kind_prefix = f"{kind_clean} - "
        canvas.setFont("Helvetica-Bold", self.detail_size)
        canvas.setFillColor(colors.HexColor(kind_colors.get(kind_raw, "#1E293B")))
        canvas.drawString(0, detail_y, kind_prefix)
        prefix_w = canvas.stringWidth(kind_prefix, "Helvetica-Bold", self.detail_size)
        canvas.setFillColor(colors.HexColor("#0F172A"))
        canvas.drawString(prefix_w, detail_y, str(self.item["planet"]))

        # Dasa rows describe the larger cycle; their date horizon badge can
        # distract from the more actionable Bhukthi and Transit rows.
        if not self.is_dasa:
            if horizon == "Active Window" and self.item["tick_color"] == "#D4A017":
                badge_bg, badge_fg = "#FEF3C7", "#92400E"
            else:
                horizon_style = {
                    "Past": ("#F1F5F9", "#94A3B8"),
                    "Active Window": ("#DCFCE7", "#047857"),
                    "Future": ("#E2E8F0", "#475569"),
                }
                badge_bg, badge_fg = horizon_style[horizon]
            tag_size = 7.2 if self.is_mobile else 8
            tag = horizon
            tag_width = canvas.stringWidth(tag, "Helvetica-Bold", tag_size)
            tag_x = self.width - tag_width - 10
            canvas.setFillColor(colors.HexColor(badge_bg))
            canvas.roundRect(tag_x - 4, detail_y - 2, tag_width + 8, tag_size + 4, 2, stroke=0, fill=1)
            canvas.setFillColor(colors.HexColor(badge_fg))
            canvas.setFont("Helvetica-Bold", tag_size)
            canvas.drawString(tag_x, detail_y, tag)

        canvas.setStrokeColor(colors.HexColor("#E2E8F0"))
        canvas.setLineWidth(0.55)
        canvas.line(0, 0, self.width, 0)


def _merge_transit_periods(
    rows: list[dict[str, Any]],
    bhava: int,
    selected_planets: set[str],
    window_start: date | None = None,
    window_end_exclusive: date | None = None,
    include_boundary_values: bool = False,
) -> list[dict[str, Any]]:
    """Merge adjacent calendar-day intervals for the same planet and bhava."""
    grouped: dict[str, list[tuple[date, date, dict[str, Any]]]] = {}
    for row in rows:
        planet = row.get("planet")
        if planet not in selected_planets or row.get("actual_bhava", row.get("bhava")) != bhava:
            continue
        start = _parse_event_date(row.get("date"))
        end = _parse_event_date(row.get("exit_date"))
        if start is None or end is None or end < start:
            continue
        if window_end_exclusive is not None and start >= window_end_exclusive:
            continue
        if window_start is not None and end < window_start:
            continue
        grouped.setdefault(planet, []).append((start, end, row))

    merged: list[dict[str, str]] = []
    for planet, intervals in grouped.items():
        intervals.sort(key=lambda interval: (
            interval[0], interval[1], _as_utc_datetime(interval[2].get("date")),
        ))
        current_start = current_end = None
        start_row = end_row = None

        def append_current():
            if current_start is None or current_end is None or start_row is None:
                return
            item = {
                "planet": PLANET_ABBREVIATIONS.get(planet, planet),
                "start": current_start.isoformat(),
                "end": current_end.isoformat(),
                "location_value": f"{PLANET_ABBREVIATIONS.get(planet, planet).upper()}({bhava})",
                "start_timestamp": start_row.get("date"),
                "end_timestamp": end_row.get("exit_date") if end_row else None,
            }
            item.update({
                "planet_name": planet,
                "start_degree": start_row.get("entry_degree"),
                "end_degree": end_row.get("exit_degree") if end_row else None,
            })
            merged.append(item)

        for start, end, row in intervals:
            if current_start is None:
                current_start, current_end = start, end
                start_row = end_row = row
            elif start <= current_end + timedelta(days=1):
                if end > current_end or (
                    end == current_end and end_row is not None
                    and _as_utc_datetime(row.get("exit_date")) > _as_utc_datetime(end_row.get("exit_date"))
                ):
                    current_end = max(current_end, end)
                    end_row = row
            else:
                append_current()
                current_start, current_end = start, end
                start_row = end_row = row
        append_current()
    return sorted(merged, key=lambda row: (row["start"], row["planet"], row["end"]))


def _render_period_table(
    entries: list[dict[str, str]],
    headers: list[str],
    columns: list[str],
    widths: list[float],
    usable_width: float,
    cell,
    small_style,
    mark_long_periods: bool = False,
    mark_font_size: float = 7,
    mark_tick_color: str = "#16A34A",
    boundary_font_size: float | None = None,
    row_padding: float = 3,
):
    if not entries:
        return Paragraph("No matching periods.", small_style)
    data = [[cell(header) for header in headers]]
    for row in entries:
        rendered_row = []
        for column in columns:
            if mark_long_periods and column == "planet":
                rendered_row.append(TransitPlanetCell(
                    str(row.get(column, "")), row.get("start"), row.get("end"), mark_font_size,
                    row.get("tick_color", mark_tick_color), row.get("show_tick"), row.get("location_value"),
                ))
            elif column in {"start", "end"} and row.get(f"{column}_cuspal_link_value"):
                summary_size = boundary_font_size or max(4.8, mark_font_size - 1.4)
                summary = re.sub(r"(\([^)]*\))", r"<nobr>\1</nobr>", str(row[f"{column}_cuspal_link_value"]))
                rendered_row.append(cell(
                    f"{row.get(column, '')}<br/><font size=\"{summary_size}\" color=\"#64748B\">{summary}</font>"
                ))
            else:
                rendered_row.append(cell(row.get(column, "")))
        data.append(rendered_row)
    table = LongTable(data, colWidths=[width * usable_width for width in widths], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F0FA")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#072A7D")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), row_padding),
        ("BOTTOMPADDING", (0, 0), (-1, -1), row_padding),
    ]))
    return table


def _marriage_significator_story(
    significators, dba, transits, level1_style, level2_style, level3_style,
    subheading_style, cell_style, small_style, usable_width, body_size, cell,
    item_overrides: list[dict[str, Any]] | None = None,
    target_bhavas: tuple[int, ...] = (7, 3, 11),
    primary_bhava: int = 7,
):
    story = []
    bhava_significators = significators["bhavas"]
    combined_values = significators["combined_values"]
    natal_cusps = significators["cusps"]
    transit_rows = transits.get("transit_periods", [])
    slow_planets = {"Jupiter", "Saturn", "Rahu", "Ketu"}
    location_transit_intervals: dict[int, set[tuple[str, str, str]]] = {}
    transit_summary_cache: dict[tuple[str, float], tuple[str | None, str | None]] = {}

    def transit_summary(planet: str, degree: Any) -> tuple[str | None, str | None]:
        try:
            key = (planet, float(degree))
        except (TypeError, ValueError):
            return _transit_location_and_cuspal_values(planet, degree, natal_cusps)
        if key not in transit_summary_cache:
            transit_summary_cache[key] = _transit_location_and_cuspal_values(
                planet, degree, natal_cusps,
            )
        return transit_summary_cache[key]

    overrides = _prediction_override_map(item_overrides)
    selection_is_authoritative = item_overrides is not None

    def add_category(bhava: int, label: str, planets: list[str]):
        tick_color = "#16A34A" if bhava == primary_bhava else "#D4A017"
        is_cuspal_interlink = label == "Cuspal Interlink"
        story.append(Paragraph(f"Bhava {bhava} — {label}", level2_style))
        if not planets:
            story.append(Paragraph("No planets in this category.", small_style))
            return
        selected = set(planets)
        story.append(Paragraph("Transit", level3_style))
        # Slow-moving transits are included by actual bhava and requested
        # window even when that planet is not among the natal signifiers for
        # this Location/Cuspal Interlink subsection.
        win_start = _parse_event_date(transits.get("from_date"))
        win_end_excl = _parse_event_date(transits.get("end_date_exclusive"))
        transit_entries = _merge_transit_periods(
            transit_rows,
            bhava,
            selected | slow_planets,
            window_start=win_start,
            window_end_exclusive=win_end_excl,
            include_boundary_values=is_cuspal_interlink,
        )
        def full_planet_name(row):
            if row.get("planet_name"):
                return row["planet_name"]
            return next(
                (name for name, abbreviation in PLANET_ABBREVIATIONS.items()
                 if abbreviation == row["planet"]), row["planet"]
            )

        if label == "Location":
            location_transit_intervals[bhava] = {
                (full_planet_name(row), row["start"], row["end"])
                for row in transit_entries
            }
        elif is_cuspal_interlink:
            previously_listed = location_transit_intervals.get(bhava, set())
            transit_entries = [
                row for row in transit_entries
                if (full_planet_name(row), row["start"], row["end"])
                not in previously_listed
            ]
        for row in transit_entries:
            planet_name = row.get("planet_name")
            if planet_name:
                if is_cuspal_interlink:
                    _, start_cuspal = transit_summary(planet_name, row.get("start_degree"))
                    _, end_cuspal = transit_summary(planet_name, row.get("end_degree"))
                    row["location_value"] = None
                    row["start_cuspal_link_value"] = start_cuspal
                    row["end_cuspal_link_value"] = end_cuspal
                else:
                    start_location, _ = transit_summary(planet_name, row.get("start_degree"))
                    row["location_value"] = start_location
                    row["start_cuspal_link_value"] = None
                    row["end_cuspal_link_value"] = None
        edited_transits = []
        for row in transit_entries:
            override = overrides.get(_prediction_item_key(row["planet"], "Transit", row["start"], row["end"]))
            if override and override.get("deleted"):
                continue
            if override:
                row["show_tick"] = bool(override.get("selected", True) and override.get("tick_color"))
                if override.get("tick_color"):
                    row["tick_color"] = override["tick_color"]
            elif selection_is_authoritative:
                row["show_tick"] = False
            edited_transits.append(row)
        transit_entries = edited_transits
        slow = [row for row in transit_entries if row["planet"] in {PLANET_ABBREVIATIONS.get(name, name) for name in slow_planets}]
        other = [row for row in transit_entries if row not in slow]
        for subheading, group in (("Slow-moving planets", slow), ("Other planets", other)):
            story.append(Paragraph(subheading, subheading_style))
            story.append(_render_period_table(
                group,
                ["Planet", "From", "To"],
                ["planet", "start", "end"],
                [0.30, 0.35, 0.35],
                usable_width,
                cell,
                small_style,
                mark_long_periods=True,
                mark_font_size=body_size,
                mark_tick_color=tick_color,
                boundary_font_size=max(4.8, body_size - 1.4),
                row_padding=4.5 if body_size < 9 else 3,
            ))
        story.append(Spacer(1, 2 * mm))

        story.append(Paragraph("Vimshottari Dasa", level3_style))
        entries = _dba_planet_periods(
            dba,
            selected,
            None,
            significators["location_values"] if not is_cuspal_interlink else None,
            significators["cuspal_link_values"] if is_cuspal_interlink else None,
        )
        edited_entries = []
        for row in entries:
            override = overrides.get(_prediction_item_key(
                row["planet"], f"DBA ({row['level']})", row["start"], row["end"]
            ))
            if override and override.get("deleted"):
                continue
            if override:
                row["show_tick"] = bool(override.get("selected", True) and override.get("tick_color"))
                if override.get("tick_color"):
                    row["tick_color"] = override["tick_color"]
            elif selection_is_authoritative:
                row["show_tick"] = False
            edited_entries.append(row)
        entries = edited_entries
        story.extend(_render_dba_tree(entries, body_size, small_style, tick_color))
        story.append(Spacer(1, 1.5 * mm))

    story.append(Paragraph("Primary Significators", level1_style))
    for category in ("location", "cuspal_interlink"):
        label = "Location" if category == "location" else "Cuspal Interlink"
        add_category(primary_bhava, label, bhava_significators[primary_bhava][category])
    story.append(Paragraph("Secondary Significators", level1_style))
    for bhava in target_bhavas[1:]:
        for category in ("location", "cuspal_interlink"):
            label = "Location" if category == "location" else "Cuspal Interlink"
            add_category(bhava, label, bhava_significators[bhava][category])
    return story


def _generic_period_story(dba, transits, section_style, cell_style, small_style, usable_width, cell):
    story = [Paragraph("DBA Periods", section_style)]
    bhuktis = dba.get("bhukti_periods", [])
    if bhuktis:
        data = [[cell("Dasa"), cell("Bhukthi"), cell("From"), cell("To")]]
        data.extend([[cell(row["mahadasha"]), cell(row["bhukthi"]), cell(row["start"][:10]), cell(row["end"][:10])] for row in bhuktis])
        widths = [usable_width * .19, usable_width * .22, usable_width * .30, usable_width * .29]
        table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F0FA")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#072A7D")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#CBD5E1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.extend([table, Spacer(1, 2 * mm)])
    else:
        story.append(Paragraph("No Bhukthi periods overlap this window.", small_style))
    antaras = dba.get("antara_periods", [])
    story.append(Paragraph("Antara Periods", section_style))
    if antaras:
        data = [[cell("Dasa"), cell("Bhukthi"), cell("Antara"), cell("From"), cell("To")]]
        data.extend([[cell(row["mahadasha"]), cell(row["bhukthi"]), cell(row["antara"]), cell(row["start"][:10]), cell(row["end"][:10])] for row in antaras])
        widths = [usable_width * .16, usable_width * .18, usable_width * .20, usable_width * .23, usable_width * .23]
        table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F0FA")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#072A7D")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#CBD5E1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
    else:
        story.append(Paragraph("No Antara periods overlap this window.", small_style))
    story.extend([Spacer(1, 2 * mm), Paragraph("Transit Periods", section_style)])
    rows = transits.get("transit_periods", [])
    if rows:
        data = [[cell("Planet"), cell("Star"), cell("Bhava"), cell("From"), cell("To")]]
        data.extend([[cell(row["planet"]), cell(row["star"]), cell(f"{row['actual_bhava']} ({row['bhava_type']})"), cell(str(row["date"])[:10]), cell(str(row["exit_date"])[:10])] for row in rows])
        widths = [usable_width * .16, usable_width * .25, usable_width * .20, usable_width * .195, usable_width * .195]
        table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F0FA")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#072A7D")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#CBD5E1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
    else:
        story.append(Paragraph("No matching transit periods overlap this window.", small_style))
    return story


def _filter_summary_dasa_without_bhukthi(items: list[dict[str, str]]) -> list[dict[str, str]]:
    bhukthi_rows = [row for row in items if row["kind"] == "DBA (Bhukthi)"]
    return [
        row for row in items
        if row["kind"] != "DBA (Dasa)" or any(
            row["tick_color"] == child["tick_color"]
            and row["start"] <= child["start"] and child["end"] <= row["end"]
            for child in bhukthi_rows
        )
    ]


def _marriage_summary_items(
    significators, dba, transits, reference_date: date,
    target_bhavas: tuple[int, ...] = (7, 3, 11),
    primary_bhava: int = 7,
) -> list[dict[str, str]]:
    """Collect only long, tick-worthy DBA and transit periods for the final page."""
    items: dict[tuple[str, str, str, str], dict[str, str]] = {}
    bhava_significators = significators["bhavas"]
    transit_rows = transits.get("transit_periods", [])
    slow_planets = {"Jupiter", "Saturn", "Rahu", "Ketu"}
    window_start = _parse_event_date(transits.get("from_date"))
    window_end = _parse_event_date(transits.get("end_date_exclusive"))

    present_end_date = add_calendar_years(reference_date, 1)

    def add(
        planet: str, kind: str, start: str, end: str, tick_color: str,
        context: str | None = None,
    ) -> None:
        if not _period_exceeds_six_months(start, end):
            return
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
        if end_date < reference_date:
            time_horizon = "Past"
        elif start_date <= present_end_date and end_date >= reference_date:
            time_horizon = "Active Window"
        else:
            time_horizon = "Future"
        display_kind = f"{kind} ({context})" if context else kind
        key = (planet, kind, start, end)
        existing = items.get(key)
        # A primary (green) match takes precedence over a secondary (orange)
        # match when the same period appears in more than one bhava group.
        if existing is None or tick_color == "#16A34A":
            items[key] = {
                "planet": planet,
                "kind": display_kind,
                "start": start,
                "end": end,
                "tick_color": tick_color,
                "time_horizon": time_horizon,
            }

    for bhava in target_bhavas:
        tick_color = "#16A34A" if bhava == primary_bhava else "#D4A017"
        for category in ("location", "cuspal_interlink"):
            selected = set(bhava_significators[bhava][category])
            if not selected:
                continue
            for row in _dba_planet_periods(dba, selected):
                if row.get("show_dates"):
                    add(
                        row["planet"], "DBA", row["start"], row["end"],
                        tick_color, row.get("level"),
                    )

            for row in _merge_transit_periods(
                transit_rows,
                bhava,
                selected | slow_planets,
                window_start=window_start,
                window_end_exclusive=window_end,
            ):
                add(row["planet"], "Transit", row["start"], row["end"], tick_color)

    rows = list(items.values())
    # A Dasa is useful in the client summary only when it contains at least
    # one listed Bhukthi period; otherwise it is a broad, unsupported span.
    rows = _filter_summary_dasa_without_bhukthi(rows)
    rank = {"DBA (Dasa)": 0, "DBA (Bhukthi)": 1, "DBA (Antara)": 2, "Transit": 3}
    return sorted(rows, key=lambda row: (
        row["start"], rank.get(row["kind"], 4), row["planet"], row["end"]
    ))


def _marriage_summary_story(
    items, dba, title_style, small_style, body_size, is_mobile,
    summary_title: str = "Marriage Date Prediction",
):
    story = [Paragraph(summary_title, title_style)]

    period_end = date.fromisoformat(dba["end_date_exclusive"]) - timedelta(days=1)
    research_style = ParagraphStyle(
        "PredictionResearchWindow", parent=small_style,
        fontName="Helvetica-Bold", fontSize=body_size,
        leading=body_size + 2.5, textColor=colors.HexColor("#072A7D"),
        backColor=colors.HexColor("#EFF6FF"), borderColor=colors.HexColor("#BFDBFE"),
        borderWidth=.6, borderPadding=6, spaceAfter=3 * mm,
    )
    research_start = date.fromisoformat(dba["from_date"]).strftime("%d-%m-%Y")
    research_end_label = period_end.strftime("%d-%m-%Y")
    story.append(Paragraph(
        f"Research period: {research_start} to {research_end_label}",
        research_style,
    ))
    story.append(Spacer(1, 3 * mm))

    def append_tick_section(
        label: str, tick_color: str, rows: list[dict[str, str]], space_before: float
    ) -> None:
        heading_style = ParagraphStyle(
            f"Prediction{label.replace(' ', '')}Heading", parent=small_style,
            fontName="Helvetica-Bold", fontSize=body_size + 1,
            leading=body_size + 3, textColor=colors.HexColor(tick_color),
            spaceBefore=space_before, spaceAfter=2.5 * mm, keepWithNext=True,
        )
        group_heading_style = ParagraphStyle(
            f"PredictionGroup{label.replace(' ', '')}Heading", parent=small_style,
            fontName="Helvetica-Bold", fontSize=body_size,
            leading=body_size + 2, textColor=colors.HexColor("#072A7D"),
            spaceBefore=3 * mm, spaceAfter=1.8 * mm, keepWithNext=True,
        )
        story.append(Paragraph(label, heading_style))
        if not rows:
            story.append(Paragraph("No matching periods.", small_style))
            story.append(Spacer(1, 2 * mm))
            return
        from pdf.prediction_report_ta import _group_summary_items
        from reportlab.platypus import Indenter
        transits, dasa_groups = _group_summary_items(rows)
        if transits:
            story.append(Paragraph("Transits", group_heading_style))
            for row in transits:
                story.append(MarriageSummaryRow(row, is_mobile))
                story.append(Spacer(1, 2.2 * mm if is_mobile else 2.8 * mm))
        if dasa_groups:
            story.append(Paragraph("Dasa - Bhukthi - Antara", group_heading_style))
            for dasa, children in dasa_groups:
                if dasa is not None:
                    story.append(MarriageSummaryRow(dasa, is_mobile))
                    story.append(Spacer(1, 2 * mm))
                if children:
                    if dasa is not None:
                        story.append(Indenter(left=5 * mm))
                    for child in children:
                        story.append(MarriageSummaryRow(child, is_mobile))
                        story.append(Spacer(1, 1.8 * mm if is_mobile else 2.4 * mm))
                    if dasa is not None:
                        story.append(Indenter(left=-5 * mm))
                story.append(Spacer(1, 2 * mm))

    green_items = [row for row in items if row["tick_color"] == "#16A34A"]
    orange_items = [row for row in items if row["tick_color"] != "#16A34A"]
    append_tick_section("Strong Alignment Windows (>70% possibility)", "#16A34A", green_items, 1.5 * mm)
    story.append(PageBreak())
    story.extend([
        Paragraph(summary_title, title_style),
        Paragraph(
            f"Research period: {research_start} to {research_end_label}",
            research_style,
        ),
        Spacer(1, 3 * mm),
    ])
    append_tick_section("Moderate Alignment Windows (>50% possibility)", "#D4A017", orange_items, 5 * mm)
    disclaimer_style = ParagraphStyle(
        "PredictionDisclaimer", parent=small_style,
        fontName="Helvetica", fontSize=7.4 if is_mobile else 8.2,
        leading=9.6 if is_mobile else 10.6, textColor=colors.HexColor("#475569"),
        backColor=colors.HexColor("#EFF6FF"), borderColor=colors.HexColor("#BFDBFE"),
        borderWidth=0.6, borderPadding=6, spaceBefore=5 * mm,
    )
    story.append(Paragraph(
        "<b>Disclaimer:</b> This report is provided for guidance based on astrological calculations. "
        "Its accuracy depends on the accuracy of the Date of Birth, Time of Birth, Place of Birth, and "
        "Time Zone provided. It should not be treated as a guarantee or a substitute for professional, "
        "medical, or legal advice.",
        disclaimer_style,
    ))
    return story


def _prediction_faq_story(
    faqs: list[dict[str, str]],
    title_style,
    small_style,
    body_size: float,
    is_mobile: bool,
) -> list[Any]:
    """Render 'How to Read Your Summary (FAQ)' page immediately after English summary pages."""
    from xml.sax.saxutils import escape as xml_escape

    faq_title_style = ParagraphStyle(
        "PredictionFaqTitle", parent=title_style,
        fontName="Helvetica-Bold", fontSize=12.5 if is_mobile else 15.5,
        leading=15 if is_mobile else 18.5, textColor=colors.HexColor("#072A7D"),
        alignment=0, spaceAfter=1.2 * mm,
    )
    faq_sub_style = ParagraphStyle(
        "PredictionFaqSub", parent=small_style,
        fontName="Helvetica", fontSize=7.8 if is_mobile else 9.2,
        leading=10 if is_mobile else 12, textColor=colors.HexColor("#64748B"),
        spaceAfter=3 * mm,
    )
    legend_style = ParagraphStyle(
        "PredictionFaqLegend", parent=small_style,
        fontName="Helvetica-Bold", fontSize=7.1 if is_mobile else 8.4,
        leading=10 if is_mobile else 12, textColor=colors.HexColor("#334155"),
        backColor=colors.HexColor("#F8FAFC"), borderColor=colors.HexColor("#CBD5E1"),
        borderWidth=0.6, borderPadding=5 if is_mobile else 6,
        spaceAfter=3.5 * mm,
    )
    q_style = ParagraphStyle(
        "PredictionFaqQ", parent=small_style,
        fontName="Helvetica-Bold", fontSize=7.8 if is_mobile else 9.4,
        leading=10.2 if is_mobile else 12.2, textColor=colors.HexColor("#0F172A"),
        spaceAfter=1.2 * mm,
    )
    a_style = ParagraphStyle(
        "PredictionFaqA", parent=small_style,
        fontName="Helvetica", fontSize=7.2 if is_mobile else 8.8,
        leading=9.6 if is_mobile else 11.8, textColor=colors.HexColor("#334155"),
    )

    story: list[Any] = [
        Paragraph("How to Read Your Summary", faq_title_style),
        Paragraph("Frequently Asked Questions (FAQ)", faq_sub_style),
    ]
    if is_mobile:
        legend_html = (
            '<font color="#16A34A">&#9679;</font> <font color="#15803D">Green: Strong Alignment (&gt;70%)</font>'
            '<br/>'
            '<font color="#D4A017">&#9679;</font> <font color="#A16207">Amber/Gold: Moderate Alignment (&gt;50%)</font>'
        )
    else:
        legend_html = (
            '<font color="#16A34A">&#9679;</font> <font color="#15803D">Green: Strong Alignment (&gt;70%)</font>'
            '&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;'
            '<font color="#D4A017">&#9679;</font> <font color="#A16207">Amber/Gold: Moderate Alignment (&gt;50%)</font>'
        )
    story.append(Paragraph(legend_html, legend_style))

    for idx, item in enumerate(faqs, start=1):
        card_html = [
            Paragraph(f"{idx}. {xml_escape(item['question'])}", q_style),
            Paragraph(xml_escape(item["answer"]), a_style),
        ]
        card = Table([[card_html]], colWidths=["100%"])
        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.55, colors.HexColor("#E2E8F0")),
            ("LEFTPADDING", (0, 0), (-1, -1), 7 if is_mobile else 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7 if is_mobile else 10),
            ("TOPPADDING", (0, 0), (-1, -1), 5 if is_mobile else 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5 if is_mobile else 7),
        ]))
        story.append(KeepTogether(card))
        story.append(Spacer(1, 2.2 * mm if is_mobile else 2.8 * mm))
    return story


def _prediction_pdf_page(
    dba: dict[str, Any],
    transits: dict[str, Any],
    title: str,
    version: str,
    significators: dict[int, dict[str, list[str]]] | None = None,
    reference_date: date | None = None,
    item_overrides: list[dict[str, Any]] | None = None,
    target_bhavas: tuple[int, ...] = (7, 3, 11),
    primary_bhava: int = 7,
    summary_title: str = "Marriage Date Prediction",
    part: str = "all",
    summary_items: list[dict[str, Any]] | None = None,
    report_kind: str | None = None,
) -> bytes:
    if part not in {"all", "summary", "analysis"}:
        raise ValueError("part must be all, summary, or analysis")
    buffer = BytesIO()
    is_mobile = version == "mobile"
    page_size = (MOBILE_W, MOBILE_H) if is_mobile else A4
    margin = 7.5 * mm if is_mobile else 16 * mm
    body_size = 8.6 if is_mobile else 9
    usable_width = page_size[0] - 2 * margin
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PredictionTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=14.5 if is_mobile else 17, leading=17 if is_mobile else 20,
        textColor=colors.HexColor("#072A7D"), alignment=1, spaceAfter=5 * mm,
        keepWithNext=True,
    )
    section_style = ParagraphStyle(
        "PredictionSection", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=10.5 if is_mobile else 12, leading=13 if is_mobile else 14,
        textColor=colors.HexColor("#1A659E"), spaceBefore=2 * mm, spaceAfter=1.5 * mm,
        keepWithNext=True,
    )
    level1_style = ParagraphStyle(
        "MarriageLevel1", parent=section_style, fontSize=body_size + (3.2 if is_mobile else 4),
        leading=body_size + (5.2 if is_mobile else 6), textColor=colors.HexColor("#072A7D"),
        spaceBefore=3.5 * mm, spaceAfter=1.5 * mm, keepWithNext=True,
    )
    level2_style = ParagraphStyle(
        "MarriageLevel2", parent=section_style, fontSize=body_size + (1.2 if is_mobile else 1.5),
        leading=body_size + (3.2 if is_mobile else 3.5), textColor=colors.HexColor("#1E40AF"),
        spaceBefore=2.5 * mm, spaceAfter=1 * mm, keepWithNext=True,
    )
    level3_style = ParagraphStyle(
        "MarriageLevel3", parent=section_style, fontSize=body_size + (0.2 if is_mobile else 0.5),
        leading=body_size + (2.2 if is_mobile else 2.5), textColor=colors.HexColor("#0F766E"),
        spaceBefore=2 * mm, spaceAfter=1 * mm, keepWithNext=True,
    )
    cell_style = ParagraphStyle(
        "PredictionCell", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=body_size, leading=body_size + 1,
    )
    small_style = ParagraphStyle(
        "PredictionSmall", parent=cell_style,
        fontSize=7.6 if is_mobile else body_size - 0.3,
        leading=9.6 if is_mobile else body_size + 0.4,
        textColor=colors.HexColor("#475569"),
    )
    subheading_style = ParagraphStyle(
        "MarriageLevel4", parent=small_style, fontName="Helvetica-Bold",
        keepWithNext=True, spaceAfter=0.7 * mm,
    )
    def cell(value: Any, style=cell_style):
        return Paragraph(str(value if value is not None else "—"), style)

    if significators is not None:
        reference_style = ParagraphStyle(
            "AstrologerReference", parent=small_style, fontName="Helvetica-BoldOblique",
            fontSize=body_size, leading=body_size + 2, textColor=colors.HexColor("#64748B"),
            keepWithNext=True,
        )
        overrides = _prediction_override_map(item_overrides)
        selection_is_authoritative = item_overrides is not None
        if summary_items is None:
            summary_items = _marriage_summary_items(
                significators, dba, transits, reference_date or datetime.now().date(),
                target_bhavas, primary_bhava,
            )
        edited_summary_items = []
        for item in summary_items:
            override = overrides.get(_prediction_item_key(
                item["planet"], item["kind"], item["start"], item["end"]
            ))
            if selection_is_authoritative and not override:
                continue
            if override and (override.get("deleted") or not override.get("selected", True) or not override.get("tick_color")):
                continue
            edited_summary_items.append({
                **item,
                "tick_color": override.get("tick_color", item["tick_color"]) if override else item["tick_color"],
            })
        summary_items = edited_summary_items
        # Include manually selected dated rows, even when they are shorter than
        # the automatic six-month summary threshold. Only accept values present
        # in the server-calculated detailed sections.
        valid_periods: set[tuple[str, str, str, str]] = set()
        bhava_significators = significators["bhavas"]
        slow_planets = {"Jupiter", "Saturn", "Rahu", "Ketu"}
        window_start = _parse_event_date(transits.get("from_date"))
        window_end = _parse_event_date(transits.get("end_date_exclusive"))
        for bhava in target_bhavas:
            for category in ("location", "cuspal_interlink"):
                selected = set(bhava_significators[bhava][category])
                for row in _dba_planet_periods(dba, selected):
                    if row.get("show_dates"):
                        valid_periods.add(_prediction_item_key(
                            row["planet"], f"DBA ({row['level']})", row["start"], row["end"]
                        ))
                for row in _merge_transit_periods(
                    transits.get("transit_periods", []), bhava, selected | slow_planets,
                    window_start=window_start, window_end_exclusive=window_end,
                ):
                    valid_periods.add(_prediction_item_key(
                        row["planet"], "Transit", row["start"], row["end"]
                    ))
        existing_keys = {
            _prediction_item_key(row["planet"], row["kind"], row["start"], row["end"])
            for row in summary_items
        }
        present_end_date = add_calendar_years(reference_date or datetime.now().date(), 1)
        for key, override in overrides.items():
            planet, kind, start, end = key
            tick_color = override.get("tick_color")
            if (key in existing_keys or key not in valid_periods or override.get("deleted")
                    or not override.get("selected", True) or tick_color not in {"#16A34A", "#D4A017"}):
                continue
            start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
            if end_date < (reference_date or datetime.now().date()):
                horizon = "Past"
            elif start_date <= present_end_date and end_date >= (reference_date or datetime.now().date()):
                horizon = "Active Window"
            else:
                horizon = "Future"
            summary_items.append({
                "planet": planet, "kind": kind, "start": start, "end": end,
                "tick_color": tick_color, "time_horizon": horizon,
            })
        summary_items = _filter_summary_dasa_without_bhukthi(summary_items)
        summary_story = _marriage_summary_story(
            summary_items,
            dba, title_style, small_style, body_size, is_mobile, summary_title,
        )
        analysis_story = [
            Paragraph(title, title_style),
            Paragraph("For Astrologer Reference. Clients may ignore this section.", reference_style),
            Paragraph(
                f"Prediction window: {date.fromisoformat(dba['from_date']).strftime('%d-%m-%Y')} through {(date.fromisoformat(dba['end_date_exclusive']) - timedelta(days=1)).strftime('%d-%m-%Y')}",
                small_style,
            ),
            Spacer(1, 2 * mm),
        ]
        analysis_story.extend(_marriage_significator_story(
            significators, dba, transits, level1_style, level2_style,
            level3_style, subheading_style, cell_style, small_style,
            usable_width, body_size, cell, item_overrides,
            target_bhavas, primary_bhava,
        ))
        faq_story: list[Any] = []
        if report_kind and part in {"all", "summary"}:
            from database.faq_loader import load_prediction_faqs
            faq_items = load_prediction_faqs(report_kind, "en")
            if faq_items:
                faq_story = [PageBreak(), *_prediction_faq_story(faq_items, title_style, small_style, body_size, is_mobile)]
        if part == "summary":
            story = [*summary_story, *faq_story]
        elif part == "analysis":
            story = analysis_story
        else:
            story = [*summary_story, *faq_story, PageBreak(), *analysis_story]
    else:
        story = [
            Paragraph(title, title_style),
            Paragraph(
                f"Prediction window: {date.fromisoformat(dba['from_date']).strftime('%d-%m-%Y')} through {(date.fromisoformat(dba['end_date_exclusive']) - timedelta(days=1)).strftime('%d-%m-%Y')}",
                small_style,
            ),
            Spacer(1, 2 * mm),
        ]
        story.extend(_generic_period_story(dba, transits, section_style, cell_style, small_style, usable_width, cell))

    doc = SimpleDocTemplate(
        buffer, pagesize=page_size, leftMargin=margin, rightMargin=margin,
        topMargin=margin, bottomMargin=margin,
        title=title,
    )
    doc.build(story)
    return buffer.getvalue()


def create_prediction_pdf(request: PredictionReportRequest, kind: str, bhava_number: int) -> bytes:
    report_settings = {
        "marriage": ((7, 3, 11), "Prospect of Marriage - Analysis", "Prospect of Marriage"),
        "child-birth": ((5, 1, 9), "Child Birth Prediction - Analysis", "Child Birth Prediction"),
        "property-guidance": ((4, 8, 12), "Property Guidance - Analysis", "Property Guidance"),
    }
    target_bhavas, title, summary_title = report_settings.get(
        kind, ((bhava_number,), "Prediction Analysis", "Prediction")
    )
    period_request = PredictionPeriodsRequest(
        date_of_birth=request.date_of_birth,
        time_of_birth=request.time_of_birth,
        latitude=request.latitude,
        longitude=request.longitude,
        timezone=request.timezone,
        ayanamsa=request.ayanamsa,
        from_date=request.from_date,
        duration_years=request.duration_years,
        bhava_number=bhava_number,
    )
    generation_date = datetime.now(timezone(timedelta(hours=request.timezone))).date()
    core = calculate_prediction_core(period_request, target_bhavas, generation_date)
    dba = core["dba"]
    transit = core["transits"]
    significators = core["significators"]
    item_overrides = (
        [item.model_dump() for item in request.prediction_item_overrides]
        if request.prediction_item_overrides is not None
        else None
    )
    if request.language == "ta" and kind in {"marriage", "child-birth", "property-guidance"}:
        from pdf.prediction_report_ta import (
            render_tamil_prediction_analysis_pdf,
            render_tamil_prediction_cover,
            render_tamil_prediction_summary_pdf,
        )
        client = {
            "name": request.name,
            "date_of_birth": _format_cover_dob(request.date_of_birth),
            "time_of_birth": _format_cover_tob(request.time_of_birth),
            "place": request.place,
            "timezone": f"UTC{'+' if request.timezone >= 0 else ''}{request.timezone:g}",
        }
        try:
            writer = PdfWriter()
            if request.part == "all":
                cover_pdf = render_tamil_prediction_cover(client, kind, request.version)
                writer.add_page(PdfReader(BytesIO(cover_pdf)).pages[0])
            if request.part in {"all", "summary"}:
                summary_pdf = render_tamil_prediction_summary_pdf(core["summary"], dba, kind, request.version)
                for page in PdfReader(BytesIO(summary_pdf)).pages:
                    writer.add_page(page)
                from database.faq_loader import load_prediction_faqs
                from pdf.prediction_report_ta import render_tamil_prediction_faq_pdf
                faq_items = load_prediction_faqs(kind, "ta")
                if faq_items:
                    faq_pdf = render_tamil_prediction_faq_pdf(faq_items, kind, request.version)
                    for page in PdfReader(BytesIO(faq_pdf)).pages:
                        writer.add_page(page)
            if request.part in {"all", "analysis"}:
                analysis_pdf = render_tamil_prediction_analysis_pdf(core["sections"], dba, kind, request.version)
                for page in PdfReader(BytesIO(analysis_pdf)).pages:
                    writer.add_page(page)
            result = BytesIO()
            writer.write(result)
            return result.getvalue()
        except Exception as exc:
            raise HTTPException(500, f"Could not assemble Tamil prediction report: {exc}") from None

    prediction_pdf = _prediction_pdf_page(
        dba, transit, title, request.version, significators, generation_date,
        item_overrides=item_overrides,
        target_bhavas=target_bhavas,
        primary_bhava=target_bhavas[0],
        summary_title=summary_title,
        part=request.part,
        summary_items=core["summary"],
        report_kind=kind,
    )
    if request.part != "all":
        return prediction_pdf
    base_pdf = _report_cover(request, kind)

    try:
        cover = PdfReader(BytesIO(base_pdf)).pages[0]
        prediction_pages = PdfReader(BytesIO(prediction_pdf)).pages
        writer = PdfWriter()
        writer.add_page(cover)
        for page in prediction_pages:
            writer.add_page(page)
        result = BytesIO()
        writer.write(result)
        return result.getvalue()
    except Exception as exc:
        raise HTTPException(500, f"Could not assemble prediction report: {exc}") from None


def create_combined_prediction_pdf(request: PredictionReportBatchRequest) -> bytes:
    """Build prediction pages in the requested part, with cover for full reports."""
    if len({item.kind for item in request.reports}) != len(request.reports):
        raise HTTPException(400, "Choose each prediction report type only once")
    settings = {
        "marriage": ((7, 3, 11), 7, "marriage", "Marriage Date - Analysis", "Marriage Date Prediction"),
        "child_birth": ((5, 1, 9), 5, "child-birth", "Child Birth - Analysis", "Child Birth Prediction"),
        "property_guidance": ((4, 8, 12), 4, "property-guidance", "Property Guidance - Analysis", "Property Guidance Prediction"),
    }
    order = {"marriage": 0, "child_birth": 1, "property_guidance": 2}
    reports = sorted(request.reports, key=lambda item: order[item.kind])

    try:
        writer = PdfWriter()
        first_spec = reports[0]
        first_request = request.model_copy(update={
            "from_date": first_spec.from_date or request.from_date,
            "duration_years": first_spec.duration_years,
        })
        _, _, first_cover_kind, _, _ = settings[first_spec.kind]
        if request.part == "all":
            if request.language == "ta":
                from pdf.prediction_report_ta import render_tamil_prediction_cover
                cover_bytes = render_tamil_prediction_cover({
                    "name": first_request.name,
                    "date_of_birth": _format_cover_dob(first_request.date_of_birth),
                    "time_of_birth": _format_cover_tob(first_request.time_of_birth),
                    "place": first_request.place,
                    "timezone": f"UTC{'+' if first_request.timezone >= 0 else ''}{first_request.timezone:g}",
                }, first_cover_kind, first_request.version)
                writer.add_page(PdfReader(BytesIO(cover_bytes)).pages[0])
            else:
                cover_pdf = PdfReader(BytesIO(_report_cover(first_request, first_cover_kind)))
                writer.add_page(cover_pdf.pages[0])

        summary_pdfs: list[bytes] = []
        analysis_pdfs: list[bytes] = []
        for spec in reports:
            target_bhavas, bhava_number, cover_kind, title, summary_title = settings[spec.kind]
            report_request = request.model_copy(update={
                "from_date": spec.from_date or request.from_date,
                "duration_years": spec.duration_years,
                "prediction_item_overrides": None,
            })
            period_request = PredictionPeriodsRequest(
                date_of_birth=report_request.date_of_birth,
                time_of_birth=report_request.time_of_birth,
                latitude=report_request.latitude,
                longitude=report_request.longitude,
                timezone=report_request.timezone,
                ayanamsa=report_request.ayanamsa,
                from_date=report_request.from_date,
                duration_years=report_request.duration_years,
                bhava_number=bhava_number,
            )
            generation_date = datetime.now(timezone(timedelta(hours=report_request.timezone))).date()
            core = calculate_prediction_core(period_request, target_bhavas, generation_date)
            common = (
                core["dba"], core["transits"], title, report_request.version, core["significators"],
                generation_date,
            )
            if request.language == "ta":
                from database.faq_loader import load_prediction_faqs
                from pdf.prediction_report_ta import (
                    render_tamil_prediction_analysis_pdf,
                    render_tamil_prediction_faq_pdf,
                    render_tamil_prediction_summary_pdf,
                )
                summary_pdfs.append(render_tamil_prediction_summary_pdf(
                    core["summary"], core["dba"], cover_kind, report_request.version,
                ))
                faq_items = load_prediction_faqs(cover_kind, "ta")
                if faq_items:
                    summary_pdfs.append(render_tamil_prediction_faq_pdf(
                        faq_items, cover_kind, report_request.version,
                    ))
                analysis_pdfs.append(render_tamil_prediction_analysis_pdf(
                    core["sections"], core["dba"], cover_kind, report_request.version,
                ))
            else:
                summary_pdfs.append(_prediction_pdf_page(
                    *common, target_bhavas=target_bhavas,
                    primary_bhava=target_bhavas[0], summary_title=summary_title,
                    part="summary",
                    summary_items=core["summary"],
                    report_kind=cover_kind,
                ))
                analysis_pdfs.append(_prediction_pdf_page(
                    *common, target_bhavas=target_bhavas,
                    primary_bhava=target_bhavas[0], summary_title=summary_title,
                    part="analysis",
                    summary_items=core["summary"],
                ))

        selected_parts = summary_pdfs + analysis_pdfs if request.part == "all" else (summary_pdfs if request.part == "summary" else analysis_pdfs)
        for pdf_bytes in selected_parts:
            for page in PdfReader(BytesIO(pdf_bytes)).pages:
                writer.add_page(page)
        result = BytesIO()
        writer.write(result)
        return result.getvalue()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Could not assemble combined prediction report: {exc}") from None


def compose_prediction_pdfs(cover_pdf_base64: str, sections: list[dict[str, Any]]) -> bytes:
    """Merge a shared cover and ordered report parts, optionally omitting source covers."""
    try:
        writer = PdfWriter()
        cover_bytes = base64.b64decode(cover_pdf_base64, validate=True)
        cover = PdfReader(BytesIO(cover_bytes))
        for page in cover.pages:
            writer.add_page(page)
        for section in sections:
            raw = base64.b64decode(section["pdf_base64"], validate=True)
            pages = PdfReader(BytesIO(raw)).pages
            for page in pages[int(section.get("skip_pages", 0)):]:
                writer.add_page(page)
        output = BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception as exc:
        raise HTTPException(400, f"Could not compose report PDFs: {exc}") from None


PREDICTION_BHAVA_GROUPS = {7: (7, 3, 11), 5: (5, 1, 9), 4: (4, 8, 12)}
PREDICTION_TITLES = {
    7: "Marriage Date Prediction",
    5: "Child Birth Prediction",
    4: "Property Guidance Prediction",
}


def calculate_prediction_core(
    request: PredictionPeriodsRequest,
    target_bhavas: tuple[int, ...] | None = None,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Calculate the canonical prediction result shared by APIs, validation and PDFs."""
    request_started = time_module.perf_counter()
    if target_bhavas is None:
        target_bhavas = PREDICTION_BHAVA_GROUPS.get(request.bhava_number)
    if target_bhavas is None:
        try:
            group = bhava_group(request.bhava_number)
        except ValueError:
            raise HTTPException(422, "bhava_number must be from 1 to 12") from None
        target_bhavas = (request.bhava_number, *(bhava for bhava in group if bhava != request.bhava_number))
    primary_bhava = target_bhavas[0]
    prediction_request = request.model_copy(update={"bhava_number": primary_bhava})
    stage_started = time_module.perf_counter()
    dba = get_dba_periods(prediction_request)
    logger.info(
        "prediction_core stage=dba_complete elapsed_ms=%d bhava=%d",
        int((time_module.perf_counter() - stage_started) * 1000), primary_bhava,
    )
    stage_started = time_module.perf_counter()
    transits = get_transit_periods(prediction_request, consolidate_house_periods=True)
    logger.info(
        "prediction_core stage=transits_complete elapsed_ms=%d rows=%d bhava=%d",
        int((time_module.perf_counter() - stage_started) * 1000),
        len(transits.get("transit_periods", [])), primary_bhava,
    )
    stage_started = time_module.perf_counter()
    significators = _prediction_significators(prediction_request, target_bhavas)
    logger.info(
        "prediction_core stage=significators_complete elapsed_ms=%d bhavas=%d",
        int((time_module.perf_counter() - stage_started) * 1000), len(target_bhavas),
    )
    transit_rows = transits.get("transit_periods", [])
    slow_planets = {"Jupiter", "Saturn", "Rahu", "Ketu"}
    full_planet_names = {abbreviation: planet for planet, abbreviation in PLANET_ABBREVIATIONS.items()}
    transit_summary_cache: dict[tuple[str, float], tuple[str | None, str | None]] = {}

    def transit_summary(planet: str, degree: Any) -> tuple[str | None, str | None]:
        try:
            key = (planet, float(degree))
        except (TypeError, ValueError):
            return _transit_location_and_cuspal_values(planet, degree, significators["cusps"])
        if key not in transit_summary_cache:
            transit_summary_cache[key] = _transit_location_and_cuspal_values(
                planet, degree, significators["cusps"],
            )
        return transit_summary_cache[key]

    win_start = _parse_event_date(transits.get("from_date"))
    win_end_excl = _parse_event_date(transits.get("end_date_exclusive"))
    sections: list[dict[str, Any]] = []

    for bhava_index, bhava in enumerate(target_bhavas):
        location_transits: set[tuple[str, str, str]] = set()
        category_sections = []
        for category, label in (("location", "Location"), ("cuspal_interlink", "Cuspal Links")):
            selected = set(significators["bhavas"][bhava][category])
            dba_entries = _dba_planet_periods(
                dba,
                selected,
                None,
                significators["location_values"] if category == "location" else None,
                significators["cuspal_link_values"] if category == "cuspal_interlink" else None,
            )
            dba_tree = _nest_dba_periods(dba_entries)
            transit_entries = _merge_transit_periods(
                transit_rows,
                bhava,
                selected | slow_planets,
                window_start=win_start,
                window_end_exclusive=win_end_excl,
                include_boundary_values=category == "cuspal_interlink",
            ) if selected else []
            if category == "location":
                location_transits = {
                    (row.get("planet_name") or full_planet_names.get(row["planet"], row["planet"]), row["start"], row["end"])
                    for row in transit_entries
                }
            else:
                transit_entries = [
                    row for row in transit_entries
                    if (row.get("planet_name") or full_planet_names.get(row["planet"], row["planet"]), row["start"], row["end"])
                    not in location_transits
                ]
            for row in transit_entries:
                planet_name = row.get("planet_name")
                if planet_name:
                    if category == "cuspal_interlink":
                        _, start_cuspal = transit_summary(planet_name, row.get("start_degree"))
                        _, end_cuspal = transit_summary(planet_name, row.get("end_degree"))
                        row["location_value"] = None
                        row["start_cuspal_link_value"] = start_cuspal
                        row["end_cuspal_link_value"] = end_cuspal
                    else:
                        start_location, _ = transit_summary(planet_name, row.get("start_degree"))
                        row["location_value"] = start_location
                        row["start_cuspal_link_value"] = None
                        row["end_cuspal_link_value"] = None

            slow_abbreviations = {PLANET_ABBREVIATIONS.get(name, name) for name in slow_planets}
            category_sections.append({
                "category": category,
                "label": label,
                "planets": sorted(selected),
                "transit": {
                    "slow_moving": [row for row in transit_entries if row["planet"] in slow_abbreviations],
                    "other": [row for row in transit_entries if row["planet"] not in slow_abbreviations],
                },
                "dba": dba_tree,
            })
        sections.append({
            "bhava": bhava,
            "title": "Primary Significator" if bhava_index == 0 else f"Secondary Significator {bhava_index}",
            "categories": category_sections,
        })

    reference_date = reference_date or datetime.now(timezone(timedelta(hours=prediction_request.timezone))).date()
    summary_items = _marriage_summary_items(significators, dba, transits, reference_date, target_bhavas, primary_bhava)
    logger.info(
        "prediction_core stage=complete elapsed_ms=%d transit_rows=%d summary_items=%d cached_boundaries=%d",
        int((time_module.perf_counter() - request_started) * 1000),
        len(transit_rows), len(summary_items), len(transit_summary_cache),
    )
    return {
        "from_date": dba["from_date"],
        "end_date_exclusive": dba["end_date_exclusive"],
        "duration_years": dba["duration_years"],
        "primary_bhava": primary_bhava,
        "secondary_bhavas": list(target_bhavas[1:]),
        "report_title": PREDICTION_TITLES.get(primary_bhava, f"Bhava {primary_bhava} Prediction"),
        "summary": summary_items,
        "sections": sections,
        "dba": dba,
        "transits": transits,
        "significators": significators,
        "planet_lord_values": significators["planet_lord_values"],
        "planet_location_values": significators["planet_location_values"],
        "planet_cuspal_link_values": significators["planet_cuspal_link_values"],
    }


def get_prediction_data(request: PredictionPeriodsRequest) -> dict[str, Any]:
    """Return the public interactive prediction result for a bhava group."""
    core = calculate_prediction_core(request)
    return {
        key: core[key]
        for key in (
            "from_date", "end_date_exclusive", "duration_years", "primary_bhava",
            "secondary_bhavas", "report_title", "summary", "sections", "planet_lord_values",
            "planet_location_values", "planet_cuspal_link_values",
        )
    }


def get_marriage_prediction_data(request: PredictionPeriodsRequest) -> dict[str, Any]:
    """Backwards-compatible marriage interactive prediction endpoint."""
    return get_prediction_data(request.model_copy(update={"bhava_number": 7}))
