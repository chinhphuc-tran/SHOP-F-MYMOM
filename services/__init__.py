"""Điểm tập hợp các service dùng chung một CSDL."""
from repositories import Database

from .auth import AuthService, SettingsService
from .catalog import CatalogService
from .customers import CustomerService
from .data import AttachmentService, BackupService, DraftService, ImportService
from .external import ExchangeRateService
from .finance import DepreciationService, FinanceService
from .reports import ReportService
from .returns import ReturnService
from .sales import SalesService
from .validators import AppError, PermissionDenied


class Services:
    def __init__(self, db: Database):
        self.db = db
        self.auth = AuthService(db)
        self.settings = SettingsService(db)
        self.catalog = CatalogService(db)
        self.customers = CustomerService(db)
        self.sales = SalesService(db)
        self.returns = ReturnService(db)
        self.finance = FinanceService(db)
        self.depreciation = DepreciationService(db)
        self.reports = ReportService(db)
        self.backup = BackupService(db)
        self.imports = ImportService(db)
        self.attachments = AttachmentService(db)
        self.drafts = DraftService(db)
        self.rates = ExchangeRateService(db)


__all__ = ["Services", "AppError", "PermissionDenied"]
