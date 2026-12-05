from sqlalchemy import inspect, text


def migrer_types_salles(engine):
    """Ajoute le type des salles aux bases existantes sans supprimer leurs données."""
    if "salles" not in inspect(engine).get_table_names():
        return

    colonnes = {colonne["name"] for colonne in inspect(engine).get_columns("salles")}
    with engine.begin() as connexion:
        if "type_salle" not in colonnes:
            connexion.execute(text(
                "ALTER TABLE salles ADD COLUMN type_salle VARCHAR(20)"
            ))
        tables = set(inspect(engine).get_table_names())
        if "seances" in tables:
            connexion.execute(text("""
                UPDATE salles SET type_salle = 'amphi'
                WHERE (type_salle IS NULL OR type_salle = '')
                  AND id IN (SELECT salle_id FROM seances WHERE type = 'CM')
            """))
            connexion.execute(text("""
                UPDATE salles SET type_salle = 'laboratoire'
                WHERE (type_salle IS NULL OR type_salle = '')
                  AND id IN (SELECT salle_id FROM seances WHERE type = 'TP')
            """))
        connexion.execute(text("""
            UPDATE salles
            SET type_salle = CASE
                WHEN LOWER(COALESCE(equipements, '')) LIKE '%labo%' THEN 'laboratoire'
                WHEN capacite >= 100 THEN 'amphi'
                ELSE 'td'
            END
            WHERE type_salle IS NULL OR type_salle = ''
        """))
