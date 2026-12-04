"""Résolution déterministe des conflits d'emploi du temps.

Le moteur ne modifie jamais la base : il produit des propositions vérifiables.
"""
from sqlalchemy.orm import Session
from ..models import Groupe, Salle, Seance

JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi"]
CRENEAUX = ["08:00-09:30", "09:40-11:10", "11:20-12:50", "13:00-14:30", "14:40-16:10"]


def _meme_section(g1: Groupe, g2: Groupe) -> bool:
    return (g1.departement_id == g2.departement_id and g1.niveau == g2.niveau
            and g1.specialite == g2.specialite and g1.section == g2.section)


def verifier_candidat(db: Session, seance: Seance, jour: str, creneau: str,
                       salle: Salle, *, ignorer_seance: bool = True) -> list[str]:
    """Retourne toutes les raisons de refus d'un candidat de remplacement."""
    erreurs = []
    if jour not in JOURS or creneau not in CRENEAUX:
        return ["Jour ou créneau hors de la grille pédagogique connue."]
    if salle.statut != "disponible":
        erreurs.append(f"Salle {salle.code} non disponible (statut : {salle.statut}).")

    effectif = len(seance.groupe.etudiants)
    if salle.capacite is not None and effectif > salle.capacite:
        erreurs.append(f"Capacité insuffisante : {effectif} étudiants pour {salle.capacite} places.")

    existantes = (db.query(Seance).filter_by(jour=jour, creneau=creneau,
                    semestre=seance.semestre).all())
    for autre in existantes:
        if ignorer_seance and autre.id == seance.id:
            continue
        if autre.enseignant_id == seance.enseignant_id:
            erreurs.append(f"Enseignant déjà occupé avec {autre.module.intitule}.")
        if autre.salle_id == salle.id:
            erreurs.append(f"Salle {salle.code} déjà occupée.")
        if autre.groupe_id == seance.groupe_id:
            erreurs.append(f"Groupe {seance.groupe.nom} déjà occupé.")
        # Un CM réunit toute la section : il bloque donc les autres groupes
        # de cette section au même créneau, dans les deux sens.
        if (autre.type in ("CM", "EMD") or seance.type in ("CM", "EMD")):
            if _meme_section(autre.groupe, seance.groupe):
                erreurs.append(f"Section {seance.groupe.section} déjà mobilisée par {autre.module.intitule}.")
    return erreurs


def proposer_solutions(db: Session, seance: Seance, limite: int = 8) -> list[dict]:
    """Classe les alternatives valides en privilégiant les changements minimaux."""
    propositions = []
    salles = db.query(Salle).order_by(Salle.code).all()
    for jour in JOURS:
        for creneau in CRENEAUX:
            for salle in salles:
                erreurs = verifier_candidat(db, seance, jour, creneau, salle)
                if erreurs:
                    continue
                # Préserver au maximum le créneau et la salle d'origine.
                score = (0 if jour == seance.jour else 2)
                score += (0 if creneau == seance.creneau else 2)
                score += (0 if salle.id == seance.salle_id else 1)
                propositions.append({
                    "jour": jour, "creneau": creneau,
                    "salle_id": salle.id, "salle": salle.code,
                    "capacite": salle.capacite, "effectif": len(seance.groupe.etudiants),
                    "score": score,
                    "explication": "Toutes les vérifications disponibles sont satisfaites. "
                                   "Le classement favorise les changements minimaux."
                })
    return sorted(propositions, key=lambda x: (x["score"], JOURS.index(x["jour"]),
                                               CRENEAUX.index(x["creneau"]), x["salle"]))[:limite]
