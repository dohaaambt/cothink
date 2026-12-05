"""Mock PROGRES (P-08, bonus) : réception idempotente des absences."""
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/progres", tags=["Mock PROGRES"])
_RECUES: set[tuple[int, int]] = set()


class AbsenceIn(BaseModel):
    seance_id: int
    etudiant_id: int


@router.post("/absences")
def recevoir_absence(a: AbsenceIn):
    cle = (a.seance_id, a.etudiant_id)
    if cle in _RECUES:
        return {"statut": "doublon ignoré"}
    _RECUES.add(cle)
    return {"statut": "reçu"}


@router.get("/absences")
def lister():
    return [{"seance_id": s, "etudiant_id": e} for s, e in sorted(_RECUES)]
