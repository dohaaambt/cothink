"""Dépendances d'authentification et de droits (contrôle CÔTÉ SERVEUR)."""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from .database import get_db
from .models import Utilisateur
from .security import decode_token


class NotAuthenticated(Exception):
    pass


def get_current_user(request: Request, db: Session = Depends(get_db)) -> Utilisateur:
    token = request.cookies.get("access_token")
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
    data = decode_token(token) if token else None
    user = db.get(Utilisateur, int(data["sub"])) if data else None
    if not user:
        raise NotAuthenticated()
    return user


def require_role(*profils: str):
    """Usage : user = Depends(require_role("N1", "A2"))"""
    def verifier(user: Utilisateur = Depends(get_current_user)) -> Utilisateur:
        if user.profil not in profils:
            raise HTTPException(403, "Votre profil n'a pas accès à cette action.")
        return user
    return verifier
