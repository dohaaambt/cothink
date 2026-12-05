"""Seuil d'absences (CDC M2) : préavis à la 5e absence, alerte du chef à la 6e.
Base SQLite en mémoire, indépendante de celle du scénario de démo."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Notification, Presence, Seance, Utilisateur
from app.routers.m2_presences import alerter_si_seuil_franchi, nb_absences
from app.seed import seed


def _base():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    seed(db)
    return db


def _absent(db, etudiant, k, justifiee=False):
    s = Seance(module_id=1, type="TD", groupe_id=1, enseignant_id=2, salle_id=1,
               jour="jeudi", creneau=f"0{k}:00-0{k}:30", statut="publiee")
    db.add(s); db.flush()
    db.add(Presence(seance_id=s.id, etudiant_id=etudiant.id, statut="absent",
                    justification="justifiee" if justifiee else "non_justifiee"))
    db.commit()
    alerter_si_seuil_franchi(db, s, etudiant)


def _nb(db, user, mot):
    return db.query(Notification).filter(Notification.destinataire_id == user.id,
                                         Notification.message.contains(mot)).count()


def test_preavis_5e_puis_alerte_chef_6e():
    db = _base()
    etu = db.query(Utilisateur).filter_by(email="etudiant1@pui.dz").one()
    chef = db.query(Utilisateur).filter_by(email="chef.info@pui.dz").one()
    for k in range(1, 5):
        _absent(db, etu, k)
    assert _nb(db, etu, "Préavis") == 0 and _nb(db, chef, "Alerte") == 0   # 4 absences : rien
    _absent(db, etu, 5)
    assert _nb(db, etu, "Préavis") == 1 and _nb(db, chef, "Alerte") == 0   # 5e : préavis étudiant
    _absent(db, etu, 6)
    assert _nb(db, etu, "Préavis") == 1 and _nb(db, chef, "Alerte") == 1   # 6e : chef alerté
    _absent(db, etu, 7)
    assert _nb(db, chef, "Alerte") == 1                                    # pas de doublon


def test_absence_justifiee_ne_compte_pas():
    db = _base()
    etu = db.query(Utilisateur).filter_by(email="etudiant1@pui.dz").one()
    for k in range(1, 4):
        _absent(db, etu, k, justifiee=True)
    assert nb_absences(db, etu.id, 1) == 0
