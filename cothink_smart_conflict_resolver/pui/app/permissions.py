from .models import Module, Utilisateur


def peut_voir_module(user: Utilisateur, module: Module) -> bool:
    """Accès aux ressources d'un module (R-03), vérifié à chaque requête."""
    if user.profil == "A1":
        return user.groupe_id is not None and any(g.id == user.groupe_id for g in module.groupes)
    if user.profil == "A2":
        return module.enseignant_id == user.id
    if user.profil == "N1":
        return module.departement_id == user.departement_id
    if user.profil == "N2":
        return True  # une seule faculté dans la démo
    return user.profil == "N3"


def peut_deposer(user: Utilisateur, module: Module) -> bool:
    return user.profil == "A2" and module.enseignant_id == user.id
