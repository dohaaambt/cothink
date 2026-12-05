"""M4 - Notifications : API JSON isolée par utilisateur, lecture, compteur. Base en mémoire."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Utilisateur
from app.seed import seed
from app.services import notifier


@pytest.fixture()
def ctx():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        seed(db)

    def override():
        s = Session()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = override
    with TestClient(app, follow_redirects=False) as c, Session() as db:
        yield c, db
    app.dependency_overrides.clear()


def uid(db, email):
    return db.query(Utilisateur).filter_by(email=email).one().id


def connexion(c, email):
    c.cookies.clear()
    assert c.post("/login", data={"email": email, "mot_de_passe": "demo1234"}).status_code == 303


def test_api_exige_authentification(ctx):
    c, _ = ctx
    c.cookies.clear()
    assert c.get("/api/notifications").status_code == 401


def test_compteur_et_isolation_entre_profils(ctx):
    c, db = ctx
    notifier(db, uid(db, "etudiant1@pui.dz"), "Séance annulée : test", "/edt")
    notifier(db, uid(db, "etudiant1@pui.dz"), "Autre message", "/presences")
    notifier(db, uid(db, "chef.info@pui.dz"), "Alerte réservée au chef", "/absences-enseignants")
    connexion(c, "etudiant1@pui.dz")
    d = c.get("/api/notifications").json()
    assert d["non_lues"] == 2 and len(d["notifications"]) == 2
    assert all("chef" not in n["message"] for n in d["notifications"])  # rien du chef
    connexion(c, "etudiant2@pui.dz")
    assert c.get("/api/notifications").json() == {"non_lues": 0, "notifications": []}


def test_nouvelle_notification_apparait_sans_recharger(ctx):
    c, db = ctx
    connexion(c, "etudiant1@pui.dz")
    assert c.get("/api/notifications").json()["non_lues"] == 0
    notifier(db, uid(db, "etudiant1@pui.dz"), "Nouveau", "/edt")  # événement pendant que la page est ouverte
    assert c.get("/api/notifications").json()["non_lues"] == 1


def test_marquer_lue_et_droits(ctx):
    c, db = ctx
    notifier(db, uid(db, "etudiant1@pui.dz"), "A lire", "/edt")
    notifier(db, uid(db, "etudiant1@pui.dz"), "A lire aussi", "/edt")
    connexion(c, "etudiant1@pui.dz")
    ids = [n["id"] for n in c.get("/api/notifications").json()["notifications"]]
    assert c.post(f"/api/notifications/{ids[0]}/lue").json() == {"non_lues": 1}
    connexion(c, "etudiant2@pui.dz")  # un autre ne peut pas marquer la notification d'autrui
    assert c.post(f"/api/notifications/{ids[1]}/lue").status_code == 404
    connexion(c, "etudiant1@pui.dz")
    assert c.get("/api/notifications").json()["non_lues"] == 1
    assert c.post("/api/notifications/lues").json() == {"non_lues": 0}


def test_pages_chargent_le_script_de_mise_a_jour(ctx):
    c, db = ctx
    notifier(db, uid(db, "etudiant1@pui.dz"), "Message <b>test</b>", "/edt")
    connexion(c, "etudiant1@pui.dz")
    page = c.get("/notifications").text
    assert "/static/notifs.js" in page and 'id="lien-notifs"' in page and "corps-notifs" in page
    assert "<b>test</b>" not in page  # le message est échappé
    assert c.get("/static/notifs.js").status_code == 200
