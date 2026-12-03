import os, tempfile
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/up"

import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, follow_redirects=False) as c:
        yield c


def connexion(client, email):
    r = client.post("/login", data={"email": email, "mot_de_passe": "demo1234"})
    assert r.status_code == 303
    return r.cookies["access_token"]


def avec(client, token):
    client.cookies.set("access_token", token)
    return client


def test_login_refuse(client):
    client.cookies.clear()
    assert client.post("/login", data={"email": "prof1@pui.dz", "mot_de_passe": "x"}).status_code == 401


def test_page_protegee_redirige(client):
    client.cookies.clear()
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_menu_par_role(client):
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Mes absences" in client.get("/").text
    avec(client, connexion(client, "ats@pui.dz"))
    assert "Ressources" not in client.get("/").text
    assert client.get("/ressources", headers={"accept": "text/html"}).status_code == 403


def test_ressources_workflow(client):
    prof = connexion(client, "prof1@pui.dz")  # Algorithmique (module 1, groupe 1)
    avec(client, prof)
    pdf = ("cours.pdf", b"%PDF-1.4 test", "application/pdf")
    r = client.post("/ressources/module/1/deposer", data={"titre": "Chap 1", "type": "cours"}, files={"fichier": pdf})
    assert r.status_code == 303
    r = client.post("/ressources/module/1/deposer", data={"ressource_id": "1"}, files={"fichier": pdf})
    assert r.status_code == 303
    # format refusé
    r = client.post("/ressources/module/1/deposer", data={"titre": "x", "type": "annale"},
                    files={"fichier": ("virus.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 400
    page = client.get("/ressources/module/1").text
    assert "Version 1" in page and "Version 2" in page  # historique

    # étudiant du groupe : accès OK ; étudiant d'un autre groupe : refus, même par lien direct
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert client.get("/ressources/fichier/1").status_code == 200
    avec(client, connexion(client, "etudiant61@pui.dz"))
    assert client.get("/ressources/fichier/1").status_code == 403
    assert client.get("/ressources/module/1").status_code == 403
    # un étudiant ne peut pas déposer
    avec(client, connexion(client, "etudiant1@pui.dz"))
    r = client.post("/ressources/module/1/deposer", data={"titre": "x", "type": "cours"}, files={"fichier": pdf})
    assert r.status_code == 403


def test_notification_depot(client):
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Chap 1" in client.get("/notifications").text
