from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from ..database import get_db
from ..deps import get_current_user
from ..m1_calendrier import charger_calendrier
from ..models import (Departement, Examen, Faculte, Justificatif, Module, Notification,
                      Presence, Ressource, RessourceVersion, Seance, Utilisateur)
from ..templating import render

router = APIRouter(tags=["Pages"])
SEMESTRE = charger_calendrier()["semestre_actif"]

ACCUEIL = {
    "A1": "Consultez votre emploi du temps, vos ressources et votre taux d'absentéisme.",
    "A2": "Faites l'appel, déposez vos ressources et consultez vos cours.",
    "A3": "Consultez l'emploi du temps (support logistique).",
    "N1": "Saisissez et publiez l'emploi du temps, validez les justificatifs.",
    "N2": "Supervisez la faculté et confirmez les exclusions.",
    "N3": "Consultation globale et indicateurs.",
}


def indicateurs_gestion(db: Session, user: Utilisateur) -> dict | None:
    if user.profil not in ("N1", "N2", "N3"):
        return None

    departements = db.query(Departement)
    if user.profil == "N1":
        departements = departements.filter(Departement.id == user.departement_id)
        perimetre = "Indicateurs du département"
    elif user.profil == "N2":
        departements = departements.filter(Departement.faculte_id == user.faculte_id)
        perimetre = "Indicateurs de la faculté"
    else:
        perimetre = "Indicateurs du campus"
    departement_ids = [departement.id for departement in departements.all()]
    if not departement_ids:
        return {
            "perimetre": perimetre, "semestre": SEMESTRE,
            "enseignants": 0, "seances_publiees": 0,
            "examens_publies": 0, "justificatifs_en_attente": 0,
        }

    enseignants = db.query(Utilisateur).filter(
        Utilisateur.profil == "A2",
        Utilisateur.departement_id.in_(departement_ids),
    ).count()
    seances_publiees = (db.query(Seance).join(Module).filter(
        Module.departement_id.in_(departement_ids),
        Seance.semestre == SEMESTRE,
        Seance.statut == "publiee",
    ).count())
    examens_publies = (db.query(Examen).join(Module).filter(
        Module.departement_id.in_(departement_ids),
        Examen.semestre == SEMESTRE,
        Examen.statut == "publie",
    ).count())
    justificatifs_en_attente = (db.query(Justificatif).join(Presence)
                                .join(Seance).join(Module).filter(
        Module.departement_id.in_(departement_ids),
        Justificatif.statut == "en_attente",
    ).count())
    return {
        "perimetre": perimetre,
        "semestre": SEMESTRE,
        "enseignants": enseignants,
        "seances_publiees": seances_publiees,
        "examens_publies": examens_publies,
        "justificatifs_en_attente": justificatifs_en_attente,
    }


@router.get("/")
def accueil(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    dernieres = (db.query(Notification).filter_by(destinataire_id=user.id)
                 .order_by(Notification.date.desc()).limit(5).all())
    recommandations = []
    if user.profil == "A1" and user.groupe:
        module_ids = [module.id for module in user.groupe.modules]
        if module_ids:
            versions = (db.query(RessourceVersion)
                        .join(Ressource, Ressource.id == RessourceVersion.ressource_id)
                        .filter(Ressource.module_id.in_(module_ids))
                        .order_by(RessourceVersion.date.desc(), RessourceVersion.id.desc())
                        .all())
            ressources_vues = set()
            for version in versions:
                if version.ressource_id in ressources_vues:
                    continue
                ressources_vues.add(version.ressource_id)
                recommandations.append({
                    "ressource": version.ressource,
                    "version": version,
                    "module": version.ressource.module,
                })
                if len(recommandations) == 4:
                    break
    return render(
        request, "accueil.html", user, db,
        texte=ACCUEIL[user.profil], dernieres=dernieres,
        indicateurs=indicateurs_gestion(db, user),
        recommandations=recommandations,
    )
