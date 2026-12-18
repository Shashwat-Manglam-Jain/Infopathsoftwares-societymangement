from django.urls import path

from apps.core import views

app_name = 'core'

urlpatterns = [
    path('data-import/', views.data_import, name='data_import'),
    path('data-import/status/<str:task_id>/', views.import_status, name='import_status'),
    path('data-export/', views.data_export, name='data_export'),
    path('data-export/status/<str:task_id>/', views.export_status, name='export_status'),
    path('data-export/download/<str:task_id>/', views.export_download, name='export_download'),
    path('import-check/', views.active_import_check, name='active_import_check'),
    path('data-import/detect-sheets/', views.detect_sheets, name='detect_sheets'),
    path('data-import/legacy-sheets/', views.legacy_import_sheets, name='legacy_import_sheets'),
]
