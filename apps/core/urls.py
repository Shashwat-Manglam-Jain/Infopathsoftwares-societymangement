from django.urls import path

from apps.core import views

app_name = 'core'

urlpatterns = [
    path('data-import/', views.data_import, name='data_import'),
]
