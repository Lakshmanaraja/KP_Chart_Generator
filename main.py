from fastapi import FastAPI,HTTPException
from fastapi.middleware.cors import CORSMiddleware
import logging
import time

from routers.chart import router as chart_router
from routers.btr import router as btr_router
from routers.dasa import router as dasa_router
from routers.transit import router as transit_router
from routers.find_patterns import router as find_patterns_router
from routers.report import router as report_router
from routers.planet_lord_summary import router as planet_lord_summary_router
from routers.predict import router as predict_router
from routers.moon_movement import router as moon_movement_router

# from dotenv import load_dotenv

# load_dotenv()

app = FastAPI() 
request_logger = logging.getLogger("uvicorn.access")


@app.middleware("http")
async def log_http_request(request, call_next):
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        request_logger.info(
            "%s %s status=%s duration_ms=%.1f",
            request.method,
            request.url.path,
            status,
            (time.perf_counter() - started) * 1000,
        )


# --- CORS for Lovable frontend ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # later restrict to your Lovable domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chart_router)
app.include_router(btr_router)
app.include_router(dasa_router)
app.include_router(transit_router)
app.include_router(find_patterns_router)
app.include_router(report_router)
app.include_router(planet_lord_summary_router)
app.include_router(predict_router)
app.include_router(moon_movement_router)


@app.get("/")
def home():
    return {"message": "KP API running!"}







