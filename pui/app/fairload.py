"""Mesure la charge planifiée et propose des transferts de séances à valider."""
from sqlalchemy.orm import Session

from .models import Module, Seance, Utilisateur


def duree_heures(creneau: str) -> float:
    debut, fin = creneau.split("-")
    debut_minutes = int(debut[:2]) * 60 + int(debut[3:])
    fin_minutes = int(fin[:2]) * 60 + int(fin[3:])
    if fin_minutes <= debut_minutes:
        raise ValueError(f"Créneau invalide : {creneau}")
    return (fin_minutes - debut_minutes) / 60


def calculer_charges(db: Session, departement_id: int, semestre: str) -> dict:
    enseignants = (db.query(Utilisateur).filter_by(
        profil="A2", departement_id=departement_id
    ).order_by(Utilisateur.nom).all())
    seances = (db.query(Seance).join(Module).filter(
        Module.departement_id == departement_id, Seance.semestre == semestre
    ).all())
    modules = db.query(Module).filter_by(departement_id=departement_id).all()
    heures_edt = {enseignant.id: 0.0 for enseignant in enseignants}
    nombre_seances = {enseignant.id: 0 for enseignant in enseignants}
    for seance in seances:
        if seance.enseignant_id in heures_edt:
            heures_edt[seance.enseignant_id] += duree_heures(seance.creneau)
            nombre_seances[seance.enseignant_id] += 1

    volume_modules = {enseignant.id: 0 for enseignant in enseignants}
    nombre_modules = {enseignant.id: 0 for enseignant in enseignants}
    for module in modules:
        if module.enseignant_id in volume_modules:
            volume_modules[module.enseignant_id] += (
                (module.vol_cm or 0) + (module.vol_td or 0) + (module.vol_tp or 0)
            )
            nombre_modules[module.enseignant_id] += 1

    lignes = [
        {
            "enseignant": enseignant,
            "heures_edt": heures_edt[enseignant.id],
            "nombre_seances": nombre_seances[enseignant.id],
            "volume_modules": volume_modules[enseignant.id],
            "nombre_modules": nombre_modules[enseignant.id],
        }
        for enseignant in enseignants
    ]
    moyenne = sum(ligne["heures_edt"] for ligne in lignes) / len(lignes) if lignes else 0
    return {"enseignants": enseignants, "lignes": lignes, "moyenne": moyenne, "seances": seances}


def proposer_repartitions(db: Session, departement_id: int, semestre: str,
                           limite: int = 3) -> list[dict]:
    charges = calculer_charges(db, departement_id, semestre)
    enseignants = charges["enseignants"]
    if len(enseignants) < 2:
        return []
    heures = {ligne["enseignant"].id: ligne["heures_edt"] for ligne in charges["lignes"]}
    moyenne = charges["moyenne"]
    variance = sum((valeur - moyenne) ** 2 for valeur in heures.values())
    toutes = db.query(Seance).filter_by(semestre=semestre).all()
    suggestions = []

    for seance in charges["seances"]:
        if seance.statut != "brouillon" or seance.enseignant_id not in heures:
            continue
        duree = duree_heures(seance.creneau)
        for enseignant in enseignants:
            if enseignant.id == seance.enseignant_id:
                continue
            occupe = any(
                autre.id != seance.id and autre.enseignant_id == enseignant.id
                and autre.jour == seance.jour and autre.creneau == seance.creneau
                for autre in toutes
            )
            if occupe:
                continue
            charges_apres = dict(heures)
            charges_apres[seance.enseignant_id] -= duree
            charges_apres[enseignant.id] += duree
            variance_apres = sum((valeur - moyenne) ** 2 for valeur in charges_apres.values())
            gain = variance - variance_apres
            if gain > 0.0001:
                suggestions.append({
                    "seance": seance,
                    "enseignant_actuel": seance.enseignant,
                    "enseignant_cible": enseignant,
                    "heures_actuelles": heures[seance.enseignant_id],
                    "heures_cible": heures[enseignant.id],
                    "heures_apres_actuel": charges_apres[seance.enseignant_id],
                    "heures_apres_cible": charges_apres[enseignant.id],
                    "gain_equilibre": gain,
                })

    suggestions.sort(key=lambda s: (
        -s["gain_equilibre"], s["seance"].id, s["enseignant_cible"].nom
    ))
    return suggestions[:limite]
