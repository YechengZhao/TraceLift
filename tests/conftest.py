"""所有测试只使用临时数据库，并禁用真实模型请求。"""

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

for key in (
    "TL_EMBEDDING",
    "TL_MYSQL_HOST",
    "TL_REDIS_URL",
    "TL_JWT_SECRET",
    "TL_SECURE_COOKIE",
    "TL_MAX_CALLS",
    "TL_IN_PER_MILLION",
    "TL_OUT_PER_MILLION",
):
    os.environ.pop(key, None)
tmp = tempfile.TemporaryDirectory()
os.environ["TRACELIFT_DATA"] = tmp.name
os.environ["TL_BASE_URL"] = ""
os.environ["TL_API_KEY"] = ""
os.environ["TL_MODEL"] = ""


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as browser:
        r = browser.post(
            "/api/v1/auth/register", json={"name": "course", "password": "Study1234!"}
        )
        assert r.status_code == 201
        yield browser


@pytest.fixture
def sample(client):
    return client.get("/api/v1/config").json()["examples"]


@pytest.fixture
def investigate(client):
    def invoke(example, **options):
        response = client.post("/api/v1/runs", json={**example, **options})
        assert response.status_code == 202, response.text
        current = client.get("/api/v1/runs/" + str(response.json()["id"])).json()
        assert current["status"] == "done"
        return current

    return invoke
