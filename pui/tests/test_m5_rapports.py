from conftest import avec, connexion


def test_reports_are_scoped_and_restricted_to_management_profiles(client):
    avec(client, connexion(client, "chef.info@pui.dz"))
    page = client.get("/rapports")
    assert page.status_code == 200
    assert "Rapports pédagogiques" in page.text
    assert "Planning des séances" in page.text
    assert "Charge par enseignant" in page.text
    assert "Occupation des salles" in page.text
    assert "Imprimer / Enregistrer en PDF" in page.text
    assert "Algorithmique" in page.text
    assert "Analyse 2" not in page.text

    avec(client, connexion(client, "doyen@pui.dz"))
    page = client.get("/rapports")
    assert page.status_code == 200
    assert "Aucune séance visible pour ce semestre." in page.text
    assert "Algorithmique" not in page.text

    avec(client, connexion(client, "etudiant1@pui.dz"))
    assert client.get("/rapports").status_code == 403
