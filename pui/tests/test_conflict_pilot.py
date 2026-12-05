from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from datetime import date

from app.conflict_pilot import (
    capacite_suffisante,
    conflits_edt,
    generer_propositions,
    type_salle_compatible,
)
from app.database import Base, SessionLocal
from app.m1_calendrier import dates_seance
from app.migrations import migrer_types_salles
from app.seed import ajouter_conflits_demo, seed
from app.models import Departement, Examen, Faculte, Groupe, Module, Notification, Salle, Seance, Utilisateur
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
        session, department.id, ["dimanche", "lundi"], ["08:00-09:30", "09:40-11:10"], None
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


def test_synthetic_kit_has_twelve_rooms_and_five_resolvable_conflicts():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    seed(session)
    assert session.query(Salle).count() == 12
    assert ajouter_conflits_demo(session) == 5
    assert ajouter_conflits_demo(session) == 0

    departement = session.query(Departement).filter_by(nom="Informatique").one()
    assert len([message for message in conflits_edt(session, departement.id)
                if message.startswith("Conflit ")]) == 5
    propositions = generer_propositions(
        session, departement.id,
        ["dimanche", "lundi", "mardi", "mercredi", "jeudi"],
        ["08:00-09:30", "09:40-11:10", "11:20-12:50", "13:00-14:30", "14:40-16:10"],
        None,
    )
    assert len(propositions) == 3
    for placement in propositions[0]["placements"]:
        seance = session.get(Seance, placement["seance_id"])
        seance.jour, seance.creneau, seance.salle_id = (
            placement["jour"], placement["creneau"], placement["salle_id"]
        )
    session.flush()
    assert conflits_edt(session, departement.id) == []
    session.close()
    engine.dispose()


def test_semester_dates_skip_holidays_and_use_ramadan_slots():
    class Meeting:
        semestre = "S1"
        jour = "dimanche"
        creneau = "08:00-09:30"

    jours = ["dimanche", "lundi", "mardi", "mercredi", "jeudi"]
    creneaux = ["08:00-09:30", "09:40-11:10", "11:20-12:50",
                "13:00-14:30", "14:40-16:10"]
    s1_dates = dates_seance(Meeting(), jours, creneaux)
    dates_s1 = {jour for jour, _ in s1_dates}
    assert date(2026, 9, 20) in dates_s1
    assert date(2026, 11, 1) not in dates_s1

    Meeting.semestre = "S2"
    Meeting.creneau = "09:40-11:10"
    ramadan_dates = dict(dates_seance(Meeting(), jours, creneaux))
    assert ramadan_dates[date(2027, 2, 14)] == "09:35-11:05"


def test_suggestions_stay_on_timetable_and_can_be_applied(client):
    with SessionLocal() as db:
        departement = db.query(Departement).filter_by(nom="Informatique").one()
        departement_id = departement.id
        initial = {
            seance.id: (seance.jour, seance.creneau, seance.salle_id)
            for seance in db.query(Seance).join(Module).filter(
                Module.departement_id == departement_id
            )
        }
        candidate = {
            "module_id": db.query(Module).filter_by(intitule="Algorithmique").one().id,
            "type": "TD",
            "groupe_id": db.query(Groupe).filter_by(niveau="L2", specialite="Informatique").one().id,
            "enseignant_id": db.query(Utilisateur).filter_by(email="prof1@pui.dz").one().id,
            "salle_id": db.query(Salle).filter_by(code="B05").one().id,
            "jour": "dimanche",
            "creneau": "08:00-09:30",
        }

    try:
        avec(client, connexion(client, "etudiant1@pui.dz"))
        assert client.post("/edt/optimisation").status_code == 403

        avec(client, connexion(client, "chef.info@pui.dz"))
        refus = client.post("/edt/seances", data=candidate)
        assert refus.status_code == 409
        assert "Conflit enseignant" in refus.text
        assert "Proposition 1" in refus.text and "Proposition 3" in refus.text
        assert "Nouvelle séance" in refus.text
        assert client.get("/edt").status_code == 200
        assert client.get("/edt/optimisation").status_code == 405
        assert client.post("/edt/optimisation/appliquer",
                           data={"index": 0, **candidate}).status_code == 303

        page = client.post("/edt/optimisation")
        assert page.status_code == 200
        assert "Proposition 1" in page.text and "Proposition 3" in page.text
        assert client.post("/edt/optimisation/appliquer", data={"index": 0}).status_code == 303
    finally:
        with SessionLocal() as db:
            for seance in db.query(Seance).join(Module).filter(
                Module.departement_id == departement_id
            ).all():
                if seance.id not in initial:
                    db.delete(seance)
                    continue
                jour, creneau, salle_id = initial[seance.id]
                seance.jour, seance.creneau, seance.salle_id = jour, creneau, salle_id
            db.commit()


def test_exams_validate_dates_offer_alternatives_and_publish(client):
    with SessionLocal() as db:
        module_id = db.query(Module).filter_by(intitule="Algorithmique").one().id
        group_id = db.query(Groupe).filter_by(niveau="L2", specialite="Informatique").one().id
        teacher_id = db.query(Utilisateur).filter_by(email="prof1@pui.dz").one().id
        room_id = db.query(Salle).filter_by(code="B01").one().id
    data = {
        "module_id": module_id, "type": "CM", "groupe_id": group_id,
        "enseignant_id": teacher_id, "salle_id": room_id,
        "date": "2027-01-25", "creneau": "08:00-09:30",
    }

    try:
        avec(client, connexion(client, "chef.info@pui.dz"))
        assert client.post("/edt/examens", data={**data, "date": "2027-02-05"}).status_code == 409
        assert client.post("/edt/examens", data=data).status_code == 303
        refus = client.post("/edt/examens", data=data)
        assert refus.status_code == 409
        assert "Conflit groupe" in refus.text and "Suggestions de créneau" in refus.text
        appliquer = client.post("/edt/examens/appliquer", data={"index": 0, **data})
        assert appliquer.status_code == 303
        assert client.post("/edt/examens/publier").status_code == 303

        avec(client, connexion(client, "etudiant1@pui.dz"))
        page = client.get("/edt")
        assert page.status_code == 200 and "Algorithmique" in page.text
        with SessionLocal() as db:
            examens = db.query(Examen).filter_by(module_id=module_id).all()
            assert len(examens) == 2
            assert all(examen.statut == "publie" for examen in examens)
            assert all(examen.date.isoformat() <= "2027-02-04" for examen in examens)
    finally:
        client.cookies.clear()
        with SessionLocal() as db:
            db.query(Notification).filter(
                Notification.message == "Les examens du semestre S1 sont publiés."
            ).delete(synchronize_session=False)
            db.query(Examen).filter_by(module_id=module_id).delete(synchronize_session=False)
            db.commit()
