TOUS = ("A1", "A2", "A3", "N1", "N2", "N3")
# (libellé, url, profils autorisés) -- matrice RBAC du CDC
MENU = [
    ("Tableau de bord", "/", TOUS),
    ("Emploi du temps", "/edt", TOUS),
    ("Charge enseignante (M0)", "/fairload", ("N1", "N2", "N3")),
    ("Rapports imprimables (M5)", "/rapports", ("N1", "N2", "N3")),
    ("Présences", "/presences", ("A2", "N1", "N2", "N3")),
    ("Mes absences", "/presences", ("A1",)),
    ("Ressources", "/ressources", ("A1", "A2", "N1", "N2", "N3")),
    ("Assistant campus", "/assistant", TOUS),
    ("Absences enseignants", "/absences-enseignants", ("A2", "N1", "N2")),
    ("Notifications", "/notifications", TOUS),
]


def menu_pour(profil: str):
    return [(l, u) for l, u, p in MENU if profil in p]
