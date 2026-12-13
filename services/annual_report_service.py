"""Calculate a year of transits through the saved chart's natal bhavas."""

from bisect import bisect_right
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from itertools import groupby
import math
import logging
import os
import re
import unicodedata
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import requests
import swisseph as swe

from models.schemas import PlanetLordSummaryRequest
from services.chart_service import compute_kp_json
from services.dasa_service import (
    calculate_antaras, calculate_bhuktis, calculate_pratyantaras, compute_major_dasha,
)
from services.planet_lord_summary_service import PLANET_ABBREVIATIONS, _calculate as calculate_planet_summary
from utils.constants import PLANETS
from utils.date_utils import to_julian_day

CHART_COLUMNS = (
    "name,date_of_birth,time_of_birth,corrected_time_of_birth,"
    "latitude,longitude,timezone,ayanamsa,place_of_birth"
)
Interval = tuple[float, float]
JULIAN_TOLERANCE = 1e-9
MIN_PERIOD_DAYS = 15
MIN_DBA_PERIOD_DAYS = 15
LONG_STAY_TRANSIT_PLANETS = frozenset({"Jupiter", "Saturn", "Rahu", "Ketu"})
logger = logging.getLogger(__name__)


def _cuspal_link_display(row: dict[str, object]) -> str:
    """Match the Planet Lord Summary's separate cuspal-link cells, without location."""
    planet = str(row.get("planet_name") or "")
    anchor = PLANET_ABBREVIATIONS.get(planet, planet).upper()
    cells = [anchor]
    for lord_key, bhava_key in (
        ("nl_lord", "nl_bhavas"), ("su_lord", "su_bhavas"),
        ("ss_lord", "ss_bhavas"), ("sk_lord", "sk_bhavas"),
    ):
        lord = str(row.get(lord_key) or "")
        bhavas = row.get(bhava_key) or []
        cells.append(
            f"{PLANET_ABBREVIATIONS.get(lord, lord)}({'-'.join(str(value) for value in bhavas)})"
            if lord and bhavas else ""
        )
    return " - ".join(cells)

ANNUAL_TOPICS = (
    ("Relationship with spouse", "Spouse outlook", "These periods describe the astrological outlook for your relationship with your spouse.", (
        ("", (7,), (6,)),
    )),
    ("Job or business", "", "The report applies separate transit rules to employment and business.", (
        ("Job", (6,), (5,)),
        ("Business", (10,), (9,)),
    )),
    ("Travel", "", "These periods describe the astrological outlook for travel plans.", (
        ("Local travel", (3,), (2, 4)),
        ("Long distance travel", (9,), (8,)),
    )),
    ("House building or land purchase", "Property outlook", "These periods describe the astrological outlook for building a house or buying land.", (
        ("", (4,), (3,)),
    )),
    ("Relationship with children", "Children outlook", "These periods describe the general astrological outlook for your relationship with your children.", (
        ("", (5,), (4,)),
    )),
    ("Health", "Health outlook", "These periods reflect astrological indicators for general wellbeing. Consult a clinician about symptoms or health concerns.", (
        ("", (5, 9), (6, 8)),
    )),
)
DEFAULT_CALENDAR_BHAVA_LABELS = {
    1: "Personal growth",
    2: "Financial steadiness",
    3: "Smooth short travel",
    4: "Home progress",
    5: "Supportive wellbeing",
    6: "Career momentum",
    7: "Warm partnership",
    8: "Resilience",
    9: "Long travel",
    10: "Business growth",
    11: "Social gains",
    12: "Quiet reflection",
}
MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


def complete_saved_birth_location(saved: dict, authorization: str | None) -> dict:
    """Resolve legacy missing location fields using the existing authenticated place APIs."""
    result = dict(saved)
    def valid(value, bound):
        try:
            return value is not None and str(value).strip() != "" and math.isfinite(float(value)) and abs(float(value)) <= bound
        except (TypeError, ValueError):
            return False
    coordinates_missing = not (valid(result.get("latitude"), 90) and valid(result.get("longitude"), 180))
    timezone_missing = not str(result.get("timezone") or "").strip() and result.get("timezone") != 0
    if not coordinates_missing and not timezone_missing:
        return result
    base = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    headers = {"apikey": os.getenv("SUPABASE_ANON_KEY", ""), "Authorization": authorization or ""}
    def invoke(name, payload):
        response = requests.post(f"{base}/functions/v1/{name}", headers=headers, json=payload, timeout=20)
        response.raise_for_status()
        return response.json()
    try:
        if coordinates_missing:
            place = str(result.get("place_of_birth") or "").strip()
            if not place:
                raise ValueError("Missing saved birthplace")
            matches = invoke("places-autocomplete", {"query": place}).get("predictions", [])
            if not matches:
                raise ValueError("Birthplace not found")
            location = invoke("places-autocomplete", {"placeId": matches[0]["place_id"]})["result"]["geometry"]["location"]
            result["latitude"], result["longitude"] = location["lat"], location["lng"]
        if timezone_missing:
            zone = invoke("get-timezone", {"lat": float(result["latitude"]), "lng": float(result["longitude"])})
            if not zone.get("timeZoneId") or zone["timeZoneId"] == "UTC":
                raise ValueError("Birth timezone unavailable")
            result["timezone"] = zone["timeZoneId"]
    except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
        raise HTTPException(422, "The saved birthplace could not be resolved automatically. Check that its city and country are complete.") from None
    return result


def _saved_timezone_offset(value: object) -> float:
    """Parse numeric offsets and common UTC±HH:MM strings stored by older clients."""
    text = str(value).strip().upper()
    if text.startswith(("UTC", "GMT")):
        text = text[3:]
    if not text:
        return 0.0
    clock_offset = re.fullmatch(r"([+-])(\d{1,2}):(\d{2})", text)
    if clock_offset:
        sign = -1 if clock_offset.group(1) == "-" else 1
        hours, minutes = int(clock_offset.group(2)), int(clock_offset.group(3))
        if minutes >= 60:
            raise ValueError("Invalid timezone offset")
        return sign * (hours + minutes / 60)
    return float(text)


def _saved_timezone(value: object, birth_date: date, birth_time: time):
    """Resolve saved numeric offsets or IANA timezone IDs at the birth instant."""
    try:
        offset = _saved_timezone_offset(value)
        return offset, timezone(timedelta(hours=offset))
    except ValueError:
        zone = ZoneInfo(str(value).strip())
        local_birth = datetime.combine(birth_date, birth_time).replace(tzinfo=zone)
        delta = local_birth.utcoffset()
        if delta is None:
            raise ValueError("Invalid saved timezone")
        return delta.total_seconds() / 3600, zone


def _saved_birth_time(value: object) -> time:
    """Accept ISO/Postgres times and legacy 12-hour birth-time strings."""
    text = str(value).strip()
    for pattern in ("%I:%M %p", "%I:%M:%S %p"):
        try:
            return datetime.strptime(text.upper(), pattern).time()
        except ValueError:
            pass
    return time.fromisoformat(text)


def _signed_angle(degrees: float) -> float:
    return (degrees + 180) % 360 - 180


def _zero_between(
    start: float, end: float, start_value: float, value: Callable[[float], float]
) -> float:
    if start_value == 0:
        return start
    if value(end) == 0:
        return end
    while end - start > JULIAN_TOLERANCE:
        middle = (start + end) / 2
        middle_value = value(middle)
        if middle_value == 0:
            return middle
        if (middle_value > 0) == (start_value > 0):
            start = middle
        else:
            end = middle
    return (start + end) / 2


def _position(jd: float, planet: int, offset: float) -> tuple[float, float]:
    values, _ = swe.calc_ut(jd, planet, swe.FLG_SWIEPH | swe.FLG_SPEED)
    ayanamsa = swe.get_ayanamsa_ut(jd)
    daily_drift = _signed_angle(swe.get_ayanamsa_ut(jd + 1) - ayanamsa)
    return (values[0] - ayanamsa + offset) % 360, values[3] - daily_drift


def _crossings(
    start: float,
    end: float,
    cusps: list[float],
    position: Callable[[float], tuple[float, float]],
) -> list[float]:
    crossings = []
    left = start
    left_lon, left_speed = position(left)
    # A six-hour bracket keeps angular movement well below 180 degrees.
    while left < end:
        right = min(left + 0.25, end)
        right_lon, right_speed = position(right)
        segments = [(left, left_lon), (right, right_lon)]
        # Split at a station so a short entry followed by a retrograde exit
        # can be detected even when the bracket endpoints lie in one bhava.
        if left_speed * right_speed < 0:
            station = _zero_between(left, right, left_speed, lambda jd: position(jd)[1])
            segments.insert(1, (station, position(station)[0]))
        for (a, a_lon), (b, b_lon) in zip(segments, segments[1:]):
            motion = _signed_angle(b_lon - a_lon)
            for cusp in cusps:
                distance = _signed_angle(cusp - a_lon)
                if motion and min(0, motion) <= distance <= max(0, motion):
                    crossing = _zero_between(
                        a, b, -distance,
                        lambda jd: _signed_angle(position(jd)[0] - a_lon) - distance,
                    )
                    if start < crossing < end:
                        crossings.append(crossing)
        left, left_lon, left_speed = right, right_lon, right_speed
    return sorted(set(crossings))


def merge_periods(periods: Iterable[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for start, end in sorted(periods):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def transit_rows_by_bhava(
    planets_by_bhava: dict[int, dict[str, list[Interval]]],
    minimum_days: int = MIN_PERIOD_DAYS,
) -> list[tuple[int, str, float, float]]:
    """Keep each planet's continuous bhava range; prefer long-stay planets per bhava."""
    rows: list[tuple[int, str, float, float]] = []
    for house, planets in sorted(planets_by_bhava.items()):
        qualifying = {
            planet: [
                period for period in merge_periods(intervals)
                if period[1] - period[0] >= minimum_days
            ]
            for planet, intervals in planets.items()
        }
        long_stay_periods = [
            period
            for planet, periods in qualifying.items()
            if planet in LONG_STAY_TRANSIT_PLANETS
            for period in periods
        ]
        for planet, periods in sorted(qualifying.items()):
            for start, end in periods:
                is_long_stay = planet in LONG_STAY_TRANSIT_PLANETS
                overlaps_long_stay = any(
                    start < long_end and end > long_start
                    for long_start, long_end in long_stay_periods
                )
                if not is_long_stay and overlaps_long_stay:
                    continue
                rows.append((house, planet, start, end))
    rows.sort(key=lambda row: (row[2], row[0], row[1], row[3]))
    return rows


def topic_periods(
    bhavas: dict[int, list[Interval]],
    favorable: tuple[int, ...],
    challenging: tuple[int, ...],
) -> list[tuple[str, float, float]]:
    events = []
    for side, houses in enumerate((favorable, challenging)):
        for start, end in merge_periods(period for house in houses for period in bhavas[house]):
            events.extend(((start, side, 1), (end, side, -1)))

    counts = [0, 0]
    periods: list[tuple[str, float, float]] = []
    previous = 0.0
    for boundary, changes in groupby(sorted(events), key=lambda event: event[0]):
        if any(counts):
            label = "Mixed" if all(counts) else ("Favorable" if counts[0] else "Challenging")
            periods.append((label, previous, boundary))
        for _, side, delta in changes:
            counts[side] += delta
        previous = boundary
    return periods


def favorable_only_periods(
    bhavas: dict[int, list[Interval]], favorable: tuple[int, ...],
) -> list[tuple[str, float, float]]:
    """Return favorable bhava windows without challenging or mixed classifications."""
    return [
        ("Favorable", start, end)
        for start, end in merge_periods(period for house in favorable for period in bhavas[house])
    ]


def _calendar_labels(labels: Iterable[str]) -> list[str]:
    unique: list[str] = []
    normalized: list[str] = []
    for label in labels:
        value = re.sub(
            r"[^a-z0-9]+", " ",
            unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().casefold(),
        ).strip()
        if not value or not 1 <= len(label.split()) <= 5 or re.search(r"\b\d+\b", label):
            continue
        if any(
            value == prior or SequenceMatcher(None, value, prior).ratio() >= 0.88
            for prior in normalized
        ):
            continue
        unique.append(label)
        normalized.append(value)
    return unique


def read_calendar_bhava_labels(authorization: str | None) -> dict[int, str]:
    """Load admin-configured calendar labels through the signed-in user's RLS scope."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Sign in to use annual calendar wording")
    base = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    if not base.startswith("https://") or not key:
        return dict(DEFAULT_CALENDAR_BHAVA_LABELS)
    try:
        response = requests.get(
            f"{base}/rest/v1/annual_calendar_bhava_labels",
            headers={"apikey": key, "Authorization": f"Bearer {token.strip()}"},
            params={"select": "bhava,label"}, timeout=10,
        )
        if response.status_code == 404:
            return dict(DEFAULT_CALENDAR_BHAVA_LABELS)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise ValueError("Unexpected annual calendar labels response")
        labels = dict(DEFAULT_CALENDAR_BHAVA_LABELS)
        for row in rows:
            if not isinstance(row, dict):
                continue
            bhava, label = row.get("bhava"), row.get("label")
            if isinstance(bhava, int) and 1 <= bhava <= 12 and isinstance(label, str):
                clean = label.strip()
                if 1 <= len(clean.split()) <= 5 and not re.search(r"\b\d+\b", clean):
                    labels[bhava] = clean
        return labels
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        raise HTTPException(503, "Annual calendar wording could not be loaded") from None


def _join_calendar_labels(labels: Iterable[str]) -> str:
    labels = _calendar_labels(labels)
    if len(labels) < 2:
        return labels[0] if labels else ""
    if len(labels) == 2:
        return f"{labels[0]} & {labels[1]}"
    return f"{', '.join(labels[:-1])} & {labels[-1]}"


def _calendar_date_label(
    start: datetime, end_exclusive: datetime, month_start: datetime, month_end: datetime,
) -> tuple[str, str] | None:
    if start <= month_start and end_exclusive >= month_end:
        return None
    last_active = (end_exclusive - timedelta(microseconds=1)).date()
    starts_mid_month = start > month_start
    ends_mid_month = end_exclusive < month_end
    month = month_start.strftime("%b")
    if starts_mid_month and ends_mid_month and start.month == last_active.month:
        return "range", f"{start.day}–{last_active.day} {month}"
    if starts_mid_month:
        return "from", f"From {start.day} {month}"
    if ends_mid_month:
        return "until", f"Until {last_active.day} {month}"
    return None


def build_favorable_calendar(
    year: int,
    transit_rows: list[tuple[int, str, float, float]],
    local_time: Callable[[float], datetime],
    bhava_labels: dict[int, str] | None = None,
) -> list[dict[str, object]]:
    """Build the shared API/PDF calendar payload from every labeled transit bhava."""
    labels = dict(DEFAULT_CALENDAR_BHAVA_LABELS)
    if bhava_labels:
        labels.update({
            house: label.strip()
            for house, label in bhava_labels.items()
            if isinstance(house, int) and house in range(1, 13)
            and isinstance(label, str) and 1 <= len(label.split()) <= 5
            and not re.search(r"\b\d+\b", label)
        })
    draft = {
        month: {"all_month": [], "all_month_planets": {}, "partial": {}}
        for month in range(1, 13)
    }
    planet_ranges_by_bhava: dict[int, list[tuple[str, datetime, datetime]]] = {}
    for house, planet, start, end in transit_rows:
        planet_ranges_by_bhava.setdefault(house, []).append((
            planet,
            local_time(start).replace(tzinfo=None),
            local_time(end).replace(tzinfo=None),
        ))
    # The annual calendar is a chart-wide transit summary, so include every
    # bhava that has a configured label and an in-year transit. Topic-specific
    # favorable rules still control the report sections, but must not hide
    # labeled bhavas from this calendar.
    for house in sorted({row_house for row_house, _, _, _ in transit_rows}):
        label = labels.get(house, DEFAULT_CALENDAR_BHAVA_LABELS.get(house, ""))
        if not label.strip():
            continue
        periods = merge_periods(
            (start, end) for row_house, _, start, end in transit_rows if row_house == house
        )
        for period_start, period_end in periods:
            local_start = local_time(period_start).replace(tzinfo=None)
            local_end = local_time(period_end).replace(tzinfo=None)
            for month in range(1, 13):
                month_start = datetime(year, month, 1)
                month_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
                if local_start >= month_end or local_end <= month_start:
                    continue
                start, end_exclusive = max(local_start, month_start), min(local_end, month_end)
                planets = sorted({
                    planet for planet, planet_start, planet_end in planet_ranges_by_bhava.get(house, [])
                    if planet_start < end_exclusive and planet_end > start
                })
                date_label = _calendar_date_label(start, end_exclusive, month_start, month_end)
                if date_label is None:
                    draft[month]["all_month"].append(label)
                    draft[month]["all_month_planets"].setdefault(label, set()).update(planets)
                else:
                    window_type, formatted_date = date_label
                    key = (window_type, formatted_date)
                    draft[month]["partial"].setdefault(key, {}).setdefault(label, set()).update(planets)

    calendar = []
    for month, month_name in enumerate(MONTH_NAMES, start=1):
        all_labels = _calendar_labels(draft[month]["all_month"])
        partial_windows = []

        def boundary_order(item: tuple[tuple[str, str], list[str]]) -> tuple[int, int, str]:
            (window_type, date_label), _ = item
            day = int(re.search(r"\d+", date_label).group())
            return day, {"until": 0, "range": 1, "from": 2}.get(window_type, 3), date_label

        for (window_type, date_label), labels_planets in sorted(
            draft[month]["partial"].items(), key=boundary_order,
        ):
            labels = list(labels_planets)
            labels = [
                label for label in _calendar_labels(labels)
                if not any(
                    SequenceMatcher(None, re.sub(r"\W+", " ", label.casefold()).strip(),
                                     re.sub(r"\W+", " ", full.casefold()).strip()).ratio() >= 0.88
                    for full in all_labels
                )
            ]
            joined = _join_calendar_labels(labels)
            if joined:
                planets_by_label = {
                    label: sorted(labels_planets.get(label, set())) for label in labels
                }
                partial_windows.append({
                    "type": window_type, "dateLabel": date_label,
                    "label": joined, "labels": labels,
                    "planetsByLabel": planets_by_label,
                })
        calendar.append({
            "month": month_name,
            "allMonth": _join_calendar_labels(all_labels) or None,
            "allMonthLabels": all_labels,
            "allMonthPlanets": {
                label: sorted(draft[month]["all_month_planets"].get(label, set()))
                for label in all_labels
            },
            "partialWindows": partial_windows,
        })
    return calendar


def build_not_favorable_calendar(
    year: int,
    transit_rows: list[tuple[int, str, float, float]],
    local_time: Callable[[float], datetime],
    bhava_labels: dict[int, str] | None = None,
) -> list[dict[str, object]]:
    """Build the separate calendar where each bhava's previous bhava is adverse."""
    # A transit through house N is unfavorable for house N+1; for house 1,
    # the previous house wraps around to 12.
    shifted_rows = [
        ((house % 12) + 1, planet, start, end)
        for house, planet, start, end in transit_rows
    ]
    return build_favorable_calendar(year, shifted_rows, local_time, bhava_labels)


def combine_monthly_calendars(
    favorable_months: list[dict[str, object]],
    not_favorable_months: list[dict[str, object]],
    bhava_labels: dict[int, str] | None = None,
) -> list[dict[str, object]]:
    """Merge favorable and not-favorable windows into one topic list per month."""
    combined = []
    for favorable_month, not_favorable_month in zip(favorable_months, not_favorable_months):
        topics: dict[str, dict[str, object]] = {}

        def normalized_label(label: str) -> str:
            return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().casefold()).strip()

        def add(label_value: object, timing: str, window_type: str, polarity: str, planets: Iterable[str] = ()) -> None:
            label = " ".join(str(label_value).split())
            if not label or not 1 <= len(label.split()) <= 5 or re.search(r"\b\d+\b", label):
                return
            key = normalized_label(label)
            if not key:
                return
            canonical = next((
                existing_key for existing_key, topic in topics.items()
                if existing_key == key or SequenceMatcher(None, existing_key, key).ratio() >= 0.88
            ), key)
            topic = topics.setdefault(canonical, {"label": label, "polarities": set(), "dates": [], "seen": set()})
            topic["polarities"].add(polarity)
            date_key = (timing, window_type, polarity)
            active_planets = sorted(set(str(planet) for planet in planets if str(planet).strip()))
            if date_key not in topic["seen"]:
                topic["dates"].append({
                    "type": window_type, "dateLabel": timing, "polarity": polarity,
                    "planets": active_planets,
                })
                topic["seen"].add(date_key)
            else:
                existing = next(date for date in topic["dates"] if (
                    date["dateLabel"], date["type"], date["polarity"]
                ) == date_key)
                existing["planets"] = sorted(set(existing.get("planets", [])) | set(active_planets))

        for month_data, polarity in ((favorable_month, "favorable"), (not_favorable_month, "unfavorable")):
            all_labels = month_data.get("allMonthLabels")
            if not isinstance(all_labels, list):
                all_labels = [month_data.get("allMonth")] if month_data.get("allMonth") else []
            all_month_planets = month_data.get("allMonthPlanets") or {}
            for label in all_labels:
                add(label, "All month", "all", polarity, all_month_planets.get(label, []))
            for window in month_data.get("partialWindows") or []:
                labels = window.get("labels")
                if not isinstance(labels, list):
                    labels = [window.get("label", "")]
                planets_by_label = window.get("planetsByLabel") or {}
                for label in labels:
                    add(
                        label, str(window.get("dateLabel", "")), str(window.get("type", "range")), polarity,
                        planets_by_label.get(label, []),
                    )

        normalized_to_bhava: dict[str, int] = {}
        labels_by_bhava = dict(DEFAULT_CALENDAR_BHAVA_LABELS)
        if bhava_labels:
            labels_by_bhava.update(bhava_labels)
        for house, label in labels_by_bhava.items():
            normalized_to_bhava.setdefault(normalized_label(label), house)
        month_topics = []
        for topic in topics.values():
            polarities = topic["polarities"]
            topic["status"] = "mixed" if len(polarities) > 1 else next(iter(polarities))
            topic["bhava"] = normalized_to_bhava.get(normalized_label(str(topic["label"])), 99)
            topic["dates"].sort(key=lambda item: (
                0 if item["type"] == "all" else int(re.search(r"\d+", item["dateLabel"]).group()) if re.search(r"\d+", item["dateLabel"]) else 0,
                {"until": 0, "range": 1, "from": 2, "all": -1}.get(item["type"], 3),
                item["polarity"],
            ))
            topic.pop("polarities", None)
            topic.pop("seen", None)
            month_topics.append(topic)
        month_topics.sort(key=lambda topic: (int(topic["bhava"]), normalized_label(str(topic["label"]))))
        combined.append({"month": favorable_month.get("month"), "topics": month_topics})
    return combined


def _interval_month_timings(
    year: int,
    month_number: int,
    periods: Iterable[Interval],
    local_time: Callable[[float], datetime],
    polarity: str,
) -> list[dict[str, str]]:
    timings: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for period_start, period_end in merge_periods(periods):
        local_start = local_time(period_start).replace(tzinfo=None)
        local_end = local_time(period_end).replace(tzinfo=None)
        month_start = datetime(year, month_number, 1)
        month_end = datetime(year + 1, 1, 1) if month_number == 12 else datetime(year, month_number + 1, 1)
        if local_start >= month_end or local_end <= month_start:
            continue
        date_label = _calendar_date_label(
            max(local_start, month_start), min(local_end, month_end), month_start, month_end,
        )
        if date_label is None:
            timing, kind = "All month", "all"
        else:
            kind, timing = date_label
        key = (timing, kind, polarity)
        if key not in seen:
            timings.append({"type": kind, "dateLabel": timing, "polarity": polarity})
            seen.add(key)
    timings.sort(key=lambda item: (
        0 if item["type"] == "all" else int(re.search(r"\d+", item["dateLabel"]).group()) if re.search(r"\d+", item["dateLabel"]) else 0,
        {"until": 0, "range": 1, "from": 2, "all": -1}.get(item["type"], 3),
        item["polarity"],
    ))
    return timings


def add_dba_calendar_periods(
    calendar_by_month: list[dict[str, object]],
    year: int,
    dba_bhavas: dict[int, list[Interval]],
    dba_cuspal_bhavas: dict[int, list[Interval]],
    local_time: Callable[[float], datetime],
    dba_details: dict[str, dict[int, list[dict[str, object]]]] | None = None,
) -> list[dict[str, object]]:
    """Attach location and cuspal periods to each labeled bhava topic by month."""
    for month in calendar_by_month:
        month_number = MONTH_NAMES.index(str(month["month"])) + 1
        for topic in month.get("topics", []):
            house = int(topic.get("bhava", 99))
            if house not in range(1, 13):
                topic["dbaLocation"] = []
                topic["dbaCuspalLink"] = []
                continue
            previous_house = 12 if house == 1 else house - 1
            location = _interval_month_timings(year, month_number, dba_bhavas.get(house, []), local_time, "favorable")
            location.extend(_interval_month_timings(year, month_number, dba_bhavas.get(previous_house, []), local_time, "unfavorable"))
            cuspal = _interval_month_timings(year, month_number, dba_cuspal_bhavas.get(house, []), local_time, "favorable")
            cuspal.extend(_interval_month_timings(year, month_number, dba_cuspal_bhavas.get(previous_house, []), local_time, "unfavorable"))
            topic["transit"] = topic.get("dates", [])
            topic["dbaLocation"] = _dedupe_sort_calendar_timings(location)
            topic["dbaCuspalLink"] = _dedupe_sort_calendar_timings(cuspal)
            details = dba_details or {}
            topic["dbaLocationEntries"] = _calendar_dba_entries(
                year, month_number, details.get("location", {}).get(house, []),
                local_time, "favorable",
            ) + _calendar_dba_entries(
                year, month_number, details.get("location", {}).get(previous_house, []),
                local_time, "unfavorable",
            )
            topic["dbaCuspalLinkEntries"] = _calendar_dba_entries(
                year, month_number, details.get("cuspal", {}).get(house, []),
                local_time, "favorable",
            ) + _calendar_dba_entries(
                year, month_number, details.get("cuspal", {}).get(previous_house, []),
                local_time, "unfavorable",
            )
            topic["dbaLocationEntries"] = _dedupe_sort_dba_entries(topic["dbaLocationEntries"])
            topic["dbaCuspalLinkEntries"] = _dedupe_sort_dba_entries(topic["dbaCuspalLinkEntries"])
            polarities = {str(item["polarity"]) for item in topic.get("dates", [])}
            polarities.update(str(item["polarity"]) for item in topic["dbaLocation"])
            polarities.update(str(item["polarity"]) for item in topic["dbaCuspalLink"])
            topic["status"] = "mixed" if len(polarities) > 1 else (next(iter(polarities)) if polarities else "favorable")
    return calendar_by_month


def _transit_polarity(target: int, bhavas: Iterable[int]) -> str:
    values = set(bhavas)
    favorable = target in values
    unfavorable = (12 if target == 1 else target - 1) in values
    return "mixed" if favorable and unfavorable else "favorable" if favorable else "unfavorable" if unfavorable else "neutral"


def add_dba_transit_calendar(calendar_by_month, year, details, local_time, saved):
    """Enrich existing topic DBA entries without filtering short crossing slices."""
    raw = details.get("transit_context")
    if not raw:
        return calendar_by_month
    snapshots = {}
    for month_number, month in enumerate(calendar_by_month, 1):
        month_start = datetime(year, month_number, 1)
        month_end = datetime(year + 1, 1, 1) if month_number == 12 else datetime(year, month_number + 1, 1)
        zone = local_time(raw["start"]).tzinfo
        def julian(value):
            return value.replace(tzinfo=zone).timestamp() / 86400 + 2440587.5
        start_jd, end_jd = julian(month_start), julian(month_end)
        for topic in month.get("topics", []):
            target = int(topic.get("bhava", 99))
            if target not in range(1, 13):
                continue
            previous = 12 if target == 1 else target - 1
            location_entries = []
            for house in (target, previous):
                for entry in details.get("location", {}).get(house, []):
                    if str(entry.get("planet", "")).strip().casefold() == "moon":
                        continue
                    for transit_house, planets in raw["planets_by_bhava"].items():
                        for crossing_start, crossing_end in planets.get(entry["planet"], []):
                            a = max(start_jd, float(entry["start"]), crossing_start)
                            b = min(end_jd, float(entry["end"]), crossing_end)
                            if b <= a:
                                continue
                            formatted = _calendar_dba_entries(year, month_number, [{**entry, "start": a, "end": b}], local_time, _transit_polarity(target, [transit_house]))
                            for item in formatted:
                                item.update({"transitBhava": transit_house, "startLocal": local_time(a).isoformat(), "endExclusiveLocal": local_time(b).isoformat()})
                            location_entries.extend(formatted)
            topic["dbaLocationTransitEntries"] = _dedupe_sort_dba_entries(location_entries)
            cuspal_entries = []
            listed = topic.get("dbaCuspalLinkEntries", [])
            for endpoint, jd in (("Month start", start_jd), ("Month end", end_jd - 1 / 86400)):
                cache_key = (month_number, endpoint)
                if cache_key not in snapshots:
                    moment = local_time(jd)
                    transit_chart = compute_kp_json(moment.strftime("%Y-%m-%d"), moment.strftime("%H:%M:%S"), float(saved["latitude"]), float(saved["longitude"]), moment.utcoffset().total_seconds() / 3600, saved.get("ayanamsa") or "Lahiri")
                    options = PlanetLordSummaryRequest(date_of_birth=saved["date_of_birth"], time_of_birth="00:00:00", latitude=float(saved["latitude"]), longitude=float(saved["longitude"]), timezone=0)
                    snapshots[cache_key] = {row["planet_name"]: row for row in calculate_planet_summary({"cusps": raw["cusps"], "planets": transit_chart["planets"]}, options)["rows"]}
                for entry in listed:
                    summary = snapshots[cache_key].get(entry.get("planet"))
                    if not summary:
                        continue
                    links = sorted({int(value) for field in ("nl_bhavas", "su_bhavas", "ss_bhavas", "sk_bhavas") for value in summary.get(field, [])})
                    cuspal_entries.append({**{key: value for key, value in entry.items() if key not in {"cuspalLink", "linkedBhava"}}, "type": "snapshot", "dateLabel": local_time(jd).strftime('%d %b'), "snapshotLocal": local_time(jd).isoformat(), "snapshot": local_time(jd).strftime('%d %b'), "cuspalChain": _cuspal_link_display(summary), "transitCuspalValues": summary, "polarity": _transit_polarity(target, links)})
            topic["dbaCuspalTransitSnapshots"] = _dedupe_sort_dba_entries(cuspal_entries)
    return calendar_by_month


def _calendar_dba_entries(
    year: int,
    month_number: int,
    entries: list[dict[str, object]],
    local_time: Callable[[float], datetime],
    polarity: str,
) -> list[dict[str, object]]:
    month_start = datetime(year, month_number, 1)
    month_end = datetime(year + 1, 1, 1) if month_number == 12 else datetime(year, month_number + 1, 1)
    results = []
    for entry in entries:
        local_start = local_time(float(entry["start"])).replace(tzinfo=None)
        local_end = local_time(float(entry["end"])).replace(tzinfo=None)
        if local_start >= month_end or local_end <= month_start:
            continue
        date_label = _calendar_date_label(
            max(local_start, month_start), min(local_end, month_end), month_start, month_end,
        )
        if date_label is None:
            kind, timing = "all", "All month"
        else:
            kind, timing = date_label
        results.append({
            **{key: value for key, value in entry.items() if key not in {"start", "end"}},
            "type": kind,
            "dateLabel": timing,
            "polarity": polarity,
        })
    return results


def _dedupe_sort_dba_entries(entries: list[dict[str, object]]) -> list[dict[str, object]]:
    unique = {}
    for entry in entries:
        key = tuple((key, repr(value)) for key, value in sorted(entry.items()))
        unique[key] = entry
    return sorted(unique.values(), key=lambda item: (
        0 if item["type"] == "all" else int(re.search(r"\d+", str(item["dateLabel"])).group()) if re.search(r"\d+", str(item["dateLabel"])) else 0,
        {"until": 0, "range": 1, "from": 2, "all": -1}.get(str(item["type"]), 3),
        str(item["polarity"]), str(item.get("dasa", "")), str(item.get("bhukthi", "")),
        str(item.get("antara", "")), str(item.get("sukshama", "")),
    ))


def _resolve_cuspal_entry_levels(
    entries_by_bhava: dict[int, list[dict[str, object]]],
) -> dict[int, list[dict[str, object]]]:
    """Prefer the deepest active DBA lord linked to each cuspal bhava."""
    resolved: dict[int, list[dict[str, object]]] = {}
    level_depth = {"Dasa": 1, "Bhukthi": 2, "Antara": 3, "Sukshama": 4}
    minimum_days = MIN_DBA_PERIOD_DAYS
    for bhava, entries in entries_by_bhava.items():
        boundaries = sorted({float(entry[key]) for entry in entries for key in ("start", "end")})
        selected: list[dict[str, object]] = []
        for start, end in zip(boundaries, boundaries[1:]):
            if end - start < minimum_days:
                continue
            midpoint = (start + end) / 2
            active = [entry for entry in entries if float(entry["start"]) <= midpoint < float(entry["end"])]
            if not active:
                continue
            winner = max(active, key=lambda entry: level_depth.get(str(entry.get("periodLevel")), 0))
            row = {**winner, "start": start, "end": end}
            identity = tuple((key, repr(value)) for key, value in sorted(row.items()) if key not in {"start", "end"})
            if selected:
                previous = selected[-1]
                previous_identity = tuple((key, repr(value)) for key, value in sorted(previous.items()) if key not in {"start", "end"})
                if previous_identity == identity and abs(float(previous["end"]) - start) < 1e-8:
                    previous["end"] = end
                    continue
            selected.append(row)
        resolved[bhava] = selected
    return resolved


def _dedupe_sort_calendar_timings(timings: list[dict[str, str]]) -> list[dict[str, str]]:
    unique = {(item["type"], item["dateLabel"], item["polarity"]): item for item in timings}
    return sorted(unique.values(), key=lambda item: (
        0 if item["type"] == "all" else int(re.search(r"\d+", item["dateLabel"]).group()) if re.search(r"\d+", item["dateLabel"]) else 0,
        {"until": 0, "range": 1, "from": 2, "all": -1}.get(item["type"], 3),
        item["polarity"],
    ))


def calculate_annual_transits(
    saved: dict, year: int
) -> tuple[str, dict[int, list[Interval]], list[tuple[int, str, float, float]], dict[int, list[Interval]], list[tuple[int, str, str, str, float, float]], dict[int, list[Interval]], Callable[[float], datetime], dict[str, dict[int, list[dict[str, object]]]]]:
    stage = "saved birth date and time"
    try:
        birth_date = date.fromisoformat(saved["date_of_birth"])
        birth_time = _saved_birth_time(saved.get("corrected_time_of_birth") or saved["time_of_birth"])
        stage = "saved birth coordinates"
        lat, lon = float(saved["latitude"]), float(saved["longitude"])
        if not (-90 < lat < 90 and -180 <= lon <= 180):
            raise ValueError("Invalid coordinates")
        stage = "saved birth timezone"
        offset, zone = _saved_timezone(saved["timezone"], birth_date, birth_time)
        if not math.isfinite(offset) or not -12 <= offset <= 14:
            raise ValueError("Invalid timezone offset")
        ayanamsa = saved.get("ayanamsa") or "Lahiri"
        stage = "natal chart calculation"
        chart = compute_kp_json(
            birth_date.isoformat(), birth_time.isoformat(timespec="seconds"),
            lat, lon, offset, ayanamsa,
        )
        stage = "natal cusp validation"
        cusps = sorted((house["full_degree"] % 360, house["house_id"]) for house in chart["houses"])
        if len(cusps) != 12 or len({angle for angle, _ in cusps}) != 12:
            raise ValueError("Unavailable cusps")
        stage = "natal planet-link calculation"
        moon = next(planet for planet in chart["planets"] if planet.get("planet_name") == "Moon")
        moon_longitude = float(moon["full_degree"])
        summary = calculate_planet_summary(
            {"cusps": chart["houses"], "planets": chart["planets"]},
            PlanetLordSummaryRequest(
                date_of_birth=birth_date.isoformat(),
                time_of_birth=birth_time.isoformat(timespec="seconds"),
                latitude=lat, longitude=lon, timezone=offset, ayanamsa=ayanamsa,
            ),
        )
        natal_locations = {
            row["planet_name"]: int(row["location"])
            for row in summary["rows"]
            if row.get("location") is not None
        }
        natal_location_chains = {row["planet_name"]: row.get("location_value", "") for row in summary["rows"]}
        natal_cuspal_chains = {row["planet_name"]: _cuspal_link_display(row) for row in summary["rows"]}
        natal_cuspal_interlinks = {
            row["planet_name"]: sorted({
                int(bhava)
                for field in ("su_bhavas", "ss_bhavas", "sk_bhavas")
                for bhava in (row.get(field) or [])
            } - ({int(row["location"])} if row.get("location") is not None else set()))
            for row in summary["rows"]
        }
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, swe.Error) as exc:
        logger.warning(
            "Annual report calculation failed during %s (%s)", stage, type(exc).__name__,
            exc_info=True,
        )
        raise HTTPException(
            422,
            f"Annual report could not complete {stage}. Check the saved birth details and try again.",
        ) from None

    local_start = datetime(year, 1, 1, tzinfo=zone)
    local_end = datetime(year + 1, 1, 1, tzinfo=zone)
    utc_start = local_start.astimezone(timezone.utc)
    utc_end = local_end.astimezone(timezone.utc)
    start = to_julian_day(utc_start.year, utc_start.month, utc_start.day,
                          utc_start.hour, utc_start.minute, utc_start.second)
    end = to_julian_day(utc_end.year, utc_end.month, utc_end.day,
                        utc_end.hour, utc_end.minute, utc_end.second)
    angles = [angle for angle, _ in cusps]
    bhavas: dict[int, list[Interval]] = {number: [] for number in range(1, 13)}
    planets_by_bhava: dict[int, dict[str, list[Interval]]] = {number: {} for number in range(1, 13)}
    # Ketu moves opposite the mean north node (Rahu).
    planets = [(planet, 0.0, name) for planet, name in PLANETS] + [(swe.MEAN_NODE, 180.0, "Ketu")]
    try:
        for planet, planet_offset, planet_name in planets:
            def position(jd: float) -> tuple[float, float]:
                return _position(jd, planet, planet_offset)

            boundaries = [start, *_crossings(start, end, angles, position), end]
            for a, b in zip(boundaries, boundaries[1:]):
                longitude, _ = position((a + b) / 2)
                _, bhava = cusps[bisect_right(angles, longitude) - 1]
                bhavas[bhava].append((a, b))
                planets_by_bhava[bhava].setdefault(planet_name, []).append((a, b))
    except swe.Error:
        raise HTTPException(503, "Planetary transit calculations are temporarily unavailable") from None

    def local_time(jd: float) -> datetime:
        utc_seconds = (jd - 2440587.5) * 86400
        return datetime.fromtimestamp(utc_seconds, timezone.utc).astimezone(zone)

    transit_rows = transit_rows_by_bhava(planets_by_bhava)

    # DBA dates are generated in local birth time. Clip each Bhukthi, Antara and Sukshama
    # to the selected local calendar year, then map its lord's natal location.
    dba_bhavas: dict[int, list[Interval]] = {number: [] for number in range(1, 13)}
    dba_rows: list[tuple[int, str, str, str, float, float]] = []
    dba_cuspal_bhavas: dict[int, list[Interval]] = {number: [] for number in range(1, 13)}
    dba_location_details: dict[int, list[dict[str, object]]] = {number: [] for number in range(1, 13)}
    dba_cuspal_details: dict[int, list[dict[str, object]]] = {number: [] for number in range(1, 13)}
    birth_datetime = datetime.combine(birth_date, birth_time)
    year_start = datetime(year, 1, 1)
    year_end = datetime(year + 1, 1, 1)

    def local_julian(value: datetime) -> float:
        utc = value.replace(tzinfo=zone).astimezone(timezone.utc)
        return to_julian_day(utc.year, utc.month, utc.day, utc.hour, utc.minute, utc.second)

    def add_dba_period(
        level: str, planet: str, period_start: datetime, period_end: datetime,
        dasa_planet: str, bhukti_planet: str, antara_planet: str | None = None,
        sukshama_planet: str | None = None,
    ) -> None:
        clipped_start = max(period_start, year_start)
        clipped_end = min(period_end, year_end)
        if (clipped_end <= clipped_start
                or clipped_end - clipped_start < timedelta(days=MIN_DBA_PERIOD_DAYS)):
            return
        jd_start, jd_end = local_julian(clipped_start), local_julian(clipped_end)
        house = natal_locations.get(planet)
        detail = {
            "dasa": dasa_planet,
            "bhukthi": bhukti_planet,
            "antara": antara_planet,
            "sukshama": sukshama_planet,
            "periodLevel": level,
            "planet": planet,
            "start": jd_start,
            "end": jd_end,
        }
        if house is not None:
            dba_bhavas[house].append((jd_start, jd_end))
            dba_rows.append((house, dasa_planet, level, planet, jd_start, jd_end))
            dba_location_details[house].append({**detail, "natalBhava": house, "natalLocationChain": natal_location_chains.get(planet, "")})
        cuspal_links = natal_cuspal_interlinks.get(planet, [])
        for interlinked_bhava in cuspal_links:
            dba_cuspal_bhavas[interlinked_bhava].append((jd_start, jd_end))
            dba_cuspal_details[interlinked_bhava].append({
                **{key: value for key, value in detail.items() if key in {
                    "dasa", "bhukthi", "antara", "sukshama", "periodLevel", "planet", "start", "end",
                }},
                "natalCuspalChain": natal_cuspal_chains.get(planet, ""),
                "cuspalLink": [interlinked_bhava],
                "linkedBhava": interlinked_bhava,
            })

    try:
        for mahadasha in compute_major_dasha(birth_datetime, moon_longitude):
            dasa_start = max(mahadasha["start"], year_start)
            dasa_end = min(mahadasha["end"], year_end)
            if dasa_end > dasa_start and dasa_end - dasa_start >= timedelta(days=MIN_DBA_PERIOD_DAYS):
                dasa_jd_start, dasa_jd_end = local_julian(dasa_start), local_julian(dasa_end)
                for interlinked_bhava in natal_cuspal_interlinks.get(mahadasha["planet"], []):
                    dba_cuspal_bhavas[interlinked_bhava].append((dasa_jd_start, dasa_jd_end))
                    dba_cuspal_details[interlinked_bhava].append({
                        "dasa": mahadasha["planet"],
                        "bhukthi": None,
                        "antara": None,
                        "sukshama": None,
                        "periodLevel": "Dasa",
                        "planet": mahadasha["planet"],
                        "start": dasa_jd_start,
                        "end": dasa_jd_end,
                        "natalCuspalChain": natal_cuspal_chains.get(mahadasha["planet"], ""),
                        "cuspalLink": [interlinked_bhava],
                        "linkedBhava": interlinked_bhava,
                    })
            for bhukti in calculate_bhuktis(mahadasha["planet"], mahadasha["start"], mahadasha["end"]):
                if bhukti["start"] < year_end and bhukti["end"] > year_start:
                    add_dba_period(
                        "Bhukthi", bhukti["planet"], bhukti["start"], bhukti["end"],
                        mahadasha["planet"], bhukti["planet"],
                    )
                    for antara in calculate_antaras(bhukti["planet"], bhukti["start"], bhukti["end"]):
                        if antara["start"] >= year_end or antara["end"] <= year_start:
                            continue
                        add_dba_period(
                            "Antara", antara["planet"], antara["start"], antara["end"],
                            mahadasha["planet"], bhukti["planet"], antara["planet"],
                        )
                        for sukshma in calculate_pratyantaras(
                            antara["planet"], antara["start"], antara["end"],
                        ):
                            add_dba_period(
                                "Sukshama", sukshma["planet"], sukshma["start"], sukshma["end"],
                                mahadasha["planet"], bhukti["planet"], antara["planet"], sukshma["planet"],
                            )
    except (ValueError, TypeError, OverflowError, KeyError):
        raise HTTPException(422, "The saved chart could not produce valid Dasa, Bhukthi, Antara and Sukshama periods") from None

    dba_cuspal_details = _resolve_cuspal_entry_levels(dba_cuspal_details)

    minimum_duration = MIN_PERIOD_DAYS
    return saved.get("name") or "", {
        house: [
            period for period in merge_periods(periods)
            if period[1] - period[0] >= minimum_duration
        ]
        for house, periods in bhavas.items()
    }, transit_rows, {
        house: merge_periods(periods)
        for house, periods in dba_bhavas.items()
    }, dba_rows, {
        house: merge_periods(periods)
        for house, periods in dba_cuspal_bhavas.items()
    }, local_time, {
        "location": dba_location_details,
        "cuspal": dba_cuspal_details,
        "transit_context": {"start": start, "cusps": chart["houses"], "planets_by_bhava": planets_by_bhava},
    }
