"""Page Paramètres : profil de l'entreprise cliente (nom, coordonnées),
devise d'affichage, logo client — réservée à l'Administrateur
(``SETTINGS_VIEW``/``SETTINGS_UPDATE``).

Le logo géré ici est celui de l'entreprise cliente, destiné aux futurs
reçus/documents PDF qui la concernent : entièrement distinct du logo
StockManager/SM (identité du produit), ni affiché ni modifiable depuis
cette page.
"""
from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.models.enums import StatutLocation
from app.resources import AppTheme, DEFAULT_THEME, contrasting_text_color, load_stylesheet
from app.services.auth.account_recovery_service import AccountRecoveryService
from app.services.auth.permission_service import PermissionService
from app.services.rentals.location_service import LocationService
from app.services.settings.company_settings_service import (
    CompanySettingsConfig,
    CompanySettingsService,
    DEFAULT_RECEIPT_FOOTER,
    SUPPORTED_CURRENCIES,
    is_multi_price_enabled,
    is_rental_module_enabled,
)
from app.services.settings.theme_settings_service import ThemeSettingsService
from app.utils.exceptions import AppError
from app.views.common import build_required_field_legend, confirm_action, required_label
from app.views.recovery_code_display_dialog import RecoveryCodeDisplayDialog

# Mission « Valorisation de l'identité visuelle », Priorité 2 — même motif
# que ``theme_settings_service._HEX_COLOR_RE`` (dupliqué volontairement,
# cette page ne doit jamais dépendre d'un détail d'implémentation privé du
# service) : valide la saisie AVANT tout envoi au service, pour un retour
# immédiat (aperçu) sans attendre un aller-retour ``update_theme``.
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_THEME_FIELDS: tuple[tuple[str, str], ...] = (
    ("primary", "Couleur principale (boutons, actions)"),
    ("secondary", "Couleur secondaire (survol des menus)"),
    ("menu_background", "Couleur de fond des menus"),
    ("menu_text", "Couleur du texte des menus"),
    ("menu_selected", "Couleur des éléments de menu sélectionnés"),
)

# Lot 16 : seul le statut EN_COURS représente une location « encore en
# cours » au sens de la décision métier (le départ, CONFIRMEE -> EN_COURS,
# est le seul moment où LocationService décrémente réellement le stock —
# voir sa docstring de module : BROUILLON/CONFIRMEE ne réservent rien
# physiquement et peuvent être modifiées/annulées/supprimées sans aucune
# conséquence sur le stock, les paiements ou la caution). Avertir aussi
# pour BROUILLON/CONFIRMEE élargirait l'avertissement sans justification
# opérationnelle réelle.
_ONGOING_LOCATION_STATUSES = (StatutLocation.EN_COURS,)

_LOGO_PREVIEW_SIZE = 160


class SettingsPage(QWidget):
    def __init__(
        self,
        settings_service: CompanySettingsService,
        permission_service: PermissionService,
        account_recovery_service: AccountRecoveryService,
        rental_service: LocationService,
        theme_service: ThemeSettingsService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings_service = settings_service
        self._permissions = permission_service
        self._account_recovery_service = account_recovery_service
        self._rental_service = rental_service
        self._theme_service = theme_service
        # {nom de champ -> (bouton pastille, champ hexadécimal)}, rempli par
        # _build_theme_group() — voir cette méthode.
        self._theme_fields: dict[str, tuple[QPushButton, QLineEdit]] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Zone défilante (Lot 22, anomalie C) : regroupe les sections —
        # même principe déjà établi dans ``SaleDetailDialog`` (Lot 15) —
        # pour qu'un empilement de groupes plus haut que l'espace disponible
        # (notamment sous Windows, où les métriques de police par défaut
        # diffèrent) défile au lieu de comprimer les champs des
        # ``QFormLayout`` ou de couper l'aperçu du logo.
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(scroll_area)
        content_layout = QVBoxLayout(content)
        content_layout.addWidget(self._build_profile_group())
        content_layout.addWidget(self._build_logo_group())
        content_layout.addWidget(self._build_receipt_footer_group())
        content_layout.addWidget(self._build_theme_group())
        content_layout.addWidget(self._build_modules_group())
        content_layout.addWidget(self._build_security_group())
        content_layout.addStretch(1)

        scroll_area.setWidget(content)
        layout.addWidget(scroll_area)

        self._load_config_into_form()
        self._load_modules_into_form()
        self._load_theme_into_form()

    # -- profil de l'entreprise -----------------------------------------------

    def _build_profile_group(self) -> QGroupBox:
        group = QGroupBox("Informations de l'entreprise", self)
        form = QFormLayout(group)

        self.nom_edit = QLineEdit(self)
        form.addRow(required_label("Nom de l'entreprise"), self.nom_edit)

        self.adresse_edit = QLineEdit(self)
        form.addRow("Adresse", self.adresse_edit)

        self.telephone_edit = QLineEdit(self)
        form.addRow("Téléphone", self.telephone_edit)

        self.email_edit = QLineEdit(self)
        form.addRow("Email", self.email_edit)

        self.devise_combo = QComboBox(self)
        self.devise_combo.addItems(sorted(SUPPORTED_CURRENCIES))
        form.addRow(required_label("Devise"), self.devise_combo)

        # Mission « Valorisation de l'identité visuelle » : affiché en
        # complément du logo sur le tableau de bord (voir ``DashboardPage``).
        self.slogan_edit = QLineEdit(self)
        self.slogan_edit.setPlaceholderText("Ex. « La qualité à votre service »")
        form.addRow("Slogan", self.slogan_edit)

        can_update = self._permissions.has_permission("SETTINGS_UPDATE")
        for widget in (
            self.nom_edit, self.adresse_edit, self.telephone_edit, self.email_edit, self.devise_combo,
            self.slogan_edit,
        ):
            widget.setEnabled(can_update)

        self.save_profile_button = QPushButton("Enregistrer", self)
        self.save_profile_button.setProperty("variant", "primary")
        self.save_profile_button.setEnabled(can_update)
        form.addRow(self.save_profile_button)

        form.addRow(build_required_field_legend(self))

        self.save_profile_button.clicked.connect(self._on_save_profile_clicked)

        return group

    def _load_config_into_form(self) -> None:
        try:
            config = self._settings_service.get_config()
        except AppError:
            return
        self._apply_config_to_form(config)

    def _apply_config_to_form(self, config: CompanySettingsConfig) -> None:
        self.nom_edit.setText(config.nom or "")
        self.adresse_edit.setText(config.adresse or "")
        self.telephone_edit.setText(config.telephone or "")
        self.email_edit.setText(config.email or "")
        self.slogan_edit.setText(config.slogan or "")
        index = self.devise_combo.findText(config.devise)
        if index != -1:
            self.devise_combo.setCurrentIndex(index)
        self._apply_logo_preview(config)
        self.receipt_footer_edit.setText(config.recu_pied_de_page)

    def _on_save_profile_clicked(self) -> None:
        self._save_profile()

    def _save_profile(self) -> bool:
        """Isolé de ``_on_save_profile_clicked`` pour rester testable sans
        dialogue modal."""
        try:
            self._settings_service.update_config(
                nom=self.nom_edit.text(),
                adresse=self.adresse_edit.text(),
                telephone=self.telephone_edit.text(),
                email=self.email_edit.text(),
                devise=self.devise_combo.currentText(),
                slogan=self.slogan_edit.text(),
            )
            QMessageBox.information(
                self, "Paramètres enregistrés", "Les paramètres de l'entreprise ont été enregistrés."
            )
        except AppError as exc:
            QMessageBox.warning(self, "Enregistrement refusé", str(exc))
            return False
        self._load_config_into_form()
        return True

    # -- logo de l'entreprise cliente -------------------------------------------

    def _build_logo_group(self) -> QGroupBox:
        group = QGroupBox("Logo de l'entreprise cliente", self)
        layout = QVBoxLayout(group)

        self.logo_preview_label = QLabel(self)
        self.logo_preview_label.setFixedSize(_LOGO_PREVIEW_SIZE, _LOGO_PREVIEW_SIZE)
        self.logo_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview_label.setStyleSheet("border: 1px solid palette(mid);")
        layout.addWidget(self.logo_preview_label)

        can_update = self._permissions.has_permission("SETTINGS_UPDATE")

        buttons_row = QHBoxLayout()
        self.choose_logo_button = QPushButton("Choisir un logo…", self)
        self.choose_logo_button.setEnabled(can_update)
        buttons_row.addWidget(self.choose_logo_button)

        self.clear_logo_button = QPushButton("Supprimer le logo", self)
        self.clear_logo_button.setProperty("variant", "danger")
        self.clear_logo_button.setEnabled(can_update)
        buttons_row.addWidget(self.clear_logo_button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)

        self.choose_logo_button.clicked.connect(self._on_choose_logo_clicked)
        self.clear_logo_button.clicked.connect(self._on_clear_logo_clicked)

        return group

    def _apply_logo_preview(self, config: CompanySettingsConfig) -> None:
        if config.logo_path is not None and config.logo_path.exists():
            pixmap = QPixmap(str(config.logo_path))
            if not pixmap.isNull():
                self.logo_preview_label.setPixmap(
                    pixmap.scaled(
                        _LOGO_PREVIEW_SIZE, _LOGO_PREVIEW_SIZE,
                        Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
                    )
                )
                return
        self.logo_preview_label.setPixmap(QPixmap())
        self.logo_preview_label.setText("Aucun logo")

    def _on_choose_logo_clicked(self) -> None:
        file_path, _filter = QFileDialog.getOpenFileName(
            self, "Choisir un logo", "", "Images (*.png *.jpg *.jpeg)"
        )
        if not file_path:
            return
        self._set_logo_from_file(file_path)

    def _set_logo_from_file(self, file_path: str) -> bool:
        """Isolé de ``_on_choose_logo_clicked`` pour rester testable sans
        dialogue modal de sélection de fichier."""
        try:
            self._settings_service.set_logo(file_path)
            QMessageBox.information(self, "Logo mis à jour", "Le logo de l'entreprise a été mis à jour.")
        except AppError as exc:
            QMessageBox.warning(self, "Logo refusé", str(exc))
            return False
        self._load_config_into_form()
        return True

    # -- pied de reçu (Lot 21 — reçu unifié) --------------------------------------

    def _build_receipt_footer_group(self) -> QGroupBox:
        group = QGroupBox("Pied de reçu", self)
        form = QFormLayout(group)

        self.receipt_footer_edit = QLineEdit(self)
        self.receipt_footer_edit.setPlaceholderText(DEFAULT_RECEIPT_FOOTER)
        form.addRow("Phrase affichée en bas du reçu", self.receipt_footer_edit)

        hint = QLabel(
            "Laissez ce champ vide pour n'imprimer aucun pied de reçu.", group
        )
        hint.setWordWrap(True)
        form.addRow(hint)

        can_update = self._permissions.has_permission("SETTINGS_UPDATE")
        self.receipt_footer_edit.setEnabled(can_update)

        self.save_receipt_footer_button = QPushButton("Enregistrer", self)
        self.save_receipt_footer_button.setProperty("variant", "primary")
        self.save_receipt_footer_button.setEnabled(can_update)
        form.addRow(self.save_receipt_footer_button)

        self.save_receipt_footer_button.clicked.connect(self._on_save_receipt_footer_clicked)

        return group

    def _on_save_receipt_footer_clicked(self) -> None:
        self._save_receipt_footer()

    def _save_receipt_footer(self) -> bool:
        """Isolé de ``_on_save_receipt_footer_clicked`` pour rester testable
        sans boîte modale. La modification ne touche jamais les ventes ou
        paiements déjà enregistrés (voir ``CompanySettingsService.set_receipt_footer``,
        une simple clé de paramètres) — seuls les futurs reçus imprimés en
        tiennent compte."""
        try:
            self._settings_service.set_receipt_footer(self.receipt_footer_edit.text())
            QMessageBox.information(
                self, "Paramètres enregistrés", "Le pied de reçu a été mis à jour."
            )
        except AppError as exc:
            QMessageBox.warning(self, "Enregistrement refusé", str(exc))
            return False
        self._load_config_into_form()
        return True

    # -- personnalisation des couleurs (mission « Valorisation de l'identité
    #    visuelle », Priorité 2) ---------------------------------------------------

    def _build_theme_group(self) -> QGroupBox:
        """5 couleurs personnalisables, jamais plus : les couleurs
        fonctionnelles (succès/erreur/avertissement/information) restent
        toujours fixes, quel que soit ce réglage (voir
        ``app.resources.AppTheme``/``_theme_tokens`` — ce groupe ne fait
        qu'appeler ``ThemeSettingsService``, jamais une seconde logique de
        validation ou de persistance)."""
        group = QGroupBox("Personnalisation des couleurs", self)
        layout = QVBoxLayout(group)

        description = QLabel(
            "Adaptez les couleurs des boutons, des actions et de la navigation à "
            "l'identité visuelle de votre entreprise. Les couleurs de statut (succès, "
            "erreur, avertissement) ne sont jamais modifiées.",
            self,
        )
        description.setWordWrap(True)
        description.setProperty("role", "secondary")
        layout.addWidget(description)

        can_update = self._permissions.has_permission("SETTINGS_UPDATE")
        form = QFormLayout()
        for field_name, label in _THEME_FIELDS:
            swatch, hex_edit = self._build_color_picker_row(field_name, can_update)
            row = QHBoxLayout()
            row.addWidget(swatch)
            row.addWidget(hex_edit)
            row.addStretch(1)
            form.addRow(label, row)
            self._theme_fields[field_name] = (swatch, hex_edit)
        layout.addLayout(form)

        layout.addLayout(self._build_theme_preview())

        buttons_row = QHBoxLayout()
        self.save_theme_button = QPushButton("Enregistrer les couleurs", self)
        self.save_theme_button.setProperty("variant", "primary")
        self.save_theme_button.setEnabled(can_update)
        buttons_row.addWidget(self.save_theme_button)
        self.reset_theme_button = QPushButton("Réinitialiser les couleurs par défaut", self)
        self.reset_theme_button.setEnabled(can_update)
        buttons_row.addWidget(self.reset_theme_button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)

        self.save_theme_button.clicked.connect(self._on_save_theme_clicked)
        self.reset_theme_button.clicked.connect(self._on_reset_theme_clicked)

        return group

    def _build_color_picker_row(self, field_name: str, can_update: bool) -> tuple[QPushButton, QLineEdit]:
        """Pastille cliquable (``QColorDialog``) + saisie HEX directe — les
        deux restent toujours synchronisées entre elles, jamais une
        incohérence entre la couleur affichée et le code texte."""
        swatch = QPushButton(self)
        swatch.setFixedSize(28, 28)
        swatch.setToolTip("Choisir une couleur…")
        swatch.setEnabled(can_update)

        hex_edit = QLineEdit(self)
        hex_edit.setPlaceholderText(getattr(DEFAULT_THEME, field_name))
        hex_edit.setMaxLength(7)
        hex_edit.setFixedWidth(90)
        hex_edit.setEnabled(can_update)

        def _apply_swatch(hex_value: str) -> None:
            swatch.setStyleSheet(
                f"background-color: {hex_value}; border: 1px solid #94A3B8; border-radius: 4px;"
            )

        def _on_text_changed(text: str) -> None:
            if _HEX_COLOR_RE.match(text):
                _apply_swatch(text)
            self._update_theme_preview()

        def _on_swatch_clicked() -> None:
            current = hex_edit.text()
            initial = QColor(current) if _HEX_COLOR_RE.match(current) else QColor(getattr(DEFAULT_THEME, field_name))
            color = QColorDialog.getColor(initial, self, "Choisir une couleur")
            if color.isValid():
                hex_edit.setText(color.name().upper())

        hex_edit.textChanged.connect(_on_text_changed)
        swatch.clicked.connect(_on_swatch_clicked)
        return swatch, hex_edit

    def _build_theme_preview(self) -> QHBoxLayout:
        """Aperçu non interactif, mis à jour à chaque changement de couleur
        (voir :meth:`_update_theme_preview`) — jamais besoin d'enregistrer
        pour voir l'effet d'un choix."""
        row = QHBoxLayout()

        self.theme_preview_menu = QFrame(self)
        self.theme_preview_menu.setFixedSize(170, 104)
        menu_layout = QVBoxLayout(self.theme_preview_menu)
        menu_layout.setContentsMargins(8, 8, 8, 8)
        menu_layout.setSpacing(4)
        self.theme_preview_menu_text_label = QLabel("Articles", self.theme_preview_menu)
        self.theme_preview_menu_selected_label = QLabel("Ventes", self.theme_preview_menu)
        self.theme_preview_menu_hover_label = QLabel("Stocks", self.theme_preview_menu)
        for label in (
            self.theme_preview_menu_text_label, self.theme_preview_menu_selected_label,
            self.theme_preview_menu_hover_label,
        ):
            label.setContentsMargins(6, 4, 6, 4)
            menu_layout.addWidget(label)
        row.addWidget(self.theme_preview_menu)

        self.theme_preview_button = QPushButton("Exemple de bouton", self)
        self.theme_preview_button.setEnabled(False)  # jamais cliquable : un aperçu seulement.
        row.addWidget(self.theme_preview_button)
        row.addStretch(1)
        return row

    def _theme_field_hex(self, field_name: str) -> str:
        """Valeur hexadécimale saisie pour ce champ, ou la valeur par
        défaut si la saisie en cours est invalide/incomplète — jamais une
        exception ni un aperçu cassé pendant que l'utilisateur tape
        encore."""
        _, hex_edit = self._theme_fields[field_name]
        text = hex_edit.text().strip()
        return text if _HEX_COLOR_RE.match(text) else getattr(DEFAULT_THEME, field_name)

    def _update_theme_preview(self) -> None:
        primary = self._theme_field_hex("primary")
        secondary = self._theme_field_hex("secondary")
        menu_background = self._theme_field_hex("menu_background")
        menu_text = self._theme_field_hex("menu_text")
        menu_selected = self._theme_field_hex("menu_selected")

        self.theme_preview_menu.setStyleSheet(f"background-color: {menu_background}; border-radius: 6px;")
        self.theme_preview_menu_text_label.setStyleSheet(f"color: {menu_text}; background: transparent;")
        self.theme_preview_menu_selected_label.setStyleSheet(
            f"background-color: {menu_selected}; color: {contrasting_text_color(menu_selected)}; "
            "border-radius: 4px; font-weight: 600;"
        )
        self.theme_preview_menu_hover_label.setStyleSheet(
            f"background-color: {secondary}; color: {contrasting_text_color(secondary)}; border-radius: 4px;"
        )
        self.theme_preview_button.setStyleSheet(
            f"background-color: {primary}; color: {contrasting_text_color(primary)}; "
            "border-radius: 6px; padding: 6px 12px; font-weight: 600; border: none;"
        )

    def _load_theme_into_form(self) -> None:
        try:
            theme = self._theme_service.get_theme()
        except AppError:
            theme = DEFAULT_THEME
        for field_name, (_, hex_edit) in self._theme_fields.items():
            hex_edit.setText(getattr(theme, field_name))
        self._update_theme_preview()

    def _on_save_theme_clicked(self) -> None:
        self._save_theme()

    def _save_theme(self) -> bool:
        """Isolé de ``_on_save_theme_clicked`` pour rester testable sans
        boîte modale. Applique le nouveau thème au ``QApplication`` courant
        immédiatement après l'enregistrement (voir :meth:`_apply_theme_live`)
        — une page déjà construite avant ce changement (ex. le tableau de
        bord) ne reconstruit pas ses propres widgets pour autant : seule une
        réouverture de la page (ou un redémarrage) reflète entièrement le
        nouveau thème sur celle-ci, d'où le message ci-dessous."""
        try:
            theme = self._theme_service.update_theme(
                primary=self._theme_field_hex("primary"),
                secondary=self._theme_field_hex("secondary"),
                menu_background=self._theme_field_hex("menu_background"),
                menu_text=self._theme_field_hex("menu_text"),
                menu_selected=self._theme_field_hex("menu_selected"),
            )
            self._apply_theme_live(theme)
            QMessageBox.information(
                self, "Couleurs enregistrées",
                "Les couleurs personnalisées ont été enregistrées et seront appliquées à "
                "toute l'application. Fermez et rouvrez les pages déjà affichées pour "
                "qu'elles reflètent entièrement le nouveau thème.",
            )
        except AppError as exc:
            QMessageBox.warning(self, "Enregistrement refusé", str(exc))
            return False
        self._load_theme_into_form()
        return True

    def _on_reset_theme_clicked(self) -> None:
        self._reset_theme()

    def _reset_theme(self) -> bool:
        if not confirm_action(
            self, "Réinitialiser les couleurs",
            "Voulez-vous vraiment restaurer les couleurs par défaut de StockManager ?",
        ):
            return False
        theme = self._theme_service.reset_to_default()
        self._apply_theme_live(theme)
        self._load_theme_into_form()
        QMessageBox.information(self, "Couleurs réinitialisées", "Les couleurs par défaut ont été restaurées.")
        return True

    def _apply_theme_live(self, theme: AppTheme) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(load_stylesheet(theme))

    # -- modules optionnels (Lot 16) ---------------------------------------------

    def _build_modules_group(self) -> QGroupBox:
        group = QGroupBox("Modules optionnels", self)
        layout = QVBoxLayout(group)

        self.locations_module_checkbox = QCheckBox("Activer le module Location", self)
        layout.addWidget(self.locations_module_checkbox)

        # Mission « Gestion configurable des prix multiples » — même
        # principe exactement que la case ci-dessus (voir
        # ``is_multi_price_enabled``/``set_multi_price_enabled``) : une
        # case supplémentaire dans ce même groupe, jamais une nouvelle
        # section ni une refonte de cette page.
        self.multi_price_checkbox = QCheckBox("Autoriser plusieurs prix par article", self)
        layout.addWidget(self.multi_price_checkbox)
        multi_price_description = QLabel(
            "Permettre de définir plusieurs prix pour un même article et de sélectionner le "
            "prix applicable lors d'une vente ou d'une location.", self,
        )
        multi_price_description.setWordWrap(True)
        multi_price_description.setProperty("role", "secondary")
        layout.addWidget(multi_price_description)

        can_update = self._permissions.has_permission("SETTINGS_UPDATE")
        self.locations_module_checkbox.setEnabled(can_update)
        self.multi_price_checkbox.setEnabled(can_update)

        self.save_modules_button = QPushButton("Enregistrer", self)
        self.save_modules_button.setProperty("variant", "primary")
        self.save_modules_button.setEnabled(can_update)
        layout.addWidget(self.save_modules_button)

        self.save_modules_button.clicked.connect(self._on_save_modules_clicked)

        return group

    def _load_modules_into_form(self) -> None:
        self.locations_module_checkbox.setChecked(is_rental_module_enabled())
        self.multi_price_checkbox.setChecked(is_multi_price_enabled())

    def _has_ongoing_locations(self) -> bool:
        """Utilisée uniquement pour l'avertissement non bloquant avant une
        désactivation — ``LocationService.list_locations`` existant,
        jamais modifié ni dupliqué ; le filtrage « en cours » reste une
        simple lecture du statut déjà exposé par ``LocationSummary``."""
        try:
            locations = self._rental_service.list_locations()
        except AppError:
            return False
        return any(location.statut in _ONGOING_LOCATION_STATUSES for location in locations)

    def _on_save_modules_clicked(self) -> None:
        self._save_modules()

    def _save_modules(self) -> bool:
        """Isolé de ``_on_save_modules_clicked`` pour rester testable sans
        boîte modale. Le changement prend effet à la prochaine ouverture de
        la fenêtre principale (navigation calculée une fois à la
        construction, voir ``MainWindow``) — jamais en direct dans cette
        même session."""
        enabled = self.locations_module_checkbox.isChecked()
        is_deactivating = not enabled and is_rental_module_enabled()
        if is_deactivating and self._has_ongoing_locations():
            if not confirm_action(
                self, "Confirmation",
                "Des locations sont encore en cours (article(s) remis au client, retour non "
                "effectué). Désactiver le module Location rendra leur suivi opérationnel "
                "(retour, paiement, caution) inaccessible jusqu'à réactivation — aucune donnée "
                "ni aucun statut ne sera modifié. Voulez-vous vraiment continuer ?",
            ):
                return False

        multi_price_enabled = self.multi_price_checkbox.isChecked()
        try:
            self._settings_service.set_rental_module_enabled(enabled)
            self._settings_service.set_multi_price_enabled(multi_price_enabled)
            QMessageBox.information(
                self, "Paramètres enregistrés",
                "Les modules optionnels ont été mis à jour. Le module Location prendra effet "
                "à la prochaine ouverture de la fenêtre principale ; le choix des prix "
                "multiples s'applique immédiatement aux nouvelles ventes et locations.",
            )
        except AppError as exc:
            QMessageBox.warning(self, "Enregistrement refusé", str(exc))
            return False
        self._load_modules_into_form()
        return True

    # -- récupération administrateur --------------------------------------------

    def _build_security_group(self) -> QGroupBox:
        group = QGroupBox("Sécurité — récupération administrateur", self)
        layout = QVBoxLayout(group)

        notice = QLabel(
            "Génère un code de récupération à usage unique pour votre propre "
            "compte, utilisable depuis l'écran de connexion en cas de mot de "
            "passe oublié. Régénérer un code invalide immédiatement le précédent.",
            self,
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)

        can_manage = self._permissions.has_permission("ADMIN_RECOVERY_MANAGE")
        self.generate_recovery_code_button = QPushButton("Générer un nouveau code de récupération", self)
        self.generate_recovery_code_button.setEnabled(can_manage)
        layout.addWidget(self.generate_recovery_code_button)

        self.generate_recovery_code_button.clicked.connect(self._on_generate_recovery_code_clicked)

        return group

    def _on_generate_recovery_code_clicked(self) -> None:
        if not confirm_action(
            self, "Confirmation",
            "Générer un nouveau code de récupération ? Le code actuel (s'il en existe un) sera "
            "immédiatement invalidé.",
        ):
            return
        self._generate_recovery_code()

    def _generate_recovery_code(self) -> Optional[str]:
        """Isolé de ``_on_generate_recovery_code_clicked`` pour rester
        testable sans boîte de confirmation modale (même principe que
        ``_clear_logo``)."""
        try:
            code = self._account_recovery_service.generate_code()
        except AppError as exc:
            QMessageBox.warning(self, "Génération refusée", str(exc))
            return None
        RecoveryCodeDisplayDialog(code, parent=self).exec()
        return code

    def _on_clear_logo_clicked(self) -> None:
        if not confirm_action(self, "Confirmation", "Voulez-vous vraiment supprimer le logo de l'entreprise ?"):
            return
        self._clear_logo()

    def _clear_logo(self) -> bool:
        """Isolé de ``_on_clear_logo_clicked`` pour rester testable sans
        boîte de confirmation modale."""
        try:
            self._settings_service.clear_logo()
        except AppError as exc:
            QMessageBox.warning(self, "Suppression refusée", str(exc))
            return False
        self._load_config_into_form()
        return True
