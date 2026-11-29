from config.exceptions import api_exception_handler


def test_health_returns_iso_z_timestamp(client):
    response = client.get("/api/health/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["time"].endswith("Z")


def test_health_rejects_post_with_json_envelope(client):
    response = client.post("/api/health/")

    assert response.status_code == 405
    assert response.json()["error"]["status"] == 405


def test_unknown_route_returns_json_404(client):
    response = client.get("/api/does-not-exist/")

    assert response.status_code == 404
    assert response.json()["error"]["status"] == 404


def test_unhandled_exception_returns_json_500_without_leaking_internals():
    response = api_exception_handler(RuntimeError("secret-dsn-password"), {})

    assert response.status_code == 500
    assert response.data["error"]["status"] == 500
    assert "secret-dsn-password" not in response.data["error"]["detail"]
