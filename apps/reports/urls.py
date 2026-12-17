from django.urls import path

from . import views
from .toolkit import toolkit_view

app_name = 'reports'

urlpatterns = [
    path('', views.report_index, name='index'),
    path('toolkit/', toolkit_view, name='toolkit'),
    path('trial-balance/', views.trial_balance, name='trial_balance'),
    path('profit-loss/', views.profit_loss, name='profit_loss'),
    path('balance-sheet/', views.balance_sheet, name='balance_sheet'),
    path('subsidiary-ledger/', views.subsidiary_ledger, name='subsidiary_ledger'),
    path('personal-ledger/', views.personal_ledger, name='personal_ledger'),
    path('cashbook/', views.cashbook_report, name='cashbook_report'),
    path('deposit-reports/', views.deposit_reports, name='deposit_reports'),
    path('loan-reports/', views.loan_reports, name='loan_reports'),
    path('balance-reports/', views.balance_reports, name='balance_reports'),
    path('enquiry/', views.enquiry, name='enquiry'),
    path('pigmmy-reports/', views.pigmmy_reports, name='pigmmy_reports'),
    path('notices/', views.notices, name='notices'),
    path('calculator/', views.calculator, name='calculator'),
    path('npa-report/', views.npa_report, name='npa_report'),
    path('agent-reconciliation/', views.agent_reconciliation, name='agent_reconciliation'),
    path('fixed-assets/', views.fixed_asset_report, name='fixed_asset_report'),
    path('customer-based/', views.customer_based_report, name='customer_based_report'),
    path('reprint/', views.reprint_report, name='reprint_report'),
    path('export-all/', views.export_all, name='export_all'),
]
