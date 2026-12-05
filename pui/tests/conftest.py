import os, sys, tempfile
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["PUI_SURVEILLANCE"] = "0"  # pas de thread de surveillance M3 pendant les tests
os.environ["UPLOAD_DIR"] = f"{_tmp}/up"
sys.path.insert(0, os.path.dirname(__file__))

import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app, follow_redirects=False) as c:
        yield c


def connexion(client, email):
    r = client.post("/login", data={"email": email, "mot_de_passe": "demo1234"})
    assert r.status_code == 303
    return r.cookies["access_token"]


def avec(client, token):
    client.cookies.clear()
    client.cookies.set("access_token", token)
    return client
