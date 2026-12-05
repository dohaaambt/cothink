"""M3 - Ressources pédagogiques (R-01 à R-04)."""
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..config import MAX_UPLOAD_MB, UPLOAD_DIR
from ..database import get_db
from ..deps import require_role
from ..models import Module, Ressource, RessourceVersion
from ..permissions import peut_deposer, peut_voir_module
from ..services import journaliser, notifier
from ..templating import render

router = APIRouter(prefix="/ressources", tags=["M3 Ressources"])
ACCES = require_role("A1", "A2", "N1", "N2", "N3")

EXTENSIONS = {
    "cours": {".pdf", ".ppt", ".pptx", ".mp4"},
    "td": {".pdf", ".doc", ".docx"},
    "annale": {".pdf"},
    "bibliographie": {".pdf", ".docx", ".txt"},
}


def _module_visible(db, user, module_id) -> Module:
    module = db.get(Module, module_id)
    if not module:
        raise HTTPException(404, "Module introuvable.")
    if not peut_voir_module(user, module):
        raise HTTPException(403, "Accès refusé : vous n'êtes pas inscrit à ce module.")
    return module


@router.get("")
def arborescence(request: Request, user=Depends(ACCES), db: Session = Depends(get_db)):
    """Spécialité > niveau > module, limité aux modules accessibles (R-02)."""
    arbre = {}
    for m in db.query(Module).order_by(Module.specialite, Module.niveau, Module.intitule):
        if peut_voir_module(user, m):
            arbre.setdefault(m.specialite, {}).setdefault(m.niveau, []).append(m)
    return render(request, "ressources.html", user, db, arbre=arbre)


@router.get("/module/{module_id}")
def page_module(module_id: int, request: Request, user=Depends(ACCES), db: Session = Depends(get_db)):
    module = _module_visible(db, user, module_id)
    ressources = (db.query(Ressource).filter_by(module_id=module.id)
                  .order_by(Ressource.id.desc()).all())
    return render(request, "module_ressources.html", user, db, module=module,
                  ressources=ressources, peut_deposer=peut_deposer(user, module),
                  types=list(EXTENSIONS), max_mo=MAX_UPLOAD_MB)


@router.post("/module/{module_id}/deposer")
async def deposer(module_id: int, titre: str = Form(""), type: str = Form("cours"),
                  ressource_id: int | None = Form(None), fichier: UploadFile = File(...),
                  user=Depends(ACCES), db: Session = Depends(get_db)):
    module = _module_visible(db, user, module_id)
    if not peut_deposer(user, module):
        raise HTTPException(403, "Seul l'enseignant du module peut déposer des ressources.")

    ext = Path(fichier.filename or "").suffix.lower()
    res = None
    if ressource_id:  # nouvelle version d'une ressource existante
        res = db.get(Ressource, ressource_id)
        if not res or res.module_id != module.id:
            raise HTTPException(404, "Ressource introuvable.")
        type = res.type
    if type not in EXTENSIONS:
        raise HTTPException(400, "Type de ressource inconnu.")
    if ext not in EXTENSIONS[type]:
        raise HTTPException(400, f"Format {ext or 'inconnu'} refusé pour « {type} » "
                                 f"(autorisés : {', '.join(sorted(EXTENSIONS[type]))}).")
    donnees = await fichier.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(donnees) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Fichier trop volumineux (maximum {MAX_UPLOAD_MB} Mo).")

    if not res:
        if not titre.strip():
            raise HTTPException(400, "Le titre est obligatoire.")
        res = Ressource(module_id=module.id, titre=titre.strip(), type=type, auteur_id=user.id)
        db.add(res); db.flush()
    numero = (res.versions[0].numero + 1) if res.versions else 1

    dossier = UPLOAD_DIR / str(module.id)
    dossier.mkdir(parents=True, exist_ok=True)
    nom_stocke = f"{uuid.uuid4().hex}{ext}"
    (dossier / nom_stocke).write_bytes(donnees)
    db.add(RessourceVersion(ressource_id=res.id, numero=numero, fichier=f"{module.id}/{nom_stocke}",
                            nom_original=fichier.filename, taille=len(donnees), auteur_id=user.id))
    db.commit()

    journaliser(db, user, "depot_ressource", f"{res.titre} v{numero} (module {module.id})")
    etudiants = [e.id for g in module.groupes for e in g.etudiants]
    notifier(db, etudiants, f"{module.intitule} : « {res.titre} » (version {numero}) est disponible.",
             f"/ressources/module/{module.id}")
    return RedirectResponse(f"/ressources/module/{module.id}", status_code=303)


@router.get("/fichier/{version_id}")
def telecharger(version_id: int, user=Depends(ACCES), db: Session = Depends(get_db)):
    """Droits vérifiés à CHAQUE téléchargement : le lien direct est aussi protégé (R-03)."""
    version = db.get(RessourceVersion, version_id)
    if not version:
        raise HTTPException(404, "Fichier introuvable.")
    _module_visible(db, user, version.ressource.module_id)
    chemin = UPLOAD_DIR / version.fichier
    if not chemin.exists():
        raise HTTPException(404, "Fichier introuvable sur le serveur.")
    return FileResponse(chemin, filename=version.nom_original or chemin.name)
