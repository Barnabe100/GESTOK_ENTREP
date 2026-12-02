"""Regroupe les services applicatifs construits au démarrage.

Évite de faire grossir indéfiniment la signature de ``MainWindow`` et de
``run_session`` à chaque nouveau module métier ; centralise aussi leur
construction (chaque service partage la même instance de
``PermissionService``, elle-même liée à l'unique ``AuthService`` de la
session). Réutilisé tel quel par les tests (voir ``tests/conftest.py``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.config.settings import Settings, get_settings
from app.services.articles.article_service import ArticleService
from app.services.audit.audit_service import AuditService
from app.services.auth.account_recovery_service import AccountRecoveryService
from app.services.auth.auth_service import AuthService
from app.services.auth.permission_service import PermissionService
from app.services.backups.backup_service import BackupService
from app.services.backups.external_backup_service import ExternalBackupService
from app.services.categories.category_service import CategoryService
from app.services.clients.client_service import ClientService
from app.services.dashboard.dashboard_service import DashboardService
from app.services.database_admin.database_admin_service import DatabaseAdminService
from app.services.documents.receipt_service import ReceiptService
from app.services.entries.entry_service import EntryService
from app.services.exit_reasons.exit_reason_service import ExitReasonService
from app.services.exits.exit_service import ExitService
from app.services.inventory.inventory_service import InventoryService
from app.services.licensing.activation_service import ActivationService
from app.services.licensing.feature_gate import FeatureGate
from app.services.licensing.license_server_client import UnconfiguredLicenseServerClient
from app.services.licensing.license_service import LicenseService
from app.services.licensing.permission_map import PERMISSION_TO_FEATURE
from app.services.licensing.public_key import PRODUCTION_PUBLIC_KEY_BYTES
from app.services.onboarding.onboarding_service import OnboardingService
from app.services.rentals.location_service import LocationService
from app.services.reports.report_service import ReportService
from app.services.roles.role_service import RoleService
from app.services.sales.sale_service import SaleService
from app.services.settings.company_settings_service import CompanySettingsService
from app.services.settings.theme_settings_service import ThemeSettingsService
from app.services.stock.movement_service import MovementService
from app.services.suppliers.supplier_service import SupplierService
from app.services.system.data_reset_service import DataResetService
from app.services.units.unite_article_service import UniteArticleService
from app.services.users.user_service import UserService


@dataclass
class ServiceRegistry:
    # Chantier D (synchronisation automatique) : ``MainWindow`` a besoin de
    # connaître le moteur actif (SQLite/PostgreSQL) de CETTE pile de
    # services précisément — jamais ``app.config.get_settings()`` (le
    # paramètre global du processus, qui peut différer de l'instance
    # ``Settings`` effectivement utilisée pour construire cette pile,
    # notamment en test) — voir ``build_service_registry`` ci-dessous.
    settings: Settings
    auth: AuthService
    permissions: PermissionService
    users: UserService
    categories: CategoryService
    suppliers: SupplierService
    clients: ClientService
    exit_reasons: ExitReasonService
    articles: ArticleService
    unites_article: UniteArticleService
    entries: EntryService
    exits: ExitService
    sales: SaleService
    inventory: InventoryService
    movements: MovementService
    reports: ReportService
    backups: BackupService
    external_backups: ExternalBackupService
    licenses: LicenseService
    activation: ActivationService
    dashboard: DashboardService
    parameters: CompanySettingsService
    theme: ThemeSettingsService
    documents: ReceiptService
    audit: AuditService
    roles: RoleService
    onboarding: OnboardingService
    data_reset: DataResetService
    account_recovery: AccountRecoveryService
    rentals: LocationService
    database_admin: DatabaseAdminService


def build_service_registry(
    settings: Optional[Settings] = None, license_public_key_bytes: bytes = PRODUCTION_PUBLIC_KEY_BYTES
) -> ServiceRegistry:
    """``license_public_key_bytes`` n'est jamais surchargée en production : le
    seul appelant qui la remplace est ``tests/conftest.py``, avec une clé de
    test éphémère (jamais la clé de production, et surtout jamais une clé
    privée — seule la clé publique correspondante est nécessaire ici)."""
    resolved_settings = settings or get_settings()
    auth_service = AuthService(settings)
    # PermissionService est construit sans FeatureGate : LicenseService en a
    # besoin pour vérifier LICENSE_VIEW/LICENSE_ACTIVATE (permissions non
    # soumises au contrôle de licence, voir permission_map.py), ce qui
    # empêcherait une construction directe FeatureGate -> PermissionService.
    permission_service = PermissionService(auth_service, permission_to_feature=PERMISSION_TO_FEATURE)
    license_service = LicenseService(permission_service, settings, public_key_bytes=license_public_key_bytes)
    permission_service.set_feature_gate(FeatureGate(license_service))
    # ActivationService orchestre le CHOIX de mode (LOCAL/SERVER) autour de
    # LicenseService, qui reste l'unique autorité de validation
    # cryptographique — une seule instance de LicenseService, jamais
    # dupliquée. UnconfiguredLicenseServerClient est la seule implémentation
    # de LicenseServerClient tant que le serveur TechNova n'existe pas.
    activation_service = ActivationService(
        license_service, UnconfiguredLicenseServerClient(), permission_service, settings
    )
    report_service = ReportService(permission_service, settings)
    backup_service = BackupService(permission_service, settings)
    external_backup_service = ExternalBackupService(backup_service, permission_service, settings)
    sale_service = SaleService(permission_service, settings)
    rental_service = LocationService(permission_service, settings)

    return ServiceRegistry(
        settings=resolved_settings,
        auth=auth_service,
        permissions=permission_service,
        users=UserService(permission_service, settings, license_service=license_service),
        categories=CategoryService(permission_service, settings),
        suppliers=SupplierService(permission_service, settings),
        clients=ClientService(permission_service, settings),
        exit_reasons=ExitReasonService(permission_service, settings),
        articles=ArticleService(permission_service, settings),
        unites_article=UniteArticleService(permission_service, settings),
        entries=EntryService(permission_service, settings),
        exits=ExitService(permission_service, settings),
        sales=sale_service,
        inventory=InventoryService(permission_service, settings),
        movements=MovementService(permission_service, settings),
        reports=report_service,
        backups=backup_service,
        external_backups=external_backup_service,
        licenses=license_service,
        activation=activation_service,
        dashboard=DashboardService(permission_service, report_service, sale_service, rental_service, settings),
        parameters=CompanySettingsService(permission_service, settings),
        theme=ThemeSettingsService(permission_service, settings),
        documents=ReceiptService(permission_service, settings),
        audit=AuditService(permission_service, settings),
        roles=RoleService(permission_service, settings),
        onboarding=OnboardingService(settings),
        data_reset=DataResetService(permission_service, backup_service, settings),
        account_recovery=AccountRecoveryService(permission_service, settings),
        rentals=rental_service,
        database_admin=DatabaseAdminService(permission_service, settings),
    )
