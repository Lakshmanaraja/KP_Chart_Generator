"""Calculate a year of transits through the saved chart's natal bhavas."""

from bisect import bisect_right
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta, timezone
from itertools import groupby
import math

from fastapi import HTTPException
import swisseph as swe

from models.schemas import PlanetLordSummaryRequest
from services.chart_service import compute_kp_json
from services.dasa_service import (
    calculate_antaras, calculate_bhuktis, calculate_pratyantaras, compute_major_dasha,
)
from services.planet_lord_summary_service import _calculate as calculate_planet_summary
from utils.constants import PLANETS
from utils.date_utils import to_julian_day

CHART_COLUMNS = (
    "name,date_of_birth,time_of_birth,corrected_time_of_birth,"
    "latitude,longitude,timezone,ayanamsa"
)
Interval = tuple[float, float]
JULIAN_TOLERANCE = 1e-9
MIN_PERIOD_DAYS = 15
MIN_DBA_PERIOD_DAYS = 15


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
    bhavas: dict[int, list[Interval]],
    minimum_days: int = MIN_PERIOD_DAYS,
) -> list[tuple[int, str, float, float]]:
    """Split consolidated bhava ranges where the active transit planet set changes."""
    rows: list[tuple[int, str, float, float]] = []
    for house, periods in sorted(bhavas.items()):
        planet_periods = {
            planet: merge_periods(intervals)
            for planet, intervals in planets_by_bhava[house].items()
        }
        for start, end in merge_periods(periods):
            if end - start < minimum_days:
                continue
            boundaries = {start, end}
            for intervals in planet_periods.values():
                for planet_start, planet_end in intervals:
                    if start < planet_start < end:
                        boundaries.add(planet_start)
                    if start < planet_end < end:
                        boundaries.add(planet_end)
            ordered = sorted(boundaries)
            for segment_start, segment_end in zip(ordered, ordered[1:]):
                midpoint = (segment_start + segment_end) / 2
                active = sorted(
                    planet for planet, intervals in planet_periods.items()
                    if any(period_start <= midpoint < period_end for period_start, period_end in intervals)
                )
                if not active:
                    continue
                planet_names = ", ".join(active)
                if rows and rows[-1][0] == house and rows[-1][1] == planet_names and rows[-1][3] == segment_start:
                    previous = rows[-1]
                    rows[-1] = (house, planet_names, previous[2], segment_end)
                else:
                    rows.append((house, planet_names, segment_start, segment_end))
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


def calculate_annual_transits(
    saved: dict, year: int
) -> tuple[str, dict[int, list[Interval]], list[tuple[int, str, float, float]], dict[int, list[Interval]], list[tuple[int, str, str, str, float, float]], dict[int, list[Interval]], Callable[[float], datetime]]:
    try:
        birth_date = date.fromisoformat(saved["date_of_birth"])
        birth_time = time.fromisoformat(saved.get("corrected_time_of_birth") or saved["time_of_birth"])
        lat, lon = float(saved["latitude"]), float(saved["longitude"])
        if not (-90 < lat < 90 and -180 <= lon <= 180):
            raise ValueError("Invalid coordinates")
        timezone_value = str(saved["timezone"]).strip().upper().removeprefix("UTC")
        offset = float(timezone_value or "0")
        if not math.isfinite(offset) or not -12 <= offset <= 14:
            raise ValueError("Invalid timezone offset")
        zone = timezone(timedelta(hours=offset))
        ayanamsa = saved.get("ayanamsa") or "Lahiri"
        chart = compute_kp_json(
            birth_date.isoformat(), birth_time.isoformat(timespec="seconds"),
            lat, lon, offset, ayanamsa,
        )
        cusps = sorted((house["full_degree"] % 360, house["house_id"]) for house in chart["houses"])
        if len(cusps) != 12 or len({angle for angle, _ in cusps}) != 12:
            raise ValueError("Unavailable cusps")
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
        natal_cuspal_interlinks = {
            row["planet_name"]: sorted({
                int(bhava)
                for field in ("su_bhavas", "ss_bhavas", "sk_bhavas")
                for bhava in (row.get(field) or [])
            } - ({int(row["location"])} if row.get("location") is not None else set()))
            for row in summary["rows"]
        }
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, swe.Error):
        raise HTTPException(422, "The saved chart needs valid birth details and all 12 natal cusps") from None

    local_start = datetime(year, 1, 1, tzinfo=zone)
    utc_start = local_start.astimezone(timezone.utc)
    start = to_julian_day(utc_start.year, utc_start.month, utc_start.day,
                          utc_start.hour, utc_start.minute, utc_start.second)
    end = start + (date(year + 1, 1, 1) - local_start.date()).days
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
        return local_start + timedelta(seconds=round((jd - start) * 86400))

    transit_rows = transit_rows_by_bhava(planets_by_bhava, bhavas)

    # DBA dates are generated in local birth time. Clip each Bhukthi, Antara and Sukshama
    # to the selected local calendar year, then map its lord's natal location.
    dba_bhavas: dict[int, list[Interval]] = {number: [] for number in range(1, 13)}
    dba_rows: list[tuple[int, str, str, str, float, float]] = []
    dba_cuspal_bhavas: dict[int, list[Interval]] = {number: [] for number in range(1, 13)}
    birth_datetime = datetime.combine(birth_date, birth_time)
    year_start = datetime(year, 1, 1)
    year_end = datetime(year + 1, 1, 1)

    def local_julian(value: datetime) -> float:
        utc = value.replace(tzinfo=zone).astimezone(timezone.utc)
        return to_julian_day(utc.year, utc.month, utc.day, utc.hour, utc.minute, utc.second)

    def add_dba_period(
        level: str, planet: str, period_start: datetime, period_end: datetime, dasa_planet: str,
    ) -> None:
        clipped_start = max(period_start, year_start)
        clipped_end = min(period_end, year_end)
        if (clipped_end <= clipped_start
                or clipped_end - clipped_start < timedelta(days=MIN_DBA_PERIOD_DAYS)):
            return
        jd_start, jd_end = local_julian(clipped_start), local_julian(clipped_end)
        house = natal_locations.get(planet)
        if house is not None:
            dba_bhavas[house].append((jd_start, jd_end))
            dba_rows.append((house, dasa_planet, level, planet, jd_start, jd_end))
        for interlinked_bhava in natal_cuspal_interlinks.get(planet, []):
            dba_cuspal_bhavas[interlinked_bhava].append((jd_start, jd_end))

    try:
        for mahadasha in compute_major_dasha(birth_datetime, moon_longitude):
            for bhukti in calculate_bhuktis(mahadasha["planet"], mahadasha["start"], mahadasha["end"]):
                if bhukti["start"] < year_end and bhukti["end"] > year_start:
                    add_dba_period("Bhukthi", bhukti["planet"], bhukti["start"], bhukti["end"], mahadasha["planet"])
                    for antara in calculate_antaras(bhukti["planet"], bhukti["start"], bhukti["end"]):
                        if antara["start"] >= year_end or antara["end"] <= year_start:
                            continue
                        add_dba_period("Antara", antara["planet"], antara["start"], antara["end"], mahadasha["planet"])
                        for sukshma in calculate_pratyantaras(
                            antara["planet"], antara["start"], antara["end"],
                        ):
                            add_dba_period(
                                "Sukshama", sukshma["planet"], sukshma["start"], sukshma["end"],
                                mahadasha["planet"],
                            )
    except (ValueError, TypeError, OverflowError, KeyError):
        raise HTTPException(422, "The saved chart could not produce valid Dasa, Bhukthi, Antara and Sukshama periods") from None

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
    }, local_time
