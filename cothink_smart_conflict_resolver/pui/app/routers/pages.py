from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from ..database import get_db
from ..deps import get_current_user
from ..models import Notification
from ..templating import render

router = APIRouter(tags=["Pages"])

ACCUEIL = {
    "A1": "Consultez votre emploi du temps, vos ressources et votre taux d'absentéisme.",
    "A2": "Faites l'appel, déposez vos ressources et consultez vos cours.",
    "A3": "Consultez l'emploi du temps (support logistique).",
    "N1": "Saisissez et publiez l'emploi du temps, validez les justificatifs.",
    "N2": "Supervisez la faculté et confirmez les exclusions.",
    "N3": "Consultation globale et indicateurs.",
}


@router.get("/")
def accueil(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    dernieres = (db.query(Notification).filter_by(destinataire_id=user.id)
                 .order_by(Notification.date.desc()).limit(5).all())
    return render(request, "accueil.html", user, db, texte=ACCUEIL[user.profil], dernieres=dernieres)
