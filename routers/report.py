"""Time Science Character Report API (white-label)."""
#from __future__ import annotations
from fastapi import APIRouter
from fastapi import Depends, Header, HTTPException, Query
from fastapi.security import APIKeyHeader
from fastapi.responses import Response
from database.seed_loader import load_mappings, reload_mappings
from models.schemas import MarriageMatchingRequest, ReportRequest
from services.marriage_matching_service import build_marriage_matching_data
from pdf.marriage_matching_report import render_marriage_matching_pdf
from services.client_gender_service import resolve_report_gender

from services.report_service import _sections, _pdf, _trait, _topics, NoTraitsFoundError
import base64
import io
import os
import re
import threading
import time
from contextlib import contextmanager

router = APIRouter(prefix="/report", tags=["Report"])



# 1. Define the security scheme for Swagger UI (creates the Authorize button)
# Change "X-API-Key" to whatever header name your API expects
# API_KEY_NAME = "X-API-Key"
# api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

API_KEYS = {k.strip() for k in os.getenv("API_KEYS", "").split(",") if k.strip()}

# Change Optional[str] to str | None
def auth(x_api_key: str | None = Header(None)):
    if API_KEYS and x_api_key not in API_KEYS:
        raise HTTPException(401, "Invalid or missing X-API-Key")


@router.get("/api/health")
def health():
    return {"status": "ok", "rules": len(load_mappings())}


@router.get("/api/topics", dependencies=[Depends(auth)])
def topics():
    return (_topics())


def authorized_report_request(req: ReportRequest, authorization: str | None = Header(None)):
    return resolve_report_gender(req, authorization)


@router.post("/api/traits", dependencies=[Depends(auth)])
def traits(req: ReportRequest = Depends(authorized_report_request)):
    return {"name": req.name, "sections": _trait(req)}


@router.post("/api/character", dependencies=[Depends(auth)])
def character_report(req: ReportRequest = Depends(authorized_report_request), format: str = Query("pdf", pattern="^(pdf|json)$")):
    try:
        if format == "pdf":
            with _pdf_render_slot():
                pdf = _pdf(req)
            sections = None
        else:
            pdf = None
            sections = _sections(req)
    except NoTraitsFoundError:
        raise HTTPException(422, "No matching character traits for this chart")
    if format == "json":
        return {"name": req.name, "sections": sections}
    fname = ("understanding-your-child-" if req.text_source == "child" else "character-report-") + re.sub(r"[^a-z0-9]+", "-", req.name.lower()).strip("-") + ".pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.post("/api/reload-rules", dependencies=[Depends(auth)])
def reload_rules():
    return {"rules": len(reload_mappings())}


_SAMPLE_CACHE: dict[tuple[str, str, int], tuple[float, list[str]]] = {}
_SAMPLE_TTL_SECONDS = 3600
_PDF_RENDER_LIMIT = max(1, int(os.getenv("MAX_CONCURRENT_PDF_RENDERS", "1")))
_PDF_RENDER_WAIT_SECONDS = max(1.0, float(os.getenv("PDF_RENDER_WAIT_SECONDS", "60")))
_PDF_RENDER_SEMAPHORE = threading.BoundedSemaphore(_PDF_RENDER_LIMIT)


@contextmanager
def _pdf_render_slot():
    """Limit concurrent PDF renders to prevent CPU/GIL/RAM exhaustion."""
    if not _PDF_RENDER_SEMAPHORE.acquire(timeout=_PDF_RENDER_WAIT_SECONDS):
        raise HTTPException(
            status_code=503,
            detail="PDF generator is busy. Please retry shortly.",
            headers={"Retry-After": "10"},
        )
    try:
        yield
    finally:
        _PDF_RENDER_SEMAPHORE.release()


@router.get("/api/sample")
def sample_report_pages(
    language: str = Query("en", pattern="^(en|ta)$"),
    text_source: str = Query("child", pattern="^(report|child)$"),
    pages: int = Query(4, ge=1, le=6),
):
    """Return watermarked JPEG data URLs for the first N pages of the live sample report."""
    cache_key = (language, text_source, pages)
    cached = _SAMPLE_CACHE.get(cache_key)
    now = time.monotonic()
    if cached and now - cached[0] < _SAMPLE_TTL_SECONDS:
        return Response(
            content=__import__("json").dumps({"language": language, "text_source": text_source, "pages": cached[1]}),
            media_type="application/json",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    with _pdf_render_slot():
        cached = _SAMPLE_CACHE.get(cache_key)
        now = time.monotonic()
        if cached and now - cached[0] < _SAMPLE_TTL_SECONDS:
            return Response(
                content=__import__("json").dumps({"language": language, "text_source": text_source, "pages": cached[1]}),
                media_type="application/json",
                headers={"Cache-Control": "public, max-age=3600"},
            )
        req = ReportRequest(
            language=language,
            name="Anbu Selvan",
            date_of_birth="2011-01-01",
            time_of_birth="01:01:01",
            latitude=11.7401,
            longitude=78.9597,
            timezone=5.5,
            place="Kallakurichi, Tamil Nadu, India",
            version="mobile",
            text_source=text_source,
            gender="male",
        )
        pdf_bytes = _pdf(req)

        try:
            import fitz  # PyMuPDF
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise HTTPException(503, f"Sample image rendering dependency missing: {exc}")

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        rendered: list[str] = []
        try:
            for index in range(min(pages, len(doc))):
                pix = doc[index].get_pixmap(dpi=120, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).convert("RGBA")
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)
                w, h = img.size
                draw.line([(0, 0), (w, h)], fill=(180, 190, 205, 90), width=1)
                draw.line([(w, 0), (0, h)], fill=(180, 190, 205, 90), width=1)
                combined = Image.alpha_composite(img, overlay).convert("RGB")
                buf = io.BytesIO()
                combined.save(buf, format="JPEG", quality=82, optimize=True)
                rendered.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"))
                combined.close()
                overlay.close()
                img.close()
        finally:
            doc.close()

        _SAMPLE_CACHE[cache_key] = (now, rendered)
    return Response(
        content=__import__("json").dumps({"language": language, "text_source": text_source, "pages": rendered}),
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=3600"},
    )

@router.post("/api/marriage-matching", dependencies=[Depends(auth)])
def marriage_matching_report(req: MarriageMatchingRequest, format: str = Query("pdf", pattern="^(pdf|json)$")):
    data = build_marriage_matching_data(req)
    if format == "json":
        return data
    with _pdf_render_slot():
        pdf = render_marriage_matching_pdf(data, version=req.version)
    a_slug = re.sub(r"[^a-z0-9]+", "-", req.person_a.name.lower()).strip("-") or "partner-1"
    b_slug = re.sub(r"[^a-z0-9]+", "-", req.person_b.name.lower()).strip("-") or "partner-2"
    fname = f"marriage-matching-{a_slug}-{b_slug}.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
