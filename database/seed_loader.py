"""Loads tag rules from the bundled JSON seed, or live from PostgreSQL when DATABASE_URL is set."""
import json
import os
import threading
import time
from typing import List

SEED = os.path.join(os.path.dirname(__file__), "tag_mappings_seed.json")

# Report Content (report_tag_contents): one row per tag per report type.
CONTENT_SQL = """
SELECT m.tag, COALESCE(m.display_name, m.tag) AS display_name, m.pairs, m.display_order,
       m.match_mode, m.group_name, c.report_type, c.report_text, c.guidance, c.summary_title,
       c.report_text_ta, c.guidance_ta, c.summary_title_ta, s.name_ta AS section_name_ta,
       s.name AS report_section, s.section_order AS report_section_order, q.bhava_no,
       COALESCE(q.section_order, 0) AS section_order
FROM report_tag_contents c
JOIN client_tag_mappings m ON m.id = c.tag_mapping_id
LEFT JOIN report_sections s ON s.id = c.section_id
LEFT JOIN kp_answer_options_v2 a ON a.client_tag_mapping_id = m.id
LEFT JOIN kp_questions_v2 q ON q.id = a.question_id
WHERE m.is_active AND trim(coalesce(c.report_text, '')) <> ''
"""

# Legacy columns, used only if the Report Content tables are unavailable.
SQL = """
SELECT m.tag, COALESCE(m.display_name, m.tag) AS display_name, m.pairs, m.display_order,
       m.match_mode, m.group_name, m.report_text, m.child_report_text, m.report_section, m.report_section_order, m.summary_title, q.bhava_no,
       COALESCE(q.section_order, 0) AS section_order
FROM client_tag_mappings m
LEFT JOIN kp_answer_options_v2 a ON a.client_tag_mapping_id = m.id
LEFT JOIN kp_questions_v2 q ON q.id = a.question_id
WHERE m.is_active
  AND (trim(coalesce(m.report_text, '')) <> '' OR trim(coalesce(m.child_report_text, '')) <> '')
"""


# Rules are re-read from the database at most every RULES_TTL_SECONDS (default 60),
# so edits made in Client Tag Mapping reach reports without a restart.
# Set RULES_TTL_SECONDS=0 to read fresh rules on every request.
TTL = float(os.getenv("RULES_TTL_SECONDS", "60"))
_lock = threading.Lock()
_cache = {"rows": None, "at": 0.0}


def load_mappings() -> List[dict]:
    with _lock:
        if _cache["rows"] is not None and TTL > 0 and time.time() - _cache["at"] < TTL:
            return _cache["rows"]
        rows = _fetch()
        _cache.update(rows=rows, at=time.time())
        return rows


def _fetch() -> List[dict]:
    url = os.getenv("DATABASE_URL")
    if url:
        import psycopg  # optional dependency
        with psycopg.connect(url) as conn, conn.cursor() as cur:
            try:
                cur.execute(CONTENT_SQL)
            except Exception:
                conn.rollback()
                cur.execute(SQL)
            cols = [c.name for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    else:
        with open(SEED, encoding="utf-8") as f:
            rows = json.load(f)
    for r in rows:
        r.setdefault("is_active", True)
        if isinstance(r.get("pairs"), str):
            r["pairs"] = json.loads(r["pairs"])
    return rows


def reload_mappings():
    with _lock:
        _cache.update(rows=None, at=0.0)
    return load_mappings()
