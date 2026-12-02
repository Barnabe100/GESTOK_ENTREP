"""Page Dashboard (§10-12 du cahier des charges de cette phase) : rendu des
KPI, visibilité des accès rapides selon les permissions, actualisation.

Complété par le Lot D (UX) : présence du QScrollArea, messages "aucune
donnée" par section, et renommage du libellé KPI ventes -> chiffre
d'affaires. Complété par le Lot E-B.2 : QDateEdit obligatoires pour la
période (plus de saisie texte, donc plus de QMessageBox d'avertissement
sur une période invalide — ce cas n'existe plus)."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QDate
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDateEdit, QScrollArea, QToolTip

from app.services.entries.entry_service import EntreeLigneInput
from app.services.exits.exit_service import SortieLigneInput
from app.services.inventory.inventory_service import InventaireLigneInput
from app.services.sales.sale_service import VenteLigneInput
from app.utils.money import format_money
from app.views.pages.dashboard_page import DashboardPage


def _build_page(stack, on_navigate=None) -> DashboardPage:
    return DashboardPage(stack.dashboard, stack.permissions, on_navigate=on_navigate)


def _make_test_logo(path: Path, width: int = 40, height: int = 20) -> None:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    assert image.save(str(path))


def _setup_catalog(stack):
    category = stack.categories.create_category("Boissons")
    stack.suppliers.create_supplier("Fournisseur A")
    stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("2")
    )
    stack.articles.create_article(
        "ART-2", "Soda", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("0")
    )


def test_kpi_cards_reflect_service_data(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_articles_label.text() == "2"
    assert page.kpi_low_stock_label.text() == "2"
    assert page.kpi_out_of_stock_label.text() == "1"


def test_low_stock_table_populated(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.low_stock_table.rowCount() == 2


def test_navigation_buttons_hidden_for_role_without_target_permission(qtbot, login_as) -> None:
    """Le Vendeur n'a ni STOCK_ENTRY_VIEW, ni STOCK_EXIT_VIEW, ni
    STOCK_MOVEMENT_VIEW, ni REPORT_VIEW (voir app/db/seed.py) : les boutons
    correspondants ne doivent pas être affichés (§12)."""
    stack, _ = login_as("Vendeur")

    page = _build_page(stack)
    qtbot.addWidget(page)

    # isHidden() reflète l'indicateur de visibilité propre au widget, sans
    # dépendre de l'affichage réel de la fenêtre (jamais appelée en test) —
    # contrairement à isVisible(), qui serait toujours False ici.
    assert page.navigation_buttons["Ventes"].isHidden() is False
    assert page.navigation_buttons["Entrées"].isHidden() is True
    assert page.navigation_buttons["Sorties"].isHidden() is True
    assert page.navigation_buttons["Mouvements"].isHidden() is True
    assert page.low_stock_alert_button.isHidden() is True
    assert page.out_of_stock_alert_button.isHidden() is True


def test_navigation_buttons_all_visible_for_administrateur(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")

    page = _build_page(stack)
    qtbot.addWidget(page)

    for target in ("Ventes", "Entrées", "Sorties", "Mouvements"):
        assert page.navigation_buttons[target].isHidden() is False
    assert page.low_stock_alert_button.isHidden() is False
    assert page.out_of_stock_alert_button.isHidden() is False


def test_clicking_navigation_button_calls_on_navigate_callback(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    calls = []

    page = _build_page(stack, on_navigate=lambda module, preset: calls.append((module, preset)))
    qtbot.addWidget(page)

    page.navigation_buttons["Ventes"].click()

    assert calls == [("Ventes", None)]


def test_clicking_low_stock_alert_navigates_to_reports_with_preset(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    calls = []

    page = _build_page(stack, on_navigate=lambda module, preset: calls.append((module, preset)))
    qtbot.addWidget(page)

    page.low_stock_alert_button.click()

    assert calls == [("Rapports", "Stock faible")]


def test_refresh_button_reloads_kpis_after_change(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")

    page = _build_page(stack)
    qtbot.addWidget(page)
    assert page.kpi_articles_label.text() == "0"

    stack.articles.create_article("ART-1", "Eau", category.id, "u", Decimal("10"), Decimal("15"), Decimal("5"))
    page.refresh_button.click()

    assert page.kpi_articles_label.text() == "1"


def test_dashboard_page_never_modifies_stock(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("10"), Decimal("15"), Decimal("5"), stock_initial=Decimal("7")
    )
    before = stack.articles.get_article(article.id).stock_actuel

    page = _build_page(stack)
    qtbot.addWidget(page)
    page.refresh_button.click()

    after = stack.articles.get_article(article.id).stock_actuel
    assert after == before


def test_status_message_shown_when_license_blocks_dashboard(qtbot, login_as, license_envelope_factory) -> None:
    from app.models.enums import EditionLicence
    from app.services.licensing.license_payload import DEFAULT_FEATURES_BY_EDITION

    stack, _ = login_as("Administrateur")
    envelope = license_envelope_factory(
        edition="DEMO", features=sorted(DEFAULT_FEATURES_BY_EDITION[EditionLicence.DEMO])
    )
    stack.licenses.activate_license(envelope)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.status_label.isHidden() is False


# -- Lot D : QScrollArea ---------------------------------------------------------------


def test_dashboard_content_wrapped_in_scroll_area(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    scroll_areas = page.findChildren(QScrollArea)
    assert len(scroll_areas) == 1
    scroll_area = scroll_areas[0]
    assert scroll_area.widgetResizable() is True
    assert scroll_area.widget() is not None
    # Le contenu existant (cartes KPI, etc.) a bien été déplacé dans le
    # widget porté par le QScrollArea, pas perdu ni dupliqué.
    assert scroll_area.widget().isAncestorOf(page.kpi_articles_card)


def test_scroll_area_never_shows_horizontal_scrollbar_policy(qtbot, login_as) -> None:
    from PySide6.QtCore import Qt as QtCore_Qt

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    scroll_area = page.findChildren(QScrollArea)[0]
    assert scroll_area.horizontalScrollBarPolicy() == QtCore_Qt.ScrollBarPolicy.ScrollBarAlwaysOff


# -- Lot D : messages "aucune donnée" ----------------------------------------------------


def test_sales_chart_shows_message_when_no_sales_in_period(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.sales_empty_label.isHidden() is False
    assert page.sales_chart_view.isHidden() is True
    assert page.sales_empty_label.text() == "Aucune vente sur cette période."


def test_sales_chart_message_disappears_when_sale_exists(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("50")
    )
    sale = stack.sales.create_sale(date.today(), [VenteLigneInput(article.id, Decimal("2"), Decimal("150"))])
    stack.sales.validate_sale(sale.id)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.sales_empty_label.isHidden() is True
    assert page.sales_chart_view.isHidden() is False


def test_movement_chart_shows_message_when_no_movements(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.movement_empty_label.isHidden() is False
    assert page.movement_chart_view.isHidden() is True
    assert page.movement_empty_label.text() == "Aucun mouvement sur cette période."


def test_movement_chart_message_disappears_when_movement_exists(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    supplier = stack.suppliers.create_supplier("Fournisseur A")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5")
    )
    entry = stack.entries.create_entry(
        supplier.id, date.today(), [EntreeLigneInput(article.id, Decimal("10"), Decimal("100"))]
    )
    stack.entries.validate_entry(entry.id)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.movement_empty_label.isHidden() is True
    assert page.movement_chart_view.isHidden() is False


def test_category_chart_shows_message_when_no_catalog(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.category_value_empty_label.isHidden() is False
    assert page.category_value_chart_view.isHidden() is True
    assert page.category_value_empty_label.text() == "Aucune donnée de stock par catégorie."


def test_category_chart_message_disappears_when_article_exists(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")
    stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("2")
    )

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.category_value_empty_label.isHidden() is True
    assert page.category_value_chart_view.isHidden() is False


def test_low_stock_table_shows_message_when_empty(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.low_stock_empty_label.isHidden() is False
    assert page.low_stock_table.isHidden() is True
    assert page.low_stock_empty_label.text() == "Aucun article en stock faible."


def test_low_stock_table_message_disappears_when_article_below_minimum(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.low_stock_empty_label.isHidden() is True
    assert page.low_stock_table.isHidden() is False


def test_recent_activity_shows_message_when_no_movements(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.recent_activity_empty_label.isHidden() is False
    assert page.recent_activity_table.isHidden() is True
    assert page.recent_activity_empty_label.text() == "Aucune activité récente."


def test_recent_activity_message_disappears_when_movement_exists(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    supplier = stack.suppliers.create_supplier("Fournisseur A")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5")
    )
    entry = stack.entries.create_entry(
        supplier.id, date.today(), [EntreeLigneInput(article.id, Decimal("10"), Decimal("100"))]
    )
    stack.entries.validate_entry(entry.id)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.recent_activity_empty_label.isHidden() is True
    assert page.recent_activity_table.isHidden() is False


# -- Lot D : libellé KPI chiffre d'affaires -----------------------------------------------


def test_kpi_sales_card_title_renamed_to_chiffre_affaires(qtbot, login_as) -> None:
    """Refonte visuelle globale : les cartes KPI ne sont plus des
    QGroupBox (sans .title()) mais des KpiCard dédiées (voir
    app/views/design_system.py) — l'intitulé est désormais porté par le
    QLabel#kpiTitle interne, le fait vérifié reste identique."""
    from PySide6.QtWidgets import QLabel

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    title_label = page.kpi_sales_card.findChild(QLabel, "kpiTitle")
    assert title_label is not None
    assert title_label.text() == "Chiffre d'affaires (période)"


def test_kpi_sales_value_unchanged_after_rename(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("50")
    )
    sale = stack.sales.create_sale(date.today(), [VenteLigneInput(article.id, Decimal("2"), Decimal("150"))])
    stack.sales.validate_sale(sale.id)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert "300" in page.kpi_sales_label.text()  # 2 x 150 = 300, valeur/calcul inchangés


# -- Lot E-B.2 : QDateEdit obligatoires pour la période ----------------------------------


def test_period_fields_are_qdateedit_with_calendar_popup_and_format(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert isinstance(page.date_from_edit, QDateEdit)
    assert isinstance(page.date_to_edit, QDateEdit)
    for widget in (page.date_from_edit, page.date_to_edit):
        assert widget.calendarPopup() is True
        assert widget.displayFormat() == "dd/MM/yyyy"


def test_period_defaults_to_first_day_of_month_and_today(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    today = date.today()
    assert page.date_from_edit.date() == QDate(today.year, today.month, 1)
    assert page.date_to_edit.date() == QDate(today.year, today.month, today.day)


def test_read_period_returns_python_date_objects(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    period_from, period_to = page._read_period()

    assert isinstance(period_from, date)
    assert isinstance(period_to, date)
    today = date.today()
    assert period_from == today.replace(day=1)
    assert period_to == today


def test_changing_dates_is_reflected_by_read_period(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    page.date_from_edit.setDate(QDate(2026, 3, 1))
    page.date_to_edit.setDate(QDate(2026, 3, 17))

    period_from, period_to = page._read_period()

    assert period_from == date(2026, 3, 1)
    assert period_to == date(2026, 3, 17)


def test_changing_dates_and_refreshing_transmits_selected_period_to_service(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Boissons")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("100"), Decimal("150"), Decimal("5"), stock_initial=Decimal("50")
    )
    # Une vente hors de la période par défaut (mois courant) : ne doit
    # apparaître dans le chiffre d'affaires qu'une fois la période élargie
    # pour l'inclure, preuve que la période sélectionnée est bien transmise
    # au service plutôt qu'une valeur figée.
    past_date = date(2020, 1, 15)
    sale = stack.sales.create_sale(past_date, [VenteLigneInput(article.id, Decimal("2"), Decimal("150"))])
    stack.sales.validate_sale(sale.id)

    page = _build_page(stack)
    qtbot.addWidget(page)
    assert "300" not in page.kpi_sales_label.text()  # hors période par défaut (mois courant)

    page.date_from_edit.setDate(QDate(2020, 1, 1))
    page.date_to_edit.setDate(QDate(2020, 1, 31))
    page.refresh_button.click()

    assert "300" in page.kpi_sales_label.text()


def test_refresh_still_works_after_selecting_a_date_range(qtbot, login_as) -> None:
    """Non-régression : le Dashboard reste fonctionnel (aucun crash, aucun
    statut d'erreur) après une modification manuelle des deux dates."""
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    page.date_from_edit.setDate(QDate(2025, 6, 1))
    page.date_to_edit.setDate(QDate(2025, 6, 30))
    page.refresh_button.click()

    assert page.status_label.isHidden() is True


def test_dashboard_works_for_vendeur_role_with_selected_period(qtbot, login_as) -> None:
    """Non-régression des permissions (Lot D/§9 du Lot D) : un Vendeur sans
    REPORT_VIEW continue de voir un Dashboard partiel, y compris après
    changement de période."""
    stack, _ = login_as("Vendeur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    page.date_from_edit.setDate(QDate(2025, 1, 1))
    page.date_to_edit.setDate(QDate(2025, 12, 31))
    page.refresh_button.click()

    assert page.kpi_stock_value_label.text() == "—"  # section REPORT_VIEW toujours masquée


# -- Lot D.1 : KPI secondaires (déjà calculés, jusqu'ici non affichés) -----------------


def _setup_full_activity(stack):
    """Une entrée, une sortie, une vente et un inventaire validés
    aujourd'hui — même patron que
    test_dashboard_service.py::test_activity_kpis_counts_only_validated_documents."""
    category = stack.categories.create_category("Boissons")
    supplier = stack.suppliers.create_supplier("Fournisseur A")
    motif = stack.exit_reasons.create_exit_reason("Casse")
    article = stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("10"), Decimal("15"), Decimal("5"), stock_initial=Decimal("50")
    )
    today = date.today()

    entry = stack.entries.create_entry(
        supplier.id, today, [EntreeLigneInput(article.id, Decimal("10"), Decimal("10"))]
    )
    stack.entries.validate_entry(entry.id)

    exit_doc = stack.exits.create_exit(motif.id, today, [SortieLigneInput(article.id, Decimal("5"))])
    stack.exits.validate_exit(exit_doc.id)

    sale = stack.sales.create_sale(today, [VenteLigneInput(article.id, Decimal("2"), Decimal("15"))])
    stack.sales.validate_sale(sale.id)

    inventory = stack.inventory.create_inventory(today, [InventaireLigneInput(article.id, Decimal("100"))])
    stack.inventory.validate_inventory(inventory.id)

    return article


def test_secondary_kpi_cards_exist(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    for attr in (
        "kpi_stock_quantity_label", "kpi_entries_label", "kpi_exits_label",
        "kpi_sales_count_label", "kpi_inventories_label",
    ):
        assert hasattr(page, attr)


def test_secondary_kpi_stock_quantity_matches_service(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    from app.utils.quantity import format_quantity

    expected = format_quantity(stack.dashboard.get_stock_kpis().total_quantity)
    assert page.kpi_stock_quantity_label.text() == expected


def test_secondary_kpi_activity_counts_reflect_validated_documents(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_full_activity(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_entries_label.text() == "1"
    assert page.kpi_exits_label.text() == "1"
    assert page.kpi_sales_count_label.text() == "1"
    assert page.kpi_inventories_label.text() == "1"


def test_existing_sales_amount_kpi_unaffected_by_new_sales_count_kpi(qtbot, login_as) -> None:
    """Non-régression : le KPI existant « Chiffre d'affaires (période) »
    (montant) reste distinct du nouveau « Ventes (période) » (nombre)."""
    stack, _ = login_as("Administrateur")
    _setup_full_activity(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_sales_label.text() == format_money(Decimal("30.00"), page._currency_code)
    assert page.kpi_sales_count_label.text() == "1"


def test_secondary_kpi_cards_show_dash_without_report_view(qtbot, login_as) -> None:
    """§ lot dates/permissions : entrées/sorties/inventaires restent « — »
    pour un Vendeur (pas de REPORT_VIEW), mais « Ventes (période) » est
    désormais renseignée (SALE_VIEW, présent par défaut chez le Vendeur) —
    ici « 0 » puisque la base de test ne contient aucune vente."""
    stack, _ = login_as("Vendeur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_stock_quantity_label.text() == "—"
    assert page.kpi_entries_label.text() == "—"
    assert page.kpi_exits_label.text() == "—"
    assert page.kpi_sales_count_label.text() == "0"
    assert page.kpi_inventories_label.text() == "—"


def test_secondary_kpi_cards_show_zero_with_no_activity_in_period(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_entries_label.text() == "0"
    assert page.kpi_exits_label.text() == "0"
    assert page.kpi_sales_count_label.text() == "0"
    assert page.kpi_inventories_label.text() == "0"


# -- Lot D.1 : tooltips natifs Qt Charts ------------------------------------------------


def test_sales_chart_tooltip_shows_exact_amount_on_hover(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_full_activity(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert len(page._sales_chart_points) == 1
    page._on_sales_bar_hovered(True, 0, None)

    point = page._sales_chart_points[0]
    expected = f"{point.label} : {format_money(point.amount, page._currency_code)}"
    assert QToolTip.text() == expected
    assert "FCFA" in QToolTip.text()  # XOF par défaut : vérifie le format monétaire


def test_sales_chart_tooltip_out_of_range_index_hides_without_crash(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_full_activity(stack)
    page = _build_page(stack)
    qtbot.addWidget(page)

    page._on_sales_bar_hovered(True, 999, None)
    page._on_sales_bar_hovered(False, 0, None)


def test_movement_chart_tooltip_reuses_real_slice_label_on_hover(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_full_activity(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    series = page.movement_chart_view.chart().series()[0]
    slices = series.slices()
    assert slices  # au moins la VENTE générée par _setup_full_activity
    target_slice = slices[0]

    page._on_movement_slice_hovered(target_slice, True)

    assert QToolTip.text() == target_slice.label()
    page._on_movement_slice_hovered(target_slice, False)


def test_category_chart_tooltip_shows_exact_value_on_hover(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert len(page._category_chart_rows) == 1
    page._on_category_bar_hovered(True, 0, None)

    row = page._category_chart_rows[0]
    expected = f"{row.category_nom} : {format_money(row.valeur_stock, page._currency_code)}"
    assert QToolTip.text() == expected
    assert "FCFA" in QToolTip.text()


# -- Lot D.1 : rafraîchissement de la devise --------------------------------------------


def test_currency_defaults_to_xof(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert "FCFA" in page.kpi_stock_value_label.text()


def test_refresh_reloads_currency_and_updates_displayed_amounts(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    _setup_catalog(stack)
    page = _build_page(stack)
    qtbot.addWidget(page)
    assert "FCFA" in page.kpi_stock_value_label.text()

    stack.parameters.update_config(nom="Ma Société", adresse=None, telephone=None, email=None, devise="EUR")
    page.refresh()

    assert "€" in page.kpi_stock_value_label.text()
    assert "FCFA" not in page.kpi_stock_value_label.text()
    assert page._currency_code == "EUR"


# -- contrôle des dates dans l'UI (§ lot dates) -----------------------------------------


def test_date_edits_cannot_be_set_beyond_today(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    today_qdate = QDate.currentDate()
    assert page.date_from_edit.maximumDate() == today_qdate
    assert page.date_to_edit.maximumDate() == today_qdate


def test_n_changing_start_date_updates_end_date_minimum(qtbot, login_as) -> None:
    """§N : le minimum de la date de fin suit la date de début choisie."""
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    new_start = QDate(2026, 3, 15)
    page.date_from_edit.setDate(new_start)

    assert page.date_to_edit.minimumDate() == new_start


def test_end_date_cannot_be_set_below_start_date(qtbot, login_as) -> None:
    """Qt ajuste automatiquement la valeur courante de la date de fin si
    elle tombe sous le nouveau minimum — jamais de période incohérente
    sélectionnable via l'interface."""
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    page.date_from_edit.setDate(QDate(2026, 6, 1))
    page.date_to_edit.setDate(QDate(2026, 1, 1))  # antérieure au nouveau minimum

    assert page.date_to_edit.date() >= page.date_from_edit.date()


# -- distinction permission manquante / aucune donnée (§ lot dates/permissions, §Q) -----


def _strip_report_view_from_consultation(stack) -> None:
    """Retire REPORT_VIEW et SALE_VIEW du rôle Consultation (qui a désormais
    SALE_VIEW par défaut, voir seed.py — extension lecture seule phase accès
    réseau) pour obtenir, le temps de ce test, un rôle sans aucune des deux
    voies d'accès au domaine Ventes du Dashboard — modification en base
    comme le ferait un administrateur réel depuis l'écran Rôles, jamais du
    seed lui-même ni de la matrice de référence."""
    role_id = next(r.id for r in stack.roles.list_roles() if r.nom == "Consultation")
    current_codes = stack.roles.get_role_permissions(role_id)
    stack.roles.update_role_permissions(
        role_id, [c for c in current_codes if c not in ("REPORT_VIEW", "SALE_VIEW")]
    )


def test_q_sales_chart_shows_permission_message_when_sale_view_missing(qtbot, login_as) -> None:
    """§Q : le message affiché quand ni SALE_VIEW ni REPORT_VIEW ne sont
    présents ne doit jamais être « Aucune vente sur cette période. » (qui
    affirmerait à tort qu'il n'existe aucune donnée)."""
    admin_stack, _ = login_as("Administrateur")
    _strip_report_view_from_consultation(admin_stack)

    stack, _ = login_as("Consultation")  # ni SALE_VIEW ni REPORT_VIEW (retirés ci-dessus)
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.sales_chart_view.isHidden() is True
    assert page.sales_empty_label.isHidden() is False
    assert page.sales_empty_label.text() == "Vous n'avez pas la permission de consulter cette information."
    assert page.sales_empty_label.text() != "Aucune vente sur cette période."


def test_q_sales_chart_shows_no_data_message_when_permission_present_but_period_empty(
    qtbot, login_as
) -> None:
    """§Q : à l'inverse, quand la permission est présente mais qu'il
    n'existe réellement aucune vente, le message « Aucune vente sur cette
    période. » reste affiché — jamais le message de permission manquante."""
    stack, _ = login_as("Vendeur")  # a SALE_VIEW, base de test vide
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.sales_empty_label.isHidden() is False
    assert page.sales_empty_label.text() == "Aucune vente sur cette période."


def test_q_movement_chart_shows_permission_message_for_vendeur(qtbot, login_as) -> None:
    """Le Vendeur n'a pas REPORT_VIEW : le graphique des mouvements doit
    afficher le message de permission manquante, jamais « Aucun mouvement
    sur cette période. » (qui laisserait croire à tort qu'il n'existe
    réellement aucun mouvement)."""
    stack, _ = login_as("Vendeur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.movement_empty_label.text() == "Vous n'avez pas la permission de consulter cette information."


def test_f_gestionnaire_stock_sales_kpi_still_visible(qtbot, login_as) -> None:
    """§F : non-régression UI — le Gestionnaire de stock continue de voir
    les indicateurs de ventes (via REPORT_VIEW), le Dashboard n'a pas changé
    pour lui."""
    admin_stack, _ = login_as("Administrateur")
    category = admin_stack.categories.create_category("Boissons")
    article = admin_stack.articles.create_article(
        "ART-1", "Eau", category.id, "u", Decimal("10"), Decimal("15"), Decimal("5"), stock_initial=Decimal("50")
    )
    sale = admin_stack.sales.create_sale(date.today(), [VenteLigneInput(article.id, Decimal("2"), Decimal("150"))])
    admin_stack.sales.validate_sale(sale.id)

    stack, _ = login_as("Gestionnaire de stock")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_sales_count_label.text() == "1"
    assert page.kpi_sales_label.text() != "—"


# -- Mission 3 : KPI Locations + personnalisation du Dashboard --------------------


def test_rental_kpi_cards_exist_with_expected_accents(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_rental_count_card.property("accent") == "blue"
    assert page.kpi_rental_amount_card.property("accent") == "violet"
    assert page.kpi_rental_in_progress_card.property("accent") == "indigo"
    assert page.kpi_rental_returns_card.property("accent") == "green"


def test_rental_kpi_values_reflect_overview(qtbot, login_as) -> None:
    from app.models.enums import ModeGestionArticle
    from app.services.rentals.location_service import LocationLigneInput

    stack, _ = login_as("Administrateur")
    category = stack.categories.create_category("Matériel")
    article = stack.articles.create_article(
        "ART-LOC", "Article de location", category.id, "unité", Decimal("100"), Decimal("0"), Decimal("0"),
        stock_initial=Decimal("10"), tarif_location_jour=Decimal("20"),
    )
    stack.articles.switch_mode_gestion(article.id, ModeGestionArticle.LOCATION)
    client = stack.clients.create_client("Client Location")
    today = date.today()
    location = stack.rentals.create_location(today, client.id, [LocationLigneInput(article.id, Decimal("2"))])
    stack.rentals.confirm_location(location.id)

    page = _build_page(stack)
    qtbot.addWidget(page)
    page.date_from_edit.setDate(QDate(today.year, today.month, today.day))
    page.date_to_edit.setDate(QDate(today.year, today.month, today.day))
    page.refresh()

    assert page.kpi_rental_count_label.text() == "1"
    # Confirmée mais jamais partie : rien n'est encore réellement facturé.
    assert page.kpi_rental_amount_label.text() == format_money(Decimal("0"), page._currency_code)
    assert page.kpi_rental_in_progress_label.text() == "0"
    assert page.kpi_rental_returns_label.text() == "0"


def test_rental_evolution_chart_view_exists(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.rental_chart_view is not None
    assert page.rental_empty_label.text() == "Aucune location sur cette période."


def test_customize_button_exists_and_opens_a_modal_dialog(qtbot, login_as, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    dialog_opened = {"value": False}

    def _fake_exec(self):
        dialog_opened["value"] = True
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr("app.views.pages.dashboard_page.DashboardKpiSettingsDialog.exec", _fake_exec)

    page.customize_button.click()

    assert dialog_opened["value"] is True


def test_default_kpi_selection_shows_historic_cards_and_hides_rental_ones(qtbot, login_as) -> None:
    """§6.4 : sélection par défaut inchangée par rapport à la refonte
    précédente — les 4 nouveaux indicateurs Locations ne sont jamais
    imposés d'office."""
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page.kpi_articles_card.isHidden() is False
    assert page.kpi_sales_card.isHidden() is False
    assert page.kpi_rental_count_card.isHidden() is True
    assert page.kpi_rental_amount_card.isHidden() is True
    assert page.kpi_rental_in_progress_card.isHidden() is True
    assert page.kpi_rental_returns_card.isHidden() is True


def test_customize_dialog_accept_updates_card_visibility_and_persists(qtbot, login_as, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    def _fake_exec(self):
        for checkbox in self._checkboxes.values():
            checkbox.setChecked(False)
        self._checkboxes["rental_count"].setChecked(True)
        self._checkboxes["rental_amount"].setChecked(True)
        self.accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("app.views.pages.dashboard_page.DashboardKpiSettingsDialog.exec", _fake_exec)

    page.customize_button.click()

    assert page.kpi_rental_count_card.isHidden() is False
    assert page.kpi_rental_amount_card.isHidden() is False
    assert page.kpi_articles_card.isHidden() is True


def test_kpi_selection_persists_across_page_rebuild_for_same_user(qtbot, login_as, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    def _fake_exec(self):
        for checkbox in self._checkboxes.values():
            checkbox.setChecked(False)
        self._checkboxes["rental_count"].setChecked(True)
        self.accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("app.views.pages.dashboard_page.DashboardKpiSettingsDialog.exec", _fake_exec)
    page.customize_button.click()

    # Même utilisateur (même ``stack``), nouvelle instance de page — simule
    # une fermeture/réouverture de l'application.
    reopened = _build_page(stack)
    qtbot.addWidget(reopened)

    assert reopened.kpi_rental_count_card.isHidden() is False
    assert reopened.kpi_articles_card.isHidden() is True


def test_reset_to_defaults_in_dialog_restores_historic_selection(qtbot, login_as, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)

    def _customize_to_rental_only(self):
        for checkbox in self._checkboxes.values():
            checkbox.setChecked(False)
        self._checkboxes["rental_count"].setChecked(True)
        self.accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("app.views.pages.dashboard_page.DashboardKpiSettingsDialog.exec", _customize_to_rental_only)
    page.customize_button.click()
    assert page.kpi_articles_card.isHidden() is True

    def _reset_then_save(self):
        self.reset_button.click()
        self.accept()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr("app.views.pages.dashboard_page.DashboardKpiSettingsDialog.exec", _reset_then_save)
    page.customize_button.click()

    assert page.kpi_articles_card.isHidden() is False
    assert page.kpi_rental_count_card.isHidden() is True


def test_rental_kpis_not_offered_to_role_without_location_view(qtbot, login_as) -> None:
    """§8 : « les KPI doivent être calculés uniquement à partir des données
    accessibles à l'utilisateur » — un rôle sans LOCATION_VIEW ne doit même
    pas pouvoir sélectionner les indicateurs Locations."""
    admin_stack, _ = login_as("Administrateur")
    role_id = next(r.id for r in admin_stack.roles.list_roles() if r.nom == "Consultation")
    current_codes = admin_stack.roles.get_role_permissions(role_id)
    admin_stack.roles.update_role_permissions(role_id, [c for c in current_codes if c != "LOCATION_VIEW"])

    stack, _ = login_as("Consultation")
    page = _build_page(stack)
    qtbot.addWidget(page)

    available_ids = {kpi.id for kpi in page._available_kpi_definitions()}
    assert "rental_count" not in available_ids
    assert page.kpi_rental_count_label.text() == "—"


# -- mission « Valorisation de l'identité visuelle » ---------------------------------
#
# Réutilise exclusivement ``CompanySettingsService`` (``stack.parameters``,
# même mécanisme que tests/test_settings_page.py) — jamais un second
# paramètre ni une seconde voie de configuration du logo/slogan.


def test_branding_header_hidden_when_neither_logo_nor_slogan_is_configured(qtbot, login_as) -> None:
    """§ « Prévoir un affichage propre lorsqu'aucun logo ou slogan n'est
    renseigné » : jamais un bandeau vide au-dessus des indicateurs."""
    stack, _ = login_as("Administrateur")

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page._branding_header.isHidden() is True
    assert page.branding_logo_label.isHidden() is True
    assert page.branding_slogan_label.isHidden() is True


def test_branding_header_shows_configured_slogan(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    stack.parameters.update_config(
        nom="Société", adresse=None, telephone=None, email=None, devise="XOF",
        slogan="La qualité à votre service",
    )

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page._branding_header.isHidden() is False
    assert page.branding_slogan_label.isHidden() is False
    assert page.branding_slogan_label.text() == "La qualité à votre service"
    assert page.branding_logo_label.isHidden() is True


def test_branding_header_shows_configured_logo_without_deformation(qtbot, login_as, tmp_path) -> None:
    stack, _ = login_as("Administrateur")
    logo_path = tmp_path / "logo.png"
    _make_test_logo(logo_path)
    stack.parameters.set_logo(logo_path)

    page = _build_page(stack)
    qtbot.addWidget(page)

    assert page._branding_header.isHidden() is False
    assert page.branding_logo_label.isHidden() is False
    pixmap = page.branding_logo_label.pixmap()
    assert pixmap is not None and not pixmap.isNull()
    # Jamais déformé : le ratio largeur/hauteur de l'image d'origine (2:1,
    # voir _make_test_logo) doit rester respecté après mise à l'échelle.
    assert pixmap.height() == 56  # _BRANDING_LOGO_MAX_HEIGHT
    assert pixmap.width() == 2 * pixmap.height()


def test_branding_header_updates_after_refresh_when_slogan_is_added(qtbot, login_as) -> None:
    """§ « Actualiser l'affichage lorsque le logo ou le slogan est modifié
    dans les paramètres » — même mécanisme que la devise (voir
    ``refresh()``), jamais un second canal de notification."""
    stack, _ = login_as("Administrateur")
    page = _build_page(stack)
    qtbot.addWidget(page)
    assert page._branding_header.isHidden() is True

    stack.parameters.update_config(
        nom="Société", adresse=None, telephone=None, email=None, devise="XOF", slogan="Nouvelle accroche",
    )
    page.refresh()

    assert page._branding_header.isHidden() is False
    assert page.branding_slogan_label.text() == "Nouvelle accroche"


def test_branding_header_updates_after_refresh_when_slogan_is_removed(qtbot, login_as) -> None:
    stack, _ = login_as("Administrateur")
    stack.parameters.update_config(
        nom="Société", adresse=None, telephone=None, email=None, devise="XOF", slogan="Accroche initiale",
    )
    page = _build_page(stack)
    qtbot.addWidget(page)
    assert page._branding_header.isHidden() is False

    stack.parameters.update_config(nom="Société", adresse=None, telephone=None, email=None, devise="XOF", slogan="")
    page.refresh()

    assert page._branding_header.isHidden() is True
    assert page.branding_slogan_label.isHidden() is True
