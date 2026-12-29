"""Marriage Matching Report: compares Character Assessment traits for two people.

Classification rules:
  * Both primary            -> Strong Match ("Both Primary")
  * Primary + Low           -> Strong Match
  * Both secondary          -> Strong Match ("Both Secondary")
  * Both low                -> Strong Match ("Both Low")
  * Primary + Secondary     -> Neutral Match
  * Secondary + Low         -> Neutral Match
  * Primary + absent/lowest -> Mismatch (attributed to the Primary holder)
  * Secondary/Low + absent  -> omitted
"""
from __future__ import annotations
from typing import Dict, List, Optional, Tuple
from database.seed_loader import load_mappings
from models.schemas import MarriageMatchingPerson, MarriageMatchingRequest
from services.chart_service import compute_kp_json
from services.matcher_service import CHARACTER_TIER, GENERATION_COLUMNS, chart_mapping_matches
from services.pronoun_service import personalize_pronouns
from services.ranker_service import clean_text, report_section, section_allowed

# Match strength tier index from CHARACTER_TIER (1-based) -> bucket name
def _bucket_for_tier(tier_value: int) -> str:
    if tier_value in (1, 2, 3, 7):
        return "primary"
    if tier_value == 4:
        return "secondary"
    if tier_value == 5:
        return "low"
    return "lowest"


def _select_mappings(all_mappings: List[dict], report_type: str) -> Tuple[List[dict], str]:
    """Use requested report_type rows; fall back to character_assessment if none exist yet."""
    if not any("report_type" in m for m in all_mappings):
        return all_mappings, "legacy"
    rt = (report_type or "marriage_matching").strip()
    exact = [m for m in all_mappings if m.get("report_type") == rt]
    if exact:
        return exact, rt
    fallback = [m for m in all_mappings if m.get("report_type") == "character_assessment"]
    return fallback, "character_assessment"


def _person_traits(
    chart: dict,
    mappings: List[dict],
    topics: Optional[List[str]],
    extra_tags: Optional[List[str]],
    include_sn: bool,
    include_sk: bool,
) -> Dict[str, dict]:
    """Return canonical_key -> {bucket, tier, section, section_order, summary_title, raw_text, bhava_no, display_order}."""
    enabled = [
        c for c in GENERATION_COLUMNS
        if (c != "SN" or include_sn) and (c != "SK" or include_sk)
    ]
    matches = chart_mapping_matches(chart, mappings, enabled)
    all_matches = chart_mapping_matches(chart, mappings)
    generated = {t.lower() for t in matches}
    blocked = {t.lower() for t in all_matches if t not in matches}
    generated |= {t.lower() for t in (extra_tags or []) if t.lower() not in blocked}

    cands = [
        m for m in mappings
        if m.get("is_active", True)
        and m["tag"].lower() in generated
        and (m.get("report_text") or "").strip()
        and section_allowed(report_section(m), topics)
    ]
    tiers = {
        m["tag"]: min([CHARACTER_TIER[c] for c in matches.get(m["tag"], ())] or [7])
        for m in cands
    }
    # Sort so best tier wins deduplication when two tags share identical report text.
    cands.sort(key=lambda m: (
        tiers.get(m["tag"], 7),
        m.get("bhava_no") or 99,
        m.get("section_order") or 0,
        m.get("display_order") or 0,
    ))
    out: Dict[str, dict] = {}
    for m in cands:
        raw_text = clean_text(m["report_text"])
        if not raw_text:
            continue
        key = raw_text.lower()
        if key in out:
            continue
        t_val = tiers.get(m["tag"], 7)
        title = str(m.get("summary_title") or "").strip().rstrip(": ")
        if not title:
            title = " ".join(str(m.get("display_name") or "Personality Insight").split()[:3]).rstrip(": ")
        sec = report_section(m)
        sec_ord = m.get("report_section_order")
        out[key] = {
            "key": key,
            "tag": m["tag"],
            "bucket": _bucket_for_tier(t_val),
            "tier": t_val,
            "section": sec,
            "section_order": float(sec_ord) if isinstance(sec_ord, (int, float)) else float("inf"),
            "summary_title": title,
            "raw_text": raw_text,
            "bhava_no": m.get("bhava_no") or 99,
            "display_order": m.get("display_order") or 0,
        }
    return out


def _group_sections(items: List[dict], sec_ord_map: Dict[str, float]) -> List[dict]:
    buckets: Dict[str, List[dict]] = {}
    for item in items:
        buckets.setdefault(item["section"], []).append(item)
    ordered_titles = sorted(
        buckets.keys(),
        key=lambda title: (sec_ord_map.get(title, float("inf")), title),
    )
    out = []
    for title in ordered_titles:
        entries = sorted(
            buckets[title],
            key=lambda x: (x["priority"], x["bhava_no"], x["display_order"], x["summary_title"]),
        )
        out.append({
            "title": title,
            "items": [
                {
                    "summary_title": e["summary_title"],
                    "text": e["text"],
                    "detail": e["detail"],
                    "subkind": e["subkind"],
                }
                for e in entries
            ],
        })
    return out


def _format_tz(tz: float) -> str:
    return f"UTC{'+' if tz >= 0 else ''}{tz:g}"


def _person_meta(person: MarriageMatchingPerson) -> dict:
    return {
        "name": person.name.strip(),
        "date_of_birth": person.date_of_birth,
        "time_of_birth": person.time_of_birth,
        "place": person.place or "",
        "timezone": _format_tz(person.timezone),
        "gender": person.gender or "",
    }


def _short_name(name: str) -> str:
    parts = (name or "").strip().split()
    return parts[0] if parts else "Partner"


def compare_marriage_traits(
    traits_a: Dict[str, dict],
    traits_b: Dict[str, dict],
    person_a: MarriageMatchingPerson,
    person_b: MarriageMatchingPerson,
    sec_ord_map: Dict[str, float],
    include_lowest: bool = False,
) -> dict:
    """Compare pre-pronoun trait dicts and return grouped Strong / Neutral / Mismatch results."""
    name_a = person_a.name.strip()
    name_b = person_b.name.strip()
    short_a = _short_name(name_a)
    short_b = _short_name(name_b)
    if short_a.lower() == short_b.lower():
        short_a, short_b = name_a, name_b

    strong_items: List[dict] = []
    neutral_items: List[dict] = []
    mismatch_items: List[dict] = []
    topic_counts: Dict[str, Dict[str, int]] = {}

    def bump(sec: str, cat: str):
        row = topic_counts.setdefault(sec, {"strong": 0, "neutral": 0, "mismatch": 0})
        row[cat] += 1

    matched_buckets = ("primary", "secondary", "low", "lowest") if include_lowest else ("primary", "secondary", "low")
    same_labels = {
        "primary": (0, "both_primary", "Both Primary"),
        "secondary": (2, "both_secondary", "Both Secondary"),
        "low": (3, "both_low", "Both Low"),
    }
    pair_rules = {
        frozenset(("primary", "low")): ("strong", 1, "Primary", "Low"),
        frozenset(("primary", "secondary")): ("neutral", 0, "Primary", "Secondary"),
        frozenset(("secondary", "low")): ("neutral", 1, "Secondary", "Low"),
    }
    if include_lowest:
        same_labels["lowest"] = (5, "both_lowest", "Both Lowest")
        pair_rules[frozenset(("primary", "lowest"))] = ("strong", 2, "Primary", "Lowest")
        pair_rules[frozenset(("low", "lowest"))] = ("strong", 4, "Low", "Lowest")
        pair_rules[frozenset(("secondary", "lowest"))] = ("neutral", 2, "Secondary", "Lowest")

    all_keys = set(traits_a.keys()) | set(traits_b.keys())
    for key in all_keys:
        a = traits_a.get(key)
        b = traits_b.get(key)
        ba = a["bucket"] if a else "absent"
        bb = b["bucket"] if b else "absent"
        ref = a or b
        assert ref is not None

        if ba == bb and ba in same_labels:
            prio, subkind, detail = same_labels[ba]
            strong_items.append({
                **ref,
                "priority": prio,
                "subkind": subkind,
                "detail": detail,
                "text": personalize_pronouns(ref["raw_text"], "neutral"),
            })
            bump(ref["section"], "strong")
        elif frozenset((ba, bb)) in pair_rules:
            cat, prio, high_lbl, low_lbl = pair_rules[frozenset((ba, bb))]
            a_is_higher = ba == high_lbl.lower()
            first_name, second_name = (short_a, short_b) if a_is_higher else (short_b, short_a)
            target = strong_items if cat == "strong" else neutral_items
            target.append({
                **ref,
                "priority": prio,
                "subkind": f"{ba}_{bb}",
                "detail": f"{first_name}: {high_lbl} · {second_name}: {low_lbl}",
                "text": personalize_pronouns(ref["raw_text"], "neutral"),
            })
            bump(ref["section"], cat)
        elif ba == "primary" and bb not in matched_buckets:
            mismatch_items.append({
                **ref,
                "priority": 0,
                "subkind": "a_only_primary",
                "detail": f"{short_a} (Primary)",
                "text": personalize_pronouns(ref["raw_text"], person_a.gender),
            })
            bump(ref["section"], "mismatch")
        elif bb == "primary" and ba not in matched_buckets:
            mismatch_items.append({
                **ref,
                "priority": 1,
                "subkind": "b_only_primary",
                "detail": f"{short_b} (Primary)",
                "text": personalize_pronouns(ref["raw_text"], person_b.gender),
            })
            bump(ref["section"], "mismatch")

    by_topic = [
        {"title": title, **topic_counts[title]}
        for title in sorted(topic_counts.keys(), key=lambda t: (sec_ord_map.get(t, float("inf")), t))
    ]
    return {
        "person_a": _person_meta(person_a),
        "person_b": _person_meta(person_b),
        "summary": {
            "strong": len(strong_items),
            "neutral": len(neutral_items),
            "mismatch": len(mismatch_items),
            "by_topic": by_topic,
        },
        "strong": _group_sections(strong_items, sec_ord_map),
        "neutral": _group_sections(neutral_items, sec_ord_map),
        "mismatch": _group_sections(mismatch_items, sec_ord_map),
        "include_lowest": include_lowest,
    }


def _compute_chart(person: MarriageMatchingPerson) -> dict:
    if person.chart and isinstance(person.chart, dict) and person.chart.get("houses"):
        return person.chart
    return compute_kp_json(
        person.date_of_birth,
        person.time_of_birth,
        person.latitude,
        person.longitude,
        person.timezone,
        person.ayanamsa,
    )


def build_marriage_matching_data(req: MarriageMatchingRequest, mappings: Optional[List[dict]] = None) -> dict:
    raw_mappings = load_mappings() if mappings is None else mappings
    selected, used_report_type = _select_mappings(raw_mappings, req.report_type)
    sec_ord_map: Dict[str, float] = {}
    for m in selected:
        n = m.get("report_section_order")
        if isinstance(n, (int, float)):
            sec = report_section(m)
            sec_ord_map[sec] = min(float(n), sec_ord_map.get(sec, float(n)))

    chart_a = _compute_chart(req.person_a)
    chart_b = _compute_chart(req.person_b)
    traits_a = _person_traits(chart_a, selected, req.topics, req.person_a.extra_tags, req.include_sn, req.include_sk)
    traits_b = _person_traits(chart_b, selected, req.topics, req.person_b.extra_tags, req.include_sn, req.include_sk)
    result = compare_marriage_traits(traits_a, traits_b, req.person_a, req.person_b, sec_ord_map, include_lowest=bool(req.include_sn or req.include_sk))
    result["report_type_used"] = used_report_type
    return result
