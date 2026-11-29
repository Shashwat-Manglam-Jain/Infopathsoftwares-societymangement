from django.urls import path

from apps.core import views

app_name = 'core'

urlpatterns = [
    path('setup/', views.standard_setup, name='standard_setup'),
    path('setup-master/', views.setup_master, name='setup_master'),
    path('descriptions/', views.description_list, name='description_list'),
    path('descriptions/create/', views.description_create, name='description_create'),
    path('descriptions/<int:pk>/edit/', views.description_edit, name='description_edit'),
    path('descriptions/<int:pk>/delete/', views.description_delete, name='description_delete'),
]
