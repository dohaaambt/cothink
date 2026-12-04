from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Utilisateur
from ..security import create_token, verify_password
from ..services import journaliser
from ..templating import render
from ..config import TOKEN_MINUTES

router = APIRouter(tags=["Authentification"])

COMPTES_DEMO = [("Étudiant (L2 Info)", "etudiant1@pui.dz"), ("Étudiant (autre groupe)", "etudiant61@pui.dz"),
                ("Enseignant", "prof1@pui.dz"), ("Chef de département", "chef.info@pui.dz"),
                ("Doyen", "doyen@pui.dz")]


@router.get("/login")
def page_login(request: Request):
    return render(request, "login.html", comptes=COMPTES_DEMO, suivant=request.query_params.get("next", "/"))


@router.post("/login")
def login(request: Request, email: str = Form(...), mot_de_passe: str = Form(...), suivant: str = Form("/"),
          db: Session = Depends(get_db)):
    user = db.query(Utilisateur).filter_by(email=email.strip().lower()).first()
    if not user or not verify_password(mot_de_passe, user.mot_de_passe):
        return render(request, "login.html", status_code=401, comptes=COMPTES_DEMO,
                      erreur="Email ou mot de passe incorrect.")
    reponse = RedirectResponse(suivant if suivant.startswith("/") and not suivant.startswith("//") else "/", status_code=303)
    reponse.set_cookie("access_token", create_token(user.id, user.profil), httponly=True,
                       samesite="lax", max_age=TOKEN_MINUTES * 60)
    journaliser(db, user, "connexion")
    return reponse


@router.get("/logout")
def logout():
    reponse = RedirectResponse("/login", status_code=303)
    reponse.delete_cookie("access_token")
    return reponse


@router.post("/api/token", tags=["Authentification"])
def api_token(email: str = Form(...), mot_de_passe: str = Form(...), db: Session = Depends(get_db)):
    """Jeton JWT pour l'API (Swagger : bouton Authorize / en-tête Bearer)."""
    from fastapi import HTTPException
    user = db.query(Utilisateur).filter_by(email=email).first()
    if not user or not verify_password(mot_de_passe, user.mot_de_passe):
        raise HTTPException(401, "Identifiants invalides")
    return {"access_token": create_token(user.id, user.profil), "token_type": "bearer"}
