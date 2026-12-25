import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.btr import router
from services.btr_service import _scan_times

app = FastAPI()
app.include_router(router)


def test_scan_times_rejects_backward_and_unbounded_scans():
    with pytest.raises(ValueError, match="non-negative"):
        list(_scan_times("12:00:00", -1, 1))
    with pytest.raises(ValueError, match="exceeds"):
        list(_scan_times("12:00:00", 1, 20))


def test_scan_times_preserves_single_chart_and_inclusive_range():
    assert [t.strftime("%H:%M:%S") for t in _scan_times("12:00:00", 0, 5)] == ["11:55:00"]
    assert [t.strftime("%H:%M:%S") for t in _scan_times("12:00:00", 60, 1)] == [
        "11:59:00", "12:00:00", "12:01:00"
    ]


def test_btr_route_rejects_negative_step_before_calculation():
    response = TestClient(app).get("/btr/api/bhava_planet_presence_for_questions", params={
        "dateOfBirth": "2000-01-01", "originalBirthTime": "12:00:00",
        "lat": 0, "lon": 0, "tz": 0, "time_delta": -1, "time_range": 1,
        "bhava_start": 1, "bhava_end": 12,
    })
    assert response.status_code == 422
