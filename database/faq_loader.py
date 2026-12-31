"""Loads prediction report Summary Page FAQs live from PostgreSQL (with 60s TTL cache)."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

KIND_TO_REPORT_TYPE: dict[str, str] = {
    "marriage": "marriage-report",
    "marriage-report": "marriage-report",
    "child-birth": "child-birth-report",
    "child_birth": "child-birth-report",
    "child-birth-report": "child-birth-report",
    "property-guidance": "property-report",
    "property_guidance": "property-report",
    "property-report": "property-report",
}

FAQ_SQL = """
SELECT report_type, display_order, question_en, answer_en, question_ta, answer_ta
FROM public.prediction_report_faqs
WHERE is_active = true
ORDER BY report_type, display_order, created_at
"""

TTL = float(os.getenv("RULES_TTL_SECONDS", "60"))
_lock = threading.Lock()
_cache: dict[str, Any] = {"rows": None, "at": 0.0}


def _fetch_all() -> list[dict[str, Any]] | None:
    url = os.getenv("DATABASE_URL")
    if not url:
        return None
    try:
        import psycopg

        with psycopg.connect(url) as conn, conn.cursor() as cur:
            cur.execute(FAQ_SQL)
            cols = [c.name for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception as exc:
        logger.warning("Could not load prediction_report_faqs from DB: %s", exc)
        return None


def load_prediction_faqs(kind: str, language: str = "en") -> list[dict[str, str]]:
    """Return ordered active FAQ items for the given prediction report kind and language."""
    report_type = KIND_TO_REPORT_TYPE.get((kind or "").strip().lower())
    if not report_type:
        return []

    with _lock:
        now = time.time()
        if _cache["rows"] is None or TTL <= 0 or now - _cache["at"] >= TTL:
            fetched = _fetch_all()
            if fetched is not None:
                _cache.update(rows=fetched, at=now)
        rows = _cache["rows"] or []

    is_ta = language == "ta"
    out: list[dict[str, str]] = []
    for row in rows:
        if row.get("report_type") != report_type:
            continue
        if is_ta:
            q = (row.get("question_ta") or row.get("question_en") or "").strip()
            a = (row.get("answer_ta") or row.get("answer_en") or "").strip()
        else:
            q = (row.get("question_en") or "").strip()
            a = (row.get("answer_en") or "").strip()
        if q and a:
            out.append({"question": q, "answer": a})
    return out


def reload_prediction_faqs() -> None:
    with _lock:
        _cache.update(rows=None, at=0.0)
