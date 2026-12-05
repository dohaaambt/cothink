from app.database import SessionLocal
from app.fairload import calculer_charges, duree_heures, proposer_repartitions
from app.models import Departement, Module, Seance, Utilisateur
from conftest import avec, connexion
from app.m1_calendrier import charger_calendrier


def test_slot_duration_and_department_loads(client):
    assert duree_heures("08:00-09:30") == 1.5

    with SessionLocal() as db:
        departement = db.query(Departement).filter_by(nom="Informatique").one()
        charges = calculer_charges(
            db, departement.id, charger_calendrier()["semestre_actif"]
        )
        assert len(charges["enseignants"]) == 5
        assert sum(ligne["nombre_seances"] for ligne in charges["lignes"]) == 3
        assert round(sum(ligne["heures_edt"] for ligne in charges["lignes"]), 2) == 4.5
        assert proposer_repartitions(
            db, departement.id, charger_calendrier()["semestre_actif"]
        )

    avec(client, connexion(client, "chef.info@pui.dz"))
    page = client.get("/fairload")
    assert page.status_code == 200
    assert "Charge enseignante (M0)" in page.text
    assert "Propositions de rééquilibrage" in page.text


def test_only_department_head_can_apply_valid_draft_transfer(client):
    with SessionLocal() as db:
        departement = db.query(Departement).filter_by(nom="Informatique").one()
        suggestion = proposer_repartitions(
            db, departement.id, charger_calendrier()["semestre_actif"]
        )[0]
        seance_id = suggestion["seance"].id
        ancien_enseignant_id = suggestion["enseignant_actuel"].id
        nouvel_enseignant_id = suggestion["enseignant_cible"].id

    try:
        avec(client, connexion(client, "etudiant1@pui.dz"))
        assert client.post("/fairload/appliquer", data={
            "seance_id": seance_id, "enseignant_id": nouvel_enseignant_id
        }).status_code == 403

        avec(client, connexion(client, "chef.info@pui.dz"))
        assert client.post("/fairload/appliquer", data={
            "seance_id": seance_id, "enseignant_id": nouvel_enseignant_id
        }).status_code == 303
        with SessionLocal() as db:
            assert db.get(Seance, seance_id).enseignant_id == nouvel_enseignant_id
            assert db.query(Module).filter_by(intitule="Algorithmique").one().enseignant_id \
                == ancien_enseignant_id
    finally:
        client.cookies.clear()
        with SessionLocal() as db:
            seance = db.get(Seance, seance_id)
            if seance:
                seance.enseignant_id = ancien_enseignant_id
                db.commit()
