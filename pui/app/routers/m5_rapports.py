"""M5 : rapports imprimables de planning, charge et occupation des salles."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_role
from ..fairload import duree_heures
from ..m1_calendrier import charger_calendrier
from ..models import Departement, Examen, Faculte, Module, Salle, Seance, Utilisateur
from ..templating import render
from .m1_edt import JOURS

router = APIRouter(tags=["M5 Rapports"])
SEMESTRE = charger_calendrier()["semestre_actif"]


def _departements_accessibles(db: Session, user: Utilisateur) -> list[Departement]:
    requete = db.query(Departement)
    if user.profil == "N1":
        requete = requete.filter(Departement.id == user.departement_id)
    elif user.profil == "N2":
        requete = requete.filter(Departement.faculte_id == user.faculte_id)
    return requete.order_by(Departement.nom).all()


@router.get("/rapports")
def rapports(request: Request, user=Depends(require_role("N1", "N2", "N3")),
             db: Session = Depends(get_db)):
    departements = _departements_accessibles(db, user)
    if not departements:
        raise HTTPException(404, "Aucun département accessible pour ce profil.")

    departement_ids = [departement.id for departement in departements]
    seances_query = (db.query(Seance).join(Module)
                     .filter(Module.departement_id.in_(departement_ids),
                             Seance.semestre == SEMESTRE))
    examens_query = (db.query(Examen).join(Module)
                     .filter(Module.departement_id.in_(departement_ids),
                             Examen.semestre == SEMESTRE))
    if user.profil != "N1":
        seances_query = seances_query.filter(Seance.statut != "brouillon")
        examens_query = examens_query.filter(Examen.statut == "publie")

    seances = seances_query.all()
    seances.sort(key=lambda seance: (
        JOURS.index(seance.jour) if seance.jour in JOURS else len(JOURS),
        seance.creneau,
        seance.module.intitule,
    ))
    examens = examens_query.order_by(Examen.date, Examen.creneau, Examen.id).all()

    enseignants = (db.query(Utilisateur).filter(
        Utilisateur.profil == "A2",
        Utilisateur.departement_id.in_(departement_ids),
    ).order_by(Utilisateur.nom).all())
    charges = {
        enseignant.id: {"enseignant": enseignant, "nombre_seances": 0, "heures": 0.0}
        for enseignant in enseignants
    }
    salles = {}
    for seance in seances:
        charge = charges.get(seance.enseignant_id)
        if charge:
            charge["nombre_seances"] += 1
            charge["heures"] += duree_heures(seance.creneau)
        salle = salles.setdefault(seance.salle_id, {
            "salle": seance.salle, "seances": 0, "heures": 0.0, "examens": 0,
        })
        salle["seances"] += 1
        salle["heures"] += duree_heures(seance.creneau)
    for examen in examens:
        salle = salles.setdefault(examen.salle_id, {
            "salle": examen.salle, "seances": 0, "heures": 0.0, "examens": 0,
        })
        salle["examens"] += 1

    if user.profil == "N1":
        perimetre = f"Département : {departements[0].nom}"
    elif user.profil == "N2":
        faculte = db.get(Faculte, user.faculte_id)
        perimetre = f"Faculté : {faculte.nom}" if faculte else "Faculté"
    else:
        perimetre = "Tous les départements"

    return render(
        request, "rapports.html", user, db,
        semestre=SEMESTRE,
        perimetre=perimetre,
        seances=seances,
        examens=examens,
        charges=list(charges.values()),
        salles=sorted(salles.values(), key=lambda ligne: ligne["salle"].code),
        nb_heures=sum(ligne["heures"] for ligne in charges.values()),
    )
