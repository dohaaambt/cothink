"""Moteur de propositions de placement pour les séances d'un département."""
from sqlalchemy.orm import Session

from .models import Module, Salle, Seance

MAX_PROPOSITIONS = 3
MAX_NOEUDS = 100_000
SALLE_PAR_TYPE = {"CM": "amphi", "TD": "td", "TP": "laboratoire"}


def capacite_suffisante(seance: Seance, salle: Salle) -> bool:
    return salle.capacite is not None and salle.capacite >= len(seance.groupe.etudiants)


def type_salle_compatible(type_cours: str, salle: Salle) -> bool:
    return salle.type_salle == SALLE_PAR_TYPE.get(type_cours)


def erreurs_salle(seance: Seance, salle: Salle) -> list[str]:
    erreurs = []
    if salle.statut == "maintenance":
        erreurs.append(f"Salle {salle.code} indisponible : elle est en maintenance.")
    if not capacite_suffisante(seance, salle):
        effectif = len(seance.groupe.etudiants)
        erreurs.append(
            f"Salle {salle.code} trop petite : {effectif} étudiants pour {salle.capacite or 0} places."
        )
    attendu = SALLE_PAR_TYPE.get(seance.type)
    if attendu and not type_salle_compatible(seance.type, salle):
        erreurs.append(
            f"Salle {salle.code} inadaptée : {seance.type} nécessite une salle de type {attendu}."
        )
    return erreurs


def conflits_edt(db: Session, departement_id: int) -> list[str]:
    departement = (db.query(Seance).join(Module)
                   .filter(Module.departement_id == departement_id).all())
    toutes = db.query(Seance).all()
    erreurs = []
    vus = set()

    for seance in departement:
        for erreur in erreurs_salle(seance, seance.salle):
            erreurs.append(f"{seance.module.intitule} : {erreur}")
        for autre in toutes:
            if (autre.id == seance.id or autre.semestre != seance.semestre
                    or autre.jour != seance.jour or autre.creneau != seance.creneau):
                continue
            cle = tuple(sorted((seance.id, autre.id)))
            if cle in vus:
                continue
            vus.add(cle)
            quand = f"le {seance.jour} de {seance.creneau}"
            if seance.enseignant_id == autre.enseignant_id:
                erreurs.append(
                    f"Conflit enseignant : {seance.enseignant.nom} est déjà occupé {quand}."
                )
            if seance.salle_id == autre.salle_id:
                erreurs.append(
                    f"Conflit salle : la salle {seance.salle.code} est déjà occupée {quand}."
                )
            if seance.groupe_id == autre.groupe_id:
                erreurs.append(
                    f"Conflit groupe : {seance.groupe.nom} a déjà cours {quand}."
                )
    return erreurs


def generer_propositions(db: Session, departement_id: int, jours: list[str],
                         creneaux: list[str], nouvelle_seance: Seance | None = None) -> list[dict]:
    seances = (db.query(Seance).join(Module)
               .filter(Module.departement_id == departement_id, Seance.statut == "brouillon")
               .order_by(Seance.id).all())
    if nouvelle_seance is not None:
        seances.append(nouvelle_seance)
    if not seances:
        return []

    ids_variables = {seance.id for seance in seances}
    fixes = [seance for seance in db.query(Seance).all() if seance.id not in ids_variables]
    salles = db.query(Salle).filter(Salle.statut != "maintenance").order_by(Salle.code).all()
    candidats = {}

    for seance in seances:
        options = []
        for jour in jours:
            for creneau in creneaux:
                for salle in salles:
                    if erreurs_salle(seance, salle):
                        continue
                    if _occupe(seance, jour, creneau, salle.id, fixes):
                        continue
                    cout = int((jour, creneau) != (seance.jour, seance.creneau))
                    cout += int(salle.id != seance.salle_id)
                    options.append((cout, jour, creneau, salle))
        options.sort(key=lambda option: (
            option[0], jours.index(option[1]), creneaux.index(option[2]), option[3].code
        ))
        if not options:
            return []
        candidats[seance.id] = options

    ordre = sorted(seances, key=lambda seance: (len(candidats[seance.id]), seance.id))
    seances_par_id = {seance.id: seance for seance in seances}
    trouves = []
    affectations = {}
    noeuds = 0

    def chercher(index: int, cout_total: int):
        nonlocal noeuds
        if len(trouves) >= MAX_PROPOSITIONS * 10 or noeuds >= MAX_NOEUDS:
            return
        if index == len(ordre):
            placements = {
                seance_id: option
                for seance_id, option in affectations.items()
            }
            cle = tuple(sorted(
                (seance_id, option[1], option[2], option[3].id)
                for seance_id, option in placements.items()
            ))
            if all(proposition["cle"] != cle for proposition in trouves):
                trouves.append({"cout": cout_total, "cle": cle, "placements": placements})
            return

        seance = ordre[index]
        for option in candidats[seance.id]:
            noeuds += 1
            _, jour, creneau, salle = option
            if any(
                autre.semestre == seance.semestre
                and autre.jour == jour and autre.creneau == creneau
                and (autre.enseignant_id == seance.enseignant_id
                     or autre.groupe_id == seance.groupe_id
                     or autre.salle_id == salle.id)
                for autre in fixes
            ):
                continue
            if any(
                seances_par_id[autre_id].semestre == seance.semestre
                and placement[1] == jour and placement[2] == creneau
                and (seances_par_id[autre_id].enseignant_id == seance.enseignant_id
                     or seances_par_id[autre_id].groupe_id == seance.groupe_id
                     or placement[3].id == salle.id)
                for autre_id, placement in affectations.items()
            ):
                continue
            affectations[seance.id] = option
            chercher(index + 1, cout_total + option[0])
            del affectations[seance.id]
            if len(trouves) >= MAX_PROPOSITIONS * 10 or noeuds >= MAX_NOEUDS:
                return

    chercher(0, 0)
    trouves.sort(key=lambda proposition: (proposition["cout"], proposition["cle"]))

    propositions = []
    for proposition in trouves[:MAX_PROPOSITIONS]:
        placements = []
        for seance in seances:
            _, jour, creneau, salle = proposition["placements"][seance.id]
            placements.append({
                "seance_id": None if seance.id < 0 else seance.id,
                "est_nouvelle": seance.id < 0,
                "module": seance.module.intitule,
                "type": seance.type,
                "jour": jour,
                "creneau": creneau,
                "salle_id": salle.id,
                "salle": salle.code,
                "module_id": seance.module_id,
                "groupe_id": seance.groupe_id,
                "enseignant_id": seance.enseignant_id,
                "ancien_jour": seance.jour,
                "ancien_creneau": seance.creneau,
                "ancienne_salle": seance.salle.code,
            })
        propositions.append({
            "cout": proposition["cout"],
            "placements": placements,
            "changements": sum(
                (placement["jour"], placement["creneau"])
                != (placement["ancien_jour"], placement["ancien_creneau"])
                or placement["salle"] != placement["ancienne_salle"]
                for placement in placements
            ),
        })
    return propositions


def _occupe(seance: Seance, jour: str, creneau: str, salle_id: int,
            autres: list[Seance]) -> bool:
    return any(
        autre.semestre == seance.semestre and autre.jour == jour and autre.creneau == creneau
        and (autre.enseignant_id == seance.enseignant_id
             or autre.groupe_id == seance.groupe_id
             or autre.salle_id == salle_id)
        for autre in autres
    )
