"""M1 - Emploi du temps (E-01 à E-06, W1) + mock R13 (E-03)."""
import os
import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..conflict_pilot import conflits_edt, erreurs_salle, generer_propositions
from ..deps import get_current_user, require_role
from ..models import Groupe, JournalAction, Module, Salle, Seance, Utilisateur
from ..services import journaliser, notifier
from ..templating import render
from .m3_absences_ens import annulations_a_venir

router = APIRouter(tags=["M1 Emploi du temps"])
JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi"]
CRENEAUX = ["08:00-09:30", "09:40-11:10", "11:20-12:50", "13:00-14:30", "14:40-16:10"]
TYPES = ["CM", "TD", "TP"]
SEMESTRE = "S1"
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
def detecter_conflits(db, enseignant_id, salle_id, groupe_id, jour, creneau):
    """E-02 : message précis nommant la ressource en conflit."""
    msgs = []
    for s in db.query(Seance).filter_by(jour=jour, creneau=creneau, semestre=SEMESTRE):
        quand = f"le {jour} de {creneau} ({s.module.intitule} {s.type})"
        if s.enseignant_id == enseignant_id:
            msgs.append(f"Conflit enseignant : {s.enseignant.nom} est déjà occupé {quand}.")
        if s.salle_id == salle_id:
            msgs.append(f"Conflit salle : la salle {s.salle.code} est déjà occupée {quand}.")
        if s.groupe_id == groupe_id:
            msgs.append(f"Conflit groupe : le groupe {s.groupe.nom} a déjà cours {quand}.")
    return msgs


def edt_verrouille(db, dept_id) -> bool:
    return db.query(Seance).join(Module).filter(Module.departement_id == dept_id,
                                                 Seance.statut == "publiee").count() > 0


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


def _page(request, user, db, erreurs=None, status=200):
    seances = seances_visibles(db, user)
    grille = {}
    for s in seances:
        grille.setdefault(f"{s.jour}|{s.creneau}", []).append(s)
    ctx = dict(seances=seances, grille=grille, annulees=annulations_a_venir(db, [s.id for s in seances]), jours=JOURS, creneaux=CRENEAUX, erreurs=erreurs,
               info=request.query_params.get("info"), types=TYPES)
    if user.profil == "N1":
        nb_b = sum(1 for s in seances if s.statut == "brouillon")
        nb_p = len(seances) - nb_b
        pub = (db.query(JournalAction).filter_by(action="publication_edt", objet=f"dept {user.departement_id}")
               .order_by(JournalAction.id.desc()).first())
        date = pub.horodatage.strftime("%d/%m/%Y %H:%M") if pub else None
        publie = nb_p > 0 and nb_b == 0
        ctx.update(
            verrouille=edt_verrouille(db, user.departement_id),
            etapes=[("1. Saisie des séances", "fait" if seances and (nb_b == 0 or publie) else "encours", None),
                    ("2. Validation et publication", "fait" if publie else ("encours" if nb_b else "avenir"), date if publie else None),
                    ("3. Notification des étudiants et enseignants", "fait" if publie else "avenir", date if publie else None)],
            modules=db.query(Module).filter_by(departement_id=user.departement_id).all(),
            groupes=db.query(Groupe).filter_by(departement_id=user.departement_id).all(),
            profs=db.query(Utilisateur).filter_by(profil="A2").order_by(Utilisateur.nom).all(),
            salles=db.query(Salle).order_by(Salle.code).all(), nb_brouillons=nb_b)
    return render(request, "edt.html", user, db, status_code=status, **ctx)


# ---------- Pages et actions ----------
@router.get("/edt")
def edt(request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _page(request, user, db)


@router.post("/edt/seances")
def creer_seance(request: Request, module_id: int = Form(...), type: str = Form(...),
                 groupe_id: int = Form(...), enseignant_id: int = Form(...), salle_id: int = Form(...),
                 jour: str = Form(...), creneau: str = Form(...),
                 user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    if edt_verrouille(db, user.departement_id):
        return _page(request, user, db, ["L'emploi du temps est publié et verrouillé : toute modification "
                                         "passe par une demande de rattrapage ou de remplacement."], 403)
    module, groupe, salle = db.get(Module, module_id), db.get(Groupe, groupe_id), db.get(Salle, salle_id)
    prof = db.get(Utilisateur, enseignant_id)
    if (not (module and groupe and salle and prof) or module.departement_id != user.departement_id
            or prof.profil != "A2" or jour not in JOURS or creneau not in CRENEAUX or type not in TYPES):
        return _page(request, user, db, ["Données invalides : vérifiez les champs du formulaire."], 400)

    erreurs = detecter_conflits(db, prof.id, salle.id, groupe.id, jour, creneau)
    candidate = Seance(module=module, type=type, groupe=groupe, enseignant=prof, salle=salle,
                       jour=jour, creneau=creneau, semestre=SEMESTRE)
    erreurs.extend(erreurs_salle(candidate, salle))
    dispo = verifier_r13(db, salle, jour, creneau)
    info = None
    if dispo is None:
        info = "R13 ne répond pas : disponibilité de la salle non vérifiée (mode dégradé)."
    elif not dispo["disponible"]:
        erreurs.append(f"Salle {salle.code} refusée par R13 : indisponible ({dispo['motif']}).")
    if erreurs:
        return _page(request, user, db, erreurs, 409)

    s = Seance(module_id=module.id, type=type, groupe_id=groupe.id, enseignant_id=prof.id,
               salle_id=salle.id, jour=jour, creneau=creneau, semestre=SEMESTRE)
    db.add(s); db.commit()
    journaliser(db, user, "creation_seance", f"{module.intitule} {type} {jour} {creneau}")
    return RedirectResponse("/edt?info=" + (info or "Séance enregistrée."), status_code=303)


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
    """W1 étape 2-3 : passe en « Publié », verrouille, notifie."""
    erreurs = conflits_edt(db, user.departement_id)
    if erreurs:
        return _page(request, user, db, erreurs, 409)
    brouillons = (db.query(Seance).join(Module).filter(Module.departement_id == user.departement_id,
                                                        Seance.statut == "brouillon").all())
    if not brouillons:
        return _page(request, user, db, ["Aucune séance à publier."], 400)
    concernes = set()
    for s in brouillons:
        s.statut = "publiee"
        concernes.add(s.enseignant_id)
        concernes.update(e.id for e in s.groupe.etudiants)
    db.commit()
    notifier(db, concernes, "L'emploi du temps du semestre S1 est publié.", "/edt")
    journaliser(db, user, "publication_edt", f"dept {user.departement_id}")
    return RedirectResponse(f"/edt?info=Emploi du temps publié ({len(brouillons)} séances) et verrouillé.", status_code=303)


@router.get("/edt/optimisation")
def optimisation(request: Request, user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    if edt_verrouille(db, user.departement_id):
        raise HTTPException(403, "L'emploi du temps est publié et verrouillé.")
    propositions = generer_propositions(db, user.departement_id, JOURS, CRENEAUX)
    return render(request, "conflict_pilot.html", user, db, propositions=propositions)


@router.post("/edt/optimisation/appliquer")
def appliquer_optimisation(index: int = Form(...), user=Depends(require_role("N1")),
                           db: Session = Depends(get_db)):
    if edt_verrouille(db, user.departement_id):
        raise HTTPException(403, "L'emploi du temps est publié et verrouillé.")
    propositions = generer_propositions(db, user.departement_id, JOURS, CRENEAUX)
    if index < 0 or index >= len(propositions):
        raise HTTPException(409, "Cette proposition n'est plus disponible; relancez ConflictPilot.")
    proposition = propositions[index]
    seances = {s.id: s for s in db.query(Seance).filter(
        Seance.id.in_([p["seance_id"] for p in proposition["placements"]])
    ).all()}
    for placement in proposition["placements"]:
        seance = seances[placement["seance_id"]]
        seance.jour = placement["jour"]
        seance.creneau = placement["creneau"]
        seance.salle_id = placement["salle_id"]
    db.commit()
    journaliser(db, user, "optimisation_edt", f"proposition {index + 1} appliquée")
    return RedirectResponse("/edt?info=Proposition ConflictPilot appliquée.", status_code=303)
