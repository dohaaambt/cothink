# PUI - R2 Pédagogie (hackathon)

Stack : FastAPI + SQLAlchemy + Jinja2 (pages serveur) + PostgreSQL (SQLite en local).

## Lancer
**Docker (une commande)** : `docker compose up --build` puis http://localhost:8000

**Sans Docker** :
```
pip install -r requirements.txt
uvicorn app.main:app --reload
```
La base (SQLite `pui.db`) et les données de démo sont créées au premier démarrage.
Réinitialiser : `python -m app.seed --reset`. Tests : `pytest`. Swagger : `/docs`.

### Démo M1 avec calendrier et conflits synthétiques
Depuis le dossier `pui`, lancer `python -m app.seed --demo-conflits` pour ajouter le kit M1 à une base existante : 12 salles (dont une en maintenance) et 5 conflits intentionnels, sans effacer vos données. Sur une base neuve, la commande crée aussi les comptes et données de base. Pour repartir de zéro : `python -m app.seed --reset --demo-conflits`.

Le calendrier dans `app/data/m1_demo.json` est un **exemple synthétique 2026-2027**, pas un calendrier officiel : dates de semestre, jours fériés, période d'examens et Ramadan doivent être vérifiés et modifiés selon les informations de l'université. Lors de la publication, l'application génère les dates de chaque séance récurrente, en excluant les jours fériés configurés et en appliquant les créneaux Ramadan fournis. Sur la même page EDT, le chef peut aussi planifier et publier les EMD ; l'application contrôle les dates, salles, groupes et enseignants, et propose des créneaux alternatifs. La période affichée vient du même fichier synthétique.

La grille EDT comporte cinq jours (dimanche à jeudi) et cinq créneaux par jour. Le chef voit la progression sur les 25 cases ; le planning reste modifiable après publication. Les nouvelles séances restent en brouillon jusqu'à leur publication. Le chef peut déplacer une séance publiée : les conflits sont contrôlés, les dates futures sont recalculées et les personnes concernées sont notifiées.

### M0 FairLoad
Le menu **Charge enseignante (M0)** compare les heures hebdomadaires des séances récurrentes du semestre actif, ainsi que les volumes CM/TD/TP déclarés dans les modules (affichés séparément). FairLoad propose des transferts de séances brouillon vers un enseignant libre seulement s'ils réduisent l'écart de charge. Le chef N1 doit confirmer chaque changement ; N2 et N3 consultent les résultats. Les compétences par module n'étant pas enregistrées, le chef doit aussi valider la pertinence pédagogique de la proposition.

### M5 Rapports imprimables
Les profils N1, N2 et N3 peuvent ouvrir **Rapports imprimables (M5)** pour consulter les séances, examens publiés, charges hebdomadaires et salles utilisées dans leur périmètre. Le bouton **Imprimer / Enregistrer en PDF** utilise la fonction d'impression du navigateur. Les séances brouillon restent visibles uniquement par le chef de département.

### M6 Indicateurs de pilotage
Le tableau de bord affiche aux profils N1, N2 et N3 le nombre d'enseignants, de séances et d'examens publiés, ainsi que les justificatifs en attente, respectivement pour leur département, faculté ou campus. Les étudiants et enseignants ne voient pas ces indicateurs de gestion.

Les bases existantes reçoivent automatiquement la colonne `salles.type_salle` au démarrage. La migration conserve les données; elle classe les salles de 100 places ou plus comme amphithéâtres, les autres comme salles de TD, et reconnaît les laboratoires indiqués dans `equipements`.

### Assistant Campus
L'assistant est une aide locale à base de règles, accessible depuis le menu par profil. Il répond aux questions courantes sur l'emploi du temps, les présences, les notifications et les ressources. Les suggestions de ressources respectent les mêmes permissions que la page Ressources; aucune question ni donnée du portail n'est envoyée à un service d'IA externe.

## Comptes de démo (mot de passe : `demo1234`)
| Profil | E-mail |
|---|---|
| Étudiant (groupe L2 Info) | etudiant1@pui.dz (etudiant1 à 30) |
| Étudiant (L3 Info) | etudiant31@pui.dz (31 à 60) |
| Étudiant (L2 Maths, autre groupe) | etudiant61@pui.dz (61 à 90) |
| Enseignant | prof1@pui.dz à prof8@pui.dz (prof1 = Algorithmique) |
| Chef de département N1 | chef.info@pui.dz, chef.math@pui.dz |
| Doyen N2 | doyen@pui.dz |
| Rectorat N3 | rectorat@pui.dz |
| Personnel ATS | ats@pui.dz |

Salles B01 à B12 ; **B10 est en maintenance** (mock R13). B01, B03, B06 et B09 sont des amphithéâtres, B08 et B11 des laboratoires, les autres des salles de TD.

## Organisation du code
```
app/
  models.py        modèles communs (modifié par P1 seulement)
  deps.py          get_current_user, require_role(...)
  services.py      notifier(), journaliser()
  permissions.py   droits d'accès aux modules/ressources
  templating.py    render() : injecte menu par rôle + compteur de notifications
  routers/
    auth.py, pages.py, notifications.py, ressources.py   (P1)
    m0_fairload.py  M0 charge enseignante
    m1_edt.py        M1 emploi du temps + mock R13 (P2)
    m2_presences.py  M2 présences, QR, justificatifs (P3)
    progres.py       mock PROGRES idempotent (bonus)
  templates/ static/
```

## Scénario de démo (7 min)
1. Après `python -m app.seed --demo-conflits`, `chef.info@pui.dz` : Emploi du temps > les séances du scénario déclenchent cinq conflits (enseignant, salle et groupe). Les propositions ConflictPilot sont affichées sur la même page. En appliquer une, puis **Publier** : les dates récurrentes se calculent avec le calendrier de démonstration.
2. `prof1@pui.dz` : Présences > Appel par QR Code. Sur téléphone (même Wi-Fi, ouvrir le portail via l'IP du PC, pas localhost), `etudiant1@pui.dz` scanne.
3. Enseignant : vérifier l'appel, décocher un absent, enregistrer : l'alerte de seuil part.
4. L'étudiant absent dépose un justificatif ; `chef.info@pui.dz` l'accepte ; le taux est recalculé.
5. `etudiant61@pui.dz` ouvre une ressource du module 1 : refus.
Test automatique du scénario : `pytest`. Variable `R13_URL` : si R13 ne répond pas, mode dégradé avec message.

## Guide pour développer (P2 et P3)
```python
from fastapi import APIRouter, Depends, Request
from ..database import get_db
from ..deps import require_role
from ..services import notifier, journaliser
from ..templating import render

@router.post("/seances")
def creer(request: Request, user=Depends(require_role("N1")), db=Depends(get_db)):
    ...                                   # droit vérifié CÔTÉ SERVEUR
    notifier(db, [id1, id2], "EDT publié", "/edt")   # notification in-app
    journaliser(db, user, "publication_edt", "S1")   # journal horodaté
    return render(request, "ma_page.html", user, db, mes_donnees=...)
```
- Nouvelle page : `{% extends "base.html" %}` et `{% block contenu %}`.
- Couleurs de statut : classes `badge vert`, `badge orange`, `badge rouge`.
- Si vous avez besoin d'une colonne ou d'une table : demandez à P1 (un seul `models.py`).
- Les modèles Seance, Presence, Justificatif, Salle existent déjà.
- Aucune saisie de notes, nulle part.
Test de modification
