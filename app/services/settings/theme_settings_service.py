"""Personnalisation des couleurs de l'identité graphique (mission
« Valorisation de l'identité visuelle », Priorité 2) — persistée dans la
table clé-valeur ``parametres`` existante (voir
``app.repositories.parameter_repository``), même mécanisme que
``CompanySettingsService``/``BackupService``, réutilisé tel quel plutôt que
d'ajouter une nouvelle table.

Seules les 5 couleurs de :class:`~app.resources.AppTheme` sont
personnalisables (boutons/actions, navigation latérale) — jamais les
couleurs fonctionnelles (succès/erreur/avertissement/information) ni les
accents décoratifs des graphiques et cartes KPI, qui restent toujours fixes
(voir ``app/resources/styles/app.qss`` et ``app.resources._theme_tokens``,
qui ne substituent jamais ces couleurs-là). Ce service ne connaît jamais
``app.qss`` lui-même : il ne fait que lire/écrire/valider les 5 couleurs,
``app.resources.load_stylesheet`` est seul responsable de les appliquer à
la feuille de style."""
from __future__ import annotations

import re
from typing import Optional

from app.config.settings import Settings, get_settings
from app.db.session import session_scope
from app.models.audit import AuditLog
from app.models.enums import ResultatAudit
from app.repositories.parameter_repository import ParameterRepository
from app.resources import AppTheme, DEFAULT_THEME
from app.services.auth.permission_service import PermissionService
from app.utils.exceptions import ValidationError
from app.utils.logging_config import get_logger

logger = get_logger("services.settings.theme")

_KEY_PRIMARY = "theme.primary"
_KEY_SECONDARY = "theme.secondary"
_KEY_MENU_BACKGROUND = "theme.menu_background"
_KEY_MENU_TEXT = "theme.menu_text"
_KEY_MENU_SELECTED = "theme.menu_selected"

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_FIELD_LABELS = {
    "primary": "couleur principale",
    "secondary": "couleur secondaire",
    "menu_background": "couleur de fond des menus",
    "menu_text": "couleur du texte des menus",
    "menu_selected": "couleur des éléments de menu sélectionnés",
}


def _validate_hex_color(value: str, field_name: str) -> str:
    """Un code hexadécimal à 6 chiffres, toujours précédé de ``#`` (ex.
    ``#2563EB``) — jamais une forme courte (``#FFF``) ni un nom de couleur
    CSS, pour que la valeur stockée soit directement réutilisable telle
    quelle dans ``app.qss`` sans normalisation supplémentaire."""
    value = (value or "").strip()
    if not _HEX_COLOR_RE.match(value):
        label = _FIELD_LABELS.get(field_name, field_name)
        raise ValidationError(
            f"La {label} doit être un code hexadécimal à 6 chiffres précédé de « # » "
            f"(ex. « #2563EB »), jamais « {value} »."
        )
    return value.upper()


def get_effective_theme(settings: Optional[Settings] = None) -> AppTheme:
    """Thème actif pour l'affichage — fonction autonome, sans vérification
    de permission (même convention que ``get_effective_currency``) :
    utilisée par ``app.main`` au démarrage pour construire la feuille de
    style, jamais réservée à l'Administrateur. Retourne
    :data:`~app.resources.DEFAULT_THEME` tant qu'aucune couleur n'a jamais
    été personnalisée — un poste qui ne configure jamais rien obtient un
    rendu strictement identique à l'ancienne feuille de style codée en
    dur."""
    effective_settings = settings or get_settings()
    with session_scope(effective_settings) as session:
        repo = ParameterRepository(session)
        primary = repo.get_value(_KEY_PRIMARY)
        secondary = repo.get_value(_KEY_SECONDARY)
        menu_background = repo.get_value(_KEY_MENU_BACKGROUND)
        menu_text = repo.get_value(_KEY_MENU_TEXT)
        menu_selected = repo.get_value(_KEY_MENU_SELECTED)
    return AppTheme(
        primary=primary or DEFAULT_THEME.primary,
        secondary=secondary or DEFAULT_THEME.secondary,
        menu_background=menu_background or DEFAULT_THEME.menu_background,
        menu_text=menu_text or DEFAULT_THEME.menu_text,
        menu_selected=menu_selected or DEFAULT_THEME.menu_selected,
    )


class ThemeSettingsService:
    def __init__(self, permission_service: PermissionService, settings: Optional[Settings] = None) -> None:
        self._permissions = permission_service
        self._settings = settings

    def _acting_user_id(self) -> Optional[int]:
        current_user = self._permissions.current_user
        return current_user.id if current_user else None

    def _effective_settings(self) -> Settings:
        return self._settings or get_settings()

    def _audit(self, action: str, resultat: ResultatAudit, details: Optional[str] = None) -> None:
        with session_scope(self._settings) as session:
            session.add(
                AuditLog(
                    user_id=self._acting_user_id(), action=action, entite="parametres",
                    entite_id=None, resultat=resultat, details=details,
                )
            )

    def get_theme(self) -> AppTheme:
        self._permissions.require_permission("SETTINGS_VIEW")
        return get_effective_theme(self._settings)

    def update_theme(
        self, *, primary: str, secondary: str, menu_background: str, menu_text: str, menu_selected: str,
    ) -> AppTheme:
        self._permissions.require_permission("SETTINGS_UPDATE")

        theme = AppTheme(
            primary=_validate_hex_color(primary, "primary"),
            secondary=_validate_hex_color(secondary, "secondary"),
            menu_background=_validate_hex_color(menu_background, "menu_background"),
            menu_text=_validate_hex_color(menu_text, "menu_text"),
            menu_selected=_validate_hex_color(menu_selected, "menu_selected"),
        )

        with session_scope(self._settings) as session:
            repo = ParameterRepository(session)
            repo.set_value(_KEY_PRIMARY, theme.primary)
            repo.set_value(_KEY_SECONDARY, theme.secondary)
            repo.set_value(_KEY_MENU_BACKGROUND, theme.menu_background)
            repo.set_value(_KEY_MENU_TEXT, theme.menu_text)
            repo.set_value(_KEY_MENU_SELECTED, theme.menu_selected)

        self._audit("SETTINGS_THEME_UPDATE", ResultatAudit.SUCCES)
        logger.info("Thème de couleurs personnalisé mis à jour.")
        return theme

    def reset_to_default(self) -> AppTheme:
        """Restaure les 5 couleurs par défaut — jamais une suppression des
        clés (qui reviendrait au même via :func:`get_effective_theme`, mais
        laisserait planer une ambiguïté dans l'historique de l'audit entre
        « jamais configuré » et « explicitement réinitialisé ») : les clés
        sont réécrites avec les valeurs de :data:`~app.resources.DEFAULT_THEME`,
        toujours explicitement."""
        self._permissions.require_permission("SETTINGS_UPDATE")

        with session_scope(self._settings) as session:
            repo = ParameterRepository(session)
            repo.set_value(_KEY_PRIMARY, DEFAULT_THEME.primary)
            repo.set_value(_KEY_SECONDARY, DEFAULT_THEME.secondary)
            repo.set_value(_KEY_MENU_BACKGROUND, DEFAULT_THEME.menu_background)
            repo.set_value(_KEY_MENU_TEXT, DEFAULT_THEME.menu_text)
            repo.set_value(_KEY_MENU_SELECTED, DEFAULT_THEME.menu_selected)

        self._audit("SETTINGS_THEME_RESET", ResultatAudit.SUCCES)
        logger.info("Thème de couleurs réinitialisé aux valeurs par défaut.")
        return DEFAULT_THEME
