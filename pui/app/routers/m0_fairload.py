"""M0 FairLoad : analyse et propositions de répartition de la charge enseignante."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_role
from ..fairload import calculer_charges, proposer_repartitions
from ..m1_calendrier import charger_calendrier
from ..models import Departement, Seance, Utilisateur
from ..services import journaliser
from ..templating import render

router = APIRouter(tags=["M0 FairLoad"])
SEMESTRE = charger_calendrier()["semestre_actif"]


def departements_accessibles(db: Session, user: Utilisateur) -> list[Departement]:
    requete = db.query(Departement)
    if user.profil == "N1":
        requete = requete.filter(Departement.id == user.departement_id)
    elif user.profil == "N2":
        requete = requete.filter(Departement.faculte_id == user.faculte_id)
    return requete.order_by(Departement.nom).all()


def page_fairload(request: Request, user: Utilisateur, db: Session,
                  departement_id: int | None = None, erreur: str | None = None):
    departements = departements_accessibles(db, user)
    if not departements:
        raise HTTPException(404, "Aucun département accessible pour ce profil.")
    ids_accessibles = {departement.id for departement in departements}
    if user.profil == "N1":
        departement_id = user.departement_id
    elif departement_id is None:
        departement_id = departements[0].id
    if departement_id not in ids_accessibles:
        raise HTTPException(403, "Ce département ne vous est pas accessible.")

    departement = db.get(Departement, departement_id)
    charges = calculer_charges(db, departement_id, SEMESTRE)
    suggestions = proposer_repartitions(db, departement_id, SEMESTRE)
    return render(
        request, "fairload.html", user, db, departement=departement,
        departements=departements, charges=charges, suggestions=suggestions,
        semestre=SEMESTRE, erreur=erreur, peut_appliquer=user.profil == "N1",
        info=request.query_params.get("info"),
    )


@router.get("/fairload")
def fairload(request: Request, departement_id: int | None = None,
             user=Depends(require_role("N1", "N2", "N3")), db: Session = Depends(get_db)):
    return page_fairload(request, user, db, departement_id)


@router.post("/fairload/appliquer")
def appliquer_repartition(request: Request, seance_id: int = Form(...),
                          enseignant_id: int = Form(...),
                          user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    seance = db.get(Seance, seance_id)
    enseignant = db.get(Utilisateur, enseignant_id)
    if (not seance or seance.module.departement_id != user.departement_id
            or not enseignant or enseignant.profil != "A2"
            or enseignant.departement_id != user.departement_id):
        raise HTTPException(404, "Séance ou enseignant introuvable dans votre département.")
    if seance.statut != "brouillon":
        return page_fairload(request, user, db, erreur="La séance est publiée et ne peut pas être réaffectée.")

    suggestion_valide = any(
        proposition["seance"].id == seance.id
        and proposition["enseignant_cible"].id == enseignant.id
        for proposition in proposer_repartitions(db, user.departement_id, SEMESTRE)
    )
    if not suggestion_valide:
        return page_fairload(
            request, user, db,
            erreur="Cette proposition n'est plus équilibrante ou l'enseignant est désormais occupé.",
        )

    seance.enseignant_id = enseignant.id
    db.commit()
    journaliser(db, user, "repartition_fairload",
                f"séance {seance.id} réaffectée à {enseignant.nom}")
    return RedirectResponse("/fairload?info=Répartition enregistrée.", status_code=303)
