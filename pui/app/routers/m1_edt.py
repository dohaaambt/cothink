"""M1 - Emploi du temps (E-01 à E-06, W1) + mock R13 (E-03)."""
import os
from datetime import date as Date, timedelta
import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..conflict_pilot import conflits_edt, erreurs_salle, generer_propositions
from ..deps import get_current_user, require_role
from ..m1_calendrier import charger_calendrier, dates_seance, periode_examens
from ..models import Examen, Groupe, JournalAction, Module, Salle, Seance, SeanceDatee, Utilisateur
from ..services import journaliser, notifier
from ..templating import render
from .m3_absences_ens import annulations_a_venir

router = APIRouter(tags=["M1 Emploi du temps"])
JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi"]
CRENEAUX = ["08:00-09:30", "09:40-11:10", "11:20-12:50", "13:00-14:30", "14:40-16:10"]
TYPES = ["CM", "TD", "TP"]
SEMESTRE = charger_calendrier()["semestre_actif"]
R13_URL = os.getenv("R13_URL")  # vide = mock appelé en interne ; sinon appel HTTP (mode dégradé si échec)


# ---------- Mock R13 (API simulée de disponibilité des salles) ----------
@router.get("/r13/salles/{code}/disponibilite", tags=["Mock R13"])
def r13_disponibilite(code: str, jour: str, creneau: str, db: Session = Depends(get_db)):
    salle = db.query(Salle).filter_by(code=code).first()
    if not salle:
        raise HTTPException(404, "Salle inconnue")
    dispo = salle.statut != "maintenance"
    return {"code": code, "disponible": dispo, "motif": None if dispo else "maintenance"}


def verifier_r13(db, salle, jour, creneau):
    """Retourne le JSON de R13, ou None si R13 ne répond pas (mode dégradé)."""
    try:
        if R13_URL:
            r = httpx.get(f"{R13_URL}/r13/salles/{salle.code}/disponibilite",
                          params={"jour": jour, "creneau": creneau}, timeout=2)
            r.raise_for_status()
            return r.json()
        return r13_disponibilite(salle.code, jour, creneau, db)
    except Exception:
        return None


# ---------- Règles métier ----------
def detecter_conflits(db, enseignant_id, salle_id, groupe_id, jour, creneau,
                      exclude_seance_id=None, semestre=SEMESTRE):
    """E-02 : message précis nommant la ressource en conflit."""
    msgs = []
    seances = db.query(Seance).filter_by(jour=jour, creneau=creneau, semestre=semestre)
    if exclude_seance_id is not None:
        seances = seances.filter(Seance.id != exclude_seance_id)
    for s in seances:
        quand = f"le {jour} de {creneau} ({s.module.intitule} {s.type})"
        if s.enseignant_id == enseignant_id:
            msgs.append(f"Conflit enseignant : {s.enseignant.nom} est déjà occupé {quand}.")
        if s.salle_id == salle_id:
            msgs.append(f"Conflit salle : la salle {s.salle.code} est déjà occupée {quand}.")
        if s.groupe_id == groupe_id:
            msgs.append(f"Conflit groupe : le groupe {s.groupe.nom} a déjà cours {quand}.")
    return msgs

def seances_visibles(db, user):
    q = db.query(Seance)

    if user.profil == "N1":
        q = q.join(Module).filter(Module.departement_id == user.departement_id)
    else:
        q = q.filter(Seance.statut != "brouillon")
        if user.profil == "A1":
            q = q.filter(Seance.groupe_id == user.groupe_id)
        elif user.profil == "A2":
            q = q.filter(Seance.enseignant_id == user.id)
    return sorted(q.all(), key=lambda s: (JOURS.index(s.jour), s.creneau))


def compter_creneaux_occupes(seances, semestre: str) -> int:
    return len({
        (seance.jour, seance.creneau)
        for seance in seances
        if seance.semestre == semestre
        and seance.jour in JOURS
        and seance.creneau in CRENEAUX
    })


def examens_visibles(db, user):
    q = db.query(Examen).filter(Examen.semestre == SEMESTRE)
    if user.profil == "N1":
        q = q.join(Module).filter(Module.departement_id == user.departement_id)
    else:
        q = q.filter(Examen.statut == "publie")
        if user.profil == "A1":
            q = q.filter(Examen.groupe_id == user.groupe_id)
        elif user.profil == "A2":
            q = q.filter(Examen.enseignant_id == user.id)
    return q.order_by(Examen.date, Examen.creneau).all()


def _erreurs_examen(examen, examens, occurrences, periode):
    debut, fin = periode
    erreurs = []
    if not debut <= examen.date <= fin:
        erreurs.append(f"La date doit être comprise entre {debut:%d/%m/%Y} et {fin:%d/%m/%Y}.")
    erreurs.extend(erreurs_salle(examen, examen.salle))
    for autre in examens:
        if (autre.id == examen.id or autre.semestre != examen.semestre
                or autre.date != examen.date or autre.creneau != examen.creneau):
            continue
        if autre.enseignant_id == examen.enseignant_id:
            erreurs.append(f"Conflit enseignant : {autre.enseignant.nom} a déjà un examen à ce créneau.")
        if autre.salle_id == examen.salle_id:
            erreurs.append(f"Conflit salle : {autre.salle.code} est déjà occupée à ce créneau.")
        if autre.groupe_id == examen.groupe_id:
            erreurs.append(f"Conflit groupe : {autre.groupe.nom} a déjà un examen à ce créneau.")
    for occurrence in occurrences:
        if (occurrence.statut == "annulee" or occurrence.date != examen.date
                or occurrence.creneau != examen.creneau):
            continue
        seance = occurrence.seance
        if seance.enseignant_id == examen.enseignant_id:
            erreurs.append(f"Conflit enseignant : {seance.enseignant.nom} a cours à ce créneau.")
        if seance.salle_id == examen.salle_id:
            erreurs.append(f"Conflit salle : {seance.salle.code} a cours à ce créneau.")
        if seance.groupe_id == examen.groupe_id:
            erreurs.append(f"Conflit groupe : {seance.groupe.nom} a cours à ce créneau.")
    return erreurs


def erreurs_examen(db, examen):
    examens = db.query(Examen).filter_by(semestre=examen.semestre).all()
    occurrences = (db.query(SeanceDatee).join(Seance)
                   .filter(Seance.semestre == examen.semestre).all())
    return _erreurs_examen(examen, examens, occurrences, periode_examens(examen.semestre))


def proposer_dates_examen(db, examen):
    debut, fin = periode_examens(examen.semestre)
    examens = db.query(Examen).filter_by(semestre=examen.semestre).all()
    occurrences = (db.query(SeanceDatee).join(Seance)
                   .filter(Seance.semestre == examen.semestre).all())
    salles = db.query(Salle).filter(Salle.statut != "maintenance").order_by(Salle.code).all()
    propositions = []
    jour = debut
    while jour <= fin:
        for creneau in CRENEAUX:
            for salle in salles:
                essai = Examen(
                    module_id=examen.module_id, module=examen.module, type=examen.type,
                    groupe_id=examen.groupe_id, groupe=examen.groupe,
                    enseignant_id=examen.enseignant_id, enseignant=examen.enseignant,
                    salle_id=salle.id, salle=salle, date=jour, creneau=creneau,
                    semestre=examen.semestre,
                )
                if _erreurs_examen(essai, examens, occurrences, (debut, fin)):
                    continue
                changements = int(jour != examen.date) + int(creneau != examen.creneau)
                changements += int(salle.id != examen.salle_id)
                propositions.append((changements, jour, creneau, salle))
        jour += timedelta(days=1)
    propositions.sort(key=lambda p: (p[0], p[1], CRENEAUX.index(p[2]), p[3].code))
    return [
        {"changements": changements, "date": jour, "creneau": creneau, "salle": salle.code,
         "salle_id": salle.id}
        for changements, jour, creneau, salle in propositions[:3]
    ]


def _page(request, user, db, erreurs=None, status=200, propositions=None, nouvelle=None,
          propositions_examens=None, nouvel_examen=None):
    seances = seances_visibles(db, user)
    examens = examens_visibles(db, user)
    grille = {}
    for s in seances:
        grille.setdefault(f"{s.jour}|{s.creneau}", []).append(s)
    creneaux_occupes = compter_creneaux_occupes(seances, SEMESTRE)
    ctx = dict(seances=seances, grille=grille, annulees=annulations_a_venir(db, [s.id for s in seances]), jours=JOURS, creneaux=CRENEAUX, erreurs=erreurs,
               semestre=SEMESTRE, examens=examens,
               periode_examens=periode_examens(SEMESTRE),
               info=request.query_params.get("info"), types=TYPES,
               creneaux_occupes=creneaux_occupes,
               total_creneaux=len(JOURS) * len(CRENEAUX))
    ctx.update(propositions=propositions, nouvelle=nouvelle,
               propositions_examens=propositions_examens, nouvel_examen=nouvel_examen)
    if user.profil == "N1":
        nb_b = sum(1 for s in seances if s.statut == "brouillon")
        nb_p = len(seances) - nb_b
        pub = (db.query(JournalAction).filter_by(action="publication_edt", objet=f"dept {user.departement_id}")
               .order_by(JournalAction.id.desc()).first())
        date = pub.horodatage.strftime("%d/%m/%Y %H:%M") if pub else None
        publie = nb_p > 0 and nb_b == 0
        ctx.update(
            etapes=[("1. Saisie des séances", "fait" if seances and (nb_b == 0 or publie) else "encours", None),
                    ("2. Validation et publication", "fait" if publie else ("encours" if nb_b else "avenir"), date if publie else None),
                    ("3. Notification des étudiants et enseignants", "fait" if publie else "avenir", date if publie else None)],
            modules=db.query(Module).filter_by(departement_id=user.departement_id).all(),
            groupes=db.query(Groupe).filter_by(departement_id=user.departement_id).all(),
            profs=db.query(Utilisateur).filter_by(profil="A2").order_by(Utilisateur.nom).all(),
            salles=db.query(Salle).order_by(Salle.code).all(), nb_brouillons=nb_b,
            nb_examens_brouillon=sum(1 for e in examens if e.statut == "brouillon"))
    return render(request, "edt.html", user, db, status_code=status, **ctx)


# ---------- Pages et actions ----------
@router.get("/edt")
def edt(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _page(request, user, db)


@router.post("/edt/examens")
def creer_examen(request: Request, module_id: int = Form(...), type: str = Form(...),
                 groupe_id: int = Form(...), enseignant_id: int = Form(...),
                 salle_id: int = Form(...), date_iso: str = Form(..., alias="date"),
                 creneau: str = Form(...), user=Depends(require_role("N1")),
                 db: Session = Depends(get_db)):
    module, groupe = db.get(Module, module_id), db.get(Groupe, groupe_id)
    prof, salle = db.get(Utilisateur, enseignant_id), db.get(Salle, salle_id)
    try:
        date_examen = Date.fromisoformat(date_iso)
    except ValueError:
        return _page(request, user, db, ["Date d'examen invalide."], 400)
    if (not (module and groupe and prof and salle)
            or module.departement_id != user.departement_id
            or groupe not in module.groupes or prof.profil != "A2"
            or type not in TYPES or creneau not in CRENEAUX):
        return _page(request, user, db, ["Données invalides : vérifiez les champs de l'examen."], 400)

    examen = Examen(
        module_id=module.id, module=module, type=type, groupe_id=groupe.id, groupe=groupe,
        enseignant_id=prof.id, enseignant=prof, salle_id=salle.id, salle=salle,
        date=date_examen, creneau=creneau, semestre=SEMESTRE,
    )
    erreurs = erreurs_examen(db, examen)
    if erreurs:
        valeurs = dict(module_id=module.id, type=type, groupe_id=groupe.id,
                       enseignant_id=prof.id, salle_id=salle.id, date=date_iso,
                       creneau=creneau)
        return _page(request, user, db, erreurs, 409,
                     propositions_examens=proposer_dates_examen(db, examen),
                     nouvel_examen=valeurs)
    db.add(examen)
    db.commit()
    journaliser(db, user, "creation_examen", f"{module.intitule} {date_examen:%d/%m/%Y} {creneau}")
    return RedirectResponse("/edt?info=Examen enregistré.", status_code=303)


@router.post("/edt/examens/appliquer")
def appliquer_proposition_examen(request: Request, index: int = Form(...),
                                 module_id: int = Form(...), type: str = Form(...),
                                 groupe_id: int = Form(...), enseignant_id: int = Form(...),
                                 salle_id: int = Form(...), date_iso: str = Form(..., alias="date"),
                                 creneau: str = Form(...), user=Depends(require_role("N1")),
                                 db: Session = Depends(get_db)):
    module, groupe = db.get(Module, module_id), db.get(Groupe, groupe_id)
    prof, salle = db.get(Utilisateur, enseignant_id), db.get(Salle, salle_id)
    try:
        date_examen = Date.fromisoformat(date_iso)
    except ValueError:
        raise HTTPException(400, "Date d'examen invalide.")
    if (not (module and groupe and prof and salle)
            or module.departement_id != user.departement_id
            or groupe not in module.groupes or prof.profil != "A2"
            or type not in TYPES or creneau not in CRENEAUX):
        raise HTTPException(400, "L'examen proposé n'est plus valide.")
    examen = Examen(
        module_id=module.id, module=module, type=type, groupe_id=groupe.id, groupe=groupe,
        enseignant_id=prof.id, enseignant=prof, salle_id=salle.id, salle=salle,
        date=date_examen, creneau=creneau, semestre=SEMESTRE,
    )
    propositions = proposer_dates_examen(db, examen)
    if index < 0 or index >= len(propositions):
        return _page(request, user, db, ["Cette proposition n'est plus disponible."], 409)
    proposition = propositions[index]
    examen.date = proposition["date"]
    examen.creneau = proposition["creneau"]
    examen.salle_id = proposition["salle_id"]
    examen.salle = db.get(Salle, proposition["salle_id"])
    erreurs = erreurs_examen(db, examen)
    if erreurs:
        return _page(request, user, db, erreurs, 409)
    db.add(examen)
    db.commit()
    journaliser(db, user, "creation_examen", f"{module.intitule} {examen.date:%d/%m/%Y} {examen.creneau}")
    return RedirectResponse("/edt?info=Proposition d'examen appliquée.", status_code=303)


@router.post("/edt/examens/{examen_id}/supprimer")
def supprimer_examen(examen_id: int, request: Request, user=Depends(require_role("N1")),
                     db: Session = Depends(get_db)):
    examen = db.get(Examen, examen_id)
    if not examen or examen.module.departement_id != user.departement_id:
        raise HTTPException(404, "Examen introuvable.")
    if examen.statut != "brouillon":
        return _page(request, user, db, ["Examen publié : suppression impossible."], 403)
    db.delete(examen)
    db.commit()
    return RedirectResponse("/edt?info=Examen supprimé.", status_code=303)


@router.post("/edt/examens/publier")
def publier_examens(request: Request, user=Depends(require_role("N1")),
                    db: Session = Depends(get_db)):
    brouillons = (db.query(Examen).join(Module).filter(
        Module.departement_id == user.departement_id,
        Examen.semestre == SEMESTRE, Examen.statut == "brouillon",
    ).all())
    if not brouillons:
        return _page(request, user, db, ["Aucun examen à publier."], 400)
    tous_examens = db.query(Examen).filter_by(semestre=SEMESTRE).all()
    occurrences = (db.query(SeanceDatee).join(Seance)
                   .filter(Seance.semestre == SEMESTRE).all())
    periode = periode_examens(SEMESTRE)
    erreurs = []
    for examen in brouillons:
        erreurs.extend(_erreurs_examen(examen, tous_examens, occurrences, periode))
    if erreurs:
        return _page(request, user, db, erreurs, 409)

    concernes = set()
    for examen in brouillons:
        examen.statut = "publie"
        concernes.add(examen.enseignant_id)
        concernes.update(etudiant.id for etudiant in examen.groupe.etudiants)
    db.commit()
    notifier(db, concernes, f"Les examens du semestre {SEMESTRE} sont publiés.", "/edt")
    journaliser(db, user, "publication_examens", f"dept {user.departement_id}")
    return RedirectResponse(f"/edt?info={len(brouillons)} examen(s) publié(s).", status_code=303)


@router.post("/edt/seances")
def creer_seance(request: Request, module_id: int = Form(...), type: str = Form(...),
                 groupe_id: int = Form(...), enseignant_id: int = Form(...), salle_id: int = Form(...),
                 jour: str = Form(...), creneau: str = Form(...),
                 user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    module, groupe, salle = db.get(Module, module_id), db.get(Groupe, groupe_id), db.get(Salle, salle_id)
    prof = db.get(Utilisateur, enseignant_id)
    if (not (module and groupe and salle and prof) or module.departement_id != user.departement_id
            or groupe not in module.groupes or prof.profil != "A2"
            or jour not in JOURS or creneau not in CRENEAUX or type not in TYPES):
        return _page(request, user, db, ["Données invalides : vérifiez les champs du formulaire."], 400)

    erreurs = detecter_conflits(db, prof.id, salle.id, groupe.id, jour, creneau)
    candidate = Seance(
        id=-1, module_id=module.id, module=module, type=type,
        groupe_id=groupe.id, groupe=groupe, enseignant_id=prof.id, enseignant=prof,
        salle_id=salle.id, salle=salle, jour=jour, creneau=creneau, semestre=SEMESTRE,
    )
    erreurs.extend(erreurs_salle(candidate, salle))
    dispo = verifier_r13(db, salle, jour, creneau)
    info = None
    if dispo is None:
        info = "R13 ne répond pas : disponibilité de la salle non vérifiée (mode dégradé)."
    elif not dispo["disponible"]:
        erreurs.append(f"Salle {salle.code} refusée par R13 : indisponible ({dispo['motif']}).")
    if erreurs:
        propositions = generer_propositions(db, user.departement_id, JOURS, CRENEAUX, candidate)
        nouvelle = dict(module_id=module.id, type=type, groupe_id=groupe.id,
                        enseignant_id=prof.id, salle_id=salle.id, jour=jour, creneau=creneau)
        return _page(request, user, db, erreurs, 409, propositions, nouvelle)

    s = Seance(module_id=module.id, type=type, groupe_id=groupe.id, enseignant_id=prof.id,
               salle_id=salle.id, jour=jour, creneau=creneau, semestre=SEMESTRE)
    db.add(s); db.commit()
    journaliser(db, user, "creation_seance", f"{module.intitule} {type} {jour} {creneau}")
    return RedirectResponse("/edt?info=" + (info or "Séance enregistrée."), status_code=303)


@router.post("/edt/seances/{seance_id}/modifier")
def modifier_seance(seance_id: int, request: Request, jour: str = Form(...),
                    creneau: str = Form(...), user=Depends(require_role("N1")),
                    db: Session = Depends(get_db)):
    seance = db.get(Seance, seance_id)
    if not seance or seance.module.departement_id != user.departement_id:
        raise HTTPException(404, "Séance introuvable.")
    if jour not in JOURS or creneau not in CRENEAUX:
        return _page(request, user, db, ["Jour ou créneau invalide."], 400)
    if jour == seance.jour and creneau == seance.creneau:
        return RedirectResponse("/edt?info=Aucun changement de jour ou de créneau.", status_code=303)

    candidate = Seance(
        id=seance.id, module_id=seance.module_id, module=seance.module, type=seance.type,
        groupe_id=seance.groupe_id, groupe=seance.groupe,
        enseignant_id=seance.enseignant_id, enseignant=seance.enseignant,
        salle_id=seance.salle_id, salle=seance.salle, jour=jour, creneau=creneau,
        semestre=seance.semestre,
    )
    erreurs = detecter_conflits(
        db, seance.enseignant_id, seance.salle_id, seance.groupe_id,
        jour, creneau, exclude_seance_id=seance.id, semestre=seance.semestre)
    erreurs.extend(erreurs_salle(candidate, seance.salle))
    dispo = verifier_r13(db, seance.salle, jour, creneau)
    if dispo is not None and not dispo["disponible"]:
        erreurs.append(f"Salle {seance.salle.code} refusée par R13 : indisponible ({dispo['motif']}).")
    if erreurs:
        return _page(request, user, db, erreurs, 409)

    try:
        dates_futures = {
            date: creneau_date
            for date, creneau_date in dates_seance(candidate, JOURS, CRENEAUX)
            if date >= Date.today()
        }
    except ValueError as exc:
        return _page(request, user, db, [f"Calendrier invalide : {exc}"], 400)

    etait_publiee = seance.statut == "publiee"
    seance.jour, seance.creneau = jour, creneau
    occurrences_futures = (db.query(SeanceDatee)
                           .filter(SeanceDatee.seance_id == seance.id,
                                   SeanceDatee.date >= Date.today()).all())
    for occurrence in occurrences_futures:
        nouveau_creneau = dates_futures.pop(occurrence.date, None)
        if nouveau_creneau is None:
            db.delete(occurrence)
        else:
            occurrence.creneau = nouveau_creneau
    db.add_all(SeanceDatee(seance_id=seance.id, date=date, creneau=creneau_date)
               for date, creneau_date in dates_futures.items())
    db.commit()

    concernes = [seance.enseignant_id, *(etudiant.id for etudiant in seance.groupe.etudiants)]
    if etait_publiee:
        notifier(db, concernes, "Une séance de votre emploi du temps a changé de jour ou de créneau.", "/edt")
    journaliser(db, user, "modification_seance",
                f"séance {seance.id} déplacée au {jour} {creneau}")
    return RedirectResponse("/edt?info=Jour et créneau de la séance mis à jour.", status_code=303)


@router.post("/edt/seances/{seance_id}/supprimer")
def supprimer_seance(seance_id: int, request: Request, user=Depends(require_role("N1")),
                     db: Session = Depends(get_db)):
    s = db.get(Seance, seance_id)
    if not s or s.module.departement_id != user.departement_id:
        raise HTTPException(404, "Séance introuvable.")
    if s.statut != "brouillon":
        return _page(request, user, db, ["Séance publiée : suppression impossible, demandez un rattrapage."], 403)
    db.delete(s); db.commit()
    return RedirectResponse("/edt?info=Séance supprimée.", status_code=303)


@router.post("/edt/publier")
def publier(request: Request, user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    """W1 étape 2-3 : publie les séances en brouillon et notifie."""
    erreurs = conflits_edt(db, user.departement_id)
    if erreurs:
        return _page(request, user, db, erreurs, 409)
    brouillons = (db.query(Seance).join(Module).filter(Module.departement_id == user.departement_id,
                                                        Seance.statut == "brouillon").all())
    if not brouillons:
        return _page(request, user, db, ["Aucune séance à publier."], 400)
    try:
        dates = {s.id: dates_seance(s, JOURS, CRENEAUX) for s in brouillons}
    except ValueError as exc:
        return _page(request, user, db, [f"Calendrier invalide : {exc}"], 400)
    if any(not occurrences for occurrences in dates.values()):
        return _page(request, user, db, ["Aucune date de séance dans la période configurée."], 400)

    concernes = set()
    for s in brouillons:
        dates_existantes = {occurrence.date for occurrence in s.occurrences}
        db.add_all(SeanceDatee(seance_id=s.id, date=jour, creneau=creneau)
                   for jour, creneau in dates[s.id] if jour not in dates_existantes)
        s.statut = "publiee"
        concernes.add(s.enseignant_id)
        concernes.update(e.id for e in s.groupe.etudiants)
    db.commit()
    notifier(db, concernes, f"L'emploi du temps du semestre {SEMESTRE} est publié.", "/edt")
    journaliser(db, user, "publication_edt", f"dept {user.departement_id}")
    return RedirectResponse(f"/edt?info=Emploi du temps publié ({len(brouillons)} séances).", status_code=303)


@router.post("/edt/optimisation")
def optimisation(request: Request, user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    propositions = generer_propositions(db, user.departement_id, JOURS, CRENEAUX)
    return _page(request, user, db, propositions=propositions)


@router.post("/edt/optimisation/appliquer")
def appliquer_optimisation(request: Request, index: int = Form(...),
                           module_id: int | None = Form(None), type: str | None = Form(None),
                           groupe_id: int | None = Form(None), enseignant_id: int | None = Form(None),
                           salle_id: int | None = Form(None), jour: str | None = Form(None),
                           creneau: str | None = Form(None), user=Depends(require_role("N1")),
                           db: Session = Depends(get_db)):
    valeurs_nouvelle = (module_id, type, groupe_id, enseignant_id, salle_id, jour, creneau)
    candidate = None
    if any(valeur is not None for valeur in valeurs_nouvelle):
        if any(valeur is None for valeur in valeurs_nouvelle):
            raise HTTPException(400, "Informations incomplètes pour la séance refusée.")
        module, groupe = db.get(Module, module_id), db.get(Groupe, groupe_id)
        prof, salle = db.get(Utilisateur, enseignant_id), db.get(Salle, salle_id)
        if (not (module and groupe and prof and salle)
                or module.departement_id != user.departement_id
                or groupe not in module.groupes or prof.profil != "A2" or type not in TYPES
                or jour not in JOURS or creneau not in CRENEAUX):
            raise HTTPException(400, "La séance proposée n'est plus valide.")
        candidate = Seance(
            id=-1, module_id=module.id, module=module, type=type,
            groupe_id=groupe.id, groupe=groupe, enseignant_id=prof.id, enseignant=prof,
            salle_id=salle.id, salle=salle, jour=jour, creneau=creneau, semestre=SEMESTRE,
        )
    propositions = generer_propositions(db, user.departement_id, JOURS, CRENEAUX, candidate)
    if index < 0 or index >= len(propositions):
        return _page(request, user, db, ["Cette proposition n'est plus disponible. Relancez les suggestions."],
                     409)
    proposition = propositions[index]
    ids = [p["seance_id"] for p in proposition["placements"] if not p["est_nouvelle"]]
    seances = {s.id: s for s in db.query(Seance).filter(Seance.id.in_(ids)).all()} if ids else {}
    for placement in proposition["placements"]:
        if placement["est_nouvelle"]:
            db.add(Seance(
                module_id=candidate.module_id, type=candidate.type, groupe_id=candidate.groupe_id,
                enseignant_id=candidate.enseignant_id, salle_id=placement["salle_id"],
                jour=placement["jour"], creneau=placement["creneau"], semestre=SEMESTRE,
            ))
        else:
            seance = seances[placement["seance_id"]]
            seance.jour = placement["jour"]
            seance.creneau = placement["creneau"]
            seance.salle_id = placement["salle_id"]
    db.flush()
    erreurs = conflits_edt(db, user.departement_id)
    if erreurs:
        db.rollback()
        return _page(request, user, db, erreurs, 409)
    db.commit()
    journaliser(db, user, "optimisation_edt", f"proposition {index + 1} appliquée")
    return RedirectResponse("/edt?info=Proposition ConflictPilot appliquée.", status_code=303)
