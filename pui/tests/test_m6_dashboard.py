from conftest import avec, connexion


def test_management_dashboard_shows_scoped_live_indicators(client):
    avec(client, connexion(client, "chef.info@pui.dz"))
    page = client.get("/")
    assert page.status_code == 200
    assert "Indicateurs du département" in page.text
    assert "Enseignants" in page.text
    assert "Séances publiées" in page.text
    assert "Examens publiés" in page.text
    assert "Justificatifs en attente" in page.text
    assert "metric-card-pending" in page.text
    assert 'class="metric-action" href="/presences"' in page.text

    avec(client, connexion(client, "etudiant1@pui.dz"))
    page = client.get("/")
    assert page.status_code == 200
    assert "Indicateurs du département" not in page.text
