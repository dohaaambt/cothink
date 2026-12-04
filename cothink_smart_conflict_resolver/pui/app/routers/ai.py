"""API du Smart Conflict Resolver (suggestions puis validation humaine)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..deps import require_role
from ..models import JournalAction, Module, Salle, Seance
from ..services import journaliser
from ..ai.conflict_resolver import proposer_solutions, verifier_candidat, JOURS, CRENEAUX

router = APIRouter(prefix="/api/ai", tags=["Smart Conflict Resolver"])


def _seance_autorisee(db: Session, seance_id: int, user):
    seance = db.get(Seance, seance_id)
    if not seance or seance.module.departement_id != user.departement_id:
        raise HTTPException(404, "Séance introuvable dans votre département.")
    return seance


@router.get("/seances/{seance_id}/suggestions")
def suggestions(seance_id: int, user=Depends(require_role("N1")),
                db: Session = Depends(get_db)):
    seance = _seance_autorisee(db, seance_id, user)
    if seance.statut != "brouillon":
        raise HTTPException(409, "Seule une séance en brouillon peut être réorganisée.")
    return {"seance_id": seance.id, "module": seance.module.intitule,
            "conflits_actuels": verifier_candidat(db, seance, seance.jour,
                                                   seance.creneau, seance.salle,
                                                   ignorer_seance=True),
            "suggestions": proposer_solutions(db, seance)}


@router.post("/seances/{seance_id}/appliquer")
def appliquer_suggestion(seance_id: int, proposition: dict,
                         user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    """Applique uniquement une proposition revérifiée côté serveur."""
    seance = _seance_autorisee(db, seance_id, user)
    if seance.statut != "brouillon":
        raise HTTPException(409, "La séance n'est plus modifiable.")
    jour, creneau, salle_id = (proposition.get("jour"), proposition.get("creneau"),
                               proposition.get("salle_id"))
    if jour not in JOURS or creneau not in CRENEAUX or not isinstance(salle_id, int):
        raise HTTPException(422, "Proposition invalide.")
    salle = db.get(Salle, salle_id)
    if not salle:
        raise HTTPException(404, "Salle inconnue.")
    erreurs = verifier_candidat(db, seance, jour, creneau, salle)
    if erreurs:
        raise HTTPException(409, {"message": "La proposition n'est plus valide.",
                                  "raisons": erreurs})
    ancien = f"{seance.jour} {seance.creneau}, salle {seance.salle.code}"
    seance.jour, seance.creneau, seance.salle_id = jour, creneau, salle.id
    db.add(JournalAction(utilisateur_id=user.id, action="resolution_conflit_ia",
                         objet=f"Séance {seance.id}: {ancien} -> {jour} {creneau}, salle {salle.code}"))
    db.commit()
    return {"message": "Suggestion appliquée après nouvelle vérification.",
            "seance_id": seance.id, "jour": seance.jour,
            "creneau": seance.creneau, "salle": salle.code}
