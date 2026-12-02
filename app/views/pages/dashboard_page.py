"""Page Dashboard : synthèse et visualisation, strictement en lecture seule
(§9-10 du cahier des charges de cette phase).

Cette page n'appelle jamais ``StockService`` ni aucun service métier en
écriture : elle ne consulte que :class:`DashboardService` (lui-même
strictement lecture seule, voir son docstring). Aucune requête SQL ni
logique d'agrégation ici — uniquement construction de widgets/graphiques à
partir des DTO déjà calculés par le service (architecture UI -> Services ->
Repositories, §9).

Les accès rapides (§12) réutilisent le mécanisme de navigation de
``MainWindow`` (callback ``on_navigate``) et respectent individuellement la
permission du module cible : un bouton n'est jamais affiché vers un module
que l'utilisateur ne peut pas utiliser.

Refonte visuelle globale (identité graphique StockManager Desktop) :
réorganisation complète de la présentation (grille de cartes KPI avec
accent coloré par nature d'indicateur, graphiques en cartes homogènes,
accès rapides en disposition en flux pour ne jamais déborder
horizontalement) — aucune donnée ni aucun calcul métier n'est modifié par
cette refonte, uniquement sa présentation. Voir ``app/views/design_system.py``
pour les composants réutilisables (``KpiCard``, ``FlowLayout``) et
``app/resources/styles/app.qss`` pour la feuille de style globale.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtCharts import (
    QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView, QPieSeries, QPieSlice, QValueAxis,
)
from PySide6.QtGui import QCursor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDateEdit,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app.models.enums import TypeMouvement
from app.services.auth.permission_service import PermissionService
from app.services.dashboard.dashboard_preferences import load_selected_kpis, save_selected_kpis
from app.services.dashboard.dashboard_service import DashboardOverview, DashboardService, default_period
from app.services.settings.company_settings_service import get_company_profile, get_effective_currency
from app.utils.exceptions import AppError
from app.utils.money import format_money
from app.utils.quantity import format_quantity
from app.views.common import date_to_qdate
from app.views.dashboard_kpi_settings_dialog import DashboardKpiSettingsDialog, KpiOption
from app.views.design_system import (
    COLOR_DANGER,
    COLOR_INDIGO,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_TEXT_SECONDARY,
    COLOR_VIOLET,
    COLOR_WARNING,
    FlowLayout,
    KpiCard,
    qcolor,
)

# Message affiché à la place d'un graphique/tableau lorsque la section est
# vide parce que la permission source manque — jamais confondu avec
# l'absence réelle de données sur la période (§ lot dates/permissions) :
# une absence de permission n'est jamais présentée comme une absence de
# données.
_PERMISSION_MISSING_MESSAGE = "Vous n'avez pas la permission de consulter cette information."

# Mission « Valorisation de l'identité visuelle » : hauteur maximale du
# logo dans l'en-tête du tableau de bord — modeste par rapport à l'aperçu
# de la page Paramètres (``_LOGO_PREVIEW_SIZE`` = 160, une vignette de
# consultation dédiée) : ici, le logo ne doit jamais dominer visuellement
# les indicateurs qui restent l'objet principal de cette page.
_BRANDING_LOGO_MAX_HEIGHT = 56

# Permissions requises pour chaque accès rapide (§12) — jamais affiché si
# l'utilisateur courant ne les a pas, indépendamment de DASHBOARD_VIEW.
_NAVIGATION_TARGETS: list[tuple[str, str, str, Optional[str]]] = [
    # (libellé bouton, module cible, permission requise, préréglage rapport)
    ("Voir les ventes", "Ventes", "SALE_VIEW", None),
    ("Voir les entrées", "Entrées", "STOCK_ENTRY_VIEW", None),
    ("Voir les sorties", "Sorties", "STOCK_EXIT_VIEW", None),
    ("Voir les mouvements", "Mouvements", "STOCK_MOVEMENT_VIEW", None),
]

# Couleur associée à chaque type de mouvement dans le tableau « Activité
# récente » (§4.6) — purement cosmétique, jamais une donnée recalculée :
# la valeur affichée reste strictement ``movement.type.value`` tel que
# fourni par le service.
_MOVEMENT_TYPE_COLORS: dict[TypeMouvement, str] = {
    TypeMouvement.ENTREE: COLOR_SUCCESS,
    TypeMouvement.SORTIE: COLOR_WARNING,
    TypeMouvement.VENTE: COLOR_PRIMARY,
    TypeMouvement.ANNULATION: COLOR_DANGER,
}

# Nombre de catégories sur l'axe X au-delà duquel les étiquettes sont
# inclinées pour rester lisibles sans se chevaucher — purement une
# question de rendu, jamais un filtrage des données réellement tracées
# (toutes les catégories fournies par le service restent sur le graphique).
_AXIS_LABEL_ROTATION_THRESHOLD = 10


@dataclass(frozen=True)
class _KpiDef:
    """Un indicateur personnalisable du Dashboard (Mission 3, §6) : identité
    stable (``id``, utilisé pour la persistance des préférences — voir
    ``dashboard_preferences.py``), présentation (``label``/``icon``/
    ``accent``, repris tels quels par ``KpiCard``) et catégorie d'affichage
    pour la fenêtre de personnalisation."""

    id: str
    label: str
    icon: str
    accent: str
    category: str
    permission: Callable[[PermissionService], bool]


# Les 10 indicateurs déjà existants avant cette mission conservent leurs
# libellé/icône/accent d'origine à l'identique (voir _build_kpi_grid de la
# refonte visuelle globale) ; §6.1 ajoute 4 indicateurs Locations, dont la
# définition de « montant des locations » est documentée sur
# ``RentalKpis`` (montant RÉELLEMENT FACTURÉ, jamais la caution/un paiement
# encaissé). Pas d'indicateur « Locations en retard » : voir le docstring
# de ``RentalKpis`` — le modèle métier ne porte aucune date d'échéance.
_KPI_DEFINITIONS: list[_KpiDef] = [
    _KpiDef("articles", "Articles actifs", "📦", "blue", "Stock", lambda p: p.has_permission("ARTICLE_VIEW")),
    _KpiDef("stock_value", "Valeur du stock", "💰", "indigo", "Stock", lambda p: p.has_permission("REPORT_VIEW")),
    _KpiDef(
        "stock_quantity", "Quantité en stock", "📊", "blue", "Stock", lambda p: p.has_permission("REPORT_VIEW")
    ),
    _KpiDef("low_stock", "Stock faible", "⚠", "orange", "Stock", lambda p: p.has_permission("REPORT_VIEW")),
    _KpiDef("out_of_stock", "Ruptures", "⛔", "red", "Stock", lambda p: p.has_permission("REPORT_VIEW")),
    _KpiDef(
        "sales_amount", "Chiffre d'affaires (période)", "📈", "green", "Activité commerciale",
        lambda p: p.has_permission("SALE_VIEW") or p.has_permission("REPORT_VIEW"),
    ),
    _KpiDef(
        "sales_count", "Ventes (période)", "🛒", "blue", "Activité commerciale",
        lambda p: p.has_permission("SALE_VIEW") or p.has_permission("REPORT_VIEW"),
    ),
    _KpiDef(
        "entries", "Entrées (période)", "⬇", "green", "Activité commerciale",
        lambda p: p.has_permission("REPORT_VIEW"),
    ),
    _KpiDef(
        "exits", "Sorties (période)", "⬆", "orange", "Activité commerciale",
        lambda p: p.has_permission("REPORT_VIEW"),
    ),
    _KpiDef(
        "rental_count", "Locations (période)", "🔑", "blue", "Locations",
        lambda p: p.has_permission("LOCATION_VIEW"),
    ),
    _KpiDef(
        "rental_amount", "Montant des locations (période)", "💶", "violet", "Locations",
        lambda p: p.has_permission("LOCATION_VIEW"),
    ),
    _KpiDef(
        "rental_in_progress", "Locations en cours", "⏳", "indigo", "Locations",
        lambda p: p.has_permission("LOCATION_VIEW"),
    ),
    _KpiDef(
        "rental_returns", "Retours (période)", "↩", "green", "Locations",
        lambda p: p.has_permission("LOCATION_VIEW"),
    ),
    _KpiDef(
        "inventories", "Inventaires (période)", "📋", "violet", "Gestion",
        lambda p: p.has_permission("REPORT_VIEW"),
    ),
]

# Sélection par défaut (§6.4 : « huit à dix KPI visibles par défaut au
# maximum ») — les 10 déjà affichés avant cette mission, inchangés : les 4
# nouveaux indicateurs Locations sont disponibles via « Personnaliser le
# tableau de bord », jamais imposés d'office à un Dashboard déjà en place.
_DEFAULT_KPI_IDS: list[str] = [
    "articles", "stock_value", "low_stock", "out_of_stock", "sales_amount",
    "stock_quantity", "entries", "exits", "sales_count", "inventories",
]


def _decimal_to_float(value: Decimal) -> float:
    """Conversion strictement pour l'affichage graphique (géométrie des
    barres/secteurs) — jamais utilisée pour un calcul métier ; tous les
    montants affichés en texte restent formatés depuis le ``Decimal``
    d'origine via ``format_money``."""
    return float(value)


def _section_title(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setProperty("role", "sectionTitle")
    return label


def _card_frame(parent: QWidget) -> QFrame:
    """Carte blanche homogène (§4.4 : « graphiques dans des cartes
    homogènes ») — même composant pour les trois graphiques et le tableau
    des articles en stock faible, pour une présentation strictement
    identique entre ces quatre sections."""
    frame = QFrame(parent)
    frame.setObjectName("card")
    return frame


class DashboardPage(QWidget):
    def __init__(
        self,
        dashboard_service: DashboardService,
        permission_service: PermissionService,
        on_navigate: Optional[Callable[[str, Optional[str]], bool]] = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._dashboard_service = dashboard_service
        self._permissions = permission_service
        self._on_navigate = on_navigate
        # Relue à chaque refresh() (voir refresh()) plutôt qu'une seule fois
        # ici : un changement de devise dans Paramètres pendant que le
        # Dashboard est déjà ouvert doit se refléter au prochain rafraîchissement.
        self._currency_code = get_effective_currency()
        # Données brutes des graphiques, conservées pour que les gestionnaires
        # de survol (tooltips) retrouvent la valeur exacte (Decimal) associée
        # à l'index survolé, plutôt que de la reconstruire depuis le float
        # utilisé pour la géométrie des barres (voir _decimal_to_float).
        self._sales_chart_points: list = []
        self._category_chart_rows: list = []
        self._rental_chart_points: list = []

        # Le contenu (KPI + graphiques + tableaux) peut dépasser la hauteur
        # disponible sur une petite fenêtre — enveloppé dans un QScrollArea
        # pour rester accessible plutôt que d'être coupé. setWidgetResizable
        # fait suivre la largeur du contenu à celle de la zone visible, donc
        # aucun défilement horizontal parasite ; seul un défilement vertical
        # apparaît si nécessaire.
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        outer_layout.addWidget(scroll_area)

        content = QWidget(scroll_area)
        content.setObjectName("pageContainer")
        scroll_area.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(18)

        self._branding_header = self._build_branding_header()
        layout.addWidget(self._branding_header)
        layout.addWidget(self._build_period_card())
        self._kpi_flow = self._build_kpi_grid()
        layout.addLayout(self._kpi_flow)
        self._selected_kpi_ids = self._load_initial_kpi_selection()
        self._apply_kpi_selection(self._selected_kpi_ids)

        self.status_label = QLabel("", self)
        self.status_label.setProperty("status", "danger")
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        layout.addLayout(self._build_charts_grid())
        layout.addLayout(self._build_alerts_row())
        layout.addWidget(_section_title("Activité récente", self))
        layout.addLayout(self._build_recent_activity_box())

        period_from, period_to = default_period()
        self._refresh_date_bounds()
        self.date_from_edit.setDate(date_to_qdate(period_from))
        self.date_to_edit.setDate(date_to_qdate(period_to))

        self.refresh_button.clicked.connect(self.refresh)
        self.refresh()

    # -- construction ---------------------------------------------------------------

    def _build_branding_header(self) -> QFrame:
        """Identité visuelle de l'entreprise cliente (logo + slogan) en
        tête du tableau de bord (mission « Valorisation de l'identité
        visuelle ») — réutilise tel quel le logo déjà géré par la page
        Paramètres (``CompanySettingsService``/``get_company_profile``),
        jamais un second mécanisme de gestion. Masquée entièrement
        (``setVisible(False)``) si ni logo ni slogan ne sont renseignés,
        pour ne jamais laisser un bandeau vide au-dessus des indicateurs —
        voir :meth:`_apply_branding`, appelée à la construction et à
        chaque :meth:`refresh`."""
        card = _card_frame(self)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(14)

        self.branding_logo_label = QLabel(card)
        self.branding_logo_label.setFixedHeight(_BRANDING_LOGO_MAX_HEIGHT)
        self.branding_logo_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        row.addWidget(self.branding_logo_label)

        self.branding_slogan_label = QLabel(card)
        self.branding_slogan_label.setProperty("role", "secondary")
        self.branding_slogan_label.setStyleSheet("font-style: italic;")
        self.branding_slogan_label.setWordWrap(True)
        row.addWidget(self.branding_slogan_label, stretch=1)

        # Jamais appelé ici : ``self._branding_header`` (utilisé par
        # _apply_branding) n'est affecté par l'appelant qu'après le retour
        # de cette méthode — voir __init__, où refresh() (qui appelle
        # _apply_branding) s'exécute de toute façon avant le premier
        # affichage réel de la page.
        return card

    def _apply_branding(self) -> None:
        """Relit le profil entreprise (logo/slogan) — fonction autonome,
        sans permission requise (voir ``get_company_profile``), donc
        jamais de ``AppError`` à intercepter ici, contrairement au reste
        de :meth:`refresh`. Rappelée à chaque rafraîchissement (même
        principe que la devise, voir :meth:`refresh`) : un changement de
        logo ou de slogan effectué dans Paramètres pendant que le tableau
        de bord est déjà ouvert se reflète dès le prochain « Actualiser »
        ou dès que l'utilisateur revient sur cette page (voir
        ``MainWindow._on_navigation_changed``, qui appelle déjà
        ``refresh()`` à chaque navigation)."""
        profile = get_company_profile()

        has_logo = False
        if profile.logo_path is not None and profile.logo_path.exists():
            pixmap = QPixmap(str(profile.logo_path))
            if not pixmap.isNull():
                self.branding_logo_label.setPixmap(
                    pixmap.scaledToHeight(_BRANDING_LOGO_MAX_HEIGHT, Qt.TransformationMode.SmoothTransformation)
                )
                has_logo = True
        if not has_logo:
            self.branding_logo_label.setPixmap(QPixmap())
        self.branding_logo_label.setVisible(has_logo)

        slogan = (profile.slogan or "").strip()
        self.branding_slogan_label.setText(slogan)
        self.branding_slogan_label.setVisible(bool(slogan))

        self._branding_header.setVisible(has_logo or bool(slogan))

    def _build_period_card(self) -> QFrame:
        """Zone de sélection de période (§4.2) : regroupée dans une carte
        dédiée, pour se distinguer clairement du contenu qu'elle filtre —
        fonctionnement du filtrage et du bouton Actualiser strictement
        inchangé."""
        card = _card_frame(self)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(10)

        period_label = QLabel("Période", self)
        period_label.setProperty("role", "secondary")
        row.addWidget(period_label)

        row.addWidget(QLabel("du", self))
        self.date_from_edit = QDateEdit(self)
        self.date_from_edit.setCalendarPopup(True)
        self.date_from_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_from_edit.setMinimumWidth(150)
        # Quand la date de début change, la date de fin ne doit jamais
        # pouvoir devenir antérieure (§ lot dates) — QDateEdit ajuste
        # automatiquement sa valeur courante si elle tombe sous le nouveau
        # minimum, aucune logique de correction manuelle nécessaire ici.
        self.date_from_edit.dateChanged.connect(self._on_date_from_changed)
        row.addWidget(self.date_from_edit)
        row.addWidget(QLabel("au", self))
        self.date_to_edit = QDateEdit(self)
        self.date_to_edit.setCalendarPopup(True)
        self.date_to_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_to_edit.setMinimumWidth(150)
        row.addWidget(self.date_to_edit)
        row.addStretch(1)
        # Action clairement identifiable (§6.2) : ouvre la fenêtre de
        # personnalisation des KPI — neutre (jamais colorée comme une
        # action de validation), placée à côté d'Actualiser pour rester
        # visible sans encombrer le reste de l'en-tête.
        self.customize_button = QPushButton("Personnaliser le tableau de bord", self)
        self.customize_button.clicked.connect(self._on_customize_clicked)
        row.addWidget(self.customize_button)
        self.refresh_button = QPushButton("Actualiser", self)
        self.refresh_button.setProperty("variant", "primary")
        row.addWidget(self.refresh_button)
        return card

    def _on_date_from_changed(self, new_date) -> None:
        self.date_to_edit.setMinimumDate(new_date)

    def _refresh_date_bounds(self) -> None:
        """``date_debut``/``date_fin`` ne peuvent jamais dépasser aujourd'hui
        (§ lot dates), et ``date_fin`` ne peut jamais être antérieure à
        ``date_debut``. Recalculé à chaque appel — jamais une date du jour
        figée à la construction — pour rester exact si le Dashboard reste
        ouvert d'un jour sur l'autre."""
        today_qdate = date_to_qdate(date.today())
        self.date_from_edit.setMaximumDate(today_qdate)
        self.date_to_edit.setMaximumDate(today_qdate)
        self.date_to_edit.setMinimumDate(self.date_from_edit.date())

    def _build_kpi_grid(self) -> FlowLayout:
        """Grille équilibrée des indicateurs (§4.3, enrichie §6.1), en
        disposition en flux (``FlowLayout``) : s'adapte à la largeur de
        fenêtre disponible (1366 comme 1920) en répartissant naturellement
        les cartes sur plusieurs lignes, sans jamais déborder
        horizontalement.

        Les 14 cartes (10 historiques + 4 Locations, voir
        ``_KPI_DEFINITIONS``) sont TOUTES construites ici et ajoutées une
        seule fois au flux — la personnalisation (§6.2) n'en bascule que la
        visibilité (voir ``_apply_kpi_selection``), jamais une
        reconstruction : ``FlowLayout`` ignore déjà nativement tout widget
        invisible lors de la disposition (voir ``design_system.FlowLayout``),
        qui se réorganise donc automatiquement selon le nombre de cartes
        réellement affichées."""
        flow = FlowLayout(spacing=14)
        self._kpi_cards: dict[str, KpiCard] = {}

        for kpi in _KPI_DEFINITIONS:
            card = KpiCard(kpi.label, kpi.icon, kpi.accent, self)
            card.setMinimumWidth(190)
            card.setMinimumHeight(84)
            self._kpi_cards[kpi.id] = card
            flow.addWidget(card)

        # Alias historiques (refonte visuelle globale) — préservés à
        # l'identique pour ne rien casser des écrans/tests déjà écrits
        # contre ces noms d'attributs.
        self.kpi_articles_card = self._kpi_cards["articles"]
        self.kpi_articles_label = self.kpi_articles_card.value_label
        self.kpi_stock_value_card = self._kpi_cards["stock_value"]
        self.kpi_stock_value_label = self.kpi_stock_value_card.value_label
        self.kpi_low_stock_card = self._kpi_cards["low_stock"]
        self.kpi_low_stock_label = self.kpi_low_stock_card.value_label
        self.kpi_out_of_stock_card = self._kpi_cards["out_of_stock"]
        self.kpi_out_of_stock_label = self.kpi_out_of_stock_card.value_label
        self.kpi_sales_card = self._kpi_cards["sales_amount"]
        self.kpi_sales_label = self.kpi_sales_card.value_label
        self.kpi_stock_quantity_card = self._kpi_cards["stock_quantity"]
        self.kpi_stock_quantity_label = self.kpi_stock_quantity_card.value_label
        self.kpi_entries_card = self._kpi_cards["entries"]
        self.kpi_entries_label = self.kpi_entries_card.value_label
        self.kpi_exits_card = self._kpi_cards["exits"]
        self.kpi_exits_label = self.kpi_exits_card.value_label
        self.kpi_sales_count_card = self._kpi_cards["sales_count"]
        self.kpi_sales_count_label = self.kpi_sales_count_card.value_label
        self.kpi_inventories_card = self._kpi_cards["inventories"]
        self.kpi_inventories_label = self.kpi_inventories_card.value_label

        # Nouveaux indicateurs Locations (§6.1).
        self.kpi_rental_count_card = self._kpi_cards["rental_count"]
        self.kpi_rental_count_label = self.kpi_rental_count_card.value_label
        self.kpi_rental_amount_card = self._kpi_cards["rental_amount"]
        self.kpi_rental_amount_label = self.kpi_rental_amount_card.value_label
        self.kpi_rental_in_progress_card = self._kpi_cards["rental_in_progress"]
        self.kpi_rental_in_progress_label = self.kpi_rental_in_progress_card.value_label
        self.kpi_rental_returns_card = self._kpi_cards["rental_returns"]
        self.kpi_rental_returns_label = self.kpi_rental_returns_card.value_label

        return flow

    # -- personnalisation des KPI (§6.2-6.4) -------------------------------------------

    def _available_kpi_definitions(self) -> list[_KpiDef]:
        """Indicateurs que l'utilisateur courant a le droit de voir — ni
        sélectionnables dans la fenêtre de personnalisation, ni jamais
        affichés, s'il n'a pas la permission source correspondante (§8 :
        « les KPI doivent être calculés uniquement à partir des données
        accessibles à l'utilisateur »)."""
        return [kpi for kpi in _KPI_DEFINITIONS if kpi.permission(self._permissions)]

    def _load_initial_kpi_selection(self) -> list[str]:
        current_user = self._permissions.current_user
        username = current_user.username if current_user is not None else None
        saved = load_selected_kpis(username) if username else None
        available_ids = {kpi.id for kpi in self._available_kpi_definitions()}

        candidate = saved if saved is not None else _DEFAULT_KPI_IDS
        selected = [kpi_id for kpi_id in candidate if kpi_id in available_ids]
        if not selected:
            # Un rôle très restreint ou une sélection enregistrée devenue
            # totalement inaccessible (changement de permissions) ne doit
            # jamais laisser le Dashboard sans aucune carte — retombe sur
            # les indicateurs par défaut encore accessibles.
            selected = [kpi_id for kpi_id in _DEFAULT_KPI_IDS if kpi_id in available_ids]
        return selected

    def _apply_kpi_selection(self, selected_ids: list[str]) -> None:
        selected_set = set(selected_ids)
        for kpi_id, card in self._kpi_cards.items():
            card.setVisible(kpi_id in selected_set)
        self._kpi_flow.invalidate()

    def _on_customize_clicked(self) -> None:
        available = self._available_kpi_definitions()
        options = [KpiOption(kpi.id, kpi.label, kpi.category) for kpi in available]
        available_ids = {kpi.id for kpi in available}
        default_ids = [kpi_id for kpi_id in _DEFAULT_KPI_IDS if kpi_id in available_ids]

        dialog = DashboardKpiSettingsDialog(options, self._selected_kpi_ids, default_ids, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        self._selected_kpi_ids = dialog.selected_ids()
        self._apply_kpi_selection(self._selected_kpi_ids)

        current_user = self._permissions.current_user
        if current_user is not None:
            save_selected_kpis(current_user.username, self._selected_kpi_ids)

    def _build_empty_state_label(self, message: str) -> QLabel:
        """Message affiché à la place d'un graphique/tableau sans donnée —
        jamais un widget simplement vide, jamais un 0 trompeur (§2 de ce
        lot). Masqué par défaut, sa visibilité est basculée par le
        ``_apply_*`` correspondant selon que la période contient des
        données ou non."""
        label = QLabel(message, self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setProperty("role", "secondary")
        label.setVisible(False)
        return label

    def _build_chart_cell(self, title: str, chart_view: QChartView, empty_message: str) -> tuple[QFrame, QLabel]:
        """Un graphique et son message « aucune donnée » partagent la même
        carte : seul l'un des deux est visible à la fois, la carte garde
        donc la hauteur minimale du graphique (§1 : ne pas changer les
        tailles minimales) que l'un ou l'autre soit affiché."""
        container = _card_frame(self)
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(16, 14, 16, 14)
        container_layout.addWidget(_section_title(title, self))
        empty_label = self._build_empty_state_label(empty_message)
        empty_label.setMinimumHeight(chart_view.minimumHeight())
        container_layout.addWidget(chart_view)
        container_layout.addWidget(empty_label)
        return container, empty_label

    def _build_charts_grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.sales_chart_view = QChartView(self)
        self.sales_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.sales_chart_view.setMinimumHeight(260)
        sales_cell, self.sales_empty_label = self._build_chart_cell(
            "Évolution des ventes", self.sales_chart_view, "Aucune vente sur cette période."
        )
        grid.addWidget(sales_cell, 0, 0)

        self.movement_chart_view = QChartView(self)
        self.movement_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.movement_chart_view.setMinimumHeight(260)
        movement_cell, self.movement_empty_label = self._build_chart_cell(
            "Répartition des mouvements", self.movement_chart_view, "Aucun mouvement sur cette période."
        )
        grid.addWidget(movement_cell, 0, 1)

        self.category_value_chart_view = QChartView(self)
        self.category_value_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.category_value_chart_view.setMinimumHeight(260)
        category_cell, self.category_value_empty_label = self._build_chart_cell(
            "Valeur du stock par catégorie", self.category_value_chart_view, "Aucune donnée de stock par catégorie."
        )
        grid.addWidget(category_cell, 1, 0)

        # Évolution des locations (Mission 3, §5) : même présentation que
        # « Évolution des ventes », couleur distincte (violet, voir
        # _apply_rental_chart) — sur sa propre ligne, pleine largeur, pour
        # ne pas resserrer les autres graphiques déjà en place.
        self.rental_chart_view = QChartView(self)
        self.rental_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.rental_chart_view.setMinimumHeight(260)
        rental_cell, self.rental_empty_label = self._build_chart_cell(
            "Évolution des locations", self.rental_chart_view, "Aucune location sur cette période."
        )
        grid.addWidget(rental_cell, 2, 0, 1, 2)

        low_stock_card = _card_frame(self)
        low_stock_box = QVBoxLayout(low_stock_card)
        low_stock_box.setContentsMargins(16, 14, 16, 14)
        low_stock_box.addWidget(_section_title("Articles en stock faible", self))
        self.low_stock_table = QTableWidget(0, 3, self)
        self.low_stock_table.setHorizontalHeaderLabels(["Référence", "Désignation", "Stock actuel / min"])
        self.low_stock_table.horizontalHeader().setStretchLastSection(True)
        self.low_stock_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.low_stock_table.setAlternatingRowColors(True)
        self.low_stock_table.setMinimumHeight(260)
        low_stock_box.addWidget(self.low_stock_table)
        self.low_stock_empty_label = self._build_empty_state_label("Aucun article en stock faible.")
        low_stock_box.addWidget(self.low_stock_empty_label)
        grid.addWidget(low_stock_card, 1, 1)

        return grid

    def _build_alerts_row(self) -> FlowLayout:
        """Accès rapides (§4.7 / §12) : disposition en flux plutôt qu'une
        ligne horizontale unique — corrige le débordement constaté quand
        tous les boutons ne tiennent pas dans la largeur disponible,
        jamais un changement du mécanisme de navigation lui-même."""
        row = FlowLayout(spacing=10)

        self.low_stock_alert_label = QLabel("", self)
        self.low_stock_alert_label.setProperty("role", "secondary")
        row.addWidget(self.low_stock_alert_label)
        self.low_stock_alert_button = QPushButton("Voir le rapport Stock faible", self)
        self.low_stock_alert_button.setProperty("variant", "warning")
        self.low_stock_alert_button.clicked.connect(lambda: self._navigate("Rapports", "Stock faible"))
        row.addWidget(self.low_stock_alert_button)

        self.out_of_stock_alert_label = QLabel("", self)
        self.out_of_stock_alert_label.setProperty("role", "secondary")
        row.addWidget(self.out_of_stock_alert_label)
        self.out_of_stock_alert_button = QPushButton("Voir le rapport Ruptures", self)
        self.out_of_stock_alert_button.setProperty("variant", "danger")
        self.out_of_stock_alert_button.clicked.connect(lambda: self._navigate("Rapports", "Ruptures"))
        row.addWidget(self.out_of_stock_alert_button)

        self.navigation_buttons: dict[str, QPushButton] = {}
        for label, target_module, _permission_code, preset in _NAVIGATION_TARGETS:
            button = QPushButton(label, self)
            button.clicked.connect(lambda _checked=False, m=target_module, p=preset: self._navigate(m, p))
            row.addWidget(button)
            self.navigation_buttons[target_module] = button

        can_view_reports = self._permissions.has_permission("REPORT_VIEW")
        self.low_stock_alert_button.setVisible(can_view_reports)
        self.out_of_stock_alert_button.setVisible(can_view_reports)
        for _label, target_module, permission_code, _preset in _NAVIGATION_TARGETS:
            self.navigation_buttons[target_module].setVisible(self._permissions.has_permission(permission_code))

        return row

    def _build_recent_activity_box(self) -> QVBoxLayout:
        box = QVBoxLayout()
        card = _card_frame(self)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        self.recent_activity_table = QTableWidget(0, 5, self)
        self.recent_activity_table.setHorizontalHeaderLabels(
            ["Date/heure", "Type", "Article", "Utilisateur", "Quantité"]
        )
        self.recent_activity_table.horizontalHeader().setStretchLastSection(True)
        self.recent_activity_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.recent_activity_table.setAlternatingRowColors(True)
        card_layout.addWidget(self.recent_activity_table)
        self.recent_activity_empty_label = self._build_empty_state_label("Aucune activité récente.")
        card_layout.addWidget(self.recent_activity_empty_label)
        box.addWidget(card)
        return box

    # -- navigation -------------------------------------------------------------------

    def _navigate(self, module_name: str, report_preset: Optional[str]) -> None:
        if self._on_navigate is not None:
            self._on_navigate(module_name, report_preset)

    # -- rafraîchissement ---------------------------------------------------------------

    def _read_period(self) -> tuple[date, date]:
        """Les deux bornes sont toujours renseignées : un ``QDateEdit``
        porte nécessairement une date valide, aucune saisie ne peut plus
        produire une période invalide — contrairement à l'ancien
        ``QLineEdit`` texte, ``parse_date`` n'est donc plus nécessaire ici."""
        return self.date_from_edit.date().toPython(), self.date_to_edit.date().toPython()

    def refresh(self) -> None:
        # Relu à chaque rafraîchissement (voir __init__) : un changement de
        # devise dans Paramètres pendant que le Dashboard est déjà ouvert se
        # reflète dès le prochain « Actualiser », sans avoir à rouvrir la page.
        self._currency_code = get_effective_currency()
        # Même principe pour le logo/slogan (voir _apply_branding) — mission
        # « Valorisation de l'identité visuelle ».
        self._apply_branding()
        # Recalculé à chaque rafraîchissement, jamais une date du jour figée
        # (§ lot dates) : reste exact si la page reste ouverte plusieurs jours.
        self._refresh_date_bounds()
        period_from, period_to = self._read_period()

        try:
            overview = self._dashboard_service.get_overview(period_from, period_to)
        except AppError as exc:
            self._show_status(str(exc))
            return

        self._hide_status()
        self._apply_overview(overview)

    def _show_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_label.setVisible(True)

    def _hide_status(self) -> None:
        self.status_label.setText("")
        self.status_label.setVisible(False)

    def _apply_overview(self, overview: DashboardOverview) -> None:
        catalog = overview.catalog
        self.kpi_articles_label.setText(str(catalog.active_articles) if catalog.active_articles is not None else "—")

        stock = overview.stock
        if stock is not None:
            self.kpi_stock_value_label.setText(format_money(stock.total_value, self._currency_code))
            self.kpi_low_stock_label.setText(str(stock.low_stock_count))
            self.kpi_out_of_stock_label.setText(str(stock.out_of_stock_count))
            self.kpi_stock_quantity_label.setText(format_quantity(stock.total_quantity))
            self.low_stock_alert_label.setText(f"{stock.low_stock_count} article(s) en stock faible")
            self.out_of_stock_alert_label.setText(f"{stock.out_of_stock_count} article(s) en rupture")
        else:
            self.kpi_stock_value_label.setText("—")
            self.kpi_low_stock_label.setText("—")
            self.kpi_out_of_stock_label.setText("—")
            self.kpi_stock_quantity_label.setText("—")
            self.low_stock_alert_label.setText("")
            self.out_of_stock_alert_label.setText("")

        # Chaque indicateur d'activité (§ lot dates/permissions) est
        # individuellement `None` si sa permission source manque (voir
        # ActivityKpis) — jamais un bloc "tout ou rien" : les indicateurs de
        # ventes (SALE_VIEW) peuvent être disponibles même quand
        # entrées/sorties/inventaires (REPORT_VIEW) ne le sont pas, et
        # inversement.
        activity = overview.activity
        self.kpi_sales_label.setText(
            format_money(activity.sales_amount, self._currency_code) if activity.sales_amount is not None else "—"
        )
        self.kpi_entries_label.setText(
            str(activity.entries_validated) if activity.entries_validated is not None else "—"
        )
        self.kpi_exits_label.setText(str(activity.exits_validated) if activity.exits_validated is not None else "—")
        self.kpi_sales_count_label.setText(
            str(activity.sales_validated) if activity.sales_validated is not None else "—"
        )
        self.kpi_inventories_label.setText(
            str(activity.inventories_validated) if activity.inventories_validated is not None else "—"
        )

        # Indicateurs Locations (§6.1) : ``None`` dans son ensemble si
        # LOCATION_VIEW manque (voir RentalKpis) — même convention que
        # StockKpis, jamais un 0 trompeur à la place d'une permission
        # absente.
        rental = overview.rental
        if rental is not None:
            self.kpi_rental_count_label.setText(str(rental.count))
            self.kpi_rental_amount_label.setText(format_money(rental.amount, self._currency_code))
            self.kpi_rental_in_progress_label.setText(str(rental.in_progress_count))
            self.kpi_rental_returns_label.setText(str(rental.returns_count))
        else:
            self.kpi_rental_count_label.setText("—")
            self.kpi_rental_amount_label.setText("—")
            self.kpi_rental_in_progress_label.setText("—")
            self.kpi_rental_returns_label.setText("—")

        # `None` (permission manquante) et liste/dict vide (aucune donnée
        # réelle sur la période) ne doivent jamais être confondus (§ lot
        # dates/permissions) : la distinction est transmise telle quelle,
        # jamais aplatie ici — chaque `_apply_*` choisit le message adapté.
        self._apply_sales_chart(overview.sales_evolution)
        self._apply_rental_chart(overview.rental_evolution)
        self._apply_movement_chart(overview.movement_breakdown)
        self._apply_category_value_chart(overview.stock_value_by_category)
        self._apply_low_stock_table(overview.low_stock_top)
        self._apply_recent_activity_table(overview.recent_activity)

    def _make_chart_background_blend_with_card(self, chart: QChart) -> None:
        """Fond du graphique et de sa zone de tracé strictement blancs,
        pour se fondre dans la carte qui l'entoure (§4.4) — par défaut,
        ``QtCharts`` peint la zone de tracé dans une teinte grise qui
        tranche avec la carte blanche environnante."""
        chart.setBackgroundVisible(False)
        chart.setPlotAreaBackgroundVisible(True)
        chart.setPlotAreaBackgroundBrush(qcolor("#FFFFFF"))

    def _style_bar_axes(self, chart: QChart, axis_x: QBarCategoryAxis, axis_y: QValueAxis, category_count: int) -> None:
        """Présentation cohérente des deux graphiques à barres — jamais une
        donnée recalculée : uniquement la lisibilité des axes (§4.4). L'axe
        des valeurs démarre toujours à 0 (jamais de base tronquée qui
        exagérerait visuellement les écarts), et les étiquettes de l'axe
        des catégories s'inclinent au-delà d'un certain nombre pour ne
        jamais se chevaucher ni donner une impression de graphique
        incomplet lorsque la période couvre de nombreux jours."""
        axis_y.setMin(0)
        if category_count > _AXIS_LABEL_ROTATION_THRESHOLD:
            axis_x.setLabelsAngle(-60)
        chart.legend().setVisible(False)
        self._make_chart_background_blend_with_card(chart)

    def _apply_sales_chart(self, points: Optional[list]) -> None:
        has_data = bool(points)
        self.sales_chart_view.setVisible(has_data)
        self.sales_empty_label.setVisible(not has_data)
        if not has_data:
            self.sales_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if points is None else "Aucune vente sur cette période."
            )
            return

        # Conservé pour le tooltip (§Lot D.1) : retrouve la valeur Decimal
        # exacte au survol, plutôt que de la reconstruire depuis le float
        # utilisé pour la géométrie des barres (_decimal_to_float).
        self._sales_chart_points = points

        chart = QChart()
        bar_set = QBarSet("Montant des ventes")
        bar_set.setColor(qcolor(COLOR_PRIMARY))
        categories = []
        for point in points:
            bar_set.append(_decimal_to_float(point.amount))
            categories.append(point.label)
        series = QBarSeries()
        series.append(bar_set)
        series.hovered.connect(self._on_sales_bar_hovered)
        chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append(categories)
        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)

        self._style_bar_axes(chart, axis_x, axis_y, len(categories))
        self.sales_chart_view.setChart(chart)

    def _on_sales_bar_hovered(self, status: bool, index: int, _barset: QBarSet | None = None) -> None:
        """Tooltip natif Qt Charts (signal ``hovered`` de ``QBarSeries``,
        §Lot D.1) : n'ajoute qu'une précision au survol, le graphique reste
        pleinement lisible sans (libellés déjà sur l'axe)."""
        if not status or not (0 <= index < len(self._sales_chart_points)):
            QToolTip.hideText()
            return
        point = self._sales_chart_points[index]
        text = f"{point.label} : {format_money(point.amount, self._currency_code)}"
        QToolTip.showText(QCursor.pos(), text, self.sales_chart_view)

    def _apply_rental_chart(self, points: Optional[list]) -> None:
        """Évolution des locations (Mission 3, §5) : même construction que
        ``_apply_sales_chart`` (axes, granularité, carte, état vide) —
        couleur distincte (violet, jamais le bleu des ventes, §5.2) pour
        qu'un même coup d'œil distingue les deux graphiques. ``points`` est
        ``None`` si LOCATION_VIEW manque, une liste vide si la période ne
        contient réellement aucune location — jamais confondus (voir
        ``_PERMISSION_MISSING_MESSAGE``), et jamais un point inventé pour
        remplir le graphique."""
        has_data = bool(points)
        self.rental_chart_view.setVisible(has_data)
        self.rental_empty_label.setVisible(not has_data)
        if not has_data:
            self.rental_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if points is None else "Aucune location sur cette période."
            )
            return

        self._rental_chart_points = points

        chart = QChart()
        bar_set = QBarSet("Montant des locations")
        bar_set.setColor(qcolor(COLOR_VIOLET))
        categories = []
        for point in points:
            bar_set.append(_decimal_to_float(point.amount))
            categories.append(point.label)
        series = QBarSeries()
        series.append(bar_set)
        series.hovered.connect(self._on_rental_bar_hovered)
        chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append(categories)
        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)

        self._style_bar_axes(chart, axis_x, axis_y, len(categories))
        self.rental_chart_view.setChart(chart)

    def _on_rental_bar_hovered(self, status: bool, index: int, _barset: QBarSet | None = None) -> None:
        if not status or not (0 <= index < len(self._rental_chart_points)):
            QToolTip.hideText()
            return
        point = self._rental_chart_points[index]
        text = f"{point.label} : {format_money(point.amount, self._currency_code)}"
        QToolTip.showText(QCursor.pos(), text, self.rental_chart_view)

    def _apply_movement_chart(self, breakdown: Optional[dict[TypeMouvement, int]]) -> None:
        has_data = bool(breakdown)
        self.movement_chart_view.setVisible(has_data)
        self.movement_empty_label.setVisible(not has_data)
        if not has_data:
            self.movement_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if breakdown is None else "Aucun mouvement sur cette période."
            )
            return

        chart = QChart()
        series = QPieSeries()
        for type_mouvement, count in sorted(breakdown.items(), key=lambda kv: kv[0].value):
            slice_ = series.append(f"{type_mouvement.value} ({count})", count)
            color = _MOVEMENT_TYPE_COLORS.get(type_mouvement)
            if color is not None:
                slice_.setBrush(qcolor(color))
        series.hovered.connect(self._on_movement_slice_hovered)
        chart.addSeries(series)
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
        self._make_chart_background_blend_with_card(chart)
        self.movement_chart_view.setChart(chart)

    def _on_movement_slice_hovered(self, slice_: QPieSlice, state: bool) -> None:
        """Réutilise directement le libellé déjà affiché sur la part
        (``"TYPE (n)"``, construit ci-dessus) — jamais une donnée reformée
        séparément (§Lot D.1 : « utiliser les libellés réellement présents
        dans les données plutôt que de fabriquer des informations »)."""
        if not state:
            QToolTip.hideText()
            return
        QToolTip.showText(QCursor.pos(), slice_.label(), self.movement_chart_view)

    def _apply_category_value_chart(self, category_values: Optional[list]) -> None:
        has_data = bool(category_values)
        self.category_value_chart_view.setVisible(has_data)
        self.category_value_empty_label.setVisible(not has_data)
        if not has_data:
            self.category_value_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if category_values is None else "Aucune donnée de stock par catégorie."
            )
            return

        self._category_chart_rows = category_values

        chart = QChart()
        bar_set = QBarSet("Valeur du stock")
        bar_set.setColor(qcolor(COLOR_INDIGO))
        categories = []
        for row in category_values:
            bar_set.append(_decimal_to_float(row.valeur_stock))
            categories.append(row.category_nom)
        series = QBarSeries()
        series.append(bar_set)
        series.hovered.connect(self._on_category_bar_hovered)
        chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append(categories)
        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)

        self._style_bar_axes(chart, axis_x, axis_y, len(categories))
        self.category_value_chart_view.setChart(chart)

    def _on_category_bar_hovered(self, status: bool, index: int, _barset: QBarSet | None = None) -> None:
        if not status or not (0 <= index < len(self._category_chart_rows)):
            QToolTip.hideText()
            return
        row = self._category_chart_rows[index]
        text = f"{row.category_nom} : {format_money(row.valeur_stock, self._currency_code)}"
        QToolTip.showText(QCursor.pos(), text, self.category_value_chart_view)

    def _apply_low_stock_table(self, rows: Optional[list]) -> None:
        has_data = bool(rows)
        self.low_stock_table.setVisible(has_data)
        self.low_stock_empty_label.setVisible(not has_data)
        if not has_data:
            self.low_stock_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if rows is None else "Aucun article en stock faible."
            )

        rows = rows or []
        self.low_stock_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            self.low_stock_table.setItem(row_index, 0, QTableWidgetItem(row.reference))
            self.low_stock_table.setItem(row_index, 1, QTableWidgetItem(row.designation))
            quantity_item = QTableWidgetItem(f"{format_quantity(row.stock_actuel)} / {format_quantity(row.stock_min)}")
            quantity_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            # Situation critique (§4.5) : rupture effective (stock à 0),
            # distinguée visuellement d'un stock simplement sous le seuil —
            # purement cosmétique, la donnée ``stock_actuel`` elle-même
            # n'est jamais modifiée.
            if row.stock_actuel <= Decimal("0"):
                quantity_item.setForeground(qcolor(COLOR_DANGER))
            self.low_stock_table.setItem(row_index, 2, quantity_item)

    def _apply_recent_activity_table(self, rows: Optional[list]) -> None:
        has_data = bool(rows)
        self.recent_activity_table.setVisible(has_data)
        self.recent_activity_empty_label.setVisible(not has_data)
        if not has_data:
            self.recent_activity_empty_label.setText(
                _PERMISSION_MISSING_MESSAGE if rows is None else "Aucune activité récente."
            )

        rows = rows or []
        self.recent_activity_table.setRowCount(len(rows))
        for row_index, movement in enumerate(rows):
            self.recent_activity_table.setItem(
                row_index, 0, QTableWidgetItem(movement.date_heure.strftime("%Y-%m-%d %H:%M"))
            )
            type_item = QTableWidgetItem(movement.type.value)
            color = _MOVEMENT_TYPE_COLORS.get(movement.type)
            if color is not None:
                type_item.setForeground(qcolor(color))
            self.recent_activity_table.setItem(row_index, 1, type_item)
            self.recent_activity_table.setItem(row_index, 2, QTableWidgetItem(movement.article_reference))
            self.recent_activity_table.setItem(row_index, 3, QTableWidgetItem(movement.username))
            quantity_item = QTableWidgetItem(format_quantity(movement.quantite))
            quantity_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.recent_activity_table.setItem(row_index, 4, quantity_item)
