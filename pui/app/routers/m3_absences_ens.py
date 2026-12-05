"""M3 - Absences des enseignants (CDC M3, workflow W4).

Une absence concerne UNE date d'une séance récurrente. Deux origines :
  - déclarée à l'avance par l'enseignant (statut "declaree") ;
  - détectée : appel non ouvert 15 min après le début (statut "presumee"), le chef est alerté.
Le chef de département confirme ou lève (motif obligatoire, journalisé). Une absence confirmée
annule la séance à cette date : les étudiants du groupe sont notifiés et l'EDT l'affiche.
"""
from datetime import date, datetime, time, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_role
from ..models import AbsenceEnseignant, Module, Seance
from ..services import journaliser, notifier
from ..templating import render
from .m2_presences import n1_du_departement

router = APIRouter(prefix="/absences-enseignants", tags=["M3 Absences enseignants"])

DELAI_PRESUME_MIN = 15
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]  # = date.weekday()
LIEN = "/absences-enseignants"


# ---------- Dates ----------
def debut_seance(s: Seance, jour: date) -> datetime:
    h, m = s.creneau.split("-")[0].split(":")
    return datetime.combine(jour, time(int(h), int(m)))


def prochaine_date(s: Seance, depuis: date) -> date:
    return depuis + timedelta(days=(JOURS.index(s.jour) - depuis.weekday()) % 7)


def _libelle(s: Seance, jour: date) -> str:
    return f"{s.module.intitule} {s.type} ({s.jour} {s.creneau}) du {jour:%d/%m/%Y}"


# ---------- Règles métier (testables sans HTTP) ----------
def detecter_absences_presumees(db: Session, maintenant: datetime | None = None) -> list[AbsenceEnseignant]:
    """CDC M3 : appel non ouvert 15 min après le début -> « enseignant absent présumé » + alerte du chef."""
    maintenant = maintenant or datetime.now()
    auj = maintenant.date()
    crees = []
    seances = (db.query(Seance).filter(Seance.statut.in_(("publiee", "rattrapage")),
                                       Seance.jour == JOURS[auj.weekday()]).all())
    for s in seances:
        if maintenant < debut_seance(s, auj) + timedelta(minutes=DELAI_PRESUME_MIN):
            continue
        if s.appel_ouvert_le and s.appel_ouvert_le.date() == auj:
            continue  # l'appel a bien été ouvert aujourd'hui
        if db.query(AbsenceEnseignant).filter_by(seance_id=s.id, date=auj).first():
            continue  # déjà déclarée, détectée ou tranchée par le chef
        absence = AbsenceEnseignant(seance_id=s.id, enseignant_id=s.enseignant_id, date=auj,
                                    origine="detectee", statut="presumee")
        db.add(absence)
        try:
            db.commit()
        except IntegrityError:  # détecté en même temps par un autre processus
            db.rollback()
            continue
        notifier(db, n1_du_departement(db, s.module.departement_id),
                 f"Alerte : enseignant absent présumé, {s.enseignant.nom}, {_libelle(s, auj)} : "
                 f"appel non ouvert {DELAI_PRESUME_MIN} min après le début.", LIEN)
        notifier(db, s.enseignant_id,
                 f"Votre appel n'est pas ouvert pour {_libelle(s, auj)} : vous êtes noté absent présumé. "
                 "Régularisez depuis « Absences enseignants ».", LIEN)
        journaliser(db, None, "absence_enseignant_presumee", f"absence {absence.id} : séance {s.id}")
        crees.append(absence)
    return crees


def declarer_absence(db: Session, user, seance_id: int, jour: date, motif: str) -> AbsenceEnseignant:
    s = db.get(Seance, seance_id)
    if not s or s.statut == "brouillon":
        raise HTTPException(404, "Séance introuvable.")
    if s.enseignant_id != user.id:
        raise HTTPException(403, "Ce n'est pas votre séance.")
    if not motif.strip():
        raise HTTPException(400, "Le motif est obligatoire.")
    if jour < date.today():
        raise HTTPException(400, "Cette date est passée : utilisez la régularisation.")
    if JOURS[jour.weekday()] != s.jour:
        raise HTTPException(400, f"Cette séance a lieu le {s.jour} : choisissez un {s.jour}.")
    if db.query(AbsenceEnseignant).filter_by(seance_id=s.id, date=jour).first():
        raise HTTPException(409, "Une absence est déjà enregistrée pour cette séance à cette date.")
    absence = AbsenceEnseignant(seance_id=s.id, enseignant_id=user.id, date=jour, origine="declaree",
                                statut="declaree", motif=motif.strip())
    db.add(absence)
    db.commit()
    notifier(db, n1_du_departement(db, s.module.departement_id),
             f"Absence prévue : {user.nom}, {_libelle(s, jour)}. Motif : {motif.strip()}. À confirmer.", LIEN)
    journaliser(db, user, "absence_enseignant_declaree", f"absence {absence.id} : {motif.strip()}")
    return absence


def regulariser_absence(db: Session, user, absence: AbsenceEnseignant, justification: str):
    if absence.enseignant_id != user.id:
        raise HTTPException(403, "Ce n'est pas votre absence.")
    if absence.statut != "presumee":
        raise HTTPException(409, "Seule une absence présumée peut être régularisée.")
    if not justification.strip():
        raise HTTPException(400, "La justification est obligatoire.")
    absence.justification = justification.strip()
    db.commit()
    s = absence.seance
    notifier(db, n1_du_departement(db, s.module.departement_id),
             f"Régularisation : {user.nom} justifie son absence ({_libelle(s, absence.date)}) : "
             f"{absence.justification}", LIEN)
    journaliser(db, user, "absence_enseignant_regularisee", f"absence {absence.id}")


def decider_absence(db: Session, user, absence: AbsenceEnseignant, decision: str, motif: str):
    """Le chef confirme (séance annulée, étudiants notifiés) ou lève l'absence. Motif obligatoire."""
    s = absence.seance
    if user.profil != "N1" or s.module.departement_id != user.departement_id:
        raise HTTPException(403, "Cette absence ne concerne pas votre département.")
    if decision not in ("confirmee", "levee"):
        raise HTTPException(400, "Décision invalide.")
    if absence.statut not in ("declaree", "presumee"):
        raise HTTPException(409, "Cette absence a déjà fait l'objet d'une décision.")
    if not motif.strip():
        raise HTTPException(400, "Le motif de la décision est obligatoire (traçabilité).")
    absence.statut, absence.decision_motif = decision, motif.strip()
    absence.decideur_id, absence.date_decision = user.id, datetime.now()
    db.commit()
    if decision == "confirmee":
        notifier(db, [e.id for e in s.groupe.etudiants],
                 f"Séance annulée : {_libelle(s, absence.date)}, enseignant absent.", "/edt")
        notifier(db, absence.enseignant_id,
                 f"Votre absence du {absence.date:%d/%m/%Y} ({s.module.intitule}) est confirmée.", LIEN)
    else:
        notifier(db, absence.enseignant_id,
                 f"Votre absence du {absence.date:%d/%m/%Y} ({s.module.intitule}) a été levée : "
                 f"{absence.decision_motif}", LIEN)
    journaliser(db, user, f"absence_enseignant_{decision}", f"absence {absence.id} : {absence.decision_motif}")


def annulations_a_venir(db: Session, seance_ids) -> dict:
    """{séance: prochaine date annulée} pour l'affichage dans l'emploi du temps."""
    if not seance_ids:
        return {}
    lignes = (db.query(AbsenceEnseignant).filter(AbsenceEnseignant.seance_id.in_(list(seance_ids)),
                                                 AbsenceEnseignant.statut == "confirmee",
                                                 AbsenceEnseignant.date >= date.today())
              .order_by(AbsenceEnseignant.date.desc()).all())
    return {a.seance_id: a.date for a in lignes}  # tri décroissant : la plus proche écrase les autres


# ---------- Pages et actions ----------
def _retour(info: str):
    return RedirectResponse(f"{LIEN}?info={quote(info)}", status_code=303)


def _absence(db, absence_id: int) -> AbsenceEnseignant:
    a = db.get(AbsenceEnseignant, absence_id)
    if not a:
        raise HTTPException(404, "Absence introuvable.")
    return a


@router.get("")
def page(request: Request, user=Depends(require_role("A2", "N1", "N2")), db: Session = Depends(get_db)):
    detecter_absences_presumees(db)  # détection à la demande, en plus du thread de surveillance
    ctx = dict(info=request.query_params.get("info"), auj=date.today())
    q = db.query(AbsenceEnseignant).join(Seance, AbsenceEnseignant.seance_id == Seance.id)
    if user.profil == "A2":
        seances = (db.query(Seance).filter(Seance.enseignant_id == user.id, Seance.statut != "brouillon").all())
        ctx["a_venir"] = [(s, prochaine_date(s, date.today())) for s in seances]
        ctx["absences"] = q.filter(AbsenceEnseignant.enseignant_id == user.id).order_by(
            AbsenceEnseignant.date.desc()).all()
    else:
        if user.profil == "N1":
            q = q.join(Module, Seance.module_id == Module.id).filter(Module.departement_id == user.departement_id)
        toutes = q.order_by(AbsenceEnseignant.date.desc()).all()
        ctx["a_traiter"] = [a for a in toutes if a.statut in ("declaree", "presumee")]
        ctx["historique"] = [a for a in toutes if a.statut in ("confirmee", "levee")]
        ctx["peut_decider"] = user.profil == "N1"
    return render(request, "m3_absences.html", user, db, **ctx)


@router.post("/declarer")
def declarer(seance_id: int = Form(...), date_absence: str = Form(...), motif: str = Form(""),
             user=Depends(require_role("A2")), db: Session = Depends(get_db)):
    try:
        jour = date.fromisoformat(date_absence)
    except ValueError:
        raise HTTPException(400, "Date invalide.")
    declarer_absence(db, user, seance_id, jour, motif)
    return _retour("Absence déclarée : le chef de département est prévenu.")


@router.post("/{absence_id}/regulariser")
def regulariser(absence_id: int, justification: str = Form(""),
                user=Depends(require_role("A2")), db: Session = Depends(get_db)):
    regulariser_absence(db, user, _absence(db, absence_id), justification)
    return _retour("Régularisation envoyée au chef de département.")


@router.post("/{absence_id}/decision")
def decision(absence_id: int, decision: str = Form(...), motif: str = Form(""),
             user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    decider_absence(db, user, _absence(db, absence_id), decision, motif)
    return _retour("Absence confirmée : séance annulée, étudiants notifiés." if decision == "confirmee"
                   else "Absence levée.")


@router.post("/detecter")
def detecter(user=Depends(require_role("N1")), db: Session = Depends(get_db)):
    n = len(detecter_absences_presumees(db))
    return _retour(f"Vérification faite : {n} nouvelle(s) absence(s) présumée(s).")
