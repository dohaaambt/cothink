"""Services partagés : P2 et P3 les appellent depuis leurs modules."""
from sqlalchemy.orm import Session
from .models import JournalAction, Notification


def notifier(db: Session, destinataires, message: str, lien: str | None = None):
    """destinataires : un id, un Utilisateur, ou une liste des deux."""
    if not isinstance(destinataires, (list, tuple, set)):
        destinataires = [destinataires]
    for d in destinataires:
        db.add(Notification(destinataire_id=getattr(d, "id", d), message=message, lien=lien))
    db.commit()


def journaliser(db: Session, utilisateur, action: str, objet: str = ""):
    """Journal horodaté des actions de validation (exigence sécurité)."""
    db.add(JournalAction(utilisateur_id=getattr(utilisateur, "id", utilisateur),
                         action=action, objet=objet))
    db.commit()
