"""M2 - Présences et absences (P-01 à P-05, P-08, W2)."""
import base64, io, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import qrcode
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..config import SECRET_KEY, UPLOAD_DIR, PUBLIC_URL
from ..database import get_db
from ..deps import get_current_user, require_role
from ..models import Departement, Justificatif, Notification, Presence, Seance, Utilisateur
from ..services import journaliser, notifier
from ..templating import render
from .progres import AbsenceIn, recevoir_absence

router = APIRouter(prefix="/presences", tags=["M2 Présences"])
QR_SECONDES = 20
EXT_JUSTIF = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_JUSTIF_MO = 5


# ---------- Calculs (P-04, P-05) ----------
def taux_absenteisme(db, etudiant_id, module_id, sauf_seance=None) -> float:
    """% de séances appelées du module où l'étudiant est absent NON justifié."""
    q = (db.query(Presence).join(Seance, Presence.seance_id == Seance.id)
         .filter(Presence.etudiant_id == etudiant_id, Seance.module_id == module_id))
    if sauf_seance:
        q = q.filter(Presence.seance_id != sauf_seance)
    lignes = q.all()
    if not lignes:
        return 0.0
    abs_ = sum(1 for p in lignes if p.statut == "absent" and p.justification != "justifiee")
    return round(100 * abs_ / len(lignes), 1)


def n1_du_departement(db, dept_id):
    return db.query(Utilisateur).filter_by(profil="N1", departement_id=dept_id).all()


SEUIL_PAR_DEFAUT = 5


def nb_absences(db, etudiant_id, module_id, sauf_seance=None) -> int:
    """Nombre d'absences NON justifiées de l'étudiant dans le module (CDC M2)."""
    q = (db.query(Presence).join(Seance, Presence.seance_id == Seance.id)
         .filter(Presence.etudiant_id == etudiant_id, Seance.module_id == module_id,
                 Presence.statut == "absent", Presence.justification != "justifiee"))
    if sauf_seance:
        q = q.filter(Presence.seance_id != sauf_seance)
    return q.count()


def seuil_du_module(db, module) -> int:
    """Seuil d'absences fixé par le chef de département (5 par défaut)."""
    dep = db.get(Departement, module.departement_id) if module.departement_id else None
    return dep.seuil_absences if dep and dep.seuil_absences else SEUIL_PAR_DEFAUT


def _notifier_une_fois(db, destinataires, message, lien):
    for d in destinataires:
        if not db.query(Notification).filter_by(destinataire_id=d.id, message=message).first():
            notifier(db, d, message, lien)


def alerter_si_seuil_franchi(db, seance, etudiant):
    """CDC M2 : préavis à l'étudiant à la 5e absence (le seuil), alerte du chef à la 6e."""
    m = seance.module
    seuil = seuil_du_module(db, m)
    avant = nb_absences(db, etudiant.id, m.id, sauf_seance=seance.id)
    apres = nb_absences(db, etudiant.id, m.id)
    if avant < seuil <= apres:
        _notifier_une_fois(db, [etudiant],
                           f"Préavis d'exclusion : {seuil} absence(s) non justifiée(s) en {m.intitule}.",
                           "/presences")
    if avant <= seuil < apres:
        _notifier_une_fois(db, n1_du_departement(db, m.departement_id),
                           f"Alerte : {etudiant.nom} a dépassé le seuil d'absence en {m.intitule} "
                           f"({apres} absences, seuil {seuil}).", "/presences")


def depassements(db, modules):
    """Étudiants au-dessus du seuil (6e absence et plus) : (étudiant, module, nb, seuil)."""
    res = []
    for m in modules:
        seuil = seuil_du_module(db, m)
        for g in m.groupes:
            for e in g.etudiants:
                n = nb_absences(db, e.id, m.id)
                if n > seuil:
                    res.append((e, m, n, seuil))
    return res


# ---------- Jeton QR à durée limitée (P-02) ----------
def creer_token_qr(seance_id: int, secondes: int = QR_SECONDES) -> str:
    exp = datetime.now(timezone.utc) + timedelta(seconds=secondes)
    return jwt.encode({"seance": seance_id, "typ": "qr", "exp": exp}, SECRET_KEY, "HS256")


def _seance_du_prof(db, user, seance_id) -> Seance:
    s = db.get(Seance, seance_id)
    if not s:
        raise HTTPException(404, "Séance introuvable.")
    if s.enseignant_id != user.id:
        raise HTTPException(403, "Ce n'est pas votre séance.")
    if s.statut == "brouillon":
        raise HTTPException(403, "L'emploi du temps n'est pas encore publié.")
    maintenant = datetime.now()  # M3 : l'appel est ouvert (sert à détecter l'enseignant absent présumé)
    if not s.appel_ouvert_le or s.appel_ouvert_le.date() != maintenant.date():
        s.appel_ouvert_le = maintenant
        db.commit()
    return s


def _enregistrer(db, seance_id, etudiant_id, statut, mode):
    p = db.query(Presence).filter_by(seance_id=seance_id, etudiant_id=etudiant_id).first()
    if not p:
        p = Presence(seance_id=seance_id, etudiant_id=etudiant_id)
        db.add(p)
    p.statut, p.horodatage = statut, datetime.now()
    p.mode = mode if not (p.mode == "QR" and statut == "present") else "QR"
    return p


# ---------- Page principale (selon le profil) ----------
@router.get("")
def page(request: Request, user=Depends(require_role("A1", "A2", "N1", "N2", "N3")),
         db: Session = Depends(get_db)):
    ctx = dict(info=request.query_params.get("info"), peut_valider=user.profil == "N1")
    if user.profil == "A1":
        modules = user.groupe.modules if user.groupe else []
        ctx["stats"] = [(m, nb_absences(db, user.id, m.id), seuil_du_module(db, m)) for m in modules]
        absences = (db.query(Presence).filter(Presence.etudiant_id == user.id, Presence.statut == "absent")
                    .order_by(Presence.id.desc()).all())
        ctx["absences"] = [(p, db.query(Justificatif).filter_by(presence_id=p.id)
                            .order_by(Justificatif.id.desc()).first()) for p in absences]
    elif user.profil == "A2":
        ctx["mes_seances"] = db.query(Seance).filter(Seance.enseignant_id == user.id,
                                                      Seance.statut != "brouillon").all()
    else:
        from ..models import Module
        mq = db.query(Module)
        if user.profil == "N1":
            mq = mq.filter_by(departement_id=user.departement_id)
        modules = mq.all()
        ids = {m.id for m in modules}
        en_attente = [j for j in db.query(Justificatif).filter_by(statut="en_attente").all()
                      if j.presence.seance.module_id in ids]
        ctx.update(en_attente=en_attente, depasses=depassements(db, modules))
    return render(request, "presences.html", user, db, **ctx)


# ---------- Appel web (P-01) ----------
@router.get("/appel/{seance_id}")
def appel(seance_id: int, request: Request, user=Depends(require_role("A2")), db: Session = Depends(get_db)):
    s = _seance_du_prof(db, user, seance_id)
    existantes = {p.etudiant_id: p for p in db.query(Presence).filter_by(seance_id=s.id)}
    par_qr = any(p.mode == "QR" for p in existantes.values())
    lignes = []
    for e in sorted(s.groupe.etudiants, key=lambda e: e.nom):
        p = existantes.get(e.id)
        present = (p.statut == "present") if p else (not par_qr)  # appel QR : non scanné = absent
        lignes.append((e, present, p.mode if p else None))
    return render(request, "appel.html", user, db, seance=s, lignes=lignes)


@router.post("/appel/{seance_id}")
def enregistrer_appel(seance_id: int, present: list[int] = Form([]), user=Depends(require_role("A2")),
                      db: Session = Depends(get_db)):
    s = _seance_du_prof(db, user, seance_id)
    absents = []
    for e in s.groupe.etudiants:
        ok = e.id in present
        _enregistrer(db, s.id, e.id, "present" if ok else "absent", "web")
        if not ok:
            absents.append(e)
    db.commit()
    for e in absents:
        alerter_si_seuil_franchi(db, s, e)
    journaliser(db, user, "appel", f"séance {s.id} : {len(absents)} absent(s)")
    return RedirectResponse(f"/presences?info=Appel enregistré : {len(absents)} absent(s).", status_code=303)


# ---------- Appel par QR Code (P-02) ----------
@router.get("/appel/{seance_id}/qr")
def afficher_qr(seance_id: int, request: Request, user=Depends(require_role("A2")), db: Session = Depends(get_db)):
    s = _seance_du_prof(db, user, seance_id)
    base = PUBLIC_URL or str(request.base_url).rstrip("/")
    lien = f"{base}/presences/scan?token={creer_token_qr(s.id)}"
    img = qrcode.make(lien)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    nb = db.query(Presence).filter_by(seance_id=s.id, mode="QR", statut="present").count()
    return render(request, "qr.html", user, db, seance=s, nb_scans=nb, secondes=QR_SECONDES, lien=lien,
                  image=base64.b64encode(buf.getvalue()).decode())


@router.get("/scan")
def scanner(token: str, request: Request, user=Depends(require_role("A1")), db: Session = Depends(get_db)):
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        assert data.get("typ") == "qr"
    except jwt.ExpiredSignatureError:
        raise HTTPException(400, "Ce QR Code a expiré. Demandez à l'enseignant d'en afficher un nouveau.")
    except Exception:
        raise HTTPException(400, "QR Code invalide.")
    s = db.get(Seance, data["seance"])
    if not s or s.statut == "brouillon":
        raise HTTPException(404, "Séance introuvable.")
    if user.groupe_id != s.groupe_id:
        raise HTTPException(403, "Votre groupe n'est pas concerné par cette séance : présence refusée.")
    _enregistrer(db, s.id, user.id, "present", "QR")
    db.commit()
    return render(request, "scan_ok.html", user, db, seance=s)


# ---------- Justificatifs (P-03, W2) ----------
@router.post("/absence/{presence_id}/justificatif")
async def deposer_justificatif(presence_id: int, fichier: UploadFile = File(...),
                               user=Depends(require_role("A1")), db: Session = Depends(get_db)):
    p = db.get(Presence, presence_id)
    if not p or p.etudiant_id != user.id or p.statut != "absent":
        raise HTTPException(404, "Absence introuvable.")
    if db.query(Justificatif).filter(Justificatif.presence_id == p.id,
                                     Justificatif.statut.in_(["en_attente", "accepte"])).first():
        raise HTTPException(400, "Un justificatif est déjà déposé pour cette absence.")
    ext = Path(fichier.filename or "").suffix.lower()
    if ext not in EXT_JUSTIF:
        raise HTTPException(400, "Format refusé : envoyez un PDF ou une photo (JPG, PNG).")
    donnees = await fichier.read(MAX_JUSTIF_MO * 1024 * 1024 + 1)
    if len(donnees) > MAX_JUSTIF_MO * 1024 * 1024:
        raise HTTPException(413, f"Fichier trop volumineux (maximum {MAX_JUSTIF_MO} Mo).")
    dossier = UPLOAD_DIR / "justificatifs"; dossier.mkdir(parents=True, exist_ok=True)
    nom = f"{uuid.uuid4().hex}{ext}"; (dossier / nom).write_bytes(donnees)
    db.add(Justificatif(presence_id=p.id, fichier=f"justificatifs/{nom}")); db.commit()
    m = p.seance.module
    notifier(db, n1_du_departement(db, m.departement_id),
             f"Nouveau justificatif de {user.nom} ({m.intitule}).", "/presences")
    journaliser(db, user, "depot_justificatif", f"présence {p.id}")
    return RedirectResponse("/presences?info=Justificatif reçu. Il sera examiné par le département.", status_code=303)


@router.get("/justificatif/{justif_id}/fichier")
def fichier_justificatif(justif_id: int, user=Depends(require_role("A1", "N1", "N2", "N3")),
                         db: Session = Depends(get_db)):
    j = db.get(Justificatif, justif_id)
    if not j:
        raise HTTPException(404, "Fichier introuvable.")
    dept = j.presence.seance.module.departement_id
    ok = ((user.profil == "A1" and j.presence.etudiant_id == user.id) or user.profil in ("N2", "N3")
          or (user.profil == "N1" and user.departement_id == dept))
    if not ok:
        raise HTTPException(403, "Accès refusé à ce justificatif.")
    return FileResponse(UPLOAD_DIR / j.fichier)


@router.post("/justificatif/{justif_id}/decision")
def decider(justif_id: int, decision: str = Form(...), motif: str = Form(""),
            user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    j = db.get(Justificatif, justif_id)
    if not j or j.presence.seance.module.departement_id != user.departement_id:
        raise HTTPException(404, "Justificatif introuvable.")
    if j.statut != "en_attente" or decision not in ("accepte", "refuse"):
        raise HTTPException(400, "Décision impossible pour ce justificatif.")
    if decision == "refuse" and not motif.strip():
        raise HTTPException(400, "Un motif est obligatoire pour refuser un justificatif.")
    j.statut, j.motif, j.validateur_id = decision, motif.strip() or None, user.id
    j.presence.justification = "justifiee" if decision == "accepte" else "non_justifiee"
    db.commit()
    m = j.presence.seance.module
    texte = "accepté" if decision == "accepte" else f"refusé ({j.motif})"
    notifier(db, j.presence.etudiant_id, f"Votre justificatif ({m.intitule}) a été {texte}.", "/presences")
    journaliser(db, user, f"justificatif_{decision}", f"justificatif {j.id}")
    return RedirectResponse(f"/presences?info=Justificatif {'accepté' if decision == 'accepte' else 'refusé'}.", status_code=303)


# ---------- Transmission à PROGRES (bonus P-08) ----------
@router.post("/progres/envoyer")
def envoyer_progres(user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    nouveaux = doublons = 0
    for p in db.query(Presence).filter_by(statut="absent").all():
        if p.seance.module.departement_id != user.departement_id:
            continue
        r = recevoir_absence(AbsenceIn(seance_id=p.seance_id, etudiant_id=p.etudiant_id))
        nouveaux += r["statut"] == "reçu"; doublons += r["statut"] != "reçu"
    journaliser(db, user, "envoi_progres", f"{nouveaux} nouveau(x)")
    return RedirectResponse(f"/presences?info=PROGRES : {nouveaux} absence(s) transmise(s), {doublons} déjà reçue(s).", status_code=303)
