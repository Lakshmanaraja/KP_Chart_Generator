"""Shared birth date/time formatting helpers for ALL Time Science PDF cover pages."""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any


def format_cover_dob(raw: Any) -> str:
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


def format_cover_tob(raw: Any) -> str:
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
