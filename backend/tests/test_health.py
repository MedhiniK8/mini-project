"""Health and optional-database API smoke tests."""


def test_health_is_independent_of_mongodb(client) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "sports-booking-api"}


def test_readiness_reports_unconfigured_database(client) -> None:
    response = client.get("/api/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "database": "unconfigured"}
