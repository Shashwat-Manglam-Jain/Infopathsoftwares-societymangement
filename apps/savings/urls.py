from django.urls import path

from . import views

app_name = 'savings'

urlpatterns = [
    path('', views.savings_list, name='list'),
    path('create/', views.savings_create, name='create'),
    path('<int:pk>/', views.savings_detail, name='detail'),
    path('<int:pk>/edit/', views.savings_edit, name='edit'),
    path('<int:pk>/statement/', views.savings_statement, name='statement'),
    path('receipt/<int:txn_id>/', views.DepositReceiptView.as_view(), name='receipt'),
    path('passbook/<int:account_id>/', views.PassbookPrintView.as_view(), name='passbook'),
    path('api/account-type-rate/', views.account_type_rate_api, name='account_type_rate_api'),
    path('api/member-accounts/', views.member_savings_api, name='member_savings_api'),
    path('<int:pk>/reverse/<int:txn_id>/', views.savings_reverse_txn, name='reverse_txn'),
    path('<int:pk>/joint-holders/', views.joint_holders, name='joint_holders'),
    path('joint-holder/<int:holder_pk>/delete/', views.joint_holder_delete, name='joint_holder_delete'),
]
