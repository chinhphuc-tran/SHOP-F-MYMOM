from .admin import AccountView, AuditView, DataView, DocumentsView
from .money import CashView, CustomerView, DepreciationView, ReportView
from .overview import DashboardView
from .products import ProductView
from .pos import PosView
from .sales import OrderView, ReturnView

ALL_VIEWS = [PosView, OrderView, ReturnView, ProductView, CustomerView, DepreciationView,
             DashboardView, CashView, ReportView, DocumentsView, DataView, AccountView, AuditView]
