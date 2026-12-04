from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..deps import get_current_user
from ..models import Notification
from ..templating import render

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
def liste(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    notifs = (db.query(Notification).filter_by(destinataire_id=user.id)
              .order_by(Notification.date.desc()).all())
    return render(request, "notifications.html", user, db, notifs=notifs)


@router.post("/lues")
def tout_lire(user=Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter_by(destinataire_id=user.id, lue=False).update({"lue": True})
    db.commit()
    return RedirectResponse("/notifications", status_code=303)
