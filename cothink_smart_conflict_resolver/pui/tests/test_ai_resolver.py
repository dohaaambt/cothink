from conftest import avec, connexion


def test_api_resolver_protegee_par_role(client):
    token = connexion(client, "etudiant1@pui.dz")
    avec(client, token)
    assert client.get("/api/ai/seances/1/suggestions").status_code == 403


def test_api_resolver_n1_et_proposition(client):
    token = connexion(client, "chef.info@pui.dz")
    avec(client, token)
    # L'identifiant 1 est présent dans les données de démonstration du socle.
    response = client.get("/api/ai/seances/1/suggestions")
    assert response.status_code == 200
    if response.status_code == 200:
        data = response.json()
        assert "conflits_actuels" in data
        assert "suggestions" in data
        for item in data["suggestions"]:
            assert {"jour", "creneau", "salle_id", "score"}.issubset(item)


def test_application_rejette_payload_invalide(client):
    token = connexion(client, "chef.info@pui.dz")
    avec(client, token)
    response = client.post("/api/ai/seances/1/appliquer", json={"jour": "samedi"})
    assert response.status_code == 422
