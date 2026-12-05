"""M4 - Centre de notifications : compteur de non-lues et mise à jour sans recharger la page.

L'interface interroge /api/notifications toutes les 5 s (static/notifs.js). Chaque utilisateur ne voit
que ses propres notifications : le filtre par destinataire est appliqué côté serveur.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..deps import get_current_user
from ..models import Notification
from ..templating import render

router = APIRouter(prefix="/notifications", tags=["Notifications"])
api_router = APIRouter(prefix="/api/notifications", tags=["Notifications (API)"])
LIMITE_API = 30


def _mes_notifs(db, user):
    return db.query(Notification).filter_by(destinataire_id=user.id)


@router.get("")
def liste(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    notifs = _mes_notifs(db, user).order_by(Notification.date.desc(), Notification.id.desc()).all()
    return render(request, "notifications.html", user, db, notifs=notifs)


@router.post("/lues")
def tout_lire(user=Depends(get_current_user), db: Session = Depends(get_db)):
    _mes_notifs(db, user).filter_by(lue=False).update({"lue": True})
    db.commit()
    return RedirectResponse("/notifications", status_code=303)


# ---------- API JSON (interrogée par le navigateur) ----------
@api_router.get("")
def api_liste(user=Depends(get_current_user), db: Session = Depends(get_db)):
    q = _mes_notifs(db, user)
    nb = q.filter_by(lue=False).count()
    dernieres = q.order_by(Notification.id.desc()).limit(LIMITE_API).all()
    return {"non_lues": nb,
            "notifications": [{"id": n.id, "message": n.message, "lien": n.lien, "lue": n.lue,
                               "date": n.date.strftime("%d/%m/%Y %H:%M")} for n in dernieres]}


@api_router.post("/lues")
def api_tout_lire(user=Depends(get_current_user), db: Session = Depends(get_db)):
    _mes_notifs(db, user).filter_by(lue=False).update({"lue": True})
    db.commit()
    return {"non_lues": 0}


@api_router.post("/{notif_id}/lue")
def api_lire(notif_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    n = _mes_notifs(db, user).filter_by(id=notif_id).first()
    if not n:  # inexistante ou destinée à quelqu'un d'autre : même réponse
        raise HTTPException(404, "Notification introuvable.")
    n.lue = True
    db.commit()
    return {"non_lues": _mes_notifs(db, user).filter_by(lue=False).count()}
