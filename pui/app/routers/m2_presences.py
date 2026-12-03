"""Module réservé à la personne 3 (M2) : remplacez cette page par votre module."""
from fastapi import APIRouter, Depends, Request
from ..deps import get_current_user
from ..templating import render

router = APIRouter(tags=["Présences et absences"])


@router.get("/presences")
def page(request: Request, user=Depends(get_current_user)):
    return render(request, "en_construction.html", user, titre="Présences et absences", qui="la personne 3 (M2)")
