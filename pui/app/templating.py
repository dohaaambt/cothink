from pathlib import Path
from fastapi.templating import Jinja2Templates
from .menu import menu_pour
from .models import Notification

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def render(request, nom, user=None, db=None, status_code=200, **ctx):
    """Rendu commun : injecte l'utilisateur, le menu par rôle et le compteur de notifications."""
    nb = 0
    if user and db:
        nb = db.query(Notification).filter_by(destinataire_id=user.id, lue=False).count()
    ctx.update(user=user, menu=menu_pour(user.profil) if user else [], nb_notifs=nb,
               chemin=request.url.path)
    return templates.TemplateResponse(request, nom, ctx, status_code=status_code)
