"""Le scénario de démo imposé, de bout en bout."""
from types import SimpleNamespace

from conftest import avec, connexion
from app.database import SessionLocal
from app.models import Departement, Module, Presence, Salle, Seance, SeanceDatee, Utilisateur
from app.routers.m1_edt import CRENEAUX, JOURS, compter_creneaux_occupes
from app.routers.m2_presences import creer_token_qr

PDF = ("justif.pdf", b"%PDF-1.4 justificatif", "application/pdf")


def uid(email):
    with SessionLocal() as db:
        return db.query(Utilisateur).filter_by(email=email).one().id


def salle(code):
    with SessionLocal() as db:
        return db.query(Salle).filter_by(code=code).one().id


def form(**kw):
    base = dict(module_id=1, type="TD", groupe_id=1, enseignant_id=uid("prof1@pui.dz"),
                salle_id=salle("B05"), jour="dimanche", creneau="08:00-09:30")
    base.update(kw)
    return base


def test_progression_edt_compte_les_25_cases_uniques():
    cases = [
        SimpleNamespace(jour=jour, creneau=creneau, semestre="S1")
        for jour in JOURS for creneau in CRENEAUX
    ]
    assert compter_creneaux_occupes(cases[:-1], "S1") == 24
    assert compter_creneaux_occupes(cases, "S1") == 25
    cases.append(SimpleNamespace(jour=JOURS[0], creneau=CRENEAUX[0], semestre="S1"))
    assert compter_creneaux_occupes(cases, "S1") == 25


def test_scenario(client):
    with SessionLocal() as db:  # seuil abaissé à 1 pour que l'unique absence du scénario déclenche le préavis
        db.query(Departement).filter_by(nom="Informatique").one().seuil_absences = 1
        db.commit()
    # 1. Le chef crée une séance en conflit : refusée avec la ressource nommée
    avec(client, connexion(client, "chef.info@pui.dz"))
    r = client.post("/edt/seances", data=form())
    assert r.status_code == 409 and "Conflit enseignant" in r.text
    assert "Proposition 3" in r.text  # les alternatives sont affichées directement sur /edt
    r = client.post("/edt/seances", data=form(salle_id=salle("B01"), enseignant_id=uid("prof3@pui.dz")))
    assert r.status_code == 409 and "salle B01" in r.text
    # salle en maintenance (R13)
    r = client.post("/edt/seances", data=form(salle_id=salle("B10"), jour="jeudi"))
    assert r.status_code == 409 and "maintenance" in r.text
    # 2. Il corrige, puis publie
    assert client.post("/edt/seances", data=form(jour="jeudi")).status_code == 303
    # un étudiant ne voit rien tant que ce n'est pas publié
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Algorithmique" not in client.get("/edt").text
    avec(client, connexion(client, "chef.info@pui.dz"))
    assert client.post("/edt/publier").status_code == 303
    with SessionLocal() as db:
        assert db.query(SeanceDatee).count() > 0
        dept_id = db.query(Utilisateur).filter_by(email="chef.info@pui.dz").one().departement_id
        nb_seances_dept = db.query(Seance).join(Module).filter(
            Module.departement_id == dept_id).count()
    page = client.get("/edt").text
    assert "Planning en cours :" in page and "25 créneaux occupés" in page
    assert "Le planning reste modifiable." in page and "Nouvelle séance" in page
    assert client.post("/edt/seances", data=form(jour="mardi")).status_code == 303
    assert client.post("/edt/publier").status_code == 303
    with SessionLocal() as db:
        assert db.query(SeanceDatee).count() > 0
        assert (db.query(Seance).join(Module).filter(
            Module.departement_id == dept_id, Seance.statut == "publiee").count()
                == nb_seances_dept + 1)
        seance_id = db.query(Seance).filter_by(
            module_id=1, groupe_id=1, enseignant_id=uid("prof1@pui.dz"),
            salle_id=salle("B05"), jour="jeudi", creneau="08:00-09:30").one().id
    r = client.post(f"/edt/seances/{seance_id}/modifier",
                    data={"jour": "mardi", "creneau": "08:00-09:30"})
    assert r.status_code == 409 and "Conflit" in r.text
    r = client.post(f"/edt/seances/{seance_id}/modifier",
                    data={"jour": "mardi", "creneau": "09:40-11:10"})
    assert r.status_code == 303
    with SessionLocal() as db:
        seance = db.get(Seance, seance_id)
        assert (seance.jour, seance.creneau) == ("mardi", "09:40-11:10")
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Algorithmique" in client.get("/edt").text
    assert client.post("/edt/seances", data=form()).status_code == 403  # RBAC serveur

    # 3. L'enseignant fait l'appel par QR Code
    with SessionLocal() as db:
        sid = db.query(Seance).filter_by(jour="dimanche", creneau="08:00-09:30").one().id
    avec(client, connexion(client, "prof2@pui.dz"))
    assert client.get(f"/presences/appel/{sid}").status_code == 403  # pas sa séance
    avec(client, connexion(client, "prof1@pui.dz"))
    assert "data:image/png" in client.get(f"/presences/appel/{sid}/qr").text
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert client.get(f"/presences/scan?token={creer_token_qr(sid)}").status_code == 200
    assert client.get(f"/presences/scan?token={creer_token_qr(sid, -5)}").status_code == 400  # expiré
    avec(client, connexion(client, "etudiant61@pui.dz"))
    assert client.get(f"/presences/scan?token={creer_token_qr(sid)}").status_code == 403  # hors groupe
    avec(client, connexion(client, "prof1@pui.dz"))
    r = client.get(f"/presences/appel/{sid}")  # appel QR : seul etudiant1 est coché
    assert r.text.count("checked") == 1
    ids = [uid("etudiant1@pui.dz")] + [uid(f"etudiant{i}@pui.dz") for i in range(3, 31)]
    assert client.post(f"/presences/appel/{sid}", data={"present": ids}).status_code == 303  # etudiant2 absent

    # 4. L'étudiant absent justifie, N1 valide, l'étudiant est notifié
    avec(client, connexion(client, "etudiant2@pui.dz"))
    page = client.get("/presences").text
    assert '<span class="badge orange">1</span>' in page and "Préavis" in client.get("/notifications").text  # seuil atteint
    with SessionLocal() as db:
        pid = db.query(Presence).filter_by(etudiant_id=uid("etudiant2@pui.dz"), statut="absent").one().id
    assert client.post(f"/presences/absence/{pid}/justificatif",
                       files={"fichier": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400
    assert client.post(f"/presences/absence/{pid}/justificatif", files={"fichier": PDF}).status_code == 303
    assert client.post("/presences/justificatif/1/decision", data={"decision": "accepte"}).status_code == 403
    avec(client, connexion(client, "chef.info@pui.dz"))
    assert client.post("/presences/justificatif/1/decision", data={"decision": "refuse"}).status_code == 400  # motif requis
    assert client.post("/presences/justificatif/1/decision", data={"decision": "accepte"}).status_code == 303
    avec(client, connexion(client, "etudiant2@pui.dz"))
    assert "accepté" in client.get("/notifications").text
    assert '<span class="badge vert">0</span>' in client.get("/presences").text  # compteur recalculé

    # 5. PROGRES idempotent
    avec(client, connexion(client, "chef.info@pui.dz"))
    from urllib.parse import unquote
    assert "1 absence(s) transmise(s)" in unquote(client.post("/presences/progres/envoyer").headers["location"])
    assert "0 absence(s) transmise(s), 1 déjà" in unquote(client.post("/presences/progres/envoyer").headers["location"])
    a = client.post("/progres/absences", json={"seance_id": 99, "etudiant_id": 99}).json()
    b = client.post("/progres/absences", json={"seance_id": 99, "etudiant_id": 99}).json()
    assert a["statut"] == "reçu" and b["statut"] == "doublon ignoré"
