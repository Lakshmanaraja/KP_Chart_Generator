from io import BytesIO
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from routers.predict import router
from services.annual_report_service import _crossings, merge_periods, topic_periods, MIN_PERIOD_DAYS

CHART_ID = "00000000-0000-4000-8000-000000000001"
CHART = {
    "name": "Sample Client",
    "date_of_birth": "1990-05-21",
    "time_of_birth": "14:30",
    "latitude": 13.0827,
    "longitude": 80.2707,
    "timezone": "5.5",
    "ayanamsa": "kp",
}


def test_crossings_detect_retrograde_return_within_one_sampling_bracket():
    def position(t):
        return (0.01 - (t - 0.125) ** 2) % 360, -2 * (t - 0.125)

    assert _crossings(0.0, 0.25, [0.0], position) == pytest.approx([0.025, 0.225])


def test_consolidation_preserves_gaps_and_labels_only_shared_time_mixed():
    bhavas = {7: merge_periods([(1, 4), (3, 5), (7, 9)]), 6: [(4, 6)]}

    assert bhavas[7] == [(1, 5), (7, 9)]
    assert topic_periods(bhavas, (7,), (6,)) == [
        ("Favorable", 1, 4), ("Mixed", 4, 5), ("Challenging", 5, 6), ("Favorable", 7, 9),
    ]


def test_minimum_period_threshold_is_fifteen_days():
    assert MIN_PERIOD_DAYS == 15


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_report_requires_bearer_token_and_rejects_invalid_year(client):
    assert client.post("/predict/api/annual-report", json={"chart_id": CHART_ID}).status_code == 401
    assert client.post(
        "/predict/api/annual-report", json={"chart_id": CHART_ID, "year": 0},
    ).status_code == 422


@pytest.mark.parametrize("request_year, expected_year", [({}, 2027), ({"year": 2026}, 2026), ({"year": 2028}, 2028)])
def test_annual_report_pdf(client, request_year, expected_year):
    with patch("routers.predict.read_authorized_client", return_value=CHART) as read:
        response = client.post(
            "/predict/api/annual-report",
            headers={"Authorization": "Bearer example"},
            json={"chart_id": CHART_ID, **request_year},
        )
    assert str(read.call_args.args[0]) == CHART_ID
    assert read.call_args.args[1] == "Bearer example"
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    pages = [page.extract_text() for page in PdfReader(BytesIO(response.content)).pages]
    assert f"Annual Report {expected_year}" in pages[0]
    assert "Planetary transits by bhava" in pages[1]
    first_topic = next(index for index, page in enumerate(pages) if "Relationship with spouse" in page)
    assert first_topic >= 2
    assert all("Until (exclusive)" in page for page in pages[1:first_topic])
    text = "\n".join(pages[first_topic:])
    for heading in (
        "Relationship with spouse", "Job or business", "Travel",
        "House building or land purchase", "Relationship with children", "Health", "Mixed",
    ):
        assert heading in text
