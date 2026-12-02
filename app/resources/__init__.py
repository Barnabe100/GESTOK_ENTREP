from dataclasses import dataclass
from typing import Optional

from PySide6.QtGui import QColor

from app.utils.runtime_paths import app_root

# Résolu depuis la racine applicative plutôt que ``Path(__file__).parent`` :
# reste valable une fois packagé par PyInstaller, où ``__file__`` ne
# correspond plus à un fichier réel sur disque (voir runtime_paths.py).
RESOURCES_DIR = app_root() / "app" / "resources"
STYLES_DIR = RESOURCES_DIR / "styles"
BRANDING_DIR = RESOURCES_DIR / "branding"
ICONS_DIR = RESOURCES_DIR / "icons"

APP_STYLESHEET_PATH = STYLES_DIR / "app.qss"

# Identité visuelle officielle StockManager/SM (lot Identité visuelle) —
# dérivée du logo officiel fourni par le client, jamais redessinée :
# - APP_ICON_PATH : symbole SM + carton isolé (sans texte ni slogan), pour
#   l'icône d'application (fenêtre, barre des tâches, EXE, installateur) ;
#   généré par un simple recadrage technique du logo officiel, voir
#   ``app/resources/branding/README.md``.
# - APP_LOGO_FULL_PATH : logo complet (symbole + texte + slogan), pour les
#   emplacements affichant l'identité complète du produit (ex. À propos).
# - APP_LOGO_OFFICIAL_SOURCE_PATH : fichier officiel fourni par le client,
#   conservé tel quel (archive de référence), jamais utilisé directement au
#   runtime (format WEBP non garanti disponible dans un exécutable
#   PyInstaller packagé sans le plugin Qt correspondant).
APP_ICON_PATH = BRANDING_DIR / "stockmanager_mark.png"
APP_LOGO_FULL_PATH = BRANDING_DIR / "stockmanager_logo_full.png"
APP_LOGO_OFFICIAL_SOURCE_PATH = BRANDING_DIR / "stockmanager_logo_official.webp"


@dataclass(frozen=True)
class AppTheme:
    """Les 5 couleurs personnalisables de l'identité graphique (mission
    « Valorisation de l'identité visuelle », Priorité 2) — jamais plus,
    jamais moins : les couleurs fonctionnelles (succès/erreur/avertissement/
    information) et les accents décoratifs des graphiques/cartes KPI restent
    toujours fixes, quelle que soit cette configuration (voir
    :func:`_theme_tokens`, qui ne substitue que les jetons listés ici).

    Persistée par ``app.services.settings.theme_settings_service`` (table
    ``parametres`` existante, même mécanisme que le reste des paramètres) —
    ce module (``app.resources``) ne connaît jamais ce service : il reste
    une dépendance de bas niveau, utilisée par lui, jamais l'inverse."""

    primary: str = "#2563EB"  # Boutons, actions, éléments actifs.
    secondary: str = "#1E3A5F"  # Teinte de survol de la navigation latérale.
    menu_background: str = "#172B4D"  # Fond de la navigation latérale.
    menu_text: str = "#CBD5E1"  # Texte des éléments de la navigation latérale.
    menu_selected: str = "#2563EB"  # Fond de l'élément de navigation sélectionné.


DEFAULT_THEME = AppTheme()


def contrasting_text_color(hex_color: str) -> str:
    """Texte blanc ou gris foncé (``#1E293B``, couleur de texte principale de
    ``app.qss``) selon lequel des deux offre le meilleur contraste sur
    ``hex_color`` (ratio WCAG simplifié) — jamais un texte blanc fixe qui
    deviendrait illisible si l'utilisateur choisit une couleur claire
    (mission « Valorisation de l'identité visuelle » : « la lisibilité doit
    rester prioritaire »)."""
    color = QColor(hex_color)
    r, g, b, _ = color.getRgb()

    def _channel(value: int) -> float:
        v = value / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)
    dark_text_luminance = 0.0210  # luminance relative de #1E293B, calculée une fois.
    contrast_with_white = (1.0 + 0.05) / (luminance + 0.05)
    contrast_with_dark_text = (luminance + 0.05) / (dark_text_luminance + 0.05)
    return "#FFFFFF" if contrast_with_white >= contrast_with_dark_text else "#1E293B"


def _theme_tokens(theme: AppTheme) -> dict[str, str]:
    """Jetons ``@...@`` substitués dans ``app.qss`` à partir des 5 couleurs
    de :class:`AppTheme` — les teintes de survol/pression/désactivé et les
    textes de contraste ne sont jamais saisis séparément par l'utilisateur :
    ils sont systématiquement dérivés ici (``QColor.lighter``/``darker``,
    :func:`contrasting_text_color`), pour qu'un seul choix de couleur de
    base reste toujours cohérent sur tous les états d'un même composant."""
    primary = QColor(theme.primary)
    menu_bg = QColor(theme.menu_background)
    menu_selected = QColor(theme.menu_selected)

    return {
        "@COLOR_PRIMARY@": theme.primary,
        "@COLOR_PRIMARY_TEXT@": contrasting_text_color(theme.primary),
        "@COLOR_PRIMARY_HOVER@": primary.darker(115).name(),
        "@COLOR_PRIMARY_PRESSED@": primary.darker(132).name(),
        "@COLOR_PRIMARY_DISABLED_BG@": primary.lighter(165).name(),
        "@COLOR_PRIMARY_DISABLED_TEXT@": primary.lighter(230).name(),
        "@COLOR_PRIMARY_TINT@": primary.lighter(190).name(),
        "@COLOR_MENU_BG@": theme.menu_background,
        "@COLOR_MENU_BG_SCROLLBAR@": menu_bg.lighter(180).name(),
        "@COLOR_MENU_TEXT@": theme.menu_text,
        "@COLOR_MENU_SELECTED_BG@": theme.menu_selected,
        "@COLOR_MENU_SELECTED_TEXT@": contrasting_text_color(theme.menu_selected),
        "@COLOR_MENU_HOVER_BG@": theme.secondary,
        "@COLOR_MENU_HOVER_TEXT@": contrasting_text_color(theme.secondary),
    }


def load_stylesheet(theme: Optional[AppTheme] = None) -> str:
    """Charge la feuille de style Qt principale de l'application.

    ``app.qss`` référence les icônes (flèche de QComboBox, coche de
    QCheckBox, calendrier de QDateEdit) via le jeton ``@ICONS_DIR@``,
    remplacé ici par le chemin absolu réel (POSIX, requis par ``url()``
    en QSS même sous Windows) — un chemin relatif codé en dur dans le
    fichier ``.qss`` ne resterait pas valable une fois packagé par
    PyInstaller (même raison que pour ``RESOURCES_DIR`` ci-dessus).

    ``theme`` (mission « Valorisation de l'identité visuelle », Priorité 2) :
    ``app.qss`` référence également un jeu de jetons ``@COLOR_...@`` (voir
    :func:`_theme_tokens`) pour les seuls éléments personnalisables (boutons/
    actions, navigation latérale) — ``None`` applique :data:`DEFAULT_THEME`,
    dont les valeurs reproduisent exactement l'ancienne feuille de style
    codée en dur : une installation qui ne personnalise jamais rien obtient
    un rendu strictement identique à avant cette mission."""
    css = APP_STYLESHEET_PATH.read_text(encoding="utf-8")
    css = css.replace("@ICONS_DIR@", ICONS_DIR.as_posix())
    for token, value in _theme_tokens(theme or DEFAULT_THEME).items():
        css = css.replace(token, value)
    return css
