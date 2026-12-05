from conftest import avec, connexion


def test_login_refuse(client):
    client.cookies.clear()
    assert client.post("/login", data={"email": "prof1@pui.dz", "mot_de_passe": "x"}).status_code == 401


def test_page_protegee_redirige(client):
    client.cookies.clear()
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_menu_par_role(client):
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Mes absences" in client.get("/").text
    avec(client, connexion(client, "ats@pui.dz"))
    assert "Ressources" not in client.get("/").text
    assert client.get("/ressources", headers={"accept": "text/html"}).status_code == 403


def test_ressources_workflow(client):
    prof = connexion(client, "prof1@pui.dz")  # Algorithmique (module 1, groupe 1)
    avec(client, prof)
    pdf = ("cours.pdf", b"%PDF-1.4 test", "application/pdf")
    r = client.post("/ressources/module/1/deposer", data={"titre": "Chap 1", "type": "cours"}, files={"fichier": pdf})
    assert r.status_code == 303
    r = client.post("/ressources/module/1/deposer", data={"ressource_id": "1"}, files={"fichier": pdf})
    assert r.status_code == 303
    # format refusé
    r = client.post("/ressources/module/1/deposer", data={"titre": "x", "type": "annale"},
                    files={"fichier": ("virus.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 400
    page = client.get("/ressources/module/1").text
    assert "Version 1" in page and "Version 2" in page  # historique

    # étudiant du groupe : accès OK ; étudiant d'un autre groupe : refus, même par lien direct
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert client.get("/ressources/fichier/1").status_code == 200
    dashboard = client.get("/").text
    assert "Ressources suggérées" in dashboard
    assert "Chap 1" in dashboard and "/ressources/fichier/" in dashboard
    aide = client.post("/assistant", data={"question": "Où trouver mes ressources ?"})
    assert aide.status_code == 200
    assert "Chap 1" in aide.text and "/ressources/fichier/" in aide.text
    avec(client, connexion(client, "etudiant61@pui.dz"))
    assert client.get("/ressources/fichier/1").status_code == 403
    assert client.get("/ressources/module/1").status_code == 403
    assert "Chap 1" not in client.get("/").text
    aide = client.post("/assistant", data={"question": "Où trouver mes ressources ?"})
    assert aide.status_code == 200
    assert "Chap 1" not in aide.text
    # un étudiant ne peut pas déposer
    avec(client, connexion(client, "etudiant1@pui.dz"))
    r = client.post("/ressources/module/1/deposer", data={"titre": "x", "type": "cours"}, files={"fichier": pdf})
    assert r.status_code == 403


def test_notification_depot(client):
    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert "Chap 1" in client.get("/notifications").text


def test_assistant_faq_absences(client):
    avec(client, connexion(client, "etudiant1@pui.dz"))
    reponse = client.post("/assistant", data={"question": "Combien d'absences ai-je ?"})
    assert reponse.status_code == 200
    assert "absence(s) enregistrée(s)" in reponse.text
    assert 'href="/presences"' in reponse.text
