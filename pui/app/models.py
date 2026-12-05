"""Modèles communs. Fichier modifié UNIQUEMENT par la personne 1."""
from datetime import datetime
from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Integer,
                        String, Table, Text, UniqueConstraint)
from sqlalchemy.orm import relationship
from .database import Base

# Profils du CDC
PROFILS = {"A1": "Étudiant", "A2": "Enseignant", "A3": "Personnel ATS",
           "N1": "Chef de département", "N2": "Doyen", "N3": "Rectorat"}

groupe_module = Table(
    "groupe_module", Base.metadata,
    Column("groupe_id", ForeignKey("groupes.id"), primary_key=True),
    Column("module_id", ForeignKey("modules.id"), primary_key=True))


class Faculte(Base):
    __tablename__ = "facultes"
    id = Column(Integer, primary_key=True)
    nom = Column(String, nullable=False)


class Departement(Base):
    __tablename__ = "departements"
    id = Column(Integer, primary_key=True)
    nom = Column(String, nullable=False)
    faculte_id = Column(ForeignKey("facultes.id"))
    seuil_absences = Column(Integer, default=5)  # CDC M2 : nombre d'absences (5 par défaut), fixé par le chef


class Groupe(Base):
    __tablename__ = "groupes"
    id = Column(Integer, primary_key=True)
    specialite = Column(String, nullable=False)
    niveau = Column(String, nullable=False)
    section = Column(String, default="A")
    departement_id = Column(ForeignKey("departements.id"))
    etudiants = relationship("Utilisateur", back_populates="groupe")
    modules = relationship("Module", secondary=groupe_module, back_populates="groupes")

    @property
    def nom(self):
        return f"{self.niveau} {self.specialite} - {self.section}"


class Utilisateur(Base):
    __tablename__ = "utilisateurs"
    id = Column(Integer, primary_key=True)
    nom = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False, index=True)
    mot_de_passe = Column(String, nullable=False)
    profil = Column(String, nullable=False)  # A1 A2 A3 N1 N2 N3
    departement_id = Column(ForeignKey("departements.id"))
    faculte_id = Column(ForeignKey("facultes.id"))
    groupe_id = Column(ForeignKey("groupes.id"))  # étudiants seulement
    groupe = relationship("Groupe", back_populates="etudiants")

    @property
    def profil_libelle(self):
        return PROFILS[self.profil]


class Module(Base):
    __tablename__ = "modules"
    id = Column(Integer, primary_key=True)
    intitule = Column(String, nullable=False)
    specialite = Column(String, nullable=False)
    niveau = Column(String, nullable=False)
    vol_cm = Column(Integer, default=0)
    vol_td = Column(Integer, default=0)
    vol_tp = Column(Integer, default=0)
    seuil_absence = Column(Float, default=20.0)  # % d'absences (P-05)
    departement_id = Column(ForeignKey("departements.id"))
    enseignant_id = Column(ForeignKey("utilisateurs.id"))
    enseignant = relationship("Utilisateur")
    groupes = relationship("Groupe", secondary=groupe_module, back_populates="modules")


class Salle(Base):
    __tablename__ = "salles"
    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False)
    batiment = Column(String)
    capacite = Column(Integer)
    type_salle = Column(String(20), nullable=False, default="td")  # amphi / td / laboratoire
    equipements = Column(String, default="")
    statut = Column(String, default="disponible")  # disponible / maintenance (mock R13)


class Seance(Base):
    __tablename__ = "seances"
    id = Column(Integer, primary_key=True)
    module_id = Column(ForeignKey("modules.id"), nullable=False)
    type = Column(String, nullable=False)  # CM / TD / TP
    groupe_id = Column(ForeignKey("groupes.id"), nullable=False)
    enseignant_id = Column(ForeignKey("utilisateurs.id"), nullable=False)
    salle_id = Column(ForeignKey("salles.id"), nullable=False)
    jour = Column(String, nullable=False)  # dimanche..jeudi
    creneau = Column(String, nullable=False)  # ex. "08:00-09:30"
    semestre = Column(String, default="S1")
    statut = Column(String, default="brouillon")  # brouillon / publiee / rattrapage
    appel_ouvert_le = Column(DateTime)  # M3 : dernière ouverture de l'appel (QR ou web) par l'enseignant
    module = relationship("Module")
    groupe = relationship("Groupe")
    enseignant = relationship("Utilisateur")
    salle = relationship("Salle")
    occurrences = relationship("SeanceDatee", back_populates="seance",
                               order_by="SeanceDatee.date")


class SeanceDatee(Base):
    __tablename__ = "seances_datees"
    __table_args__ = (UniqueConstraint("seance_id", "date", name="uq_seance_datee_date"),)
    id = Column(Integer, primary_key=True)
    seance_id = Column(ForeignKey("seances.id"), nullable=False)
    date = Column(Date, nullable=False)
    creneau = Column(String, nullable=False)
    statut = Column(String, nullable=False, default="prevue")  # prevue / annulee
    seance = relationship("Seance", back_populates="occurrences")


class Examen(Base):
    __tablename__ = "examens"
    id = Column(Integer, primary_key=True)
    module_id = Column(ForeignKey("modules.id"), nullable=False)
    type = Column(String, nullable=False)  # CM / TD / TP
    groupe_id = Column(ForeignKey("groupes.id"), nullable=False)
    enseignant_id = Column(ForeignKey("utilisateurs.id"), nullable=False)
    salle_id = Column(ForeignKey("salles.id"), nullable=False)
    date = Column(Date, nullable=False)
    creneau = Column(String, nullable=False)
    semestre = Column(String, nullable=False, default="S1")
    statut = Column(String, nullable=False, default="brouillon")  # brouillon / publie
    module = relationship("Module")
    groupe = relationship("Groupe")
    enseignant = relationship("Utilisateur")
    salle = relationship("Salle")


class AbsenceEnseignant(Base):
    """M3 : absence d'un enseignant pour UNE date d'une séance récurrente."""
    __tablename__ = "absences_enseignant"
    __table_args__ = (UniqueConstraint("seance_id", "date", name="uq_absence_seance_date"),)
    id = Column(Integer, primary_key=True)
    seance_id = Column(ForeignKey("seances.id"), nullable=False)
    enseignant_id = Column(ForeignKey("utilisateurs.id"), nullable=False)
    date = Column(Date, nullable=False)
    origine = Column(String, nullable=False)  # declaree (à l'avance) / detectee (appel non ouvert +15 min)
    statut = Column(String, nullable=False)  # declaree / presumee / confirmee / levee
    motif = Column(Text)  # motif donné par l'enseignant à la déclaration
    justification = Column(Text)  # régularisation a posteriori par l'enseignant
    decision_motif = Column(Text)  # motif de la décision du chef
    decideur_id = Column(ForeignKey("utilisateurs.id"))
    date_decision = Column(DateTime)
    cree_le = Column(DateTime, default=datetime.now)
    seance = relationship("Seance")
    enseignant = relationship("Utilisateur", foreign_keys=[enseignant_id])
    decideur = relationship("Utilisateur", foreign_keys=[decideur_id])


class Presence(Base):
    __tablename__ = "presences"
    id = Column(Integer, primary_key=True)
    seance_id = Column(ForeignKey("seances.id"), nullable=False)
    etudiant_id = Column(ForeignKey("utilisateurs.id"), nullable=False)
    statut = Column(String, default="present")  # present / absent
    mode = Column(String, default="web")  # web / QR
    justification = Column(String, default="non_justifiee")  # non_justifiee / justifiee
    horodatage = Column(DateTime, default=datetime.now)
    seance = relationship("Seance")
    etudiant = relationship("Utilisateur")


class Justificatif(Base):
    __tablename__ = "justificatifs"
    id = Column(Integer, primary_key=True)
    presence_id = Column(ForeignKey("presences.id"), nullable=False)
    fichier = Column(String, nullable=False)
    statut = Column(String, default="en_attente")  # en_attente / accepte / refuse
    motif = Column(Text)
    validateur_id = Column(ForeignKey("utilisateurs.id"))
    date_depot = Column(DateTime, default=datetime.now)
    presence = relationship("Presence")


class Ressource(Base):
    __tablename__ = "ressources"
    id = Column(Integer, primary_key=True)
    module_id = Column(ForeignKey("modules.id"), nullable=False)
    titre = Column(String, nullable=False)
    type = Column(String, nullable=False)  # cours / td / annale / bibliographie
    auteur_id = Column(ForeignKey("utilisateurs.id"))
    module = relationship("Module")
    auteur = relationship("Utilisateur")
    versions = relationship("RessourceVersion", back_populates="ressource",
                            order_by="RessourceVersion.numero.desc()")


class RessourceVersion(Base):
    __tablename__ = "ressource_versions"
    id = Column(Integer, primary_key=True)
    ressource_id = Column(ForeignKey("ressources.id"), nullable=False)
    numero = Column(Integer, nullable=False)
    fichier = Column(String, nullable=False)  # chemin relatif dans UPLOAD_DIR
    nom_original = Column(String)
    taille = Column(Integer)
    auteur_id = Column(ForeignKey("utilisateurs.id"))
    date = Column(DateTime, default=datetime.now)
    ressource = relationship("Ressource", back_populates="versions")
    auteur = relationship("Utilisateur")


class Notification(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True)
    destinataire_id = Column(ForeignKey("utilisateurs.id"), nullable=False, index=True)
    message = Column(String, nullable=False)
    lien = Column(String)
    date = Column(DateTime, default=datetime.now)
    lue = Column(Boolean, default=False)


class JournalAction(Base):
    __tablename__ = "journal_actions"
    id = Column(Integer, primary_key=True)
    utilisateur_id = Column(ForeignKey("utilisateurs.id"))
    action = Column(String, nullable=False)
    objet = Column(String)
    horodatage = Column(DateTime, default=datetime.now)
    utilisateur = relationship("Utilisateur")
