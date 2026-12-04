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

Salles B01 à B10 ; **B10 est en maintenance** (mock R13).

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
    m1_edt.py        M1 emploi du temps + mock R13 (P2)
    m2_presences.py  M2 présences, QR, justificatifs (P3)
    progres.py       mock PROGRES idempotent (bonus)
  templates/ static/
```

## Scénario de démo (7 min)
1. `chef.info@pui.dz` : Emploi du temps > créer une séance en conflit (prof1 dimanche 08:00-09:30) : refusée. Salle B10 : refusée (maintenance). Corriger, puis **Publier**.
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

## Smart Conflict Resolver (première intégration)

Le moteur de résolution est déterministe et n'utilise pas encore de service LLM.
Il propose des alternatives à une séance en brouillon, en conservant l'enseignant
et le groupe, puis classe les solutions selon le nombre de changements par rapport
au créneau et à la salle initiaux.

### Routes

- `GET /api/ai/seances/{id}/suggestions` : chef de département connecté (profil N1).
  Retourne les conflits du créneau actuel et les propositions valides.
- `POST /api/ai/seances/{id}/appliquer` : chef de département connecté (profil N1).
  Corps JSON : `{"jour":"lundi","creneau":"08:00-09:30","salle_id":1}`.
  La proposition est revérifiée côté serveur avant la modification. Seules les
  séances en brouillon du département du chef sont modifiables.

### Règles actuellement vérifiées

- disponibilité simultanée de l'enseignant (recherche globale, tous départements),
  de la salle et du groupe ;
- capacité de la salle par rapport au nombre d'étudiants inscrits dans le groupe ;
- salle en maintenance ;
- blocage de toute la section lorsqu'un CM/EMD est planifié ;
- grille des jours et créneaux définie dans `app/routers/m1_edt.py`.

Les équipements requis par type de séance, les créneaux Ramadan, les règles EMD
spécifiques et les effectifs réels non représentés dans les données doivent encore
être précisés avant activation en production. L'API R13 reste un contrôle séparé
à intégrer à la validation finale si elle est utilisée en environnement réel.

### Tests

Depuis le dossier `pui/` :

```bash
PYTHONPATH=. pytest -q
```
