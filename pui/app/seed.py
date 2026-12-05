"""Jeu de données de démo : python -m app.seed [--reset]"""
import sys
from .config import DEMO_PASSWORD
from .database import Base, SessionLocal, engine
from .models import (Departement, Faculte, Groupe, Module, Salle, Seance, Utilisateur)
from .security import hash_password

PRENOMS = ["Amine", "Sara", "Yacine", "Lina", "Karim", "Nour", "Walid", "Meriem", "Anis", "Imane"]
NOMS = ["Benali", "Haddad", "Messaoudi", "Boukhari", "Cherif", "Djebbar", "Rahmani", "Zerrouki",
        "Taleb", "Bouzid"]


def seed(db):
    mdp = hash_password(DEMO_PASSWORD)  # même hash pour tous les comptes de démo
    fac = Faculte(nom="Faculté des Sciences et Technologies"); db.add(fac); db.flush()
    info = Departement(nom="Informatique", faculte_id=fac.id)
    maths = Departement(nom="Mathématiques", faculte_id=fac.id)
    db.add_all([info, maths]); db.flush()

    def user(nom, email, profil, dep=None, groupe=None):
        u = Utilisateur(nom=nom, email=email, mot_de_passe=mdp, profil=profil,
                        departement_id=dep.id if dep else None, faculte_id=fac.id,
                        groupe_id=groupe.id if groupe else None)
        db.add(u); db.flush(); return u

    user("Pr. Doyen Larbi", "doyen@pui.dz", "N2")
    user("Rectorat - Direction", "rectorat@pui.dz", "N3")
    user("Mme Ferhat (ATS)", "ats@pui.dz", "A3", info)
    user("Dr. Chef Info", "chef.info@pui.dz", "N1", info)
    user("Dr. Chef Maths", "chef.math@pui.dz", "N1", maths)

    profs = []
    for i in range(1, 9):
        dep = info if i <= 5 else maths
        profs.append(user(f"Dr. {PRENOMS[i]} {NOMS[i]}", f"prof{i}@pui.dz", "A2", dep))

    g1 = Groupe(specialite="Informatique", niveau="L2", section="A", departement_id=info.id)
    g2 = Groupe(specialite="Informatique", niveau="L3", section="A", departement_id=info.id)
    g3 = Groupe(specialite="Mathématiques", niveau="L2", section="A", departement_id=maths.id)
    db.add_all([g1, g2, g3]); db.flush()
    n = 0
    for g in (g1, g2, g3):
        for k in range(30):
            n += 1
            user(f"{PRENOMS[n % 10]} {NOMS[(n * 3) % 10]}", f"etudiant{n}@pui.dz", "A1",
                 info if g is not g3 else maths, g)

    def module(titre, g, dep, prof, cm, td, tp, seuil=20.0):
        m = Module(intitule=titre, specialite=g.specialite, niveau=g.niveau, vol_cm=cm, vol_td=td,
                   vol_tp=tp, seuil_absence=seuil, departement_id=dep.id, enseignant_id=prof.id)
        m.groupes.append(g); db.add(m)

    module("Algorithmique", g1, info, profs[0], 30, 30, 15)
    module("Programmation Web", g1, info, profs[1], 15, 15, 30)
    module("Bases de données", g2, info, profs[2], 30, 15, 30)
    module("Réseaux", g2, info, profs[3], 30, 15, 15)
    module("Analyse 2", g3, maths, profs[5], 45, 30, 0)
    module("Algèbre 2", g3, maths, profs[6], 45, 30, 0)

    for i in range(1, 11):
        capacite = 40 if i % 3 else 120
        type_salle = "laboratoire" if i == 8 else ("amphi" if i == 1 or capacite >= 100 else "td")
        equipements = "Vidéoprojecteur, laboratoire informatique" if i == 8 else "Vidéoprojecteur"
        db.add(Salle(code=f"B{i:02d}", batiment="Bloc B" if i <= 5 else "Bloc C",
                     capacite=capacite, type_salle=type_salle, equipements=equipements,
                     statut="maintenance" if i == 10 else "disponible"))
    db.flush()
    mods = {m.intitule: m for m in db.query(Module)}
    salles = {s.code: s for s in db.query(Salle)}
    for mod, typ, prof, salle, jour, cr in [
            ("Algorithmique", "CM", profs[0], "B01", "dimanche", "08:00-09:30"),
            ("Programmation Web", "TD", profs[1], "B02", "dimanche", "09:40-11:10"),
            ("Algorithmique", "TD", profs[0], "B02", "lundi", "08:00-09:30")]:
        db.add(Seance(module_id=mods[mod].id, type=typ, groupe_id=g1.id, enseignant_id=prof.id,
                      salle_id=salles[salle].id, jour=jour, creneau=cr))
    db.commit()


def main():
    if "--reset" in sys.argv:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    from .migrations import migrer_types_salles
    migrer_types_salles(engine)
    db = SessionLocal()
    if db.query(Utilisateur).count() == 0:
        seed(db)
        print("Données de démo chargées.")
    else:
        print("Base déjà remplie (utilisez --reset pour recommencer).")
    db.close()
    print(f"Comptes (mot de passe {DEMO_PASSWORD}) : etudiant1@pui.dz, prof1@pui.dz, "
          "chef.info@pui.dz, doyen@pui.dz, rectorat@pui.dz, ats@pui.dz")


if __name__ == "__main__":
    main()
