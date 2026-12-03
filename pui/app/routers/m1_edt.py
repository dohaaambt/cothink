"""Module réservé à la personne 2 (M1) : remplacez cette page par votre module."""
from fastapi import APIRouter, Depends, Request
from ..deps import get_current_user
from ..templating import render

router = APIRouter(tags=["Emploi du temps"])


@router.get("/edt")
def page(request: Request, user=Depends(get_current_user)):
    return render(request, "en_construction.html", user, titre="Emploi du temps", qui="la personne 2 (M1)")
