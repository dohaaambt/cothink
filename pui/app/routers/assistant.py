import unicodedata

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..menu import menu_pour
from ..models import Module, Presence, Ressource
from ..permissions import peut_voir_module
from ..templating import render

router = APIRouter(prefix="/assistant", tags=["Assistant"])


def _normaliser(texte: str) -> str:
    decomposed = unicodedata.normalize("NFD", texte.lower())
    return "".join(caractere for caractere in decomposed
                   if unicodedata.category(caractere) != "Mn")


def _ressources_recentes(user, db):
    modules = [module for module in db.query(Module).all()
               if peut_voir_module(user, module)]
    module_ids = [module.id for module in modules]
    if not module_ids:
        return []

    ressources = db.query(Ressource).filter(Ressource.module_id.in_(module_ids)).all()
    recentes = [{"ressource": ressource, "version": ressource.versions[0]}
                for ressource in ressources if ressource.versions]
    recentes.sort(key=lambda item: (item["version"].date, item["version"].id), reverse=True)
    return recentes[:5]


def _repondre(question: str, user, db):
    texte = _normaliser(question)
    profils_menu = {url for _, url in menu_pour(user.profil)}

    if any(mot in texte for mot in ("emploi du temps", "planning", "horaire", "seance", "examen")):
        return "Votre emploi du temps et les examens accessibles sont dans la rubrique Emploi du temps.", [], "/edt"

    if any(mot in texte for mot in ("absence", "presence", "justificatif")):
        if "/presences" not in profils_menu:
            return "La rubrique Présences n'est pas accessible avec votre profil.", [], None
        if user.profil == "A1":
            nombre = db.query(Presence).filter_by(etudiant_id=user.id, statut="absent").count()
            return (f"{nombre} absence(s) enregistrée(s). Vous pouvez consulter le détail et vos justificatifs "
                    "dans Mes absences."), [], "/presences"
        return "Consultez les présences et justificatifs dans la rubrique Présences.", [], "/presences"

    if any(mot in texte for mot in ("ressource", "document", "support de cours", "cours")):
        if "/ressources" not in profils_menu:
            return "La rubrique Ressources n'est pas accessible avec votre profil.", [], None
        ressources = _ressources_recentes(user, db)
        if not ressources:
            return "Aucune ressource n'est encore disponible dans les modules accessibles à votre profil.", [], "/ressources"
        return "Voici les ressources récemment mises à jour dans vos modules accessibles.", ressources, "/ressources"

    if "notification" in texte or "message" in texte:
        return "Vos messages et alertes sont disponibles dans Notifications.", [], "/notifications"

    return ("Je peux vous aider à trouver votre emploi du temps, vos absences, vos notifications "
            "ou des ressources pédagogiques. Essayez l'une des questions proposées."), [], None


@router.get("")
def page(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return render(request, "assistant.html", user, db)


@router.post("")
def demander(request: Request, question: str = Form(..., min_length=2, max_length=300),
             user=Depends(get_current_user),
             db: Session = Depends(get_db)):
    if not question.strip():
        raise HTTPException(422, "Veuillez saisir une question.")
    reponse, ressources, lien = _repondre(question.strip(), user, db)
    return render(request, "assistant.html", user, db, question=question,
                  reponse=reponse, ressources=ressources, lien=lien)
