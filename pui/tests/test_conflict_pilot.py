from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.conflict_pilot import (
    capacite_suffisante,
    generer_propositions,
    type_salle_compatible,
)
from app.database import Base, SessionLocal
from app.migrations import migrer_types_salles
from app.models import Departement, Faculte, Groupe, Module, Salle, Seance, Utilisateur
from conftest import avec, connexion


def test_generates_three_distinct_valid_proposals():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    faculty = Faculte(nom="Sciences")
    department = Departement(nom="Informatique")
    group = Groupe(specialite="Informatique", niveau="L2", departement_id=1)
    teacher = Utilisateur(
        nom="Enseignant", email="prof@example.test", mot_de_passe="hash", profil="A2"
    )
    student = Utilisateur(
        nom="Étudiant", email="etudiant@example.test", mot_de_passe="hash", profil="A1"
    )
    room = Salle(code="A1", capacite=100, type_salle="amphi")
    session.add_all([faculty, department, group, teacher, student, room])
    session.flush()
    department.faculte_id = faculty.id
    group.departement_id = department.id
    student.groupe_id = group.id
    module = Module(
        intitule="Mathématiques", specialite="Informatique", niveau="L2",
        departement_id=department.id,
    )
    module.groupes.append(group)
    session.add(module)
    session.flush()
    meeting = Seance(
        module_id=module.id, type="CM", groupe_id=group.id, enseignant_id=teacher.id,
        salle_id=room.id, jour="dimanche", creneau="08:00-09:30",
    )
    session.add(meeting)
    session.commit()

    propositions = generer_propositions(
        session, department.id, ["dimanche", "lundi"], ["08:00-09:30", "09:40-11:10"]
    )

    assert len(propositions) == 3
    cles = {
        (p["placements"][0]["jour"], p["placements"][0]["creneau"])
        for p in propositions
    }
    assert len(cles) == 3
    session.close()
    engine.dispose()


def test_room_must_match_course_type_and_have_enough_capacity():
    class Group:
        etudiants = [1, 2, 3]

    class Meeting:
        type = "TP"
        groupe = Group()

    class Room:
        type_salle = "laboratoire"
        capacite = 2

    room = Room()
    assert type_salle_compatible("TP", room)
    assert not capacite_suffisante(Meeting(), room)
    room.capacite = 3
    assert capacite_suffisante(Meeting(), room)
    room.type_salle = "td"
    assert not type_salle_compatible("TP", room)


def test_legacy_room_table_is_migrated_without_data_loss():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE salles (id INTEGER PRIMARY KEY, code VARCHAR, capacite INTEGER, "
            "equipements VARCHAR, statut VARCHAR)"
        ))
        connection.execute(text(
            "INSERT INTO salles (id, code, capacite, equipements, statut) "
            "VALUES (1, 'A1', 120, 'projecteur', 'disponible')"
        ))

    migrer_types_salles(engine)

    with engine.connect() as connection:
        row = connection.execute(text("SELECT code, type_salle FROM salles WHERE id = 1")).one()
    assert row == ("A1", "amphi")
    engine.dispose()


def test_optimizer_page_requires_department_lead_and_applies_proposal(client):
    with SessionLocal() as db:
        departement = db.query(Departement).filter_by(nom="Informatique").one()
        initial = {
            seance.id: (seance.jour, seance.creneau, seance.salle_id)
            for seance in db.query(Seance).join(Module).filter(
                Module.departement_id == departement.id
            )
        }

    try:
        avec(client, connexion(client, "etudiant1@pui.dz"))
        assert client.get("/edt/optimisation").status_code == 403

        avec(client, connexion(client, "chef.info@pui.dz"))
        page = client.get("/edt/optimisation")
        assert page.status_code == 200
        assert "Proposition 1" in page.text and "Proposition 3" in page.text
        assert client.post("/edt/optimisation/appliquer", data={"index": 0}).status_code == 303
    finally:
        with SessionLocal() as db:
            for seance_id, (jour, creneau, salle_id) in initial.items():
                seance = db.get(Seance, seance_id)
                if seance:
                    seance.jour, seance.creneau, seance.salle_id = jour, creneau, salle_id
            db.commit()
