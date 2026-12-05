"""Calendrier pédagogique de démonstration, remplaçable par les dates officielles."""
import json
from datetime import date, timedelta
from pathlib import Path

FICHIER_CALENDRIER = Path(__file__).parent / "data" / "m1_demo.json"
JOURS_SEMAINE = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def charger_calendrier() -> dict:
    with FICHIER_CALENDRIER.open(encoding="utf-8") as fichier:
        donnees = json.load(fichier)
    calendrier = donnees["calendrier"]
    semestre = calendrier["semestre_actif"]
    if semestre not in calendrier["semestres"]:
        raise ValueError(f"Semestre actif inconnu dans {FICHIER_CALENDRIER}: {semestre}")
    return calendrier


def periode_examens(semestre: str) -> tuple[date, date]:
    calendrier = charger_calendrier()
    configuration = calendrier["semestres"].get(semestre)
    if configuration is None:
        raise ValueError(f"Calendrier absent pour le semestre {semestre}.")
    examens = configuration.get("examens")
    if not examens:
        raise ValueError(f"Période d'examens absente pour le semestre {semestre}.")
    debut = date.fromisoformat(examens["debut"])
    fin = date.fromisoformat(examens["fin"])
    if fin < debut:
        raise ValueError(f"Les dates d'examens du semestre {semestre} sont inversées.")
    return debut, fin


def dates_seance(seance, jours: list[str], creneaux: list[str]) -> list[tuple[date, str]]:
    calendrier = charger_calendrier()
    semestre = calendrier["semestres"].get(seance.semestre)
    if semestre is None:
        raise ValueError(f"Calendrier absent pour le semestre {seance.semestre}.")
    if seance.jour not in jours or seance.creneau not in creneaux:
        raise ValueError("Jour ou créneau de séance absent de la grille hebdomadaire.")

    debut = date.fromisoformat(semestre["debut"])
    fin = date.fromisoformat(semestre["fin"])
    if fin < debut:
        raise ValueError(f"Les dates du semestre {seance.semestre} sont inversées.")
    jours_feries = {date.fromisoformat(jour) for jour in semestre["jours_feries"]}
    ramadan = semestre.get("ramadan")
    if ramadan:
        debut_ramadan = date.fromisoformat(ramadan["debut"])
        fin_ramadan = date.fromisoformat(ramadan["fin"])
        if fin_ramadan < debut_ramadan or len(ramadan["creneaux"]) != len(creneaux):
            raise ValueError(f"Configuration Ramadan invalide pour le semestre {seance.semestre}.")
    else:
        debut_ramadan = fin_ramadan = None

    jour_seance = (jours.index(seance.jour) - 1) % 7
    indice_creneau = creneaux.index(seance.creneau)
    occurrences = []
    jour = debut
    while jour <= fin:
        if jour.weekday() == jour_seance and jour not in jours_feries:
            creneau = seance.creneau
            if debut_ramadan and debut_ramadan <= jour <= fin_ramadan:
                creneau = ramadan["creneaux"][indice_creneau]
            occurrences.append((jour, creneau))
        jour += timedelta(days=1)
    return occurrences
