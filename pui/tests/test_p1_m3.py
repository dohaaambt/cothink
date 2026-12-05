"""M3 - Absences des enseignants. Base SQLite en mémoire, indépendante du scénario de démo."""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import AbsenceEnseignant, Notification, Seance, Utilisateur
from app.routers.m3_absences_ens import (JOURS, annulations_a_venir, decider_absence,
                                         declarer_absence, detecter_absences_presumees,
                                         prochaine_date)
from app.seed import seed

DIMANCHE = date(2026, 12, 6)  # un dimanche : séance 1 = Algorithmique CM, prof1, dimanche 08:00-09:30


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        seed(s)
        for seance in s.query(Seance):
            seance.statut = "publiee"
        s.commit()
        s.Session = Session
        yield s


def user(db, email):
    return db.query(Utilisateur).filter_by(email=email).one()


def nb_notifs(db, email, mot):
    u = user(db, email)
    return db.query(Notification).filter(Notification.destinataire_id == u.id,
                                         Notification.message.contains(mot)).count()


def test_pas_de_detection_avant_15_minutes(db):
    assert detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 14)) == []


def test_detection_apres_15_minutes_alerte_le_chef(db):
    crees = detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 15))
    assert {a.seance_id for a in crees} == {1}  # la séance de 09:40 n'a pas encore commencé +15 min
    assert crees[0].statut == "presumee" and crees[0].origine == "detectee"
    assert nb_notifs(db, "chef.info@pui.dz", "absent présumé") == 1
    assert nb_notifs(db, "prof1@pui.dz", "absent présumé") == 1
    assert nb_notifs(db, "chef.math@pui.dz", "absent présumé") == 0  # autre département
    assert detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 40)) == []  # pas de doublon


def test_pas_de_detection_si_appel_ouvert(db):
    db.get(Seance, 1).appel_ouvert_le = datetime(2026, 12, 6, 8, 5)
    db.commit()
    assert detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 30)) == []


def test_appel_ouvert_un_autre_jour_ne_compte_pas(db):
    db.get(Seance, 1).appel_ouvert_le = datetime(2026, 11, 29, 8, 5)  # dimanche précédent
    db.commit()
    assert len(detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 30))) == 1


def test_confirmation_annule_la_seance_et_notifie_les_etudiants(db):
    absence = detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 20))[0]
    decider_absence(db, user(db, "chef.info@pui.dz"), absence, "confirmee", "Maladie")
    assert absence.statut == "confirmee" and absence.decision_motif == "Maladie"
    assert nb_notifs(db, "etudiant1@pui.dz", "Séance annulée") == 1
    assert nb_notifs(db, "etudiant30@pui.dz", "Séance annulée") == 1
    assert nb_notifs(db, "etudiant31@pui.dz", "Séance annulée") == 0  # autre groupe
    assert nb_notifs(db, "prof1@pui.dz", "confirmée") == 1


def test_levee_ne_notifie_pas_les_etudiants(db):
    absence = detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 20))[0]
    decider_absence(db, user(db, "chef.info@pui.dz"), absence, "levee", "Présent, problème de badge")
    assert absence.statut == "levee"
    assert nb_notifs(db, "etudiant1@pui.dz", "Séance annulée") == 0
    assert nb_notifs(db, "prof1@pui.dz", "levée") == 1
    assert detecter_absences_presumees(db, datetime(2026, 12, 6, 9, 0)) == []  # pas re-détectée


def test_motif_obligatoire_et_departement(db):
    from fastapi import HTTPException
    absence = detecter_absences_presumees(db, datetime(2026, 12, 6, 8, 20))[0]
    with pytest.raises(HTTPException) as e:
        decider_absence(db, user(db, "chef.info@pui.dz"), absence, "confirmee", "  ")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        decider_absence(db, user(db, "chef.math@pui.dz"), absence, "confirmee", "ok")
    assert e.value.status_code == 403
    decider_absence(db, user(db, "chef.info@pui.dz"), absence, "confirmee", "ok")
    with pytest.raises(HTTPException) as e:  # déjà tranchée
        decider_absence(db, user(db, "chef.info@pui.dz"), absence, "levee", "ok")
    assert e.value.status_code == 409


def test_declaration_a_l_avance(db):
    from fastapi import HTTPException
    prof = user(db, "prof1@pui.dz")
    s = db.get(Seance, 1)
    jour = prochaine_date(s, date.today())
    a = declarer_absence(db, prof, 1, jour, "Congrès")
    assert a.statut == "declaree" and JOURS[jour.weekday()] == "dimanche"
    assert nb_notifs(db, "chef.info@pui.dz", "Absence prévue") == 1
    with pytest.raises(HTTPException) as e:  # doublon
        declarer_absence(db, prof, 1, jour, "Congrès")
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:  # mauvais jour de semaine
        declarer_absence(db, prof, 1, date.fromordinal(jour.toordinal() + 1), "x")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:  # séance d'un autre enseignant
        declarer_absence(db, user(db, "prof2@pui.dz"), 1, jour, "x")
    assert e.value.status_code == 403
    decider_absence(db, user(db, "chef.info@pui.dz"), a, "confirmee", "Accordé")
    assert annulations_a_venir(db, [1, 2]) == {1: jour}


def test_parcours_http_et_droits(db):
    def override():
        s = db.Session()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app, follow_redirects=False) as c:
            def connexion(email):
                c.cookies.clear()
                r = c.post("/login", data={"email": email, "mot_de_passe": "demo1234"})
                assert r.status_code == 303
            connexion("etudiant1@pui.dz")
            assert c.get("/absences-enseignants").status_code in (401, 403)
            jour = prochaine_date(db.get(Seance, 1), date.today()).isoformat()
            connexion("prof1@pui.dz")
            assert "Prévenir d'une absence" in c.get("/absences-enseignants").text
            r = c.post("/absences-enseignants/declarer", data={"seance_id": 1, "date_absence": jour, "motif": "Congrès"})
            assert r.status_code == 303
            assert c.post("/absences-enseignants/1/decision", data={"decision": "confirmee", "motif": "x"}).status_code == 403
            connexion("chef.math@pui.dz")
            assert c.post("/absences-enseignants/1/decision", data={"decision": "confirmee", "motif": "x"}).status_code == 403
            connexion("chef.info@pui.dz")
            assert "Congrès" in c.get("/absences-enseignants").text
            assert c.post("/absences-enseignants/1/decision", data={"decision": "confirmee", "motif": ""}).status_code == 400
            assert c.post("/absences-enseignants/1/decision", data={"decision": "confirmee", "motif": "Accordé"}).status_code == 303
            connexion("etudiant1@pui.dz")
            assert "Annulée le" in c.get("/edt").text  # visible dans l'EDT des étudiants
            assert "Séance annulée" in c.get("/notifications").text
    finally:
        app.dependency_overrides.clear()
