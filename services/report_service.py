import os
import re
import json
from typing import List, Optional
from pydantic import BaseModel, Field
#from chart_client import get_chart
from database.seed_loader import load_mappings, reload_mappings
from services.ranker_service import build_report, report_section
from services.chart_service import compute_kp_json

from pdf.mobile_report import render_mobile_pdf
from pdf.desktop_report import render_desktop_pdf

from models.schemas import ReportRequest

class NoTraitsFoundError(Exception):
    """Raised when a chart has no matching character traits."""
    pass


def _sections(req: ReportRequest):
    chart = compute_kp_json(req.date_of_birth, req.time_of_birth, req.latitude,
                          req.longitude, req.timezone, req.ayanamsa)
    #chart = json.loads(raw)
    chart["planets"] = [p for p in chart.get("planets", []) ] #if p.get("planet_name") not in OUTER
    #chart = req.chart or get_chart(req.date_of_birth, req.time_of_birth, req.latitude,req.longitude, req.timezone, req.ayanamsa)
    return build_report(chart, load_mappings(), req.topics, req.extra_tags,
                        include_sn=req.include_sn, include_sk=req.include_sk,
                        text_source=req.text_source, gender=req.gender,
                        report_type=req.report_type)

def _pdf(req: ReportRequest):
    sections = _sections(req)
    if not sections:
        raise NoTraitsFoundError("No matching character traits for this chart")
    tz = req.timezone
    client = {"name": req.name, "date_of_birth": req.date_of_birth, "time_of_birth": req.time_of_birth,
              "place": req.place, "timezone": f"UTC{'+' if tz >= 0 else ''}{tz:g}"}
    if req.language == "ta" and req.report_type == "understanding_child":
        from pdf.mobile_report_ta import render_saved_tamil as mobile_tamil
        from pdf.desktop_report_ta import render_saved_tamil as desktop_tamil
        try:
            return (mobile_tamil if req.version == "mobile" else desktop_tamil)(sections, client)
        except RuntimeError as exc:
            if "libraqm" not in str(exc):
                raise
            # Keep generation available on hosts without Pillow's shaping support.
            from pdf.child_tamil_report import render_tamil_child
            return render_tamil_child(sections, client, mobile=req.version == "mobile")
    if req.version == "mobile":
        return render_mobile_pdf(sections, client, req.text_source)
    else:
        return render_desktop_pdf(sections, client, req.text_source)

def _trait(req: ReportRequest):
    return _sections(req)

def _topics():
    return sorted({report_section(m) for m in load_mappings()})
