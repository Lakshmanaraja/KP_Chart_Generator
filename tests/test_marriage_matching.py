"""Tests for Marriage Matching comparison logic and PDF rendering."""
import base64
import re
import zlib
from models.schemas import MarriageMatchingPerson, MarriageMatchingRequest
from pdf.marriage_matching_report import render_marriage_matching_pdf
from services.marriage_matching_service import build_marriage_matching_data, compare_marriage_traits


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.S):
        raw = m.group(1).strip()
        for data in (raw,):
            try:
                chunks.append(zlib.decompress(data).decode("latin-1", errors="ignore"))
                continue
            except zlib.error:
                pass
            try:
                chunks.append(zlib.decompress(base64.a85decode(data, adobe=True)).decode("latin-1", errors="ignore"))
            except Exception:
                pass
    return "\n".join(chunks)


def _person(name: str, gender: str) -> MarriageMatchingPerson:
    return MarriageMatchingPerson(
        name=name,
        date_of_birth="1990-05-15",
        time_of_birth="10:30:00",
        latitude=13.0827,
        longitude=80.2707,
        timezone=5.5,
        place="Chennai, Tamil Nadu, India",
        gender=gender,
    )


def _trait(tag: str, bucket: str, raw_text: str, section: str = "Personality", title: str = "Trait"):
    return {
        "key": raw_text.lower(),
        "tag": tag,
        "bucket": bucket,
        "tier": 1 if bucket == "primary" else 4 if bucket == "secondary" else 5,
        "section": section,
        "section_order": 1,
        "summary_title": title,
        "raw_text": raw_text,
        "bhava_no": 1,
        "display_order": 0,
    }


def test_classification_rules_and_gender_independent_matching():
    a = _person("Arun Kumar", "male")
    b = _person("Divya Devi", "female")
    traits_a = {
        "t1": _trait("1", "primary", "He/She enjoys calm family time.", "Family", "Calm Family"),
        "t2": _trait("2", "secondary", "He/She prefers careful planning.", "Work", "Careful Planner"),
        "t3": _trait("3", "primary", "He/She adapts quickly to change.", "Growth", "Adaptable"),
        "t4": _trait("4", "secondary", "He/She speaks softly in crowds.", "Social", "Soft Spoken"),
        "t5": _trait("5", "primary", "He/She loves outdoor sports.", "Lifestyle", "Sports Lover"),
        "t6": _trait("6", "secondary", "He/She reads before sleep.", "Habits", "Night Reader"),
        "t7": _trait("7", "low", "He/She values quiet mornings.", "Routine", "Quiet Mornings"),
        "t8": _trait("8", "low", "He/She likes creative crafts.", "Hobbies", "Crafty"),
        "t9": _trait("9", "primary", "He/She prefers spicy food.", "Food", "Spicy Food"),
    }
    traits_b = {
        "t1": _trait("1", "primary", "He/She enjoys calm family time.", "Family", "Calm Family"),
        "t2": _trait("2", "secondary", "He/She prefers careful planning.", "Work", "Careful Planner"),
        "t3": _trait("3", "secondary", "He/She adapts quickly to change.", "Growth", "Adaptable"),
        "t4": _trait("4", "primary", "He/She speaks softly in crowds.", "Social", "Soft Spoken"),
        "t5": _trait("5", "low", "He/She loves outdoor sports.", "Lifestyle", "Sports Lover"), # Primary + Low -> Strong
        "t7": _trait("7", "low", "He/She values quiet mornings.", "Routine", "Quiet Mornings"), # Both Low -> Strong
        "t8": _trait("8", "secondary", "He/She likes creative crafts.", "Hobbies", "Crafty"), # Secondary + Low -> Neutral
        "t9": _trait("9", "lowest", "He/She prefers spicy food.", "Food", "Spicy Food"), # Primary + lowest -> Mismatch
    }
    res = compare_marriage_traits(traits_a, traits_b, a, b, {})
    assert res["summary"]["strong"] == 4
    assert res["summary"]["neutral"] == 3
    assert res["summary"]["mismatch"] == 1

    strong_details = {item["detail"] for g in res["strong"] for item in g["items"]}
    assert strong_details == {"Both Primary", "Both Secondary", "Both Low", "Arun: Primary · Divya: Low"}

    neutral_details = {item["detail"] for g in res["neutral"] for item in g["items"]}
    assert "Arun: Primary · Divya: Secondary" in neutral_details
    assert "Divya: Primary · Arun: Secondary" in neutral_details
    assert "Divya: Secondary · Arun: Low" in neutral_details

    mismatch_items = [item for g in res["mismatch"] for item in g["items"]]
    assert mismatch_items[0]["detail"] == "Arun (Primary)"
    assert mismatch_items[0]["summary_title"] == "Spicy Food"


def test_fallback_to_character_assessment_when_marriage_matching_rows_missing():
    chart = {
        "houses": [{"house_id": 1, "full_degree": 0, "nakshatra_lord": "Ke", "sub_lord": "Ke", "sub_sub_lord": "Ke"}, {"house_id": 2, "full_degree": 30, "nakshatra_lord": "Ve", "sub_lord": "Ve", "sub_sub_lord": "Ve"}],
        "planets": [{"planet_name": "Ju", "full_degree": 10, "nakshatra_lord": "Ke", "sub_lord": "Ke", "sub_sub_lord": "Ke"}],
    }
    mappings = [{
        "tag": "1 - Self - Ju - Wise",
        "display_name": "Wise",
        "pairs": [{"bhava": 1, "planet": "Ju"}],
        "is_active": True,
        "report_type": "character_assessment",
        "report_section": "Personality",
        "report_section_order": 1,
        "summary_title": "Thoughtful Mind",
        "report_text": "He/She thinks deeply before acting.",
    }]
    pa = _person("Arun", "male").model_copy(update={"chart": chart})
    pb = _person("Divya", "female").model_copy(update={"chart": chart})
    req = MarriageMatchingRequest(person_a=pa, person_b=pb)
    res = build_marriage_matching_data(req, mappings=mappings)
    assert res["report_type_used"] == "character_assessment"
    assert res["summary"]["strong"] == 1


def test_pdf_renders_both_formats_without_prepared_by():
    a = _person("Arun Kumar", "male")
    b = _person("Divya Devi", "female")
    res = compare_marriage_traits(
        {"t1": _trait("1", "primary", "He/She enjoys calm family time.", "Family", "Calm Family")},
        {"t1": _trait("1", "primary", "He/She enjoys calm family time.", "Family", "Calm Family")},
        a, b, {},
    )
    for version in ("mobile", "desktop"):
        pdf_bytes = render_marriage_matching_pdf(res, version=version)
        assert pdf_bytes.startswith(b"%PDF")
        full_text = _extract_pdf_text(pdf_bytes)
        assert "Marriage Matching Report" in full_text
        assert "Arun Kumar" in full_text
        assert "Divya Devi" in full_text
        assert "Report Prepared by" not in full_text
        assert "Strong Matches" in full_text

def test_lowest_profile_rules_when_sn_or_sk_enabled():
    a = _person("Arun Kumar", "male")
    b = _person("Divya Devi", "female")
    traits_a = {
        "p_low": _trait("1", "primary", "He/She values punctuality.", "Habits", "Punctual"),
        "s_low": _trait("2", "secondary", "He/She enjoys gardening.", "Hobbies", "Gardening"),
        "l_low": _trait("3", "low", "He/She prefers tea over coffee.", "Food", "Tea"),
        "ll_low": _trait("4", "lowest", "He/She collects stamps.", "Hobbies", "Stamps"),
    }
    traits_b = {
        "p_low": _trait("1", "lowest", "He/She values punctuality.", "Habits", "Punctual"),
        "s_low": _trait("2", "lowest", "He/She enjoys gardening.", "Hobbies", "Gardening"),
        "l_low": _trait("3", "lowest", "He/She prefers tea over coffee.", "Food", "Tea"),
        "ll_low": _trait("4", "lowest", "He/She collects stamps.", "Hobbies", "Stamps"),
    }
    res = compare_marriage_traits(traits_a, traits_b, a, b, {}, include_lowest=True)
    assert res["summary"]["strong"] == 3
    assert res["summary"]["neutral"] == 1
    assert res["summary"]["mismatch"] == 0

    strong_details = {item["detail"] for g in res["strong"] for item in g["items"]}
    assert strong_details == {"Arun: Primary · Divya: Lowest", "Arun: Low · Divya: Lowest", "Both Lowest"}

    neutral_details = {item["detail"] for g in res["neutral"] for item in g["items"]}
    assert neutral_details == {"Arun: Secondary · Divya: Lowest"}
