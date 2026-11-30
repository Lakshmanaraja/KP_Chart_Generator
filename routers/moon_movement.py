"""Moon Movement report API."""
import os
import re

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response

from models.schemas import MoonMovementComposeRequest, MoonMovementReportRequest
from services.moon_movement_service import create_moon_movement_pdf, insert_moon_movement_pages

router = APIRouter(prefix="/report", tags=["Moon Movement"])
API_KEYS = {key.strip() for key in os.getenv("API_KEYS", "").split(",") if key.strip()}


def auth(x_api_key: str | None = Header(default=None)) -> None:
    if not API_KEYS:
        raise HTTPException(503, "API_KEYS are not configured")
    if x_api_key not in API_KEYS:
        raise HTTPException(401, "Invalid or missing X-API-Key")


@router.post("/api/moon-movement", dependencies=[Depends(auth)])
def moon_movement_report(
    payload: MoonMovementReportRequest,
    authorization: str | None = Header(default=None),
):
    pdf = create_moon_movement_pdf(payload, authorization)
    slug = re.sub(r"[^a-z0-9]+", "-", payload.name.lower()).strip("-") or "client"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="moon-movement-{slug}.pdf"'},
    )


@router.post("/api/moon-movement/compose", dependencies=[Depends(auth)])
def compose_moon_movement(payload: MoonMovementComposeRequest):
    pdf = insert_moon_movement_pages(
        payload.main_pdf_base64, payload.moon_pdf_base64, payload.insert_after_page,
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="time-science-chart-report.pdf"'},
    )
