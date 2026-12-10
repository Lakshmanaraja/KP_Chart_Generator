"""Prediction period APIs and downloadable prediction reports."""
import base64
import os
import re

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response

from models.schemas import AnnualReportRequest, PredictionPdfComposeRequest, PredictionPeriodsRequest, PredictionReportBatchRequest, PredictionReportRequest
from pdf.annual_report import render_annual_report
from pdf.annual_report_mobile import render_annual_report_mobile
from services.annual_report_service import (
    CHART_COLUMNS,
    complete_saved_birth_location,
    add_dba_calendar_periods,
    add_dba_transit_calendar,
    build_favorable_calendar,
    build_not_favorable_calendar,
    calculate_annual_transits,
    combine_monthly_calendars,
    read_calendar_bhava_labels,
)
from services.client_gender_service import read_authorized_client
from services.predict_service import (
    create_combined_prediction_pdf,
    compose_prediction_pdfs,
    create_prediction_pdf,
    get_dba_periods,
    get_prediction_data,
    get_marriage_prediction_data,
    get_transit_periods,
)


router = APIRouter(prefix="/predict", tags=["Predictions"])
API_KEYS = {key.strip() for key in os.getenv("API_KEYS", "").split(",") if key.strip()}


def auth(x_api_key: str | None = Header(default=None)) -> None:
    if not API_KEYS:
        raise HTTPException(503, "Prediction API_KEYS are not configured")
    if x_api_key not in API_KEYS:
        raise HTTPException(401, "Invalid or missing X-API-Key")


@router.post("/api/dba-periods", dependencies=[Depends(auth)])
def dba_periods(payload: PredictionPeriodsRequest):
    return get_dba_periods(payload)


@router.post("/api/transit-periods", dependencies=[Depends(auth)])
def transit_periods(payload: PredictionPeriodsRequest):
    return get_transit_periods(payload)


@router.post("/api/marriage-data", dependencies=[Depends(auth)])
def marriage_prediction_data(payload: PredictionPeriodsRequest):
    return get_marriage_prediction_data(payload)


@router.post("/api/prediction-data", dependencies=[Depends(auth)])
def generic_prediction_data(payload: PredictionPeriodsRequest):
    """Return prediction summary and significator details for any selected bhava."""
    return get_prediction_data(payload)


@router.post("/api/child-birth-data", dependencies=[Depends(auth)])
def child_birth_prediction_data(payload: PredictionPeriodsRequest):
    return get_prediction_data(payload.model_copy(update={"bhava_number": 5}))


@router.post("/api/property-guidance-data", dependencies=[Depends(auth)])
def property_guidance_prediction_data(payload: PredictionPeriodsRequest):
    return get_prediction_data(payload.model_copy(update={"bhava_number": 4}))


def _prediction_response(payload: PredictionReportRequest, kind: str, bhava_number: int):
    pdf = create_prediction_pdf(payload, kind, bhava_number)
    slug = re.sub(r"[^a-z0-9]+", "-", payload.name.lower()).strip("-") or "client"
    filename = f"{kind}-prediction-{slug}.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/api/annual-report",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}},
)
def annual_report(payload: AnnualReportRequest, authorization: str | None = Header(default=None)):
    saved = read_authorized_client(
        payload.chart_id, authorization, CHART_COLUMNS, purpose="a saved birth chart",
    )
    saved = complete_saved_birth_location(saved, authorization)
    name, bhavas, transit_rows, dba_bhavas, dba_rows, dba_cuspal_bhavas, local_time, dba_details = calculate_annual_transits(saved, payload.year)
    calendar_labels = payload.calendar_labels or read_calendar_bhava_labels(authorization)
    monthly_calendar = build_favorable_calendar(payload.year, transit_rows, local_time, calendar_labels)
    not_favorable_calendar = build_not_favorable_calendar(payload.year, transit_rows, local_time, calendar_labels)
    calendar_by_month = combine_monthly_calendars(monthly_calendar, not_favorable_calendar, calendar_labels)
    add_dba_calendar_periods(calendar_by_month, payload.year, dba_bhavas, dba_cuspal_bhavas, local_time, dba_details)
    add_dba_transit_calendar(calendar_by_month, payload.year, dba_details, local_time, saved)
    if payload.version == "mobile":
        if not payload.cover_pdf_base64:
            raise HTTPException(422, "A shared mobile report cover is required for mobile annual reports")
        if len(payload.cover_pdf_base64) > 1_000_000:
            raise HTTPException(413, "The mobile report cover is too large")
        body = render_annual_report_mobile(
            payload.year, name, bhavas, transit_rows, dba_bhavas, dba_rows,
            dba_cuspal_bhavas, local_time, calendar_by_month,
        )
        pdf = compose_prediction_pdfs(
            payload.cover_pdf_base64,
            [{"pdf_base64": base64.b64encode(body).decode("ascii")}],
        )
        filename = f"annual-prediction-report-{payload.year}-mobile.pdf"
    else:
        pdf = render_annual_report(
            payload.year, name, bhavas, transit_rows, dba_bhavas, dba_rows,
            dba_cuspal_bhavas, local_time, monthly_calendar, not_favorable_calendar, calendar_by_month,
        )
        filename = f"annual-report-{payload.year}.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/api/annual-report/calendar")
def annual_report_calendar(payload: AnnualReportRequest, authorization: str | None = Header(default=None)):
    """Return the same consolidated favorable calendar data used by annual report PDFs."""
    saved = read_authorized_client(
        payload.chart_id, authorization, CHART_COLUMNS, purpose="a saved birth chart",
    )
    saved = complete_saved_birth_location(saved, authorization)
    _, _, transit_rows, dba_bhavas, _, dba_cuspal_bhavas, local_time, dba_details = calculate_annual_transits(saved, payload.year)
    calendar_labels = payload.calendar_labels or read_calendar_bhava_labels(authorization)
    months = build_favorable_calendar(payload.year, transit_rows, local_time, calendar_labels)
    not_favorable_months = build_not_favorable_calendar(payload.year, transit_rows, local_time, calendar_labels)
    calendar_by_month = combine_monthly_calendars(months, not_favorable_months, calendar_labels)
    add_dba_calendar_periods(calendar_by_month, payload.year, dba_bhavas, dba_cuspal_bhavas, local_time, dba_details)
    add_dba_transit_calendar(calendar_by_month, payload.year, dba_details, local_time, saved)
    return {
        "year": payload.year,
        "months": months,
        "notFavorableMonths": not_favorable_months,
        "calendarByMonth": [
            {
                **month_data,
                "favorable": {
                    "allMonth": favorable_month["allMonth"],
                    "allMonthLabels": favorable_month["allMonthLabels"],
                    "allMonthPlanets": favorable_month["allMonthPlanets"],
                    "partialWindows": favorable_month["partialWindows"],
                },
                "notFavorable": {
                    "allMonth": not_favorable_month["allMonth"],
                    "allMonthLabels": not_favorable_month["allMonthLabels"],
                    "allMonthPlanets": not_favorable_month["allMonthPlanets"],
                    "partialWindows": not_favorable_month["partialWindows"],
                },
            }
            for month_data, favorable_month, not_favorable_month in zip(calendar_by_month, months, not_favorable_months)
        ],
        "activeMonths": [
            month["month"] for month in months
            if month["allMonth"] or month["partialWindows"]
        ],
        "notFavorableActiveMonths": [
            month["month"] for month in not_favorable_months
            if month["allMonth"] or month["partialWindows"]
        ],
    }


@router.post("/api/marriage", dependencies=[Depends(auth)])
def marriage_prediction(payload: PredictionReportRequest):
    return _prediction_response(payload, "marriage", 7)


@router.post("/api/child-birth", dependencies=[Depends(auth)])
def child_birth_prediction(payload: PredictionReportRequest):
    return _prediction_response(payload, "child-birth", 5)


@router.post("/api/property-guidance", dependencies=[Depends(auth)])
def property_guidance_prediction(payload: PredictionReportRequest):
    return _prediction_response(payload, "property-guidance", 4)


@router.post("/api/combined-predictions", dependencies=[Depends(auth)])
def combined_prediction_reports(payload: PredictionReportBatchRequest):
    pdf = create_combined_prediction_pdf(payload)
    slug = re.sub(r"[^a-z0-9]+", "-", payload.name.lower()).strip("-") or "client"
    filename = f"combined-predictions-{slug}.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/compose", dependencies=[Depends(auth)])
def compose_reports(payload: PredictionPdfComposeRequest):
    pdf = compose_prediction_pdfs(
        payload.cover_pdf_base64,
        [section.model_dump() for section in payload.sections],
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="time-science-combined-report.pdf"'},
    )
