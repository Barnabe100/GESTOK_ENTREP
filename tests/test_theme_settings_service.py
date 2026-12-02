"""app.services.settings.theme_settings_service — mission « Valorisation de
l'identité visuelle », Priorité 2. Même convention que
tests/test_company_settings_service.py (table ``parametres`` existante,
aucune nouvelle structure)."""
import pytest

from app.resources import DEFAULT_THEME
from app.services.settings.theme_settings_service import get_effective_theme
from app.utils.exceptions import PermissionDeniedError, ValidationError

_VALID_THEME_KWARGS = dict(
    primary="#16A34A", secondary="#7C2D12", menu_background="#0F172A",
    menu_text="#E2E8F0", menu_selected="#F59E0B",
)


# -- permissions --------------------------------------------------------------------


@pytest.mark.parametrize("role_name", ["Gestionnaire de stock", "Vendeur"])
def test_non_admin_roles_without_settings_view_are_denied_get_theme(login_as, role_name) -> None:
    stack, _ = login_as(role_name)

    with pytest.raises(PermissionDeniedError):
        stack.theme.get_theme()


def test_consultation_can_view_but_not_update(login_as) -> None:
    stack, _ = login_as("Consultation")

    stack.theme.get_theme()  # ne doit pas lever.

    with pytest.raises(PermissionDeniedError):
        stack.theme.update_theme(**_VALID_THEME_KWARGS)


@pytest.mark.parametrize("role_name", ["Gestionnaire de stock", "Vendeur", "Consultation"])
def test_non_admin_roles_are_denied_update(login_as, role_name) -> None:
    stack, _ = login_as(role_name)

    with pytest.raises(PermissionDeniedError):
        stack.theme.update_theme(**_VALID_THEME_KWARGS)


@pytest.mark.parametrize("role_name", ["Gestionnaire de stock", "Vendeur", "Consultation"])
def test_non_admin_roles_are_denied_reset(login_as, role_name) -> None:
    stack, _ = login_as(role_name)

    with pytest.raises(PermissionDeniedError):
        stack.theme.reset_to_default()


def test_administrateur_can_view_and_update(login_as) -> None:
    stack, _ = login_as("Administrateur")

    stack.theme.update_theme(**_VALID_THEME_KWARGS)
    theme = stack.theme.get_theme()

    assert theme.primary == "#16A34A"


# -- valeurs par défaut ---------------------------------------------------------------


def test_get_theme_before_any_customization_returns_default_theme(login_as) -> None:
    stack, _ = login_as("Administrateur")

    theme = stack.theme.get_theme()

    assert theme == DEFAULT_THEME


def test_get_effective_theme_is_callable_without_any_permission(login_as) -> None:
    """Fonction autonome (même convention que ``get_effective_currency``) —
    utilisée par ``app.main`` avant la construction de la pile de services,
    jamais réservée à l'Administrateur."""
    stack, _ = login_as("Vendeur")

    theme = get_effective_theme(stack.settings)

    assert theme == DEFAULT_THEME


# -- persistance ------------------------------------------------------------------------


def test_update_theme_persists_all_five_colors(login_as) -> None:
    stack, _ = login_as("Administrateur")

    updated = stack.theme.update_theme(**_VALID_THEME_KWARGS)

    assert updated.primary == "#16A34A"
    assert updated.secondary == "#7C2D12"
    assert updated.menu_background == "#0F172A"
    assert updated.menu_text == "#E2E8F0"
    assert updated.menu_selected == "#F59E0B"

    reloaded = stack.theme.get_theme()
    assert reloaded == updated


def test_update_theme_normalizes_hex_case_to_uppercase(login_as) -> None:
    stack, _ = login_as("Administrateur")

    updated = stack.theme.update_theme(
        primary="#16a34a", secondary="#7c2d12", menu_background="#0f172a",
        menu_text="#e2e8f0", menu_selected="#f59e0b",
    )

    assert updated.primary == "#16A34A"
    assert updated.menu_selected == "#F59E0B"


def test_get_effective_theme_reflects_saved_customization(login_as) -> None:
    stack, _ = login_as("Administrateur")
    stack.theme.update_theme(**_VALID_THEME_KWARGS)

    assert get_effective_theme(stack.settings).primary == "#16A34A"


def test_reset_to_default_restores_all_five_colors(login_as) -> None:
    stack, _ = login_as("Administrateur")
    stack.theme.update_theme(**_VALID_THEME_KWARGS)

    restored = stack.theme.reset_to_default()

    assert restored == DEFAULT_THEME
    assert stack.theme.get_theme() == DEFAULT_THEME


# -- validations --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "invalid_value",
    ["2563EB", "#2563E", "#2563EBF", "pas une couleur", "", "   ", "#GGGGGG", "rouge"],
)
def test_update_theme_rejects_invalid_hex_colors(login_as, invalid_value) -> None:
    stack, _ = login_as("Administrateur")

    with pytest.raises(ValidationError):
        stack.theme.update_theme(
            primary=invalid_value, secondary="#7C2D12", menu_background="#0F172A",
            menu_text="#E2E8F0", menu_selected="#F59E0B",
        )


def test_update_theme_rejects_invalid_colors_without_persisting_any_of_the_five(login_as) -> None:
    """Une validation échouée sur UN SEUL champ ne doit jamais enregistrer
    partiellement les quatre autres — la transaction ne doit laisser aucune
    trace d'une tentative refusée."""
    stack, _ = login_as("Administrateur")

    with pytest.raises(ValidationError):
        stack.theme.update_theme(
            primary="#16A34A", secondary="pas une couleur", menu_background="#0F172A",
            menu_text="#E2E8F0", menu_selected="#F59E0B",
        )

    assert stack.theme.get_theme() == DEFAULT_THEME


# -- audit ----------------------------------------------------------------------------


def test_update_theme_is_audited(login_as):
    from app.config.settings import get_settings
    from app.db.session import session_scope
    from app.models.audit import AuditLog

    stack, _ = login_as("Administrateur")

    stack.theme.update_theme(**_VALID_THEME_KWARGS)

    with session_scope(get_settings()) as session:
        rows = session.query(AuditLog).filter_by(action="SETTINGS_THEME_UPDATE").all()
    assert len(rows) == 1


def test_reset_to_default_is_audited(login_as):
    from app.config.settings import get_settings
    from app.db.session import session_scope
    from app.models.audit import AuditLog

    stack, _ = login_as("Administrateur")
    stack.theme.update_theme(**_VALID_THEME_KWARGS)

    stack.theme.reset_to_default()

    with session_scope(get_settings()) as session:
        rows = session.query(AuditLog).filter_by(action="SETTINGS_THEME_RESET").all()
    assert len(rows) == 1
