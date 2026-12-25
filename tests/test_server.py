from fastapi.testclient import TestClient

from coco import __version__
from coco.server.app import create_app


def test_health() -> None:
    client = TestClient(create_app())
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "name": "coco_agent", "version": __version__}
