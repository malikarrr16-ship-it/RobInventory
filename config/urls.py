from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from inventory import views as i
from operations import views as o
from reports import views as r

urlpatterns = [
    path('admin/', admin.site.urls),
    path('login/', auth_views.LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('', i.dashboard, name='dashboard'),
    path('equipment/', i.equipment_list, name='equipment_list'),
    path('equipment/add/', i.equipment_form, name='equipment_add'),
    path('equipment/<int:pk>/', i.equipment_detail, name='equipment_detail'),
    path('equipment/<int:pk>/edit/', i.equipment_form, name='equipment_edit'),
    path('equipment/<int:equipment_pk>/unit/', i.unit_form, name='unit_add'),
    path('equipment/<int:equipment_pk>/movement/', o.movement_form, name='movement_add'),
    path('categories/', i.category_list, name='category_list'),
    path('categories/add/', i.category_form, name='category_add'),
    path('categories/<int:pk>/edit/', i.category_form, name='category_edit'),
    path('locations/', i.location_list, name='location_list'),
    path('locations/add/', i.location_form, name='location_add'),
    path('locations/quick-add/', i.location_quick_create, name='location_quick_create'),
    path('locations/<int:pk>/edit/', i.location_form, name='location_edit'),
    path('archive/<str:kind>/<int:pk>/', i.archive, name='archive'),
    path('restore/<str:kind>/<int:pk>/', i.restore_directory, name='restore_directory'),
    path('users/', i.user_list, name='user_list'),
    path('users/add/', i.user_form, name='user_add'),
    path('users/<int:pk>/edit/', i.user_form, name='user_edit'),
    path('audit/', i.audit_list, name='audit_list'),
    path('malfunctions/', o.malfunction_list, name='malfunction_list'),
    path('malfunctions/add/', o.malfunction_form, name='malfunction_add'),
    path('malfunctions/<int:pk>/', o.malfunction_detail, name='malfunction_detail'),
    path('malfunctions/<int:pk>/status/', o.malfunction_status, name='malfunction_status'),
    path('malfunctions/<int:malfunction_pk>/repair/', o.repair_form, name='repair_add'),
    path('repairs/<int:pk>/complete/', o.repair_complete, name='repair_complete'),
    path('issues/', o.issue_list, name='issue_list'),
    path('issues/add/', o.issue_form, name='issue_add'),
    path('issues/<int:pk>/', o.issue_detail, name='issue_detail'),
    path('issue-items/<int:pk>/return/', o.return_form, name='return_item'),
    path('inventory/', o.inventory_list, name='inventory_list'),
    path('inventory/add/', o.inventory_form, name='inventory_add'),
    path('inventory/<int:pk>/', o.inventory_detail, name='inventory_detail'),
    path('inventory/item/<int:pk>/count/', o.inventory_count, name='inventory_count'),
    path('inventory/<int:pk>/complete/', o.inventory_complete, name='inventory_complete'),
    path('reports/', r.reports, name='reports'),
] + (static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT) if settings.DEBUG else [])
