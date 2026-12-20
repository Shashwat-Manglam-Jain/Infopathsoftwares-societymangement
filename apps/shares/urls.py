from django.urls import path

from . import views

app_name = 'shares'

urlpatterns = [
    path('', views.share_list, name='list'),
    path('transfer/', views.share_transfer, name='transfer'),
    path('surrender/', views.share_surrender, name='surrender'),
    path('api/member-info/<int:member_id>/', views.share_member_info, name='member_info'),
    path('<int:pk>/', views.share_detail, name='detail'),
    path('receipt/<int:txn_id>/', views.ShareReceiptView.as_view(), name='receipt'),
]
