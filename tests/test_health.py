import pytest
from django.db import DatabaseError


@pytest.mark.django_db
def test_health(client):
    response = client.get("/health/")
    assert response.json() == {"status": "ok"}
    assert "no-store" in response["Cache-Control"]
    assert client.post("/health/").status_code == 405


def test_failure_redacted(client, monkeypatch):
    def failed(*args):
        raise DatabaseError("sensitive")

    monkeypatch.setattr("config.urls.connection.cursor", failed)
    response = client.get("/health/")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
